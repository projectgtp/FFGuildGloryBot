"""Step 18 — JWT token pool (token_pool.py).

No live login, no real accounts, no network. All logins go through a
fake login_fn returning canned (name, uid, jwt, server_url, error)
tuples shaped like gojo_like._login_bot. Fake JWTs are clearly
marked "fake-jwt-..." and are asserted NEVER to appear in a file's
raw bytes, in a return value, in a status dict, or in CLI output.
"""
import asyncio

import pytest

import gojo_storage
import token_pool

DUMMY_KEY = "ab" * 32  # 64 hex chars; a dummy, never a real key
NOW = 10000.0
TTL = 4500  # nggl_core.TOKEN_CACHE_TTL


@pytest.fixture()
def _pool(tmp_path, monkeypatch):
    monkeypatch.setattr(token_pool, "ROOT", tmp_path)
    monkeypatch.setenv("GOJO_STORAGE_KEY", DUMMY_KEY)
    return tmp_path


def _accounts(*uids):
    return [{"uid": str(u), "name": f"Bot{u}", "pass": "pw-not-a-real-password"}
            for u in uids]


def _fake_login_factory(calls=None, fail_uids=()):
    async def fake_login(account):
        uid = str(account.get("uid"))
        if calls is not None:
            calls.append(uid)
        if uid in fail_uids:
            return account.get("name", "?"), uid, None, None, "Token grant failed"
        return (account.get("name", "?"), uid,
                f"fake-jwt-{uid}", "https://example.invalid", None)
    return fake_login


def _gen(*uids, now=NOW, **kwargs):
    return asyncio.run(token_pool.generate_pool(_accounts(*uids), login_fn=_fake_login_factory(), now=now, **kwargs))


# ------------------------------------------------------------ generate

def test_generate_stores_tokens_encrypted(_pool):
    result = _gen("111", "222")
    assert result == {"generated": 2, "reused": 0, "failed": 0, "failed_uids": []}
    path = token_pool.pool_path("BD")
    assert path.exists()
    assert gojo_storage.is_encrypted(path) is True
    raw = path.read_bytes()
    assert b"fake-jwt-111" not in raw
    assert b"fake-jwt-222" not in raw
    entries = token_pool.load_pool("BD", now=NOW)
    assert sorted(e["uid"] for e in entries) == ["111", "222"]
    assert {e["token"] for e in entries} == {"fake-jwt-111", "fake-jwt-222"}
    assert all(e["used"] is False for e in entries)


def test_generate_reuses_valid_tokens_without_relogin(_pool):
    calls = []
    fake = _fake_login_factory(calls)
    accounts = _accounts("111", "222")
    first = asyncio.run(token_pool.generate_pool(accounts, login_fn=fake, now=NOW))
    assert first["generated"] == 2
    assert calls == ["111", "222"]
    second = asyncio.run(token_pool.generate_pool(accounts, login_fn=fake, now=NOW + 100))
    assert second == {"generated": 0, "reused": 2, "failed": 0, "failed_uids": []}
    assert calls == ["111", "222"]  # no second login for either bot


def test_failed_login_recorded_by_uid_only(_pool):
    fake = _fake_login_factory(fail_uids={"222"})
    result = asyncio.run(token_pool.generate_pool(_accounts("111", "222"), login_fn=fake, now=NOW))
    assert result["generated"] == 1
    assert result["failed"] == 1
    assert result["failed_uids"] == ["222"]
    assert "pw-not-a-real-password" not in str(result)
    entries = token_pool.load_pool("BD", now=NOW)
    assert [e["uid"] for e in entries] == ["111"]


# ------------------------------------------------------------------- TTL

def test_ttl_expiry_drops_old_entries(_pool):
    _gen("111", "222")
    # Still valid 1 second before the 4500 s TTL ends.
    assert len(token_pool.load_pool("BD", now=NOW + TTL - 1)) == 2
    # At exactly TTL the entries are expired: dropped, file rewritten.
    assert token_pool.load_pool("BD", now=NOW + TTL) == []
    remaining = gojo_storage.load_json_file(token_pool.pool_path("BD"), default=None)
    assert remaining == []
    status = token_pool.pool_status("BD", now=NOW + TTL)
    assert status == {"valid": 0, "expired_dropped": 0, "total": 0}


def test_pool_status_counts_expired_before_prune(_pool):
    _gen("111", "222")
    status = token_pool.pool_status("BD", now=NOW + TTL)
    assert status == {"valid": 0, "expired_dropped": 2, "total": 2}
    assert "fake-jwt" not in str(status)


def test_refresh_regenerates_only_expired(_pool):
    calls = []
    fake = _fake_login_factory(calls)
    old = {"uid": "111", "token": "fake-jwt-111-old",
           "server_url": "https://example.invalid", "fetched_at": NOW - TTL - 10,
           "used": False}
    fresh = {"uid": "222", "token": "fake-jwt-222",
             "server_url": "https://example.invalid", "fetched_at": NOW,
             "used": False}
    token_pool._write_entries("BD", [old, fresh])
    result = asyncio.run(token_pool.refresh_pool(_accounts("111", "222"), login_fn=fake, now=NOW))
    assert result == {"generated": 1, "reused": 1, "failed": 0, "failed_uids": []}
    assert calls == ["111"]  # only the expired bot was re-logged in
    by_uid = {e["uid"]: e for e in token_pool.load_pool("BD", now=NOW)}
    assert by_uid["222"]["token"] == "fake-jwt-222"  # untouched
    assert by_uid["111"]["token"] == "fake-jwt-111"  # freshly minted


# -------------------------------------------------------------- take_token

def test_take_token_rotates_then_returns_none(_pool):
    _gen("111", "222")
    first = token_pool.take_token("BD", now=NOW)
    second = token_pool.take_token("BD", now=NOW)
    assert {first, second} == {"fake-jwt-111", "fake-jwt-222"}
    assert token_pool.take_token("BD", now=NOW) is None  # pool exhausted
    entries = token_pool.load_pool("BD", now=NOW)
    assert all(e["used"] is True for e in entries)


def test_take_token_empty_pool_returns_none(_pool):
    assert token_pool.take_token("BD", now=NOW) is None


def test_load_pool_missing_file_is_empty(_pool):
    assert token_pool.load_pool("BD", now=NOW) == []
    assert token_pool.pool_status("BD", now=NOW) == {
        "valid": 0, "expired_dropped": 0, "total": 0}


# ------------------------------------------------------- storage-key guard

def test_missing_storage_key_fails_fast_without_plaintext(_pool, monkeypatch):
    monkeypatch.delenv("GOJO_STORAGE_KEY")
    with pytest.raises(RuntimeError):
        _gen("111")
    path = token_pool.pool_path("BD")
    assert not path.exists()  # nothing written, never plaintext


# --------------------------------------------------------------------- CLI

def test_cli_prints_counts_only_never_a_token(_pool, monkeypatch, capsys):
    monkeypatch.setattr(token_pool, "_load_saved_accounts",
                        lambda: _accounts("111", "222"))
    monkeypatch.setattr(token_pool, "_default_login_fn",
                        lambda: _fake_login_factory())
    code = token_pool.run_tokens_cli("BD")
    assert code == 0
    out = capsys.readouterr().out
    assert "generated 2" in out
    assert "reused 0" in out
    assert "fake-jwt" not in out
    assert "pw-not-a-real-password" not in out


def test_cli_no_accounts_is_plain_error(_pool, monkeypatch, capsys):
    monkeypatch.setattr(token_pool, "_load_saved_accounts", lambda: [])
    code = token_pool.run_tokens_cli("BD")
    assert code == 1
    assert "No saved bot accounts" in capsys.readouterr().out
