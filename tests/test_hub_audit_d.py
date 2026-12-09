"""Audit Team D (2026-12-09) — UI/UX + tests & hygiene regressions.

Covers the fixes from this audit, on BOTH dashboards (Flask +
FastAPI) wherever both exist:

- Flask/FastAPI route parity: every API route exists on both sides
  (the audit found GET /api/client/glory Flask-only).
- The touched endpoints: GET / 200, /features 200, /api/features 200,
  register still 403, unauthenticated command still 401, glory 401
  without a token and 200 with one (no live refresh: glory_live is
  stubbed to None so no bot login is attempted).
- The /features Live Bot View JS actually parses: the takeover-button
  builders used to render an unescaped quote (Python ate the backslash
  in goodx_features.py), which made the whole inline script a
  SyntaxError — the live box never loaded and the Stop/Pause/Fire
  buttons never rendered.
- The Hub page: region dropdown matches the server's SUPPORTED_REGIONS,
  showToast() exists (deleteSquad called it), lucide is guarded, no
  invented telemetry/roster strings, logout revokes server-side.
- Test hygiene: hostile proxy env must not break engine imports
  (subprocess, real env vars), db.py has no datetime.utcnow() left,
  .gitignore covers runtime state, MANIFEST.json lists the current
  tree with no secret/runtime entry.

No live server, no match/account code, no network, no real accounts.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import goodx_features  # noqa: E402
import web_flask  # noqa: E402
import web_server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FLASK = web_flask.app.test_client()
FASTAPI = TestClient(web_server.app, raise_server_exceptions=False)


def _body(resp):
    """Response JSON for both clients: Flask's .json is a property,
    httpx (FastAPI TestClient) .json is a method."""
    j = resp.json
    return j() if callable(j) else j

_BAD_NO_PROXY = (
    "localhost,127.0.0.1,::1,[::1],198.19.0.1,198.19.0.2,"
    "fd8b:4f84:7d32:99::1,[fd8b:4f84:7d32:99::1],"
    "fd8b:4f84:7d32:99::2,[fd8b:4f84:7d32:99::2]"
)


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def _authed_user(tmp_path, monkeypatch, tokens=5):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("auditd", "password123", initial_tokens=tokens)
    return user["session_token"], user["id"]


# --- Route parity -------------------------------------------------

def _flask_routes():
    out = set()
    for rule in web_flask.app.url_map.iter_rules():
        methods = {m for m in rule.methods if m not in ("HEAD", "OPTIONS")}
        path = re.sub(r"<[^:>]+:([^>]+)>", r"{\1}", str(rule))
        for m in methods:
            out.add((m, path))
    # Flask's own auto static route duplicates the explicit one.
    out.discard(("GET", "/static/{filename}"))
    return out


def _fastapi_routes():
    out = set()
    for route in web_server.app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        # FastAPI's built-in docs pages are not app routes.
        if path in ("/openapi.json", "/docs", "/redoc",
                    "/docs/oauth2-redirect"):
            continue
        for m in methods:
            if m in ("HEAD", "OPTIONS"):
                continue
            out.add((m, path))
    return out


def test_route_parity_flask_fastapi():
    flask = _flask_routes()
    fast = _fastapi_routes()
    assert flask - fast == set(), f"Flask-only routes: {sorted(flask - fast)}"
    assert fast - flask == set(), f"FastAPI-only routes: {sorted(fast - flask)}"


# --- Touched endpoints on both dashboards -------------------------

@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_dashboard_pages_200(client):
    assert client.get("/").status_code == 200
    assert client.get("/features").status_code == 200
    r = client.get("/api/features")
    assert r.status_code == 200
    assert _body(r)["total"] > 0


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_register_still_closed(client):
    r = client.post("/api/auth/register",
                    json={"username": "x", "password": "y1234567"})
    assert r.status_code == 403


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_unauthenticated_command_still_401(client):
    r = client.post("/api/client/task/1/command", json={"command": "fire"})
    assert r.status_code == 401


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_glory_unauthenticated_401(client):
    assert client.get("/api/client/glory").status_code == 401


def test_glory_authed_200_both(tmp_path, monkeypatch):
    token, _uid = _authed_user(tmp_path, monkeypatch)
    # No live refresh in tests: stub the optional reader off so no
    # bot login is attempted on either dashboard.
    monkeypatch.setattr(web_flask, "glory_live", None)
    monkeypatch.setattr(web_server, "glory_live", None)
    headers = {"Authorization": f"Bearer {token}"}
    for client in (FLASK, FASTAPI):
        r = client.get("/api/client/glory", headers=headers)
        assert r.status_code == 400  # no squad, no ?guild_id=
        r = client.get("/api/client/glory?guild_id=3092262952",
                       headers=headers)
        assert r.status_code == 200
        body = _body(r)
        assert body["guild_id"] == "3092262952"
        assert body["total_glory"] is None  # null until a read lands


def test_glory_uses_first_active_squad(tmp_path, monkeypatch):
    token, uid = _authed_user(tmp_path, monkeypatch)
    monkeypatch.setattr(web_flask, "glory_live", None)
    db.create_squad_task_and_deduct(uid, "BD", "3092262952", "ANIMEHUN",
                                    mode="BR")
    r = FLASK.get("/api/client/glory",
                  headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert _body(r)["guild_id"] == "3092262952"


# --- /features Live Bot View JS parses -----------------------------

def test_features_live_js_parses():
    html = goodx_features.render_features_html()
    m = re.search(r"<script>(.*?)</script>", html, re.S)
    assert m, "no inline script on /features"
    js = m.group(1)
    # The bug: the takeover-button builders rendered
    # sendCommand('+t.task_id+','pause',this) — an unescaped quote
    # that ended the JS string early and killed the whole script.
    assert "+','pause'," not in js
    assert "+','fire'," not in js
    # The fix: the quote survives escaped in the rendered JS.
    assert r"\'pause\'" in js
    assert r"\'fire\'" in js
    # The live box now renders the data /api/live already carried.
    assert "guild_members" in js
    assert "like_history" in js
    assert "safe_mode" in js


def test_live_snapshot_carries_members_likes_safemode():
    snap = goodx_features.build_live_snapshot()
    assert "guild_members" in snap
    assert "like_history" in snap
    assert "safe_mode" in snap
    assert "schedule" in snap
    r = FLASK.get("/api/live")
    assert r.status_code == 200
    assert "guild_members" in _body(r)
    assert "safe_mode" in _body(r)


def test_token_shop_is_partial_not_in_code():
    """Audit D: the shop endpoints exist on both dashboards but no
    dashboard UI calls them — the Features page used to claim 'Buy +
    admin approve in dashboard'. It must stay Partial until a shop UI
    is built, so the count pins in test_step11 / test_squad_lifecycle
    (In code 45, Partial 3) stay honest."""
    items = {name: (status, proof)
             for _t, entries in goodx_features.SECTIONS
             for name, status, proof in entries}
    status, proof = items["Token shop (bKash packs)"]
    assert status == "Partial"
    assert "no dashboard UI" in proof.lower() or "NO dashboard UI" in proof


# --- Hub page (static/index.html) ---------------------------------

def _hub_html():
    return (ROOT / "static" / "index.html").read_text()


def test_region_dropdown_matches_server():
    html = _hub_html()
    m = re.search(r'<select id="squad-region"[^>]*>(.*?)</select>', html, re.S)
    assert m, "region select missing"
    options = set(re.findall(r'value="([A-Z]+)"', m.group(1)))
    assert options == web_flask.SUPPORTED_REGIONS
    assert options == web_server.SUPPORTED_REGIONS


def test_showtoast_defined_and_lucide_guarded():
    html = _hub_html()
    assert "function showToast(" in html  # deleteSquad() calls it
    assert "function refreshIcons(" in html
    assert "window.lucide" in html
    # Exactly one raw createIcons() call: inside the refreshIcons guard.
    assert html.count("lucide.createIcons()") == 1
    assert "refreshIcons()" in html


def test_no_invented_telemetry_or_roster():
    html = _hub_html()
    for invented in ("200HP", "Circling", "1.2s Fast Auto-Queue",
                     "CS replay delay", "Status: 200 OK",
                     "ping_ms || 36", "packets || 380"):
        assert invented not in html, f"invented string still present: {invented}"
    assert "not measured" in html


def test_logout_revokes_server_side():
    html = _hub_html()
    assert "fetch('/api/auth/logout'" in html


def test_password_placeholder_makes_no_min_claim():
    html = _hub_html()
    assert "min 4 chars" not in html


# --- Test hygiene ---------------------------------------------------

def test_hostile_proxy_env_does_not_break_imports():
    """The sandbox egress proxy's NO_PROXY (bracketed IPv6) made httpx
    raise InvalidURL at import time in three modules with a
    module-level AsyncClient, failing collection in 10 test files.
    A fresh interpreter with that env must still import cleanly."""
    env = dict(os.environ)
    env["HTTP_PROXY"] = "http://hatch-runtime:x@hatch-egress-proxy:3128"
    env["HTTPS_PROXY"] = env["HTTP_PROXY"]
    env["ALL_PROXY"] = env["HTTP_PROXY"]
    env["NO_PROXY"] = _BAD_NO_PROXY
    env["http_proxy"] = env["HTTP_PROXY"]
    env["https_proxy"] = env["HTTP_PROXY"]
    env["all_proxy"] = env["HTTP_PROXY"]
    env["no_proxy"] = _BAD_NO_PROXY
    code = (
        "import homer_player.skilluse, nggl_core, ariyan_br_engine, "
        "web_flask, web_server; print('imports ok')"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                       env=env, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "imports ok" in r.stdout


def test_db_has_no_utcnow_left():
    src = (ROOT / "db.py").read_text()
    assert "datetime.utcnow()" not in src
    assert "from datetime import datetime, timedelta, timezone" in src


def test_gitignore_covers_runtime_state():
    ignore = (ROOT / ".gitignore").read_text()
    for entry in (".venv/", ".pytest_cache/", "*.log", "quarantine/",
                  "account_*.json", "token_cache.json", "gojo.db",
                  ".env", "users.json", "token_bd_new.json",
                  "glory_history.json", "schedule.json", "like_targets.json",
                  "safe_mode.json", "commands_squad_*.json",
                  "daily_reports/", "backups/"):
        assert entry in ignore, f".gitignore missing: {entry}"


def test_manifest_lists_current_tree_without_secrets():
    import hashlib
    import json as _json

    manifest = _json.loads((ROOT / "MANIFEST.json").read_text())
    files = [e["file"] for e in manifest]
    assert files[-1] == "MANIFEST.json"  # self-entry last
    # Staleness regression: files added after Dec 8 must be listed.
    for needed in ("web_flask.py", "goodx_features.py", "gojo_commands.py",
                   "scheduler.py", "safe_mode.py", "cs_launch.py",
                   "tests/test_hub_audit_d.py", "regen_manifest.py"):
        assert needed in files, f"MANIFEST.json missing: {needed}"
    # No secret / runtime entry may appear in the push manifest.
    bad = [f for f in files
           if f == ".env" or f.startswith("account_")
           or f in ("token_cache.json", "gojo.db", "users.json",
                    "token_bd_new.json", "glory_history.json")
           or f.endswith((".log", ".db"))
           or f.startswith(("quarantine/", ".venv/", "__pycache__/",
                            ".pytest_cache/"))]
    assert bad == [], f"secret/runtime files in MANIFEST.json: {bad}"
    # Every listed hash still matches disk (except the self-entry,
    # which by design hashes the manifest without itself).
    for entry in manifest[:-1]:
        data = (ROOT / entry["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
        assert len(data) == entry["bytes"]
