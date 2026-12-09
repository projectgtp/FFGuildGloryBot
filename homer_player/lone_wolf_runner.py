#!/usr/bin/env python3
"""Lone Wolf solo runner (Step 6, 2026-12-09) — 1 bot, mode 43.

What existed before this file (all reused, nothing invented):
- Start packet: homer_player/tools.py lone_wolf_packet() ->
  ffcore.GenSoloCS43Packet, mode 43 from config.LoneWolf_Mode.
  Defined but never called anywhere.
- Login: homer_player/skilluse.py login_new_account() — the same
  MajorLogin + GetLoginData login the Squad CS Bot uses. Returns the
  logged-in account dict (ingame_id, jwt, key/iv, game_server, ...).
- TCP matchmaking frame: skilluse.py master_loop() — auth packet +
  keep-alive, then a 5-byte-header read loop with t_decode_packet()
  and _match_info_from_frame(). This runner does the SOLO version of
  that loop: auth + keep-alive, then sends lone_wolf_packet() instead
  of br_create_squad_pkt / br_start_squad_pkt, and waits for the same
  match_info frame.
- UDP match: homer_player/toolsudp.py run_match(..., game_mode=43)
  — MatchSession joins (cmd 447/448) and plays with buy / switch /
  Homer skill / fire logic. The match_info fields feed it directly:
  "2" = UDP server ip:port, "3" = UDP key, "4" = JWT, "42" = mask,
  "1" = match_id, "6" = map, "7" = game mode, "8" = match mode,
  "5" = sleep ms.

What this file adds (the missing glue): login 1 account, run the
solo TCP matchmaking loop, validate the assigned mode is 43 (a
different mode is refused — never played under the LW name), hand
off to toolsudp.run_match with game_mode=43.

Honest gaps (not faked):
- Level: config.LoneWolf_MinLevel = 3, but the login result carries
  no level and no level-check endpoint exists in the project, so the
  runner cannot verify level 3+ locally. The server decides; if it
  refuses, no match_info arrives and the runner reports that.
- The UDP join used here is toolsudp's (cmd 447/448 via ff_udp),
  not skilluse.py's play_game() — that is what the Step 6 task
  specifies, and it is UNPROVEN live. A phone test is the only proof.
- One match at a time, one account. No re-queue after a failed
  matchmaking wait (180 s deadline, like master_loop): it reports
  and stops instead of retrying silently.

Run:  python3 homer_player/lone_wolf_runner.py --region BD --matches 1
Accounts come from homer_player/accounts.json (the runner's own
list, not account_bd.json), moved to running/used by skilluse's
account store, same as the Squad CS Bot.
"""

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
_ROOT = _HERE.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import config  # noqa: E402
import skilluse  # noqa: E402
import tools  # noqa: E402
import toolsudp  # noqa: E402

MATCH_INFO_DEADLINE = 180.0  # seconds to wait for match_info, like master_loop


def _u(value):
    return value.get("data") if isinstance(value, dict) else value


async def solo_match_info(acct):
    """Solo TCP matchmaking: auth + keep-alive, send the LW start
    packet, wait for the server's match_info frame.

    Mirrors skilluse.master_loop() exactly for the parts that are
    mode-independent (auth, keep-alive, 5-byte frame loop,
    t_decode_packet, _match_info_from_frame). The only difference:
    lone_wolf_packet() is sent instead of the squad create/start
    packets. Returns the match_info dict, or None on timeout/error.
    """
    region = skilluse.REGION
    tag = acct["tag"]
    ip, port = acct["game_server"].split(":")
    key, iv = acct["key"], acct["iv"]
    jwt = acct["jwt"]
    aid = int(acct["ingame_id"])
    ts = acct["ts"]
    rv = acct["cfg"].get("remote_version")

    auth_online = await skilluse.build_auth_packet(aid, jwt, ts, key, iv, region, "OnLine")
    ka_bytes = await skilluse.send_keep_alive(region)
    reader, writer = await asyncio.open_connection(ip, int(port))
    ka_stop = asyncio.Event()

    async def ka_loop():
        while not ka_stop.is_set():
            try:
                await asyncio.sleep(15)
                writer.write(ka_bytes)
                await writer.drain()
            except Exception:
                return

    ka_task = asyncio.create_task(ka_loop())
    try:
        writer.write(auth_online)
        await writer.drain()
        writer.write(ka_bytes)
        await writer.drain()
        await asyncio.sleep(1.5)
        pkt = tools.lone_wolf_packet(key, iv, region=region, version=rv)
        writer.write(pkt)
        await writer.drain()
        skilluse.info(f"{tag} Lone Wolf start packet sent (mode 43)")
        buf = bytearray()
        deadline = time.time() + MATCH_INFO_DEADLINE
        while time.time() < deadline:
            try:
                chunk = await asyncio.wait_for(reader.read(65536), timeout=30)
            except asyncio.TimeoutError:
                continue
            except Exception:
                break
            if not chunk:
                break
            buf.extend(chunk)
            while len(buf) >= 5:
                ptype = buf[0]
                plen = int.from_bytes(buf[1:5], "big")
                if plen > 100_000:
                    buf.clear()
                    break
                if len(buf) < 5 + plen:
                    break
                payload = bytes(buf[5:5 + plen])
                del buf[:5 + plen]
                decoded = None
                try:
                    decoded = await skilluse.t_decode_packet(payload.hex())
                except Exception:
                    pass
                if not isinstance(decoded, dict):
                    continue
                cmd = decoded.get("4")
                if ptype == 0x05 and cmd == 10:
                    skilluse.info(f"{tag} match accepted")
                minfo = skilluse._match_info_from_frame(ptype, cmd, decoded)
                if minfo is not None:
                    skilluse.info(f"{tag} MATCH FOUND ip={minfo.get('2')}")
                    return minfo
        skilluse.err(f"{tag} no match_info in {MATCH_INFO_DEADLINE:.0f}s "
                     "(server did not match us — level, queue, or packet)")
        return None
    finally:
        ka_stop.set()
        ka_task.cancel()
        try:
            writer.close()
        except Exception:
            pass


async def run_lone_wolf(region, matches):
    skilluse._setup_region(region)
    skilluse.info(f"Region: {region} — Lone Wolf solo, mode 43")
    accounts = skilluse.pop_accounts_from_available(1, region=region)
    if len(accounts) < 1:
        skilluse.err("not enough accounts (need 1 in homer_player/accounts.json)")
        return 1
    rec = accounts[0]
    tag = f"[{rec.get('uid', '?')[:8]}]"
    try:
        acct = await skilluse.login_new_account(rec, tag)
    except Exception as e:
        skilluse.err(f"{tag} login failed: {e}")
        skilluse.return_accounts_to_available(accounts)
        return 1
    skilluse.info(f"{tag} logged in id={acct['ingame_id']} "
                  f"(level not verifiable locally — min {config.LoneWolf_MinLevel} "
                  "per config; the server decides)")
    played = 0
    try:
        for match_no in range(1, matches + 1):
            skilluse.info(f"═══ LONE WOLF MATCH #{match_no} ═══")
            minfo = await solo_match_info(acct)
            if minfo is None:
                break
            gm = _u(minfo.get("7"))
            if gm not in (None, "", 0, "0", 43):
                skilluse.err(f"assigned game_mode={gm}, not 43 — refusing "
                             "to play a different mode under the Lone Wolf name")
                break
            server_ip_port = _u(minfo["2"])
            ip, port = server_ip_port.split(":")
            joined = await asyncio.to_thread(
                toolsudp.run_match,
                ip, int(port), int(acct["ingame_id"]),
                _u(minfo["3"]), _u(minfo["4"]), str(_u(minfo["42"])),
                suffix="0", game_mode=43,
                map_id=int(_u(minfo.get("6")) or 1),
                match_mode=int(_u(minfo.get("8")) or 1),
                sleep_ms=int(_u(minfo.get("5")) or 0),
                timeout=3.0,
                match_id=int(_u(minfo.get("1")) or 0),
                verbose=False,
            )
            if joined:
                played += 1
                skilluse.info(f"Lone Wolf match #{match_no} finished")
            else:
                skilluse.err(f"Lone Wolf match #{match_no} did not join")
                break
    finally:
        skilluse.move_running_to_used(accounts)
    skilluse.info(f"loop finished · {played} match(es)")
    return 0 if played > 0 else 1


def main():
    p = argparse.ArgumentParser(description="Lone Wolf solo runner — 1 bot, mode 43")
    p.add_argument("--region", default="BD", choices=skilluse.REGION_LIST)
    p.add_argument("--matches", type=int, default=1,
                   help="matches to play (1 = one test match)")
    args = p.parse_args()
    print("\n  Lone Wolf — solo, mode 43 (start packet + solo TCP + UDP)")
    print(f"  Region: {args.region} · Matches: {args.matches}\n")
    try:
        code = asyncio.run(run_lone_wolf(args.region, max(1, args.matches)))
    except KeyboardInterrupt:
        print("\nstopped")
        code = 130
    raise SystemExit(code)


if __name__ == "__main__":
    main()
