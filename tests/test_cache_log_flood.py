"""Cache log flood fix (2026-12-09, phone proof).

The user's Termux log was flooded with the same 4 lines repeating
forever, interleaved with GET /api/client/status 200 every few seconds:

    [+] [CACHE] 19372611869 loaded
    [+] [CACHE] 19372612077 loaded
    [+] [CACHE] 19372612280 loaded
    [+] [CACHE] 19372612471 loaded

It is NOT many accounts — it is the same 4 saved bots (GOJO_S2QH92,
7A5FE5, J4SO5Y, EPMXQ7). nggl_core.process_account_uid_pass printed
"[CACHE] <id> loaded" on EVERY cache hit, and the Hub re-auths those
4 bots every squad round (plus a force-fresh retry when a cached
attempt raises). The fix logs a cache hit only once per account per
process, and again only if the cached session actually changed (new
JWT). The status endpoint itself never loads the cache (it only reads
the DB + telemetry); the flood came from the squad pipeline's
per-round re-auth in the same server process.

Checks, all without a live server or real accounts (cache_get is
monkeypatched to return a fake but valid cached session):
  (a) 3 cache-hit logins for the same bot print "[CACHE] … loaded"
      exactly once.
  (b) A changed cached token (session refreshed) logs again.
  (c) Same once-only behaviour on the token login path.
  (d) Repeated GET /api/client/status calls emit no [CACHE] lines.
"""
import asyncio
import base64
import json
import os
import time

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
# Same as test_fire.py / app.py: the old generated MajorloginReqBuild_pb2
# (imported via the nggl_core chain) needs the pure-Python protobuf
# implementation with protobuf 4.x. Must be set before importing nggl_core.
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import nggl_core  # noqa: E402
import web_flask  # noqa: E402


@pytest.fixture(autouse=True)
def _stub_version_config(monkeypatch):
    # process_account_* fetches version config before the cache check
    # (the cache decision is made against the version actually sent,
    # live-first since 2026-12-09). These tests stub the cache only,
    # so stub the version fetch too — same pinned value the fake
    # cached entries were minted under — and never touch the network.
    async def _fake_version_config(region="IND"):
        return ("OB55", nggl_core.FORCED_CLIENT_VERSION,
                "https://loginbp.ppmainecoonghj.com/",
                "https://ffmconnect.live.gop.garenanow.com", "1.134.14")

    monkeypatch.setattr(nggl_core, "version_config", _fake_version_config)

UID = "19372611869"  # one of the user's 4 saved bots, from his screenshot
ACC_ID = 19372611869


def _fake_jwt(account_id, sess="1"):
    def _b64(obj):
        raw = json.dumps(obj, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    now = int(time.time())
    return ".".join([_b64({"alg": "none", "typ": "JWT"}),
                     _b64({"exp": now + 3600, "account_id": account_id,
                           "lock_region": "BD", "sess": sess}),
                     "sig"])


def _fake_cached_entry(*, auth_type="guest", token_sess="1", **over):
    entry = {
        "account_id": ACC_ID,
        "nickname": "GOJO_S2QH92",
        "region": "BD",
        "level": 2, "exp": 0, "likes": 0,
        "token": _fake_jwt(ACC_ID, token_sess),
        "server_url": "https://example.invalid",
        "server_time": 123456,
        "aes_ak": b"0" * 16, "iv_i": b"1" * 16,
        "functional_addrs": "x", "informational_addrs": "y",
        "client_version": nggl_core.FORCED_CLIENT_VERSION,
        "release_version": "1.132.1",
        "login_payload_data": b"payload",
        "auth_type": auth_type,
        "major_login_profile": "legacy",
        "cached_at": time.time(),
    }
    entry.update(over)
    return entry


def test_cache_hit_logged_once_per_process(monkeypatch, capsys):
    nggl_core._cache_hit_logged.clear()
    entry = _fake_cached_entry(auth_uid=UID, auth_password="pw")
    monkeypatch.setattr(nggl_core, "cache_get", lambda uid: dict(entry))
    for _ in range(3):
        ad = asyncio.run(nggl_core.process_account_uid_pass(UID, "pw", "BD"))
        assert ad is not None and ad.get("_cache_hit") is True
    out = capsys.readouterr().out
    assert out.count("[CACHE] 19372611869 loaded") == 1


def test_cache_hit_logged_again_when_session_changes(monkeypatch, capsys):
    nggl_core._cache_hit_logged.clear()
    entry = _fake_cached_entry(auth_uid=UID, auth_password="pw")
    monkeypatch.setattr(nggl_core, "cache_get", lambda uid: dict(entry))
    asyncio.run(nggl_core.process_account_uid_pass(UID, "pw", "BD"))
    entry2 = _fake_cached_entry(auth_uid=UID, auth_password="pw",
                                token_sess="2")
    monkeypatch.setattr(nggl_core, "cache_get", lambda uid: dict(entry2))
    asyncio.run(nggl_core.process_account_uid_pass(UID, "pw", "BD"))
    out = capsys.readouterr().out
    assert out.count("[CACHE] 19372611869 loaded") == 2


def test_token_cache_hit_logged_once(monkeypatch, capsys):
    nggl_core._cache_hit_logged.clear()
    access_token = "tok-access-1234567890"
    entry = _fake_cached_entry(auth_type="token", auth_token=access_token)
    monkeypatch.setattr(nggl_core, "cache_get", lambda key: dict(entry))
    for _ in range(3):
        ad = asyncio.run(
            nggl_core.process_account_token(access_token, "BD"))
        assert ad is not None and ad.get("_cache_hit") is True
    out = capsys.readouterr().out
    assert out.count("[CACHE] token -> 19372611869") == 1


def test_status_polls_emit_no_cache_lines(capsys):
    client = web_flask.app.test_client()
    for _ in range(3):
        r = client.get("/api/client/status")
        assert r.status_code == 401
    out = capsys.readouterr().out
    assert "[CACHE]" not in out
