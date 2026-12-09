"""Full-project sweep (security worker) — regression tests, 2026-12-09.

Covers only the fixes made in this sweep (numbered S1-S13); the
earlier audit-A/H fixes keep their own tests in
test_security_audit_a.py. Dummy env only (conftest sets dummy
GOJO_*_HEX values). No network, no real accounts, no live server.

  S1  db.reset_user_password revokes the user's session token
  S2  db.init_db admin seeding: unchanged password keeps the admin
      session; a changed password revokes it (no more silent
      re-hash on every boot leaving old sessions alive)
  S3  db.redeem_coupon_code(None / non-str) returns an error, not 500
  S4  db.create_purchase_request validates pack_id / method / txn_id
  S5  Password length bound (8-256) in hash_password / verify_password:
      a megabyte password must not reach PBKDF2 (CPU DoS)
  S6  db.create_user rejects unknown roles and overlong usernames
  S7  Per-IP action rate-limit table prunes stale entries (was unbounded)
  S8  Registration gate fails CLOSED on any value that is not an
      explicit yes ("off"/"flase" used to OPEN registration)
  S9  gojo_env.load_dotenv warns on group-readable .env, not only
      world-readable
  S10 FastAPI auto-docs (/docs, /redoc, /openapi.json) are disabled
  S11 backup.restore_backup refuses malformed manifest entries with
      ValueError (was AttributeError); backup dirs are owner-only 0700
  S12 Flask auth/shop routes reject non-string JSON values with 400,
      not 500
  S13 Flask route level: admin password reset revokes the victim's
      session end to end; shop_buy validates pack_id / txn_id
"""
import os
import stat
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GOJO_STORAGE_KEY", "11" * 32)  # dummy 64-hex key


def _use_tmp_db(tmp_path, monkeypatch, name="sweep.db"):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / name))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db


# ---------------------------------------------------------------- S1
def test_reset_password_revokes_session(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("s1user", "password123")
    token = user["session_token"]
    assert db.get_user_by_session_token(token) is not None
    db.reset_user_password(user["id"], "newpassword123")
    assert db.get_user_by_session_token(token) is None
    assert db.authenticate_user("s1user", "password123") is None
    assert db.authenticate_user("s1user", "newpassword123") is not None


# ---------------------------------------------------------------- S2
def test_init_db_admin_password_change_revokes_session(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    monkeypatch.setenv("GOJO_ADMIN_USER", "sweep-admin2")
    monkeypatch.setenv("GOJO_ADMIN_PASSWORD", "adminpass123")
    db.init_db()
    admin = db.authenticate_user("sweep-admin2", "adminpass123")
    assert admin is not None
    token = admin["session_token"]
    # Same password on re-init: session survives, hash untouched.
    db.init_db()
    assert db.get_user_by_session_token(token) is not None
    # Changed password on re-init: old session is revoked.
    monkeypatch.setenv("GOJO_ADMIN_PASSWORD", "adminpass456")
    db.init_db()
    assert db.get_user_by_session_token(token) is None
    assert db.authenticate_user("sweep-admin2", "adminpass123") is None
    assert db.authenticate_user("sweep-admin2", "adminpass456") is not None


# ---------------------------------------------------------------- S3
def test_redeem_coupon_code_rejects_non_string(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("s3user", "password123")
    for bad in (None, 123, ["GOJO-1"], "", "   "):
        points, message = db.redeem_coupon_code(bad, user["id"])
        assert points is None
        assert message


# ---------------------------------------------------------------- S4
def test_create_purchase_request_validates_inputs(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("s4user", "password123")
    uid = user["id"]
    for bad_pack in ({"a": 1}, "abc", 1.5, None, True, [1]):
        with pytest.raises(ValueError):
            db.create_purchase_request(uid, bad_pack, "bkash", "TXN1")
    for bad_method in ("foo", 123, None, ""):
        with pytest.raises(ValueError):
            db.create_purchase_request(uid, 1, bad_method, "TXN1")
    for bad_txn in ("", "   ", "x" * 129, 123, None, ["TXN1"]):
        with pytest.raises(ValueError):
            db.create_purchase_request(uid, 1, "bkash", bad_txn)
    with pytest.raises(ValueError):
        db.create_purchase_request(uid, 99999, "bkash", "TXN1")
    row = db.create_purchase_request(uid, 1, "nagad", "TXN123")
    assert row["status"] == "pending" and row["txn_id"] == "TXN123"


# ---------------------------------------------------------------- S5
def test_password_length_bound(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        db.hash_password("short")
    with pytest.raises(ValueError):
        db.hash_password("x" * 257)
    with pytest.raises(ValueError):
        db.hash_password(123)
    stored = db.hash_password("password123")
    # A megabyte candidate must fail FAST (no PBKDF2 run): under 1s.
    start = time.time()
    assert db.verify_password("x" * 1_000_000, stored) is False
    assert time.time() - start < 1.0
    assert db.verify_password(["password123"], stored) is False
    assert db.authenticate_user(None, "password123") is None
    assert db.authenticate_user("nobody", ["password123"]) is None


# ---------------------------------------------------------------- S6
def test_create_user_rejects_bad_role_and_long_username(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        db.create_user("s6user", "password123", role="superadmin")
    with pytest.raises(ValueError):
        db.create_user("x" * 65, "password123")
    ok = db.create_user("s6user", "password123", role="client")
    assert ok["role"] == "client"


# ---------------------------------------------------------------- S7
def test_action_rate_limit_table_prunes_stale_entries():
    import web_flask
    old = time.time() - 7200
    web_flask._ACTION_RATE_LIMITS.clear()
    for i in range(1001):
        web_flask._ACTION_RATE_LIMITS[(f"10.0.0.{i}", "admin")] = [old]
    web_flask._check_action_rate_limit("127.0.0.1", "admin", 120, 60)
    assert len(web_flask._ACTION_RATE_LIMITS) == 1
    web_flask._ACTION_RATE_LIMITS.clear()
    pytest.importorskip("fastapi")
    import web_server
    web_server._ACTION_RATE_LIMITS.clear()
    for i in range(1001):
        web_server._ACTION_RATE_LIMITS[(f"10.0.1.{i}", "admin")] = [old]
    web_server._check_action_rate_limit("127.0.0.1", "admin", 120, 60)
    assert len(web_server._ACTION_RATE_LIMITS) == 1
    web_server._ACTION_RATE_LIMITS.clear()


# ---------------------------------------------------------------- S8/S12/S13 (Flask)
@pytest.fixture(scope="module")
def flask_client(tmp_path_factory):
    import db
    tmp = tmp_path_factory.mktemp("sweepflaskdb")
    db.DB_PATH = str(tmp / "gojo.db")
    os.environ.pop("GOJO_ADMIN_USER", None)
    os.environ.pop("GOJO_ADMIN_PASSWORD", None)
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_flask
    web_flask.app.config["TESTING"] = True
    return web_flask.app.test_client()


def test_register_gate_fails_closed_on_typo(flask_client, monkeypatch):
    # "off" and "flase" are not explicit yes values: registration
    # must stay closed (the old denylist opened it on these).
    for val in ("off", "flase", "FALSE ", "maybe", ""):
        monkeypatch.setenv("ALLOW_PUBLIC_REGISTER", val)
        r = flask_client.post("/api/auth/register",
                              json={"username": "sweep-mallory",
                                    "password": "password123"})
        assert r.status_code == 403, val
    monkeypatch.setenv("ALLOW_PUBLIC_REGISTER", "true")
    r = flask_client.post("/api/auth/register",
                          json={"username": "sweep-open-user",
                                "password": "password123"})
    assert r.status_code == 200
    monkeypatch.delenv("ALLOW_PUBLIC_REGISTER", raising=False)


def test_flask_auth_rejects_non_string_json(flask_client, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_REGISTER", "true")
    r = flask_client.post("/api/auth/register",
                          json={"username": ["mallory"], "password": "password123"})
    assert r.status_code == 400
    r = flask_client.post("/api/auth/register",
                          json={"username": "x" * 65, "password": "password123"})
    assert r.status_code == 400
    r = flask_client.post("/api/auth/register",
                          json={"username": "sweep-u2", "password": "x" * 300})
    assert r.status_code == 400
    monkeypatch.delenv("ALLOW_PUBLIC_REGISTER", raising=False)
    r = flask_client.post("/api/auth/login",
                          json={"username": ["mallory"], "password": "password123"})
    assert r.status_code == 400
    r = flask_client.post("/api/auth/login",
                          json={"username": "mallory", "password": "x" * 300})
    assert r.status_code == 400


def test_flask_password_reset_revokes_session_via_route(flask_client):
    import db
    admin = db.create_user("sweep-admin", "adminpass123", role="admin")
    victim = db.create_user("sweep-victim", "victimpass123")
    victim_token = victim["session_token"]
    ah = {"Authorization": f"Bearer {admin['session_token']}"}
    vh = {"Authorization": f"Bearer {victim_token}"}
    assert flask_client.get("/api/client/status", headers=vh).status_code == 200
    r = flask_client.post(f"/api/admin/user/{victim['id']}/reset-password",
                          json={"new_password": "victimpass456"}, headers=ah)
    assert r.status_code == 200
    # The victim's pre-reset token is dead at once.
    assert flask_client.get("/api/client/status", headers=vh).status_code == 401
    # New password logs in; old password does not.
    r = flask_client.post("/api/auth/login",
                          json={"username": "sweep-victim",
                                "password": "victimpass456"})
    assert r.status_code == 200
    r = flask_client.post("/api/auth/login",
                          json={"username": "sweep-victim",
                                "password": "victimpass123"})
    assert r.status_code == 401


def test_flask_reset_password_rejects_non_string(flask_client):
    import db
    admin = db.create_user("sweep-admin2", "adminpass123", role="admin")
    ah = {"Authorization": f"Bearer {admin['session_token']}"}
    r = flask_client.post("/api/admin/user/1/reset-password",
                          json={"new_password": ["x"]}, headers=ah)
    assert r.status_code == 400
    r = flask_client.post("/api/admin/user/1/reset-password",
                          json={"new_password": "x" * 300}, headers=ah)
    assert r.status_code == 400


def test_flask_shop_buy_validates_inputs(flask_client):
    import db
    import web_flask
    user = db.create_user("sweep-buyer", "buyerpass123")
    h = {"Authorization": f"Bearer {user['session_token']}"}
    # shop-buy is rate-limited to 5/15min/IP: clear the in-memory
    # limiter between calls so the test measures validation, not the
    # limiter (the limiter itself is covered by the audit-A tests).
    for bad in ({"pack_id": {"x": 1}, "txn_id": "TXN1"},
                {"pack_id": "abc", "txn_id": "TXN1"},
                {"pack_id": 1, "txn_id": ["TXN1"]},
                {"pack_id": 1, "txn_id": "x" * 129},
                {"pack_id": 1, "txn_id": "TXN1", "method": "foo"},
                {"pack_id": 99999, "txn_id": "TXN1"}):
        web_flask._ACTION_RATE_LIMITS.clear()
        r = flask_client.post("/api/shop/buy", json=bad, headers=h)
        assert r.status_code == 400, bad
    web_flask._ACTION_RATE_LIMITS.clear()
    r = flask_client.post("/api/shop/buy",
                          json={"pack_id": 1, "txn_id": "TXN123",
                                "method": "bkash"}, headers=h)
    assert r.status_code == 200


# ---------------------------------------------------------------- S9
def test_dotenv_warns_on_group_readable(tmp_path, monkeypatch, capsys):
    from gojo_env import load_dotenv
    env_file = tmp_path / ".env"
    env_file.write_text("SWEEP_ENV_TEST_X=1\n")
    os.chmod(env_file, 0o640)
    monkeypatch.delenv("SWEEP_ENV_TEST_X", raising=False)
    load_dotenv(str(env_file))
    assert "WARNING" in capsys.readouterr().out
    assert os.environ.get("SWEEP_ENV_TEST_X") == "1"
    del os.environ["SWEEP_ENV_TEST_X"]
    os.chmod(env_file, 0o600)
    monkeypatch.delenv("SWEEP_ENV_TEST_X", raising=False)
    load_dotenv(str(env_file))
    assert "WARNING" not in capsys.readouterr().out
    del os.environ["SWEEP_ENV_TEST_X"]


# ---------------------------------------------------------------- S10
@pytest.fixture(scope="module")
def fastapi_client(tmp_path_factory):
    pytest.importorskip("fastapi")
    import db
    tmp = tmp_path_factory.mktemp("sweepfastapidb")
    db.DB_PATH = str(tmp / "gojo.db")
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_server
    from fastapi.testclient import TestClient
    return TestClient(web_server.app, raise_server_exceptions=False)


def test_fastapi_docs_disabled(fastapi_client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert fastapi_client.get(path).status_code == 404, path


def test_fastapi_register_bounds_enforced(fastapi_client, monkeypatch):
    # Gate first: with registration closed, even invalid input gets
    # 403 (same contract as Flask; see test_hub_audit_d).
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "x", "password": "y1234567"})
    assert r.status_code == 403
    # Pydantic maxima run before the route: overlong values are 422
    # regardless of the gate.
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "x" * 65,
                                  "password": "password123"})
    assert r.status_code == 422
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "sweep-fa",
                                  "password": "x" * 300})
    assert r.status_code == 422
    # Minima are enforced in the route, after the gate: open the
    # gate, then a short password / short username is 400.
    monkeypatch.setenv("ALLOW_PUBLIC_REGISTER", "true")
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "sweep-fa",
                                  "password": "short"})
    assert r.status_code == 400
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "xy",
                                  "password": "password123"})
    assert r.status_code == 400
    monkeypatch.delenv("ALLOW_PUBLIC_REGISTER", raising=False)


# ---------------------------------------------------------------- S11
def test_restore_backup_rejects_malformed_manifest_entry(tmp_path, monkeypatch):
    import backup as backup_mod
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT", tmp_path / "backups")
    folder = tmp_path / "backups" / "backup-20261209-120000"
    folder.mkdir(parents=True)
    (folder / "a.txt").write_bytes(b"hello")
    import hashlib
    import json
    manifest = {"created_at": "2026-12-09T12:00:00",
                "files": {"a.txt": "not-a-dict"}}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        backup_mod.restore_backup("backup-20261209-120000", confirm=True)
    manifest["files"] = {"a.txt": {"sha256": hashlib.sha256(b"hello").hexdigest(),
                                   "size": 5}}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    out = backup_mod.restore_backup("backup-20261209-120000", confirm=True)
    assert out["restored"] == ["a.txt"]


def test_backup_dirs_are_owner_only(tmp_path, monkeypatch):
    import backup as backup_mod
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT", tmp_path / "backups")
    result = backup_mod.backup_now()
    dest = tmp_path / "backups" / result["dir"]
    assert stat.S_IMODE(os.stat(dest).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(tmp_path / "backups").st_mode) == 0o700
