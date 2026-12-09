#!/usr/bin/env python3
"""Dress Up & Social — thin runner for the real equip / bio code.

Two subcommands, nothing invented:

    python dressup_cli.py equip [--pool like_pool.json] [--index 0]
        Runs equip.run_equip_workflow() — all 9 steps at once:
        ClaimFreshSigninRewards, GetStore, GiveAccountNewbieRoles,
        SelectPresetLoadout (dress up), ClaimAvatarProficiencyAward,
        ChooseHeadPic (avatar), ChooseEmote, ClaimFreshActivityRewards,
        ChooseBanner. The steps cannot be run separately — equip.py
        has one workflow function, no per-step entry — so the menu
        offers the whole workflow, not fake single-step buttons.

    python dressup_cli.py bio [--pool like_pool.json] [--index 0]
        Sets the bio to GOODxVAMPIRE via gojox_gen.upload_bio_to().
        Custom bio text is NOT possible: upload_bio() ignores the
        text it is given and always sets _get_active_bio()
        (GOODxVAMPIRE). This runner says so plainly.

The JWT comes from a saved pool account (like_pool.json — the same
file the menu's like options use). The token is never printed.
Server URL comes from that account, falling back to equip.py's
default (client.ind.freefiremobile.com) when the account has none.

Both steps are frozen packets from 2026-12-08 — never proven live.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

from gojo_env import load_dotenv

load_dotenv()

DEFAULT_POOL = "like_pool.json"
DEFAULT_SERVER = "https://client.ind.freefiremobile.com"
GOODX_BIO = "[b][c][ffffff]GOODxVAMPIRE"


def _pick_account(pool_path, index):
    """One pool account with a token. Returns (account, error).

    Correctness sweep 2026-12-09: the pool is stored ENCRYPTED by
    like_system.py (gojo_storage, Audit A3) — reading it as plain
    JSON here failed on every real pool ("Could not read ... (not
    valid JSON)"). Read via gojo_storage first, plain JSON only as
    a legacy fallback, same as cs_launch.load_cs_accounts.
    """
    path = Path(pool_path)
    if not path.exists():
        return None, f"No pool file: {pool_path} — make accounts first (menu option 2 or 4)."
    pool = None
    try:
        import gojo_storage
        pool = gojo_storage.load_json_file(str(path), default=None)
    except Exception:
        pool = None
    if pool is None:
        try:
            pool = json.loads(path.read_text())
        except Exception:
            return None, f"Could not read {pool_path} (not valid JSON, and not a readable encrypted pool)."
    if not isinstance(pool, list) or not pool:
        return None, f"Pool is empty: {pool_path} — make accounts first."
    if index < 0 or index >= len(pool):
        return None, f"Pool has {len(pool)} accounts, no index {index}."
    acc = pool[index]
    if not acc.get("token"):
        return None, f"Pool account {index} has no token — refresh tokens first (menu option 4)."
    return acc, None


def _cmd_equip(args):
    import equip

    acc, err = _pick_account(args.pool, args.index)
    if err:
        print(err)
        return 1
    server_url = acc.get("server_url") or DEFAULT_SERVER
    print(f"Dress up & equip for {acc.get('nickname')} "
          f"(uid {acc.get('uid')}, {acc.get('region')})")
    print("All 9 steps at once — they cannot be run separately.")
    print("Steps: sign-in rewards, store, newbie roles, loadout, "
          "avatar award, head pic, emote, activity rewards, banner.")
    asyncio.run(equip.run_equip_workflow(acc["token"],
                                         server_url=server_url))
    print("Done. Frozen packets — check the account in game to see "
          "if anything changed (never proven live).")
    return 0


def _cmd_bio(args):
    import gojox_gen

    acc, err = _pick_account(args.pool, args.index)
    if err:
        print(err)
        return 1
    server_url = acc.get("server_url") or DEFAULT_SERVER
    bio_url = server_url.rstrip("/") + "/UpdateSocialBasicInfo"
    print(f"Setting bio for {acc.get('nickname')} "
          f"(uid {acc.get('uid')}, {acc.get('region')})")
    print("Bio can only be GOODxVAMPIRE — the code ignores custom text.")
    ok = gojox_gen.upload_bio_to(acc["token"], GOODX_BIO, bio_url)
    if ok:
        print("Bio set: GOODxVAMPIRE (server answered 200).")
        return 0
    print("Bio set failed (no 200 from server after retries).")
    return 1


def main():
    parser = argparse.ArgumentParser(
        description="Dress up & social — real equip / bio code, thin wrapper.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("equip", "bio"):
        p = sub.add_parser(name)
        p.add_argument("--pool", default=DEFAULT_POOL)
        p.add_argument("--index", type=int, default=0,
                       help="0 = first pool account")
    args = parser.parse_args()
    if args.cmd == "equip":
        return _cmd_equip(args)
    return _cmd_bio(args)


if __name__ == "__main__":
    raise SystemExit(main())
