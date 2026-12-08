"""GOJO like step: each squad bot likes the owner's profile, then guild glory.

Taken from the user's FF-LIKE-MAIN codebase (Vercel Flask like-API):
the LikeProfile / GetPlayerPersonalShow protobufs (like_pb2,
like_count_pb2, uid_generator_pb2), the AES key/IV, the per-region
client URLs, and the request headers. What is NOT taken: the ZIP's
stored token files (token_bd/br/ind.json) — those are third-party
accounts' bearer JWTs. GOJO likes with its OWN bots' JWTs, one like
per bot, obtained by logging the bot in (nggl_core MajorLogin).

Flow (user's words): account creation, like, guild glory.
The runner calls like_squad() after generation, before the guild
join step. A like failure never stops the run — it is logged per bot
and the run continues.

Target: the owner's profile UID, from env GOJO_LIKE_UID
(default 5722654114) and GOJO_LIKE_REGION (default BD).
The endpoint is chosen by the TARGET's region, not the bot's:
a EUROPE bot liking a BD profile still posts to the BD endpoint.
Whether the server accepts a cross-region like is a live question —
the standalone test (probe) checks it before the runner relies on it.
"""

import asyncio
import binascii
import json
import os
import ssl

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from google.protobuf.json_format import MessageToJson

import like_count_pb2
import like_pb2
import uid_generator_pb2

TARGET_UID = os.environ.get("GOJO_LIKE_UID", "5722654114")
TARGET_REGION = os.environ.get("GOJO_LIKE_REGION", "BD").upper()

# Garena LikeProfile encryption key/IV, from the FF-LIKE codebase.
_LIKE_AES_KEY = b"Yg&tc%DEuh6%Zc^8"
_LIKE_AES_IV = b"6oyZDr22E3ychjM%"

# Per-region client hosts, from the FF-LIKE codebase (target's region).
_LIKE_URLS = {
    "IND": "https://client.ind.freefiremobile.com/LikeProfile",
    "BR": "https://client.us.freefiremobile.com/LikeProfile",
    "US": "https://client.us.freefiremobile.com/LikeProfile",
    "SAC": "https://client.us.freefiremobile.com/LikeProfile",
    "NA": "https://client.us.freefiremobile.com/LikeProfile",
}
_SHOW_URLS = {
    "IND": "https://client.ind.freefiremobile.com/GetPlayerPersonalShow",
    "BR": "https://client.us.freefiremobile.com/GetPlayerPersonalShow",
    "US": "https://client.us.freefiremobile.com/GetPlayerPersonalShow",
    "SAC": "https://client.us.freefiremobile.com/GetPlayerPersonalShow",
    "NA": "https://client.us.freefiremobile.com/GetPlayerPersonalShow",
}
_DEFAULT_LIKE_URL = "https://clientbp.ppmainecoonghj.com/LikeProfile"
_DEFAULT_SHOW_URL = "https://clientbp.ppmainecoonghj.com/GetPlayerPersonalShow"
# The ZIP's hardcoded BD host (clientbp.ggblueshark.com) is DEAD —
# verified 2026-12-08: connection fails outright. The current BD game
# host is clientbp.ppmainecoonghj.com (same host MajorLogin returns
# as the bot's server_url). IND/BR hosts are the ZIP's, unverified.


def like_url(region):
    return _LIKE_URLS.get(str(region).upper(), _DEFAULT_LIKE_URL)


def personal_show_url(region):
    return _SHOW_URLS.get(str(region).upper(), _DEFAULT_SHOW_URL)


def _headers(jwt, release_version="OB49"):
    return {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Connection": "Keep-Alive",
        "Accept-Encoding": "gzip",
        "Authorization": f"Bearer {jwt}",
        "Content-Type": "application/x-www-form-urlencoded",
        "Expect": "100-continue",
        "X-Unity-Version": "2018.4.11f1",
        "X-GA": "v1 1",
        "ReleaseVersion": release_version,
    }


def _encrypt(plaintext: bytes) -> str:
    cipher = AES.new(_LIKE_AES_KEY, AES.MODE_CBC, _LIKE_AES_IV)
    return binascii.hexlify(cipher.encrypt(pad(plaintext, AES.block_size))).decode("utf-8")


async def get_like_count(jwt, target_uid, target_region, base_url=None):
    """Read a profile's like count. Returns (nickname, likes, uid) or None.

    base_url is the caller's logged-in game host (from MajorLogin) —
    preferred, because the ZIP's hardcoded BD host
    (clientbp.ggblueshark.com) is dead. Falls back to the ZIP's
    per-region host when no base_url is given.
    """
    msg = uid_generator_pb2.uid_generator()
    msg.saturn_ = int(target_uid)
    msg.garena = 1
    data = bytes.fromhex(_encrypt(msg.SerializeToString()))
    url = (base_url.rstrip("/") + "/GetPlayerPersonalShow") if base_url \
        else personal_show_url(target_region)
    ctx = ssl.create_default_context()
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                url,
                data=data,
                headers=_headers(jwt),
                ssl=ctx,
            ) as r:
                if r.status != 200:
                    return None
                body = await r.read()
        info = like_count_pb2.Info()
        info.ParseFromString(body)
        data_json = json.loads(MessageToJson(info))
        acc = data_json.get("AccountInfo", {}) or {}
        return (
            str(acc.get("PlayerNickname", "")),
            int(acc.get("Likes", 0)),
            int(acc.get("UID", 0)),
        )
    except Exception:
        return None


async def send_like(jwt, target_uid, target_region, base_url=None,
                  release_version="OB55"):
    """One LikeProfile call. Returns (status_code, response_text).

    base_url is the caller's logged-in game host (from MajorLogin) —
    preferred, because the ZIP's hardcoded BD host
    (clientbp.ggblueshark.com) is dead. Falls back to the ZIP's
    per-region host when no base_url is given.
    release_version defaults to OB55 (current): the ZIP's OB49 gets
    HTTP 200 but the like is not applied (verified 2026-12-08).
    """
    msg = like_pb2.like()
    msg.uid = int(target_uid)
    msg.region = str(target_region)
    data = bytes.fromhex(_encrypt(msg.SerializeToString()))
    url = (base_url.rstrip("/") + "/LikeProfile") if base_url \
        else like_url(target_region)
    ctx = ssl.create_default_context()
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                url,
                data=data,
                headers=_headers(jwt, release_version),
                ssl=ctx,
            ) as r:
                return r.status, (await r.text())[:200]
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


async def like_from_account(account, target_uid=TARGET_UID, target_region=TARGET_REGION):
    """Log one bot in and like the target profile with its own JWT.

    Returns a dict: {uid, name, ok, status, detail}. Never raises.
    Uses the nggl_core login path (the one that works in the VM);
    br_engine.major_login 400s for these bots, so it is not used here.
    """
    uid = str(account.get("uid") or "").strip()
    name = account.get("name", "?")
    pw = account.get("pass") or account.get("password")
    if not uid or not pw:
        return {"uid": uid, "name": name, "ok": False, "status": 0,
                "detail": "Missing uid or password"}
    try:
        import br_engine
        import nggl_core

        open_id, access_token, platform = await br_engine.GeNeRaTeAccEss(uid, pw)
        if not open_id or not access_token:
            return {"uid": uid, "name": name, "ok": False, "status": 0,
                    "detail": "Token grant failed"}
        # Full login (handles a missing server_url via ChooseRegion +
        # retry). Falls back to a manual MajorLogin for the JWT alone.
        jwt = None
        server_url = None
        try:
            full = await nggl_core._complete_major_and_getlogin(
                access_token, open_id, int(platform or 4), "1.132.21", "hi",
                "OB55", "https://loginbp.ppmainecoonghj.com", "BD")
            if full:
                jwt, server_url = full[2], full[3]
        except Exception:
            jwt, server_url = None, None
        if not jwt:
            major_payload, _login_payload = await nggl_core.get_payload(
                access_token, open_id, int(platform or 4), "1.132.21", "hi",
                region="BD",
            )
            res_json = await nggl_core.major_login(
                major_payload, "https://loginbp.ppmainecoonghj.com", "OB55")
            if not res_json:
                return {"uid": uid, "name": name, "ok": False, "status": 0,
                        "detail": "MajorLogin failed"}
            _acc_id, _region, jwt, server_url, _st, _ak, _iv = (
                nggl_core._extract_major_fields(res_json, "BD")
            )
        if not jwt:
            return {"uid": uid, "name": name, "ok": False, "status": 0,
                    "detail": "No JWT from MajorLogin"}
        # The like goes to the host this bot is logged into (its
        # server_url from MajorLogin), else the current BD game host.
        status, body = await send_like(jwt, target_uid, target_region,
                                       base_url=server_url)
        return {"uid": uid, "name": name, "ok": status == 200,
                "status": status, "detail": body}
    except Exception as e:
        return {"uid": uid, "name": name, "ok": False, "status": 0,
                "detail": f"{type(e).__name__}: {e}"}


async def like_squad(accounts, target_uid=TARGET_UID, target_region=TARGET_REGION):
    """Like the target profile once per bot. Returns a list of results.

    Never raises and never stops the caller: every bot is attempted,
    every failure is reported in its result dict.
    """
    results = []
    for acc in accounts:
        results.append(await like_from_account(acc, target_uid, target_region))
        await asyncio.sleep(0.5)
    return results
