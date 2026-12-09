"""Make fresh like-tokens for the FF-LIKE service (replaces the expired ones).

Creates real guest accounts, logs each in, and saves the JWT of every
BD-region account to token_bd_new.json as [{"token": ...}, ...] — the
same format the service's token_bd.json uses.

Usage: python3 make_like_tokens.py <count> [out.json]
Runs until <count> BD tokens are saved. Non-BD accounts are skipped
(their JWT would not work on the BD endpoint). Progress is printed
and the file is saved after every success, so a stop loses nothing.
"""
import asyncio
import base64
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k, v)

import aiohttp

_Orig = aiohttp.ClientSession


class _P(_Orig):
    def __init__(self, *a, **k):
        k.setdefault("trust_env", True)
        super().__init__(*a, **k)


aiohttp.ClientSession = _P

import gojox_gen as g
import nggl_core


def _jwt_claims(jwt):
    parts = jwt.split(".")
    p = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(p))


async def one_account():
    """Create + log in one account. Returns (uid, lock_region, jwt, ttl_h).

    MUST use _complete_major_and_getlogin (not a bare MajorLogin):
    the first MajorLogin's JWT has an invalid signature for game API
    calls (401 'signature is invalid'); the complete path re-logs in
    after ChooseRegion and returns the valid game JWT. Proven 2026-12-08.
    """
    sync_ts, _ = g.get_server_time()
    device_id = "02-" + str(uuid.uuid4())
    uid, pw = g.guest_register(device_id)
    td = g.guest_token(uid)
    open_id, access_token = td["open_id"], td["access_token"]
    g.major_register(open_id, access_token, g.generate_nickname(), sync_ts)
    full = await nggl_core._complete_major_and_getlogin(
        access_token, open_id, 4, "1.132.21", "hi",
        "OB55", "https://loginbp.ppmainecoonghj.com", "BD")
    if not full:
        return uid, None, None, None
    _aid, region, jwt, _url, _st, _ak, _iv = full[0], full[1], full[2], full[3], full[4], full[5], full[6]
    if not jwt:
        return uid, region, None, None
    claims = _jwt_claims(jwt)
    ttl_h = (claims.get("exp", 0) - claims.get("iat", 0)) / 3600.0
    return uid, (claims.get("lock_region") or region), jwt, ttl_h


async def main():
    want = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    out = sys.argv[2] if len(sys.argv) > 2 else "token_bd_new.json"
    # Audit A3 (2026-12-09): the output file holds live game JWTs —
    # store it encrypted via gojo_storage (AES-256-GCM, atomic,
    # 0600), never plaintext. Legacy plaintext files still load
    # (one-time migration). Saving without GOJO_STORAGE_KEY raises
    # instead of writing a plaintext token file.
    import gojo_storage
    saved = gojo_storage.load_json_file(out, default=[])
    if not isinstance(saved, list):
        saved = []
    print(f"have {len(saved)} BD tokens already, want {want}", flush=True)
    tried = 0
    while len(saved) < want:
        tried += 1
        try:
            uid, region, jwt, ttl_h = await one_account()
        except Exception as e:
            print(f"[{tried}] EXC {type(e).__name__}: {e}", flush=True)
            await asyncio.sleep(2)
            continue
        if not jwt:
            print(f"[{tried}] uid {uid}: login failed", flush=True)
            continue
        print(f"[{tried}] uid {uid}: region {region}, JWT TTL {ttl_h:.1f}h",
              flush=True)
        if str(region).upper() != "BD":
            continue
        if any(t.get("token") == jwt for t in saved):
            continue
        saved.append({"token": jwt})
        gojo_storage.save_json_file(out, saved)
        print(f"  saved BD token {len(saved)}/{want}", flush=True)
        await asyncio.sleep(1)
    print(f"DONE: {len(saved)} BD tokens in {out}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
