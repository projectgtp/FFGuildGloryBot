"""UI/UX sweep (2026-12-09) — Hub buttons, honest numbers, menu.

Covers the fixes from this sweep, on BOTH dashboards (Flask +
FastAPI) wherever both exist:

Hub (static/index.html):
- Auth note no longer claims only the admin can sign in (any
  account the admin made can sign in; only registration is closed).
- No fake duration claims: the squad card used to say "24H RUNNING"
  for every non-finished status and "Auto-stops after 24 hours",
  but safe mode caps a run at 2h by default (and CS stops at 8h).
  The badge now shows the real status, and the countdown only
  appears for a live match (running/matching).
- Takeover buttons (Pause / Resume / Cast Homer / Follow leader /
  Fire) now exist on the Hub squad cards, calling the real command
  endpoint — before, they only existed on the /features page.
- Admin RAM/CPU no longer shows "0 MB / CPU: 0%" when the device
  cannot read system stats (the endpoint returns a note for that).
- Bulk coupon "Points Each" max matches the server cap (10000);
  the convert-points input no longer caps below the server.
- Reset All Tokens surfaces a server failure instead of alerting
  "undefined" (covered statically: the handler checks r.ok now).

Servers (web_flask.py / web_server.py):
- Delete-squad message no longer claims "its 4 accounts deleted":
  db.delete_squad_task only deletes the task row; the bot accounts
  stay saved. Both dashboards return the honest message.
- A command to a squad that is not running is 409; a command to a
  running squad reaches gojo_commands.write_command; "shoot" is
  still unknown (400).

Features page (goodx_features.py):
- The dashboard route count proof is 34 API routes, not 37.
- The status legend is no longer printed twice.
- "Fire now work now" grammar fixed; the Take over text now says
  the same buttons are on the Hub squad cards.

Menu (gojo_menu.py):
- Option 12 (Safe Mode & Guild) shows a Back row — it was the only
  submenu without one, so the user had to guess 0.
- "Show my bots & pool" and "Check my likes" read the like pool
  through the encrypted-aware loader (the pool is encrypted; a raw
  json.loads failed on it).
- Advanced > Web dashboard runs `main.py --web`, so the FastAPI
  fallback to Flask applies on Termux (running web_server.py
  directly crashed there with ModuleNotFoundError: fastapi).
- Bad numbers are refused with a plain message before anything
  starts (hours / guild ID / CS matches); error messages no longer
  print exception class names.

No live server, no match/account code, no network, no real accounts.
Menu runs are in-process with piped stdin; nothing is launched
(the invalid-input paths return before any _run call).
"""
import io
import json
import re
import shutil
import subprocess
import sys
import types
import importlib.machinery
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import gojo_commands  # noqa: E402
import gojo_menu  # noqa: E402
import goodx_features  # noqa: E402
import squad_runner  # noqa: E402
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


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def _authed_user(tmp_path, monkeypatch, tokens=5, role="client"):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("sweep", "password123", role=role,
                          initial_tokens=tokens)
    return user["session_token"], user["id"]


def _auth(token):
    return {"Authorization": "Bearer " + token}


def _make_task(tmp_path, monkeypatch, tokens=5):
    token, uid = _authed_user(tmp_path, monkeypatch, tokens=tokens)
    task = db.create_squad_task_and_deduct(uid, "BD", "3092262952",
                                           "ANIMEHUN", mode="BR")
    return token, uid, task


# --- Hub page: wording ----------------------------------------------

def test_hub_auth_note_does_not_claim_admin_only():
    html = FLASK.get("/").get_data(as_text=True)
    assert "Registration is closed" in html
    assert "only the admin account can sign in" not in html
    assert "ask the admin for an account" in html


def test_hub_has_no_fake_duration_claims():
    html = FLASK.get("/").get_data(as_text=True)
    assert "24H RUNNING (R#" not in html
    assert "Auto-stops after 24 hours" not in html
    assert "24H limit" not in html
    assert "ACTIVE 24/7" not in html
    assert "all 24/7 squads" not in html


def test_hub_squad_cards_have_takeover_buttons():
    html = FLASK.get("/").get_data(as_text=True)
    assert "sendTaskCommand(" in html
    assert "Live controls:" in html
    for cmd in ("pause", "resume", "cast_homer_now", "follow_leader",
                "fire"):
        assert f"'{cmd}'" in html, f"Hub card is missing the {cmd} button"


def test_hub_inline_js_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    html = FLASK.get("/").get_data(as_text=True)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1
    tmp = Path("/tmp/test_sweep_ui_hub.js")
    tmp.write_text(scripts[0])
    r = subprocess.run([node, "--check", str(tmp)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_bulk_points_max_matches_server_cap():
    html = FLASK.get("/").get_data(as_text=True)
    assert 'id="bulk-points" value="5" min="1" max="10000"' in html
    assert 'id="convert-points-input" min="1" max="100"' not in html


def test_hub_shows_stats_note_when_unavailable():
    # The admin telemetry endpoint returns 0s + a note when the
    # device cannot read system stats; the Hub must show the note
    # (not "0 MB / CPU: 0%").
    html = FLASK.get("/").get_data(as_text=True)
    assert "if (data.system_stats_note)" in html
    assert "adm-ram-usage').innerText = '—'" in html
    assert "adm-cpu-usage').innerText = data.system_stats_note" in html


# --- Servers: honest messages, command channel ----------------------

def test_admin_telemetry_reports_no_fake_glory(tmp_path, monkeypatch):
    token, _uid = _authed_user(tmp_path, monkeypatch, role="admin")
    for client in (FLASK, FASTAPI):
        r = client.get("/api/admin/telemetry", headers=_auth(token))
        assert r.status_code == 200
        data = _body(r)
        assert data["total_glory_farmed"] is None
        assert "system_stats_note" in data


def test_unknown_token_is_401(tmp_path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    for client in (FLASK, FASTAPI):
        r = client.get("/api/client/status",
                       headers=_auth("0" * 32))
        assert r.status_code == 401


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_delete_message_does_not_claim_accounts_deleted(
        tmp_path, monkeypatch, client):
    token, _uid, task = _make_task(tmp_path, monkeypatch)
    r = client.delete(f"/api/client/task/{task['id']}",
                      headers=_auth(token))
    assert r.status_code == 200
    msg = _body(r)["message"]
    assert "4 accounts deleted" not in msg
    assert "stay saved" in msg


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_command_to_non_running_squad_is_409(tmp_path, monkeypatch,
                                             client):
    token, _uid, task = _make_task(tmp_path, monkeypatch)
    r = client.post(f"/api/client/task/{task['id']}/command",
                    json={"command": "pause"}, headers=_auth(token))
    assert r.status_code == 409
    assert "not running" in _body(r)["detail"]


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_command_reaches_writer_when_running(tmp_path, monkeypatch,
                                            client):
    token, _uid, task = _make_task(tmp_path, monkeypatch)
    tid = task["id"]
    squad_runner.TELEMETRY["running_tasks"][tid] = {"task_id": tid}
    seen = []

    def _stub_write(squad_no, command, root=None):
        # Mirror the real contract: unknown commands raise ValueError
        # (the servers turn that into 400); known ones are recorded.
        if command not in gojo_commands.COMMANDS:
            raise ValueError(f"unknown command: {command!r}")
        seen.append((squad_no, command))

    monkeypatch.setattr(gojo_commands, "write_command", _stub_write)
    try:
        r = client.post(f"/api/client/task/{tid}/command",
                        json={"command": "pause"}, headers=_auth(token))
        assert r.status_code == 200
        assert seen == [(tid, "pause")]
        # "shoot" is still unknown — the command is "fire".
        r = client.post(f"/api/client/task/{tid}/command",
                        json={"command": "shoot"}, headers=_auth(token))
        assert r.status_code == 400
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(tid, None)


def test_write_command_writes_real_file(tmp_path):
    gojo_commands.write_command(7, "fire", root=tmp_path)
    path = tmp_path / "commands_squad_7.json"
    assert path.exists()
    payload = json.loads(path.read_text())
    assert payload["command"] == "fire"
    assert payload["id"]
    with pytest.raises(ValueError):
        gojo_commands.write_command(7, "shoot", root=tmp_path)


# --- Features page: counts, legend, takeover text -------------------

def test_dashboard_route_count_proof_is_34():
    api_rules = {
        r.rule for r in web_flask.app.url_map.iter_rules()
        if r.rule.startswith("/api/")
    }
    assert len(api_rules) == 34
    proofs = [p for _t, items in goodx_features.SECTIONS for _n, _s, p
              in items]
    assert any("34 API routes" in p for p in proofs)
    assert not any("37 routes" in p for p in proofs)


def test_features_legend_printed_once():
    html = goodx_features.render_features_html()
    assert html.count("Done = proven on the phone") == 1
    assert "Fire now work now" not in html
    assert "Fire all work" in html
    assert "same buttons are on each running squad" in html


def test_features_live_js_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    html = goodx_features.render_features_html()
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1
    tmp = Path("/tmp/test_sweep_ui_features.js")
    tmp.write_text(scripts[0])
    r = subprocess.run([node, "--check", str(tmp)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    # The takeover buttons really are built by that script. The
    # rendered JS escapes the quotes (Python ate one backslash
    # level), so the literals read \'pause\' etc. in the source.
    assert "cast_homer_now" in scripts[0]
    assert "follow_leader" in scripts[0]
    assert "\\'fire\\'" in scripts[0]


# --- Menu: in-process runs with piped stdin -------------------------
# Rich reads from sys.stdin; capfd catches its output (the Console
# holds the original sys.stdout, so capsys would miss it).

def _run_menu(monkeypatch, capfd, text):
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    gojo_menu.main()
    return capfd.readouterr().out


def test_menu_option12_shows_back(monkeypatch, capfd):
    out = _run_menu(monkeypatch, capfd, "12\n0\n0\n")
    assert "Safe Mode & Guild" in out
    assert "Back" in out


def test_menu_option1_rejects_bad_hours(monkeypatch, capfd):
    out = _run_menu(monkeypatch, capfd, "1\ny\ny\n3092262952\ntwo\n\n0\n")
    assert "Hours must be a number over 0" in out
    assert "Starting (live log below)" not in out


def test_menu_option1_rejects_bad_guild(monkeypatch, capfd):
    out = _run_menu(monkeypatch, capfd, "1\ny\ny\nabc\n\n0\n")
    assert "Guild ID must be digits" in out
    assert "Starting (live log below)" not in out


def test_menu_cs_rejects_bad_matches(monkeypatch, capfd, tmp_path):
    cs_dir = tmp_path / "homer_player"
    cs_dir.mkdir()
    (cs_dir / "accounts.json").write_text(json.dumps([
        {"uid": "1"}, {"uid": "2"}, {"uid": "3"}, {"uid": "4"}]))
    monkeypatch.setattr(gojo_menu, "ROOT", tmp_path)
    stub = types.ModuleType("protobuf_decoder")
    stub.__spec__ = importlib.machinery.ModuleSpec("protobuf_decoder",
                                                   None)
    monkeypatch.setitem(sys.modules, "protobuf_decoder", stub)
    out = _run_menu(monkeypatch, capfd,
                    "6\nBD\n3092262952\nabc\n\n\n0\n")
    assert "Matches must be a whole number" in out
    assert "Starting (live log below)" not in out


def test_show_pool_reads_encrypted_pool(monkeypatch, capfd, tmp_path):
    import gojo_storage
    monkeypatch.setenv("GOJO_STORAGE_KEY", "ab" * 32)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gojo_menu, "ROOT", tmp_path)
    assert gojo_storage.save_json_file(
        tmp_path / "like_pool.json",
        [{"nickname": "BotA", "uid": "111"},
         {"nickname": "BotB", "uid": "222"}])
    gojo_menu._show_pool()
    out = capfd.readouterr().out
    assert "Like pool (like_pool.json): 2 accounts" in out
    assert "BotA" in out


def test_menu_web_dashboard_uses_main_web_fallback():
    src = (ROOT / "gojo_menu.py").read_text()
    assert '_run(["main.py", "--web"])' in src
    assert '_run(["web_server.py"])' not in src


def test_menu_errors_are_plain_not_tracebacks():
    src = (ROOT / "gojo_menu.py").read_text()
    assert "type(e).__name__" not in src
    assert "Could not read the profile — check the pool file" in src


# --- /api/live log tail: bare tokens must be redacted ---------------
# Security merge 2026-12-09: the old tail redactor only stripped eyJ
# JWTs, key=value secrets and long digit runs. A BARE token with no
# key label and no eyJ shape (64-hex session token, long base64,
# 3-segment token) shipped verbatim to anyone opening /api/live.
# _redact_log_line applies the gojo_logging patterns too.

def test_live_log_redacts_bare_tokens():
    hex64 = "ab12" * 16
    hex32 = "cd34" * 8
    b64 = "AbC123+/XyZ987+/QwErTyUiOpAsDfGhJkLm"
    seg3 = "a1b2c3d4e5f6.1234567890abcdef.ABCDEF1234567890"
    jwt = ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0."
           "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
    planted = [
        f"login ok session {hex64} done",
        f"got token {hex32} end",
        f"key {b64} end",
        f"auth {seg3} ok",
        f"Bearer {jwt}",
        "token=abc123secret end",
        "uid 5722654114 joined",
    ]
    secrets = [hex64, hex32, b64, seg3, jwt, "abc123secret",
               "5722654114"]
    for line in planted:
        out = goodx_features._redact_log_line(line)
        for secret in secrets:
            assert secret not in out, f"{secret[:12]}... leaked: {out!r}"
    # Positive controls: ordinary log text survives untouched.
    assert goodx_features._redact_log_line(
        "Round 2 finished, glory 704") == "Round 2 finished, glory 704"
    assert goodx_features._redact_log_line(
        "client version 1.132.21 ok") == "client version 1.132.21 ok"
    assert goodx_features._redact_log_line(
        "Squad running, 4 bots") == "Squad running, 4 bots"


def test_live_snapshot_tail_has_no_token_shapes():
    import gojo_logging
    snap = goodx_features.build_live_snapshot()
    log = snap.get("last_run_log")
    if not log:
        pytest.skip("no last-run log file in this tree")
    assert log["tail"], "expected a non-empty redacted tail"
    for line in log["tail"]:
        for pat in gojo_logging._PATTERNS:
            assert not pat.search(line), \
                f"token-shaped text in live tail: {line!r}"
        assert not re.search(r"\d{6,}", line), \
            f"long digit run in live tail: {line!r}"
