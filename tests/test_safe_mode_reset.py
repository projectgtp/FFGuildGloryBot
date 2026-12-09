"""Safe-mode daily-count reset (2026-12-09 counting-bug clean-up).

User report: menu option 1 refused the launch on his phone with
"STOP: 45 matches already recorded today (limit 8)". 45 was wrong:
before the deep audit (finding C2) EVERY worker exit — crash,
unconfirmed end, fallback timer — was counted as a finished match,
so the stored count in safe_mode_usage.json is inflated with matches
that never earned glory. The audit fixed counting going forward
(only exit code 0 counts), but the stored count stays polluted.

`safe_mode.reset_today_matches()` clears ONLY today's recorded match
count. Menu option 12 item 9 and the Hub admin endpoint
POST /api/admin/safe-mode/reset-today (both dashboards) expose it,
both asking for confirmation first (menu: y/n; Hub: confirm dialog).

No live server, no match/account code, no network, no real accounts.
"""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import safe_mode  # noqa: E402


@pytest.fixture()
def usage_file(tmp_path, monkeypatch):
    """Point safe_mode's usage + limits files at a temp dir."""
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    return tmp_path


def _seed_polluted_day(usage_file):
    """A day like the user's: 45 recorded matches, one login
    failure and one recorded ban alongside them."""
    safe_mode.record_match_finished(45)
    safe_mode.record_login_failure("8543680430", "connection reset")
    safe_mode.record_login_failure("8543680585",
                                   "MajorLogin rejected: banned for abuse")
    return safe_mode._load_usage()


def test_reset_clears_only_todays_match_count(usage_file):
    usage = _seed_polluted_day(usage_file)
    assert usage["matches_finished"] == 45
    assert usage["login_failures"] == {"8543680430": 1}
    assert usage["banned"] == {"8543680585": "banned for abuse"}

    result = safe_mode.reset_today_matches()

    assert result["cleared"] == 45
    assert result["matches_today"] == 0
    assert safe_mode.matches_today() == 0
    # Bans and login failures are untouched.
    after = safe_mode._load_usage()
    assert after["login_failures"] == {"8543680430": 1}
    assert after["banned"] == {"8543680585": "banned for abuse"}
    assert after["date"] == result["date"]


def test_reset_is_idempotent_and_keeps_limits(usage_file):
    safe_mode.record_match_finished(3)
    first = safe_mode.reset_today_matches()
    assert first["cleared"] == 3
    second = safe_mode.reset_today_matches()
    assert second["cleared"] == 0
    assert second["matches_today"] == 0
    # Limits are untouched by the reset.
    assert safe_mode.load_limits()["max_matches_per_day"] == 8


def test_reset_unblocks_launch_gate(usage_file):
    _seed_polluted_day(usage_file)
    ok, _why = safe_mode.can_start()
    assert ok is False  # 45 >= limit 8, the user's exact block
    safe_mode.reset_today_matches()
    ok, _why = safe_mode.can_start()
    assert ok is False  # still blocked — the recorded BAN remains
    assert safe_mode.clear_ban("8543680585") is True
    ok, why = safe_mode.can_start()
    assert ok is True, why


# ---------------------------------------------------------------- endpoints
@pytest.fixture(scope="module")
def flask_client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("resetflaskdb")
    db.DB_PATH = str(tmp / "gojo.db")
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_flask
    web_flask.app.config["TESTING"] = True
    return web_flask.app.test_client()


@pytest.fixture(scope="module")
def fastapi_client(tmp_path_factory):
    pytest.importorskip("fastapi")
    tmp = tmp_path_factory.mktemp("resetfastapidb")
    db.DB_PATH = str(tmp / "gojo.db")
    db.init_db()
    os.environ.pop("ALLOW_PUBLIC_REGISTER", None)
    import web_server
    from fastapi.testclient import TestClient
    return TestClient(web_server.app, raise_server_exceptions=False)


def _admin_headers():
    admin = db.create_user("admin-reset", "adminpass123", role="admin")
    return {"Authorization": f"Bearer {admin['session_token']}"}


def _seed_usage_for_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    safe_mode.record_match_finished(45)
    safe_mode.record_login_failure("8543680430", "connection reset")


def test_flask_reset_endpoint_admin_only(flask_client, tmp_path, monkeypatch):
    _seed_usage_for_endpoint(tmp_path, monkeypatch)
    # No token at all: 401.
    r = flask_client.post("/api/admin/safe-mode/reset-today")
    assert r.status_code == 401
    # Non-admin user: 403.
    user = db.create_user("client-reset", "clientpass123")
    r = flask_client.post(
        "/api/admin/safe-mode/reset-today",
        headers={"Authorization": f"Bearer {user['session_token']}"})
    assert r.status_code == 403
    assert safe_mode.matches_today() == 45  # refused, count untouched
    # Admin: 200, count cleared, failures kept.
    r = flask_client.post("/api/admin/safe-mode/reset-today",
                          headers=_admin_headers())
    assert r.status_code == 200
    data = r.get_json()
    assert data["status"] == "ok"
    assert data["cleared"] == 45
    assert data["matches_today"] == 0
    assert safe_mode.matches_today() == 0
    assert safe_mode._load_usage()["login_failures"] == {"8543680430": 1}


def test_fastapi_reset_endpoint_admin_only(fastapi_client, tmp_path,
                                          monkeypatch):
    _seed_usage_for_endpoint(tmp_path, monkeypatch)
    r = fastapi_client.post("/api/admin/safe-mode/reset-today")
    assert r.status_code == 401
    user = db.create_user("client-reset-fa", "clientpass123")
    r = fastapi_client.post(
        "/api/admin/safe-mode/reset-today",
        headers={"Authorization": f"Bearer {user['session_token']}"})
    assert r.status_code == 403
    assert safe_mode.matches_today() == 45
    r = fastapi_client.post("/api/admin/safe-mode/reset-today",
                            headers=_admin_headers())
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["cleared"] == 45
    assert data["matches_today"] == 0
    assert safe_mode.matches_today() == 0
    assert safe_mode._load_usage()["login_failures"] == {"8543680430": 1}


def test_hub_reset_button_and_route_parity():
    # The Hub admin panel must actually call the endpoint, and both
    # dashboards must expose it (route parity — audit D).
    html = (ROOT / "static" / "index.html").read_text()
    assert "adminResetSafeModeToday()" in html
    assert "/api/admin/safe-mode/reset-today" in html
    # Button (in the admin panel) + function definition, and the
    # function asks for confirmation with the counting-bug reason.
    assert html.count("adminResetSafeModeToday") >= 2
    assert "Reset today's recorded match count to 0?" in html
    assert "wrongly counted as finished" in html
    import web_flask
    import web_server
    flask_routes = {(m, str(rule)) for rule in web_flask.app.url_map.iter_rules()
                    for m in rule.methods if m in ("POST",)}
    assert ("POST", "/api/admin/safe-mode/reset-today") in flask_routes
    fast_routes = {(m, getattr(route, "path", "")) for route in web_server.app.routes
                   for m in (getattr(route, "methods", None) or set())}
    assert ("POST", "/api/admin/safe-mode/reset-today") in fast_routes


def test_menu_option_12_lists_reset():
    # The menu must offer the reset, with the counting-bug reason.
    src = (ROOT / "gojo_menu.py").read_text()
    assert "Reset today's match count" in src
    assert "reset_today_matches" in src
    assert "old counting bug" in src
