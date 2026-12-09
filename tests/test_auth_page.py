"""Auth page must not offer registration (user report 2026-12-09).

Registration is closed on the server: POST /api/auth/register returns
403 unless ALLOW_PUBLIC_REGISTER=true. The Hub auth page used to show a
"Create Account" tab and a "Create New Account" title, so the user tapped
it and it failed. The page must show Login only, with a plain note that
registration is closed. Do not re-open registration here.
"""
from web_flask import app


def test_auth_page_is_login_only():
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Sign In" in html
    assert ">Create Account<" not in html
    assert "Create New Account" not in html
    assert "Registration is closed" in html
    # No JS path can reach the register endpoint any more.
    assert "'/api/auth/register'" not in html
    assert '"/api/auth/register"' not in html


def test_register_endpoint_still_closed():
    c = app.test_client()
    r = c.post("/api/auth/register", json={"username": "x", "password": "y"})
    assert r.status_code == 403
