#!/usr/bin/env python3
"""GOJO live glory reader - reads ANIMEHUN glory from the server.

The server returns the guild data on /GetClanMainPageInfo. The
response holds the guild info AND a list of recent glory events:
each event is (account id, glory amount, type, time). A bot's
"glory this week" is the sum of its type-1 events.

Proven 2026-12-09 by a live wire dump: the sums matched the
in-game guild screen exactly at 00:24 (only one event before then:
GOJO_S2QH92 = 107, the rest 0). Confirm the numbers against the
game screen whenever they look off.

Usage:
    python3 glory_read.py [--guild 3092262952]
"""

import argparse
import asyncio
import os
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import probe_clan_glory as p

try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"


def varint(b, i):
    r = 0
    s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        if not x & 0x80:
            return r, i
        s += 7


def fields(b):
    """Yield (field_number, wire_type, value) from protobuf wire bytes.

    value is an int for varint, bytes for length-delimited.
    """
    i = 0
    while i < len(b):
        tag, i = varint(b, i)
        num, wt = tag >> 3, tag & 7
        if wt == 0:
            v, i = varint(b, i)
            yield num, wt, v
        elif wt == 2:
            ln, i = varint(b, i)
            sub = b[i:i + ln]
            i += ln
            yield num, wt, sub
        elif wt == 5:
            v = int.from_bytes(b[i:i + 4], "little")
            i += 4
            yield num, wt, v
        elif wt == 1:
            v = int.from_bytes(b[i:i + 8], "little")
            i += 8
            yield num, wt, v
        else:
            break


def parse_guild(raw):
    """Parse a GetClanMainPageInfo response.

    Returns (info dict, events list). Events are dicts:
    {uid, amount, type, time}.
    """
    info = {}
    events = []
    for num, wt, v in fields(raw):
        if num == 1 and wt == 2:
            for n2, w2, v2 in fields(v):
                if n2 == 1:
                    info["clan_id"] = v2
                elif n2 == 2:
                    info["clan_name"] = v2.decode("utf-8", "replace")
                elif n2 == 4:
                    info["captain_uid"] = v2
                elif n2 == 5:
                    info["clan_level"] = v2
                elif n2 == 6:
                    info["capacity"] = v2
                elif n2 == 7:
                    info["member_num"] = v2
                elif n2 == 12:
                    info["slogan"] = v2.decode("utf-8", "replace")
                elif n2 == 13:
                    info["region"] = v2.decode("utf-8", "replace")
                elif n2 == 39:
                    info["total_glory_guess"] = v2
                elif n2 == 36:
                    info["weekly_glory_guess"] = v2
        elif num == 3 and wt == 2:
            ev = {}
            for n2, w2, v2 in fields(v):
                if n2 == 1:
                    ev["uid"] = str(v2)
                elif n2 == 2:
                    ev["amount"] = v2
                elif n2 == 3:
                    ev["type"] = v2
                elif n2 == 4:
                    ev["time"] = v2
            if "uid" in ev:
                events.append(ev)
        elif num == 4 and wt == 0:
            info["next_reward_at"] = v
    return info, events


def bot_names():
    """Map account id -> bot name from the saved squad accounts."""
    import gojo_storage

    names = {}
    try:
        accs = gojo_storage.load_json_file("account_bd.json", default=[])
        if isinstance(accs, dict):
            accs = accs.get("accounts") or []
        for a in accs:
            uid = str(a.get("account_id") or a.get("uid") or "")
            if uid and a.get("name"):
                names[uid] = a["name"]
    except Exception:
        pass
    return names


async def main():
    ap = argparse.ArgumentParser(description="Read live guild glory")
    ap.add_argument("--guild", default=DEFAULT_GUILD)
    args = ap.parse_args()

    name, jwt, base_url = await p.login_first_bot(None)
    if not jwt:
        print("LOGIN FAILED: could not log in with a squad bot.")
        return 1
    base_url = (base_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
    payload = p.encrypt_req(args.guild)
    import httpx

    # Audit B: game traffic goes direct (see equip.py).
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as hc:
        r = await hc.post(f"{base_url}/GetClanMainPageInfo",
                          headers=p.headers(jwt, base_url), content=payload)
    if r.status_code != 200 or len(r.content) < 10:
        print(f"Server said HTTP {r.status_code}, {len(r.content)} bytes.")
        print("No guild data. Try again in a minute.")
        return 1

    info, events = parse_guild(r.content)
    names = bot_names()
    glory = {}
    for ev in events:
        if ev.get("type", 1) != 1:
            continue
        uid = ev["uid"]
        glory[uid] = glory.get(uid, 0) + int(ev.get("amount", 0))

    print("GOJO - Live Glory (from server)")
    print(f"Guild: {info.get('clan_name', '?')} "
          f"({info.get('clan_id', args.guild)})  "
          f"Lv {info.get('clan_level', '?')}  "
          f"Members {info.get('member_num', '?')}"
          f"/{info.get('capacity', '?')}")
    print("Updated: " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    print()
    print(f"{'Bot':<14}{'Glory':>10}")
    print("-" * 24)
    total = 0
    shown = set()
    for uid, g in sorted(glory.items(), key=lambda kv: -kv[1]):
        label = names.get(uid, f"UID {uid}")
        print(f"{label:<14}{g:>10}")
        total += g
        shown.add(uid)
    for uid, label in names.items():
        if uid not in shown:
            print(f"{label:<14}{0:>10}")
    print("-" * 24)
    print(f"{'Total':<14}{total:>10}")
    print()
    print(f"Events read: {len(events)} "
          f"(type 1 = match glory, summed per bot)")
    if not events:
        # A total of 0 with no events does NOT mean the guild has no
        # glory this week — it means the server's recent-events list
        # was empty, so nothing was summed. Say so, or the 0 reads
        # as a measured total.
        print("No glory events in the server's recent list — total 0 "
              "means no events seen, not necessarily no glory.")
    print("Check the numbers against the guild screen in the game.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
