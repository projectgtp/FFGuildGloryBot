"""AccountGenerator tests (AccountGenerator blocker fix, 2026-12-08).

ariyan_parallel_app.py imports AccountGenerator and
build_login_and_data_payloads from guest_generator, but the tree only
ever defined the module-level create_account()/get_token()/major_login()
functions — so the dashboard's create_four_accounts() failed fast with
"Account generation unavailable". AccountGenerator is a thin wrapper
over those exact functions; these tests verify the wrapper's interface
against a MOCKED create_account (mock at the seam, never against a live
server) plus the real payload builder, which performs no network I/O.
"""
import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _canned_account(uid="123456789"):
    # Shape of guest_generator.major_register()'s return dict.
    return {
        "uid": uid,
        "game_uid": "987654321",
        "open_id": "OPENID123",
        "token": "RAW_ACCESS_TOKEN",
        "jwt_token": "JWT.TOKEN.HERE",
        "password": "ARIYAN_AB12CD34EF56GH78",
        "name": "ARIYAN¹²³⁴",
        "region": "IND",
        "region_verified": True,
        "device_model": "SM-A325M",
        "device_id": "00" * 16,
        "created_at": "2026-12-08T00:00:00",
    }


def test_account_generator_is_a_class():
    import guest_generator

    assert isinstance(guest_generator.AccountGenerator, type)
    params = inspect.signature(guest_generator.AccountGenerator.generate_batch).parameters
    for name in ("count", "region", "prefix", "active_mode", "callback"):
        assert name in params, f"generate_batch missing parameter {name}"


def test_generate_batch_happy_path(monkeypatch):
    import guest_generator

    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []
    counter = {"n": 0}

    def fake_create_account(region, account_name, password_prefix):
        calls.append((region, account_name, password_prefix))
        counter["n"] += 1
        return _canned_account(uid=f"10000000{counter['n']}")

    monkeypatch.setattr(guest_generator, "create_account", fake_create_account)
    messages = []
    accounts = guest_generator.AccountGenerator.generate_batch(
        count=2, region="IND", prefix="ARIYAN", active_mode=True,
        callback=messages.append,
    )

    assert len(accounts) == 2
    # Called once per slot with (region, name prefix, password prefix).
    assert calls == [("IND", "ARIYAN", "ARIYAN"), ("IND", "ARIYAN", "ARIYAN")]
    for acc in accounts:
        # Dashboard spellings mapped from create_account()'s keys.
        assert acc["account_id"] == "987654321"
        assert acc["access_token"] == "RAW_ACCESS_TOKEN"
        assert acc["jwt_token"] == "JWT.TOKEN.HERE"
        assert acc["name"] == "ARIYAN¹²³⁴"
        assert acc["password"] == "ARIYAN_AB12CD34EF56GH78"
        # Active mode: Level 2, 48 EXP, as the dashboard promises.
        assert acc["level"] == 2
        assert acc["exp"] == 48
    # Progress callback reports "N/M" so the dashboard can track it.
    assert any("1/2" in m for m in messages)
    assert any("2/2" in m for m in messages)


def test_generate_batch_inactive_mode(monkeypatch):
    import guest_generator

    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(guest_generator, "create_account",
                        lambda r, n, p: _canned_account())
    accounts = guest_generator.AccountGenerator.generate_batch(
        count=1, region="BD", prefix="ARIYAN", active_mode=False,
    )
    assert len(accounts) == 1
    assert accounts[0]["level"] == 1
    assert accounts[0]["exp"] == 0
    assert accounts[0]["region"] == "IND"  # passthrough from create_account


def test_generate_batch_retries_transient_failure(monkeypatch):
    import guest_generator

    monkeypatch.setattr("time.sleep", lambda s: None)
    attempts = {"n": 0}

    def flaky_create_account(region, account_name, password_prefix):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return None
        return _canned_account()

    monkeypatch.setattr(guest_generator, "create_account", flaky_create_account)
    accounts = guest_generator.AccountGenerator.generate_batch(count=1, region="IND")
    assert len(accounts) == 1
    assert attempts["n"] == 3


def test_generate_batch_partial_on_total_failure(monkeypatch):
    import guest_generator

    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(guest_generator.AccountGenerator, "MAX_ATTEMPTS_PER_ACCOUNT", 2)
    monkeypatch.setattr(guest_generator, "create_account",
                        lambda r, n, p: None)
    messages = []
    accounts = guest_generator.AccountGenerator.generate_batch(
        count=2, region="IND", callback=messages.append,
    )
    assert accounts == []
    assert any("failed" in m.lower() for m in messages)


def test_generate_batch_rejects_bad_count():
    import guest_generator

    with pytest.raises(ValueError):
        guest_generator.AccountGenerator.generate_batch(count=0)


def test_build_login_and_data_payloads_real_builder():
    import guest_generator
    from PorTs_pb2 import GetLoginData

    out = guest_generator.build_login_and_data_payloads(
        "ACCESSTOKEN", "OPENID123", "IND",
        account_uid=123456789, account_name="TestName",
    )
    assert out["region"] == "IND"
    assert isinstance(out["login_payload"], bytes)
    assert len(out["login_payload"]) > 0
    assert isinstance(out["data_payload"], bytes)
    msg = GetLoginData()
    msg.ParseFromString(out["data_payload"])
    assert msg.AccountUID == 123456789
    assert msg.Region == "IND"
    assert msg.AccountName == "TestName"

    out2 = guest_generator.build_login_and_data_payloads(
        "ACCESSTOKEN", "OPENID123", "IND",
    )
    assert out2["data_payload"] is None
    assert isinstance(out2["login_payload"], bytes)


def test_parallel_app_has_real_account_generator():
    import ariyan_parallel_app
    import guest_generator

    assert ariyan_parallel_app.AccountGenerator is guest_generator.AccountGenerator
    assert ariyan_parallel_app.AccountGenerator is not None
    assert ariyan_parallel_app.build_login_and_data_payloads is not None
