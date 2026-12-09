"""Device identity: four bots must look like four different phones.

The user named the likely root cause of the MajorLogin 400s: all four
bots log in from the same (fake) device. The device ID itself was
already distinct per account (match_device, sha256(uid) key), but the
rest of the fingerprint was shared:

- reported IP: DEFAULT_REPORTED_IP ('27.61.46.111') for EVERY account,
  so all four MajorLogin payloads carried field 20 = the same IP.
- device profile: a blind random choice from 5 profiles — an ~81%
  chance two of four bots shared a model/OS/GPU.
- all four logins fired in the same second via asyncio.gather.

Fix: match_device() now assigns a distinct deterministic reported IP
per account (unique across the rotation store) and prefers a profile
no other account uses; nggl_core.get_payload() derives its fallback
IP per open ID instead of one literal; squad_runner staggers the four
logins 1s apart. The real network IP is still one phone — that cannot
change in code — but the reported identity is now four devices.

Update (2026-12-09, BR_AUTH_ABNORMAL_GAME_CLIENT): the profile part
of that fix turned out to be the problem — 3 of the 5 pool profiles
pair a model with a GPU that phone never had, so the squad login
sent a fingerprint no real client has and Garena rejected every
login with HTTP 400 while the like path (no profile override) logged
the same accounts in fine. app.login() stopped sending profiles
entirely (00cd3784) and used the proven HONOR defaults for every
bot — logins worked, but all four bots looked like one phone model.
Correction attempted 2026-12-09 (user: one account, one permanent
device): the stored profile was sent again — and the phone proved
it wrong on 2026-12-10 00:17: all 4 fresh bots 400d again, squad
path and like path alike. The GPU fix was not enough (OS/renderer
strings still unverified, 8 overridden fields on a HONOR payload).
Reverted 2026-12-10: profiles are assigned and stored per account
but NEVER sent; the payload keeps the proven HONOR defaults. The
tests below assert that contract, including a guard that a stored
profile exists yet login still sends None.
"""
import asyncio
import ipaddress
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app
import nggl_core
from device_profiles import reported_ip_for_key


@pytest.fixture()
def rotation_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DEVICE_ROTATION_FILE", tmp_path / "device_rotation.json")
    return tmp_path / "device_rotation.json"


def _fake_login(monkeypatch):
    captured = []

    async def fake(uid, password, region, **kwargs):
        captured.append({"uid": uid, **kwargs})
        return {"ok": True}

    monkeypatch.setattr(app.nggl, "process_account_uid_pass", fake)
    return captured


def _recs(n=4):
    return [{"uid": f"854600000{i}", "pass": "pw", "region": "BD"}
            for i in range(n)]


def test_four_accounts_four_distinct_device_identities(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    for rec in _recs(4):
        asyncio.run(app.login(rec))
    assert len(captured) == 4
    device_ids = [c["device_id"] for c in captured]
    assert len(set(device_ids)) == 4, "two bots share a device ID"
    ips = [c["reported_ip"] for c in captured]
    assert len(set(ips)) == 4, f"two bots share a reported IP: {ips}"
    # No pool profile is sent (reverted 2026-12-10, phone proof):
    # the fingerprint that reaches MajorLogin is the proven captured
    # defaults, and distinctness comes from device_id + reported IP.
    assert all(c.get("device_profile") is None for c in captured)


def test_stored_profile_exists_but_login_sends_none(rotation_file, monkeypatch):
    # Regression guard for the 2026-12-10 phone run: each account HAS
    # a stored profile (one account, one permanent device, assigned
    # by match_device), yet the login must still send None — sending
    # it 400d all 4 fresh bots with BR_AUTH_ABNORMAL_GAME_CLIENT.
    captured = _fake_login(monkeypatch)
    rec = _recs(1)[0]
    asyncio.run(app.login(rec))
    stored = app.match_profile(rec)
    assert stored is not None and stored.get("model")
    assert captured[0].get("device_profile") is None


def test_same_account_keeps_same_identity(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    rec = _recs(1)[0]
    asyncio.run(app.login(rec))
    asyncio.run(app.login(rec))
    first, second = captured
    assert first["device_id"] == second["device_id"]
    assert first["reported_ip"] == second["reported_ip"]
    assert first.get("device_profile") is None
    assert second.get("device_profile") is None


def test_reported_ip_for_key_deterministic_and_distinct():
    assert reported_ip_for_key("uid:1") == reported_ip_for_key("uid:1")
    ips = {reported_ip_for_key(f"uid:{i}") for i in range(50)}
    assert len(ips) == 50, "hash-derived IPs collide far too often"
    for ip in ips:
        parsed = ipaddress.ip_address(ip)
        assert not parsed.is_private and not parsed.is_reserved
        assert parsed.version == 4


def test_get_payload_fallback_ip_differs_per_account():
    a = nggl_core._default_reported_ip("open_id_alpha")
    b = nggl_core._default_reported_ip("open_id_beta")
    assert a != b
    assert a == nggl_core._default_reported_ip("open_id_alpha")


def test_six_accounts_keep_distinct_identities(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    # Six accounts (more than the old 5-profile pool): every one
    # must still get its own device_id + reported IP, and no pool
    # profile is sent at all (BR_AUTH_ABNORMAL_GAME_CLIENT, and
    # the 2026-12-10 phone proof that sending one 400s again).
    for rec in _recs(6):
        asyncio.run(app.login(rec))
    assert len(captured) == 6
    assert all(c.get("device_profile") is None for c in captured)
    device_ids = [c["device_id"] for c in captured]
    assert len(set(device_ids)) == 6, "two bots share a device ID"
    ips = [c["reported_ip"] for c in captured]
    assert len(set(ips)) == 6, "reported IPs must stay distinct even past 5 accounts"


def test_match_reported_ip_matches_login_ip(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    rec = _recs(1)[0]
    asyncio.run(app.login(rec))
    assert app.match_reported_ip(rec) == captured[0]["reported_ip"]
    assert app.match_device(rec) == captured[0]["device_id"]
