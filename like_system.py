"""Separate like system for GOODx (standalone, not part of the squad run).

Two jobs, one tool:

  1. create — make N real guest accounts and save EVERYTHING about them
     (uid, password, nickname, region, JWT) to a pool file, so the accounts
     can be reused later to like any profile.
  2. like — load the pool and like a target UID with those accounts,
     then read the target's count before/after and report the real delta.

Usage (run from the goodx-v8 folder):

  python3 like_system.py create --count 10 --pool like_pool.json
  python3 like_system.py like --uid 5722654114 --pool like_pool.json
  python3 like_system.py like --uid <other-uid> --pool like_pool.json --count 50

--count for create is how many accounts to make (10-9999; the file is
saved after every account, so a stop loses nothing and re-running
continues where it stopped). --count for like limits how many pool
accounts are used (default: all of them).

The pool file holds passwords and bearer JWTs. NEVER commit it, never
push it to GitHub, never share it. It stays on the machine that runs this.

Why the pool keeps the password too: a stored JWT can stop validating
(the old FF-LIKE tokens died that way). With uid + password the account
can be logged in again to get a fresh token, and the pool is updated.
"""
import argparse
import asyncio
import base64
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
# Correctness sweep 2026-12-09: importing this module used to crash
# outright when .env was missing (bare open()). A missing .env is a
# configuration problem, not an import-time fatal — skip it and let
# the calls that need the keys fail with their own errors.
try:
    _env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(_env_path):
        for line in open(_env_path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k, v)
except Exception:
    pass

import aiohttp
import warnings

_Orig = aiohttp.ClientSession
# Subclassing ClientSession is discouraged by aiohttp (it works, but
# prints a DeprecationWarning) — silence that one warning.
warnings.filterwarnings(
    "ignore", message=".*ClientSession is discouraged.*")


class _P(_Orig):
    def __init__(self, *a, **k):
        k.setdefault("trust_env", True)
        super().__init__(*a, **k)


aiohttp.ClientSession = _P

import br_engine
import gojo_like
import gojox_gen as g
import nggl_core

LOGINBP = "https://loginbp.ppmainecoonghj.com"
GAME_VERSION = "1.132.21"


def _jwt_claims(jwt):
    parts = jwt.split(".")
    p = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(p))


async def make_one_account(region="BD"):
    """Create one guest account and log it in (complete path).

    Returns dict with uid, password, nickname, region, token, or None.
    The complete login path is required: a bare MajorLogin's JWT has an
    invalid signature for game API calls (proven 2026-12-08).
    """
    sync_ts, _ = g.get_server_time()
    device_id = "02-" + str(uuid.uuid4())
    uid, pw = g.guest_register(device_id)
    td = g.guest_token(uid)
    open_id, access_token = td["open_id"], td["access_token"]
    nickname = g.generate_nickname()
    g.major_register(open_id, access_token, nickname, sync_ts)
    full = await nggl_core._complete_major_and_getlogin(
        access_token, open_id, 4, GAME_VERSION, "hi",
        "OB55", LOGINBP, region)
    if not full or not full[2]:
        return None
    _aid, lock_region, jwt, server_url, _st, _ak, _iv = full[:7]
    claims = _jwt_claims(jwt)
    return {
        "uid": str(uid),
        "password": pw,
        "nickname": nickname,
        "region": str(claims.get("lock_region") or lock_region),
        "token": jwt,
        "server_url": server_url,
        "created_at": int(time.time()),
    }


async def refresh_token(account, region="BD"):
    """Re-login with uid + password, return a fresh JWT (or None)."""
    uid, pw = account["uid"], account["password"]
    open_id, access_token, platform = await br_engine.GeNeRaTeAccEss(uid, pw)
    full = await nggl_core._complete_major_and_getlogin(
        access_token, open_id, int(platform or 4), GAME_VERSION, "hi",
        "OB55", LOGINBP, region)
    if not full or not full[2]:
        return None
    return full[2]


def load_pool(path):
    # Audit A3 (2026-12-09): the pool holds game JWTs + uid/password
    # records, so it is stored encrypted via gojo_storage
    # (AES-256-GCM, atomic, 0600) — never plaintext. Legacy plaintext
    # pool files still load (one-time migration); an encrypted file
    # without GOJO_STORAGE_KEY raises instead of silently returning
    # an empty pool.
    import gojo_storage
    data = gojo_storage.load_json_file(path, default=[])
    return data if isinstance(data, list) else []


def save_pool(path, pool):
    # Audit A3: always encrypted at rest; raises RuntimeError without
    # GOJO_STORAGE_KEY — fail fast, never write a plaintext pool.
    import gojo_storage
    gojo_storage.save_json_file(path, pool)


async def cmd_create(args):
    pool = load_pool(args.pool)
    have = len(pool)
    want = have + args.count
    print(f"pool has {have}, making {args.count} more (target {want})",
          flush=True)
    tried = 0
    while len(pool) < want:
        tried += 1
        try:
            acc = await make_one_account(args.region)
        except Exception as e:
            print(f"[{tried}] EXC {type(e).__name__}: {e}", flush=True)
            await asyncio.sleep(2)
            continue
        if not acc:
            print(f"[{tried}] login failed, skipping", flush=True)
            continue
        print(f"[{tried}] {acc['nickname']} uid {acc['uid']} "
              f"region {acc['region']}", flush=True)
        if str(acc["region"]).upper() != args.region.upper():
            print("  not target region, skipping", flush=True)
            continue
        if any(a.get("uid") == acc["uid"] for a in pool):
            continue
        pool.append(acc)
        save_pool(args.pool, pool)
        print(f"  saved {len(pool)}/{want}", flush=True)
        await asyncio.sleep(1)
    print(f"DONE: {len(pool)} accounts in {args.pool}", flush=True)


async def cmd_refresh(args):
    pool = load_pool(args.pool)
    if not pool:
        print(f"pool is empty: {args.pool}", flush=True)
        return
    print(f"refreshing tokens for {len(pool)} accounts in {args.pool}",
          flush=True)
    ok = 0
    for i, acc in enumerate(pool, start=1):
        try:
            new_jwt = await refresh_token(acc, args.region)
        except Exception as e:
            print(f"[{i}/{len(pool)}] {acc.get('nickname')} uid "
                  f"{acc.get('uid')}: EXC {type(e).__name__}: {e}",
                  flush=True)
            continue
        if new_jwt:
            acc["token"] = new_jwt
            save_pool(args.pool, pool)
            ok += 1
            print(f"[{i}/{len(pool)}] {acc.get('nickname')} uid "
                  f"{acc.get('uid')}: refreshed", flush=True)
        else:
            print(f"[{i}/{len(pool)}] {acc.get('nickname')} uid "
                  f"{acc.get('uid')}: login failed", flush=True)
        await asyncio.sleep(0.5)
    print(f"DONE: {ok}/{len(pool)} tokens refreshed", flush=True)


async def _read_like_count(accounts, uid, region):
    """Read the target's like count with the first pool account whose
    token still works.

    Correctness sweep 2026-12-09: cmd_like used only the FIRST pool
    account's token for the before/after reads — one dead token made
    both reads fail ("count read failed") even when the other
    accounts' tokens were fine and the delta was measurable. Try
    each account in turn; returns the first successful read or None.
    """
    for acc in accounts:
        jwt = (acc or {}).get("token")
        if not jwt:
            continue
        got = await gojo_like.get_like_count(
            jwt, uid, region, base_url=(acc or {}).get("server_url"))
        if got:
            return got
    return None


async def cmd_like(args):
    pool = load_pool(args.pool)
    if not pool:
        print(f"pool is empty: {args.pool}", flush=True)
        return
    use = pool[: args.count] if args.count else pool
    print(f"liking {args.uid} ({args.region}) with {len(use)} accounts",
          flush=True)
    before = await _read_like_count(use, args.uid, args.region)
    print("BEFORE:", before, flush=True)
    ok = 0
    for i, acc in enumerate(use, start=1):
        jwt = acc.get("token")
        status, _body = await gojo_like.send_like(
            jwt, args.uid, args.region, base_url=acc.get("server_url"))
        if status == 401:
            # Token died; refresh with uid + password and retry once.
            new_jwt = await refresh_token(acc, args.region)
            if new_jwt:
                acc["token"] = new_jwt
                save_pool(args.pool, pool)
                status, _body = await gojo_like.send_like(
                    new_jwt, args.uid, args.region,
                    base_url=acc.get("server_url"))
        good = status == 200
        ok += 1 if good else 0
        print(f"[{i}/{len(use)}] {acc.get('nickname')} uid {acc['uid']}: "
              f"status={status} {'OK' if good else 'FAIL'}", flush=True)
        await asyncio.sleep(0.5)
    await asyncio.sleep(20)
    after = await _read_like_count(use, args.uid, args.region)
    print("AFTER:", after, flush=True)
    if before and after:
        print(f"LIKES SENT: {ok}/{len(use)}  COUNT DELTA: "
              f"{after[1] - before[1]}", flush=True)
    else:
        print(f"LIKES SENT: {ok}/{len(use)}  (count read failed)",
              flush=True)
    try:
        import like_targets
        like_targets.record_like(args.uid, ok, len(use),
                                 before=before, after=after,
                                 region=args.region)
    except Exception:
        pass  # history must never break a like run


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="make accounts into the pool")
    c.add_argument("--count", type=int, required=True)
    c.add_argument("--pool", default="like_pool.json")
    c.add_argument("--region", default="BD")
    c.set_defaults(fn=cmd_create)
    lk = sub.add_parser("like", help="like a UID with the pool")
    lk.add_argument("--uid", required=True)
    lk.add_argument("--pool", default="like_pool.json")
    lk.add_argument("--region", default="BD")
    lk.add_argument("--count", type=int, default=0,
                    help="how many pool accounts to use (0 = all)")
    lk.set_defaults(fn=cmd_like)
    rf = sub.add_parser("refresh",
                        help="re-login every pool account, save fresh tokens")
    rf.add_argument("--pool", default="like_pool.json")
    rf.add_argument("--region", default="BD")
    rf.set_defaults(fn=cmd_refresh)
    args = ap.parse_args()
    asyncio.run(args.fn(args))


if __name__ == "__main__":
    main()
