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

A LikeProfile HTTP 200 does NOT prove the count moved (phone proof
2026-12-09: 4/4 OK, count stuck at 8121). like_squad measures the
count before and after with get_like_count and reports the real
delta; an unmeasured delta is reported as "not measured", never 0.
Each result also names its bot and whether it is a freshly generated
account or a saved one (source), so the log line can never be read
as the old accounts again.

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

# Garena LikeProfile encryption key/IV — env vars only, no values in
# code (sweep 2026-12-09). These were the LIKEapi ZIP's hardcoded
# values; they now live in the environment like every other protocol
# secret (see gojo_secrets.py). Required, 32 hex chars (16 bytes) each:
#   GOJO_LIKE_AES_KEY_HEX, GOJO_LIKE_AES_IV_HEX
# Loaded lazily on first use so importing this module never fails;
# sending a like without them raises a RuntimeError naming the var.
# Migration: the values are in the previous GitHub commit. On the
# phone, after `git pull`, run the one-paste migration in the README
# section "Like AES key migration (one-paste fix)": it reads the old
# values from git history and writes the two .env lines itself, and
# never prints the values. Do NOT paste the values into chat.
# Short form of the same move: git show HEAD~1:gojo_like.py |
# grep _LIKE_AES, then hex-encode each ASCII value into the two
# vars in .env.
_LIKE_KEY_CACHE = None


def _like_key_iv():
    global _LIKE_KEY_CACHE
    if _LIKE_KEY_CACHE is not None:
        return _LIKE_KEY_CACHE
    import os as _os
    key_hex = _os.environ.get("GOJO_LIKE_AES_KEY_HEX", "").strip()
    iv_hex = _os.environ.get("GOJO_LIKE_AES_IV_HEX", "").strip()
    if not key_hex or not iv_hex:
        missing = "GOJO_LIKE_AES_KEY_HEX" if not key_hex else "GOJO_LIKE_AES_IV_HEX"
        raise RuntimeError(
            f"gojo_like: required env var {missing} is not set. "
            "Set GOJO_LIKE_AES_KEY_HEX and GOJO_LIKE_AES_IV_HEX "
            "(32 hex chars each) in .env before liking. "
            "Fix, one paste after `git pull` (finds the old values in "
            "git history, writes the two .env lines, never prints "
            "them): see README section 'Like AES key migration "
            "(one-paste fix)'. Do NOT paste the values into chat."
        )
    try:
        key = bytes.fromhex(key_hex)
        iv = bytes.fromhex(iv_hex)
    except ValueError:
        raise RuntimeError(
            "gojo_like: GOJO_LIKE_AES_KEY_HEX / GOJO_LIKE_AES_IV_HEX "
            "must be 32 hex characters each."
        ) from None
    if len(key) != 16 or len(iv) != 16:
        raise RuntimeError(
            "gojo_like: GOJO_LIKE_AES_KEY_HEX / GOJO_LIKE_AES_IV_HEX "
            "must be 32 hex characters each (16 bytes)."
        )
    _LIKE_KEY_CACHE = (key, iv)
    return _LIKE_KEY_CACHE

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
    _key, _iv = _like_key_iv()
    cipher = AES.new(_key, AES.MODE_CBC, _iv)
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


# The profile like count updates SLOWLY on the server (like_system
# waits 20 s before the after-read for the same reason). A LikeProfile
# HTTP 200 only means the server accepted the request — it does NOT
# prove the count moved. Phone proof 2026-12-09: the log said
# "[Like] 4/4 bots liked profile 5722654114" with all OK, but the
# profile count stayed 8121, checked twice (8122 at most — 1 of 4
# registered, or the count lagged). like_squad therefore measures the
# count itself, before and after, with the same GetPlayerPersonalShow
# read the LIKE API zip uses (get_like_count below, already in this
# file — no new packet, no guessed endpoint). The summary line reports
# the real delta; when the count read itself fails, the delta is
# "not measured", never invented and never reported as 0.
LIKE_COUNT_SETTLE_SECONDS = 20.0

# Last like run's measurement, for callers that log the result (the
# squad runner's [Like] DB line). Keys: before / after (like counts,
# or None when the read failed), delta (int, or None when unmeasured),
# sent / total (bots whose LikeProfile returned 200 / bots attempted).
# Never contains a JWT.
LAST_LIKE_SUMMARY = {"before": None, "after": None, "delta": None,
                     "sent": 0, "total": 0}


def _resolve_source(account, source=None):
    """fresh / saved / unknown: where this bot account came from.

    The caller knows (squad_runner generates fresh accounts on one
    branch and resumes saved ones on the other); per-account
    acc["source"] wins, then the like_squad account_source parameter.
    Nothing is guessed from the dict: a generated account and a
    resumed one carry the same keys, so an unrecorded source stays
    "unknown" and the log line says so instead of guessing.
    """
    for cand in (account.get("source") if isinstance(account, dict) else None,
                 source):
        if isinstance(cand, str) and cand.strip().lower() in ("fresh", "saved"):
            return cand.strip().lower()
    return "unknown"


def _bot_label(name, source):
    """Display label for the log line: name + provenance, honestly."""
    if source in ("fresh", "saved"):
        return f"{name} ({source})"
    return f"{name} (fresh/saved not recorded)"


def format_like_summary(results, measurement, target_uid=TARGET_UID):
    """The [Like] summary line: who liked, and what the count did.

    results: like_from_account dicts (name, source, ok). measurement:
    {"before", "after", "delta", "sent", "total"} from like_squad.
    A 200 never claims a landed like on its own — only the measured
    delta does, and an unmeasured delta says so in plain words.
    """
    sent = measurement.get("sent", sum(1 for r in results if r.get("ok")))
    total = measurement.get("total", len(results))
    who = ", ".join(
        f"{_bot_label(r.get('name', '?'), r.get('source', 'unknown'))}"
        f"={'OK' if r.get('ok') else 'FAIL'}"
        for r in results)
    head = f"[Like] {sent}/{total} likes sent to profile {target_uid}: {who}"
    before, after, delta = (measurement.get("before"),
                            measurement.get("after"),
                            measurement.get("delta"))
    if before is not None and after is not None and delta is not None:
        sign = "+" if delta >= 0 else ""
        return (f"{head} — count before {before}, after {after}, "
                f"delta {sign}{delta}")
    if after is not None:
        return (f"{head} — count now {after} (before not measured, "
                f"delta unknown; a 200 does not prove a like landed)")
    return (f"{head} — count NOT measured (count read failed), "
            f"delta unknown; a 200 does not prove a like landed")


async def _login_bot(account):
    """Log one bot in for the like step.

    Returns (name, uid, jwt, server_url, error). The JWT is returned
    to the caller only — it is NEVER put in a result dict, so no log
    line can leak it. This is the same login like_from_account always
    did (br_engine token grant, then nggl_core MajorLogin); it is
    factored out so like_squad can log in once, read the count, and
    like with the same session instead of logging in twice.
    """
    uid = str(account.get("uid") or "").strip()
    name = account.get("name", "?")
    pw = account.get("pass") or account.get("password")
    if not uid or not pw:
        return name, uid, None, None, "Missing uid or password"
    # Device rule (user, 2026-12-09): one account, ONE device,
    # permanent — the same stored identity app.login sends. Resolve
    # the stable device id / profile / reported IP here; if the
    # rotation store fails, fall back to the proven HONOR defaults
    # (all None) rather than failing the like.
    device_id = device_profile = reported_ip = None
    try:
        import app as _app
        device_id = _app.match_device(account)
        device_profile = _app.match_profile(account)
        reported_ip = _app.match_reported_ip(account)
    except Exception:
        device_id = device_profile = reported_ip = None
    try:
        import br_engine
        import nggl_core

        open_id, access_token, platform = await br_engine.GeNeRaTeAccEss(uid, pw)
        if not open_id or not access_token:
            return name, uid, None, None, "Token grant failed"
        # Full login (handles a missing server_url via ChooseRegion +
        # retry). Falls back to a manual MajorLogin for the JWT alone.
        jwt = None
        server_url = None
        try:
            full = await nggl_core._complete_major_and_getlogin(
                access_token, open_id, int(platform or 4), "1.132.21", "hi",
                "OB55", "https://loginbp.ppmainecoonghj.com", "BD",
                device_id=device_id, device_profile=device_profile,
                reported_ip=reported_ip)
            if full:
                jwt, server_url = full[2], full[3]
        except Exception:
            jwt, server_url = None, None
        if not jwt:
            major_payload, _login_payload = await nggl_core.get_payload(
                access_token, open_id, int(platform or 4), "1.132.21", "hi",
                device_id=device_id, device_profile=device_profile,
                reported_ip=reported_ip, region="BD",
            )
            res_json = await nggl_core.major_login(
                major_payload, "https://loginbp.ppmainecoonghj.com", "OB55")
            if not res_json:
                return name, uid, None, None, "MajorLogin failed"
            _acc_id, _region, jwt, server_url, _st, _ak, _iv = (
                nggl_core._extract_major_fields(res_json, "BD")
            )
        if not jwt:
            return name, uid, None, None, "No JWT from MajorLogin"
        return name, uid, jwt, server_url, None
    except Exception as e:
        return name, uid, None, None, f"{type(e).__name__}: {e}"


async def like_from_account(account, target_uid=TARGET_UID, target_region=TARGET_REGION,
                            source=None, jwt=None, server_url=None):
    """Log one bot in and like the target profile with its own JWT.

    Returns a dict: {uid, name, source, ok, status, detail}. Never
    raises. Never contains a JWT. Uses the nggl_core login path (the
    one that works in the VM); br_engine.major_login 400s for these
    bots, so it is not used here.

    source is "fresh" (just generated) or "saved" (resumed/pool) —
    from acc["source"] or the caller, else "unknown" (never guessed).
    jwt/server_url, when given, reuse an existing login (like_squad
    passes the session it already used for the before-count read) so
    the bot is not logged in twice; otherwise this logs in itself.
    """
    name = account.get("name", "?")
    uid = str(account.get("uid") or "").strip()
    src = _resolve_source(account, source)
    if not uid:
        return {"uid": uid, "name": name, "source": src, "ok": False,
                "status": 0, "detail": "Missing uid or password"}
    if jwt is None:
        _name, _uid, jwt, server_url, error = await _login_bot(account)
        if not jwt:
            return {"uid": uid, "name": name, "source": src, "ok": False,
                    "status": 0, "detail": error or "Login failed"}
    # The like goes to the host this bot is logged into (its
    # server_url from MajorLogin), else the current BD game host.
    try:
        status, body = await send_like(jwt, target_uid, target_region,
                                       base_url=server_url)
    except Exception as e:
        return {"uid": uid, "name": name, "source": src, "ok": False,
                "status": 0, "detail": f"{type(e).__name__}: {e}"}
    return {"uid": uid, "name": name, "source": src, "ok": status == 200,
            "status": status, "detail": body}


async def like_squad(accounts, target_uid=TARGET_UID, target_region=TARGET_REGION,
                     account_source=None):
    """Like the target profile once per bot, measuring the real delta.

    Never raises and never stops the caller: every bot is attempted,
    every failure is reported in its result dict.

    Measurement (same idea as like_system.cmd_like): read the count
    with get_like_count before the first like (logging in once and
    reusing that session for the bot's own like), wait
    LIKE_COUNT_SETTLE_SECONDS for the slow server count, read it
    again, and print one [Like] summary line with "count before X,
    after Y, delta +N". If either read fails, the delta is "not
    measured" — the line says so instead of claiming the 200s landed.
    The measurement is also stored in LAST_LIKE_SUMMARY (no JWT) so
    the squad runner's [Like] DB line can quote it, and recorded in
    like history best-effort (like_targets.record_like).
    """
    results = []
    measurement = {"before": None, "after": None, "delta": None,
                   "sent": 0, "total": len(accounts)}
    # Before-read: first bot that logs in successfully lends its
    # session for the count read (and for its own like, below).
    read_jwt = None
    read_base_url = None
    read_index = None
    for idx, acc in enumerate(accounts):
        _n, _u, jwt, server_url, _err = await _login_bot(acc)
        if jwt:
            read_jwt, read_base_url, read_index = jwt, server_url, idx
            got = await get_like_count(jwt, target_uid, target_region,
                                       base_url=server_url)
            if got:
                measurement["before"] = got[1]
            break
    for idx, acc in enumerate(accounts):
        if idx == read_index:
            results.append(await like_from_account(
                acc, target_uid, target_region, source=account_source,
                jwt=read_jwt, server_url=read_base_url))
        else:
            results.append(await like_from_account(
                acc, target_uid, target_region, source=account_source))
        await asyncio.sleep(0.5)
    measurement["sent"] = sum(1 for r in results if r.get("ok"))
    # After-read: same session when the before-read landed (the count
    # lags, so wait first); without a before-read there is no delta
    # to wait for, but the current count is still worth reporting.
    if measurement["before"] is not None:
        await asyncio.sleep(LIKE_COUNT_SETTLE_SECONDS)
    if read_jwt:
        got = await get_like_count(read_jwt, target_uid, target_region,
                                   base_url=read_base_url)
        if got is None:
            # Session may have died; one fresh login, then re-read.
            _n, _u, jwt2, url2, _e = await _login_bot(accounts[read_index])
            if jwt2:
                got = await get_like_count(jwt2, target_uid, target_region,
                                           base_url=url2)
        if got:
            measurement["after"] = got[1]
    if (measurement["before"] is not None
            and measurement["after"] is not None):
        measurement["delta"] = measurement["after"] - measurement["before"]
    LAST_LIKE_SUMMARY.clear()
    LAST_LIKE_SUMMARY.update(measurement)
    print(format_like_summary(results, measurement, target_uid), flush=True)
    try:
        import like_targets
        before = ((None, measurement["before"], int(target_uid))
                  if measurement["before"] is not None else None)
        after = ((None, measurement["after"], int(target_uid))
                 if measurement["after"] is not None else None)
        like_targets.record_like(target_uid, measurement["sent"],
                                 len(accounts), before=before, after=after,
                                 region=target_region)
    except Exception:
        pass  # history must never break a like run
    return results
