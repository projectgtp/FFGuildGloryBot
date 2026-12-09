"""Hub professional redesign (2026-12-09) — regression tests.

The Hub is a dark, professional dashboard. These tests lock in the
design markers and, more importantly, that the redesign did not break
anything it must keep: Login-only auth, the features page, and the
command endpoints' auth.
"""
from web_flask import app


def _client():
    return app.test_client()


def test_dashboard_is_dark_professional():
    r = _client().get("/")
    assert r.status_code == 200
    html = r.data.decode()
    # Design system present
    assert "--bg:#0a0e16" in html
    assert "Automated Guild Glory Platform" in html
    # Product footer
    assert "GOODx SQUAD OS" in html
    assert "4-bot squads" in html


def test_dashboard_login_only_after_redesign():
    r = _client().get("/")
    html = r.data.decode()
    assert "Sign In" in html
    assert "Registration is closed" in html
    assert "auth-tab-register" not in html
    assert "/api/auth/register" not in html or "returns 403" in html
    # Server still refuses registration
    r2 = _client().post(
        "/api/auth/register", json={"username": "x", "password": "y1234567"}
    )
    assert r2.status_code == 403


def test_features_page_professional_layout():
    r = _client().get("/features")
    assert r.status_code == 200
    html = r.data.decode()
    assert 'class="stats"' in html
    assert "GOODx Hub" in html
    assert "Fire now" in html
    assert "Take over" in html
    assert "SQUAD OS v2.0" in html


def test_command_endpoint_still_requires_auth():
    r = _client().post("/api/client/task/1/command", json={"command": "fire"})
    assert r.status_code == 401
