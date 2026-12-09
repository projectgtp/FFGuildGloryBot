#!/usr/bin/env python3
"""Probe: read ANIMEHUN guild glory live from the server.

Logs in with a squad bot, POSTs GuildReq to /GetClanMainPageInfo
and /GetClanMembers, parses with infoClan_pb2, and prints the guild
name, member count, total/weekly glory, and per-member glory.

This is a READ-ONLY probe (no state change). The decisive check:
the numbers must match the in-game guild screen (ANIMEHUN, 22/35
members, GOJO_S2QH92 = 107 glory this week). If they match, the
infoClan proto field numbers are proven and glory tracking is real.

Usage:
    python3 probe_clan_glory.py [--guild 3092262952] [--uid <bot uid>]
"""

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Load .env first (the runner reads keys before loading .env).
for _line in open(ROOT / ".env", errors="ignore"):
    _line = _line.strip()
    if _line and "=" in _line and not _line.startswith("#"):
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())

import aiohttp

_Orig = aiohttp.ClientSession


class _P(_Orig):
    def __init__(self, *a, **k):
        k.setdefault("trust_env", True)
        super().__init__(*a, **k)


aiohttp.ClientSession = _P

import httpx
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

import gojo_storage
import infoClan_pb2

try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"
from gojo_secrets import AES_IV, AES_KEY


async def login_first_bot(uid_want=None):
    accs = gojo_storage.load_json_file("account_bd.json", default=[])
    if isinstance(accs, dict):
        accs = accs.get("accounts") or []
    if not accs:
        return None, None, None
    acc = None
    for a in accs:
        if uid_want and str(a.get("uid")) == str(uid_want):
            acc = a
            break
    if acc is None:
        acc = accs[0]
    import br_engine
    import nggl_core

    uid = str(acc.get("uid"))
    pw = acc.get("pass") or acc.get("password")
    open_id, access_token, platform = await br_engine.GeNeRaTeAccEss(uid, pw)
    if not open_id or not access_token:
        return None, None, None
    full = await nggl_core._complete_major_and_getlogin(
        access_token, open_id, int(platform or 4), "1.132.21", "hi",
        "OB55", "https://loginbp.ppmainecoonghj.com", "BD")
    if not full or not full[2]:
        return None, None, None
    return acc.get("name", "?"), full[2], full[3]


def headers(tok, base_url):
    return {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "ReleaseVersion": "OB55",
        "X-Unity-Version": "2018.4.12f1",
        "Host": base_url.replace("https://", "").replace("http://", "").split("/")[0],
    }


def encrypt_req(guild_id):
    req = infoClan_pb2.GuildReq()
    req.guildId = int(guild_id)
    req.garena = 1
    return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(
        pad(req.SerializeToString(), AES.block_size))


def try_parse(raw):
    """Parse raw bytes as GuildInfoResponse; if empty, try AES-decrypt."""
    pb = infoClan_pb2.GuildInfoResponse()
    try:
        pb.ParseFromString(raw)
        # Correctness sweep 2026-12-09: pb.members is a placeholder
        # field (104), never populated from a live response — do not
        # use it as a parse-success signal. Events (field 3) are.
        if pb.guildInfo.clanName or pb.guildInfo.clanId or len(pb.events):
            return pb, "plain"
    except Exception:
        pass
    try:
        dec = unpad(AES.new(AES_KEY, AES.MODE_CBC, AES_IV).decrypt(raw),
                    AES.block_size)
        pb2 = infoClan_pb2.GuildInfoResponse()
        pb2.ParseFromString(dec)
        return pb2, "aes"
    except Exception:
        pass
    return pb, "plain"


async def main():
    ap = argparse.ArgumentParser(description="Probe ANIMEHUN glory live")
    ap.add_argument("--guild", default=DEFAULT_GUILD)
    ap.add_argument("--uid", default=None)
    args = ap.parse_args()

    name, jwt, base_url = await login_first_bot(args.uid)
    if not jwt:
        print("LOGIN FAILED: could not log in with a squad bot.")
        return 1
    base_url = (base_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
    print(f"Logged in as {name} -> {base_url}")

    payload = encrypt_req(args.guild)
    # Audit B: game traffic goes direct (see equip.py).
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as hc:
        r = await hc.post(f"{base_url}/GetClanMainPageInfo",
                          headers=headers(jwt, base_url), content=payload)
        print(f"GetClanMainPageInfo: HTTP {r.status_code}, {len(r.content)} bytes")
        if r.status_code != 200 or len(r.content) < 10:
            print("No usable response. Body:", r.content[:200])
            return 1
        pb, how = try_parse(r.content)
        gi = pb.guildInfo
        print(f"Parsed as: {how}")
        print(f"Guild: {gi.clanName!r} (id {gi.clanId})")
        print(f"Level {gi.clanLevel}  Capacity {gi.capacity}  "
              f"Members {gi.memberNum}  Region {gi.region!r}")
        print(f"Slogan: {gi.slogan!r}")
        print(f"Captain UID: {gi.captainUid}")
        # Correctness sweep 2026-12-09: gi.totalActivity /
        # weeklyActivity / honorPoints are PLACEHOLDER field numbers
        # (100-104) in the corrected proto — they are never populated
        # from a live response and must not be read as glory. The only
        # proven glory source is the type-1 activity events (field 3).
        glory_by_uid = {}
        for ev in pb.events:
            if int(ev.type or 0) == 1:
                glory_by_uid[int(ev.uid)] = (
                    glory_by_uid.get(int(ev.uid), 0) + int(ev.amount or 0))
        total = sum(glory_by_uid.values())
        print(f"Glory events: {len(pb.events)} "
              f"(type-1: {sum(1 for ev in pb.events if int(ev.type or 0) == 1)})")
        print(f"Total glory (type-1 event sum): {total}")
        for uid in sorted(glory_by_uid):
            print(f"  UID {uid}: glory this week = {glory_by_uid[uid]}")
        print(f"Next reward at: {pb.nextRewardAt}")
        if not gi.clanName and not gi.clanId:
            print("RAW (first 200 bytes):", r.content[:200].hex())
        print("GetClanMembers layout is unproven (field 3 is events, "
              "not members) — member list stays To build; skipping.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
