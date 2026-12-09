"""Audit Team A (security) — regression tests for the 2026-12-09 fixes.

Covers, with dummy env only (conftest sets dummy GOJO_*_HEX values):
  A1  db.update_squad_task column allowlist (no SQL injection via kwargs)
  A2  backup.restore_backup path traversal (bad name / bad manifest path)
  A3  like_system pool stored encrypted (no plaintext JWT/password on disk)
  A4  goodx_features /api/live log tail redacts JWTs and key=value secrets
  A5  Flask CORS: unlisted Origin gets no Access-Control-Allow-Origin
  A6  trusted-proxy client IP (WEB_TRUST_PROXY=1) vs direct peer address
  A7  Bearer token parsing strips one leading prefix only
  A8  admin int validation + bulk-coupon caps (Flask + FastAPI)
  A9  daily_report.load_daily_report rejects non-date paths
  A11 .env.example documents registration as closed by default

Auth endpoints are checked with Flask's test_client and (when importable)
FastAPI's TestClient: register stays 403, protected routes stay 401
without a token. No network, no real accounts, no live server run.
"""
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GOJO_STORAGE_KEY", "11" * 32)  # dummy 64-hex key


# ---------------------------------------------------------------- A1
def test_update_squad_task_rejects_unknown_column(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    user = db.create_user("tester-a", "testpass123")
    task = db.create_squad_task(user["id"], "BD", "123456")
    with pytest.raises(ValueError, match="unknown column"):
        db.update_squad_task(task["id"], status="running",
                             evil_col="x'); DROP TABLE users; --")
    # Allowed columns still work.
    out = db.update_squad_task(task["id"], status="running")
    assert out["status"] == "running"


# ---------------------------------------------------------------- A2
def _make_backup(tmp_path, monkeypatch, manifest_files):
    import backup as backup_mod
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT", tmp_path / "backups")
    folder = tmp_path / "backups" / "backup-20261209-120000"
    folder.mkdir(parents=True)
    manifest = {"created_at": "2026-12-09T12:00:00", "files": {}}
    for rel, content in manifest_files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        import hashlib
        manifest["files"][rel] = {
            "sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content)}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return backup_mod, folder


def test_restore_backup_rejects_traversal_name(tmp_path, monkeypatch):
    import backup as backup_mod
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT", tmp_path / "backups")
    for bad in ("../../etc", "backup-20261209-120000/../../x",
                "..\\..\\evil", "backup-20261209-12000", ""):
        with pytest.raises(ValueError):
            backup_mod.restore_backup(bad, confirm=True)


def test_restore_backup_rejects_manifest_escape(tmp_path, monkeypatch):
    backup_mod, _ = _make_backup(tmp_path, monkeypatch,
                                 {"../escape.txt": b"pwned"})
    with pytest.raises(ValueError):
        backup_mod.restore_backup("backup-20261209-120000", confirm=True)
    assert not (tmp_path / "escape.txt").exists()


def test_restore_backup_good_file_still_restores(tmp_path, monkeypatch):
    backup_mod, _ = _make_backup(tmp_path, monkeypatch,
                                 {"account_bd.json": b"[]"})
    out = backup_mod.restore_backup("backup-20261209-120000", confirm=True)
    assert out["restored"] == ["account_bd.json"]
    assert (tmp_path / "account_bd.json").read_bytes() == b"[]"


# ---------------------------------------------------------------- A3
def test_like_pool_is_encrypted_on_disk(tmp_path, monkeypatch):
    pytest.importorskip("aiohttp")  # like_system pulls the engine stack
    import like_system
    pool_path = str(tmp_path / "like_pool.json")
    pool = [{"uid": "5722654114", "password": "dummy-pass",
             "token": "eyJhbGciOiJIUzI1NiJ9.eyJhY2NvdW50X2lkIjo1NzIyNjU0MTE0fQ.sig"}]
    like_system.save_pool(pool_path, pool)
    raw = Path(pool_path).read_bytes()
    assert raw.startswith(b"GOJOENC1\n")
    assert b"dummy-pass" not in raw
    assert b"eyJhbGciOiJIUzI1NiJ9" not in raw
    assert like_system.load_pool(pool_path) == pool


# ---------------------------------------------------------------- A4
def test_live_snapshot_redacts_jwt_and_secrets(tmp_path, monkeypatch):
    import goodx_features
    fake_jwt = ("eyJhbGciOiJIUzI1NiJ9.eyJhY2NvdW50X2lkIjo1NzIyNjU0MTE0"
                "fQ.c2lnbmF0dXJl")
    log = tmp_path / goodx_features.LAST_RUN_LOG
    log.write_text(
        "bot joined guild 3092262952\n"
        f"login ok token={fake_jwt}\n"
        "password=hunter2-not-real\n",
        encoding="utf-8")
    monkeypatch.setattr(goodx_features, "__file__", str(tmp_path / "x.py"))
    snap = goodx_features.build_live_snapshot()
    tail = " ".join(snap["last_run_log"]["tail"])
    assert fake_jwt not in tail
    assert "hunter2-not-real" not in tail
    assert "5722654114" not in tail  # UID digit-run redaction
    assert "[token]" in tail or "[redacted]" in tail


# ---------------------------------------------------------------- A5/A6/A7/A8 (Flask)
@pytest.fixture(scope="module")
def flask_client(tmp_path_factory):
    import db
    tmp = tmp_path_factory.mktemp("flaskdb")
    db.DB_PATH = str(tmp / "gojo.db")
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_flask
    web_flask.app.config["TESTING"] = True
    return web_flask.app.test_client()


def test_flask_register_still_closed(flask_client):
    r = flask_client.post("/api/auth/register",
                          json={"username": "mallory", "password": "password123"})
    assert r.status_code == 403


def test_flask_protected_routes_need_auth(flask_client):
    for method, path in (
            ("get", "/api/client/status"),
            ("get", "/api/client/history"),
            ("get", "/api/admin/users"),
            ("get", "/api/admin/telemetry"),
            ("get", "/api/client/stats")):
        r = getattr(flask_client, method)(path)
        assert r.status_code == 401, path


def test_flask_cors_unlisted_origin_gets_no_acac(flask_client):
    r = flask_client.get("/api/client/status",
                         headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in r.headers
    r = flask_client.get("/api/client/status",
                         headers={"Origin": "http://localhost:8000"})
    assert r.headers.get("Access-Control-Allow-Origin") == "http://localhost:8000"


def test_flask_client_ip_trust_proxy(monkeypatch):
    import web_flask
    monkeypatch.setenv("WEB_TRUST_PROXY", "1")
    with web_flask.app.test_request_context(
            "/", headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"}):
        assert web_flask._client_ip() == "203.0.113.9"
    monkeypatch.setenv("WEB_TRUST_PROXY", "0")
    with web_flask.app.test_request_context(
            "/", headers={"X-Forwarded-For": "203.0.113.9"}):
        assert web_flask._client_ip() != "203.0.113.9"


def test_flask_bearer_prefix_parsing():
    import web_flask
    with web_flask.app.test_request_context(
            "/", headers={"Authorization": "Bearer abcBearer defghijklmnop"}):
        assert web_flask._bearer_token() == "abcBearer defghijklmnop"


def test_flask_admin_int_validation_and_caps(flask_client, tmp_path, monkeypatch):
    import db
    admin = db.create_user("admin-a", "adminpass123", role="admin")
    token = admin["session_token"]
    h = {"Authorization": f"Bearer {token}"}
    # Non-int delta used to 500; now 400.
    r = flask_client.post("/api/admin/user/1/tokens",
                          json={"delta": "lots"}, headers=h)
    assert r.status_code == 400
    # Bulk coupons: count above the cap is refused, not minted.
    r = flask_client.post("/api/admin/coupons/bulk-generate",
                          json={"count": 100000, "points_each": 5}, headers=h)
    assert r.status_code == 400
    r = flask_client.post("/api/admin/coupons/bulk-generate",
                          json={"count": 2, "points_each": 5}, headers=h)
    assert r.status_code == 200
    assert r.get_json()["count"] == 2


# ---------------------------------------------------------------- A8 (FastAPI)
@pytest.fixture(scope="module")
def fastapi_client(tmp_path_factory):
    pytest.importorskip("fastapi")
    import db
    tmp = tmp_path_factory.mktemp("fastapidb")
    db.DB_PATH = str(tmp / "gojo.db")
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_server
    from fastapi.testclient import TestClient
    return TestClient(web_server.app, raise_server_exceptions=False)


def test_fastapi_register_still_closed(fastapi_client):
    r = fastapi_client.post("/api/auth/register",
                            json={"username": "mallory", "password": "password123"})
    assert r.status_code == 403


def test_fastapi_protected_routes_need_auth(fastapi_client):
    for path in ("/api/client/status", "/api/admin/users",
                 "/api/admin/telemetry", "/api/client/stats"):
        assert fastapi_client.get(path).status_code == 401, path


def test_fastapi_bulk_coupon_cap(fastapi_client):
    import db
    admin = db.create_user("admin-b", "adminpass123", role="admin")
    h = {"Authorization": f"Bearer {admin['session_token']}"}
    r = fastapi_client.post("/api/admin/coupons/bulk-generate",
                            json={"count": 100000, "points_each": 5},
                            headers=h)
    assert r.status_code == 422
    r = fastapi_client.post("/api/admin/coupons/bulk-generate",
                            json={"count": 2, "points_each": 5}, headers=h)
    assert r.status_code == 200


# ---------------------------------------------------------------- A9
def test_load_daily_report_rejects_traversal():
    import daily_report
    assert daily_report.load_daily_report("../../etc/passwd") is None
    assert daily_report.load_daily_report("1999-01-01") is None
    assert daily_report.load_daily_report("2026-12-09; rm -rf /") is None


# ---------------------------------------------------------------- A11
def test_env_example_documents_registration_closed():
    text = (ROOT / ".env.example").read_text()
    assert "ALLOW_PUBLIC_REGISTER=false" in text
    assert "Default is CLOSED" in text
