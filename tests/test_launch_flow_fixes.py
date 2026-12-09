"""Launch-flow fixes (2026-12-09).

1. Fast-queue backoff (squad_runner.py): the 24/7 loop retried a
   failed parallel session auth every 1.2s forever, hammering the
   login endpoint while it rate-limited us (MajorLogin 400 /
   guest-token grant 429). The wait now grows 1.2 -> 5 -> 15 -> 30
   -> 60s (cap) over consecutive failed-auth rounds and resets on
   a full 4/4 login. First retry is still 1.2s.
2. Launch-gate clarity (db.py + both web launch pre-checks): the
   3-active-squad refusal now names the owner, the stuck task ids
   + statuses, and points at Clear Stale Squads (menu option 12
   item 10 / Hub Admin). Cap (3) and atomic transaction unchanged.
3. Hub startup sweep first: resume_all_active_squads() already
   sweeps before resuming (added earlier today) — these tests pin
   the ORDER (sweep before the active list is read) and that both
   Hub startups actually schedule the resume.

No live server, no match/account code, no network, no real accounts.
"""
import asyncio
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import squad_runner  # noqa: E402
import web_flask  # noqa: E402
import web_server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FLASK = web_flask.app.test_client()
FASTAPI = TestClient(web_server.app, raise_server_exceptions=False)


def _body(resp):
    j = resp.json
    return j() if callable(j) else j


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def _dead_pid():
    proc = subprocess.Popen(["true"])
    pid = proc.pid
    proc.wait()
    assert proc.returncode == 0
    return pid


def _freshen_row(db_path, task_id):
    """Mark a row live: fresh heartbeat + this process as its worker."""
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "UPDATE squad_tasks SET last_heartbeat = ?, worker_pid = ?, "
        "updated_at = ? WHERE id = ?",
        (time.time(), os.getpid(),
         datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), task_id))
    conn.commit()
    conn.close()


def _fill_cap(db_path, user_id, count=3):
    """Create `count` live squads for the user (fills the cap)."""
    tasks = [db.create_squad_task_and_deduct(user_id, "BD", "3092262952",
                                             "ANIMEHUN")
             for _ in range(count)]
    for t in tasks:
        _freshen_row(db_path, t["id"])
    return tasks


# --- 1. Fast-queue backoff ---------------------------------------

def test_backoff_ladder_grows_then_caps():
    """1.2 -> 5 -> 15 -> 30 -> 60s, capped at 60s forever after."""
    assert squad_runner.auth_backoff_seconds(0) == 1.2
    assert squad_runner.auth_backoff_seconds(1) == 1.2
    assert squad_runner.auth_backoff_seconds(2) == 5.0
    assert squad_runner.auth_backoff_seconds(3) == 15.0
    assert squad_runner.auth_backoff_seconds(4) == 30.0
    assert squad_runner.auth_backoff_seconds(5) == 60.0
    assert squad_runner.auth_backoff_seconds(6) == 60.0
    assert squad_runner.auth_backoff_seconds(100) == 60.0


def test_backoff_ladder_tolerates_bad_input():
    """Non-numeric / negative input falls back to the 1.2s first retry."""
    assert squad_runner.auth_backoff_seconds(None) == 1.2
    assert squad_runner.auth_backoff_seconds("x") == 1.2
    assert squad_runner.auth_backoff_seconds(-3) == 1.2


def test_classify_auth_rate_limit_names_the_cause():
    """A reason that names 429 / 400 is labelled exactly; a generic
    reason is not mislabelled as a proven 429."""
    assert (squad_runner.classify_auth_rate_limit(
        "[LOGIN] Guest token grant: HTTP 429 (attempt 3/5)")
        == "guest token grant rate-limited (429)")
    assert (squad_runner.classify_auth_rate_limit("rate limit exceeded")
            == "guest token grant rate-limited (429)")
    assert (squad_runner.classify_auth_rate_limit(
        "[LOGIN] MajorLogin: HTTP 400")
        == "MajorLogin rejected (HTTP 400)")
    assert squad_runner.classify_auth_rate_limit(
        "NGGL login failed; check the stage and HTTP status above") is None
    assert squad_runner.classify_auth_rate_limit("") is None
    assert squad_runner.classify_auth_rate_limit(None) is None


def test_is_login_shaped_failure():
    """The generic NGGL failure IS login-shaped (it is the observable
    form of a 400/429 here — nggl_core returns None on both and
    app.login raises the same generic LoginFailure). Ban-shaped
    reasons are not: they go to replacement at full speed."""
    assert squad_runner.is_login_shaped_failure(
        "NGGL login failed; check the stage and HTTP status above")
    assert squad_runner.is_login_shaped_failure(
        "[LOGIN] Guest token grant: HTTP 429 (attempt 3/5)")
    assert squad_runner.is_login_shaped_failure(
        "[LOGIN] MajorLogin: HTTP 400")
    assert not squad_runner.is_login_shaped_failure(
        "account banned (smart detection)")
    assert not squad_runner.is_login_shaped_failure(
        "suspended: ranking_banned")
    assert not squad_runner.is_login_shaped_failure("")
    assert not squad_runner.is_login_shaped_failure(None)


def test_auth_backoff_label_prefers_exact_cause():
    """When a reason names 429, the log line says so; otherwise it
    says the honest generic wording, never a guessed 429."""
    assert squad_runner.auth_backoff_label(
        ["NGGL login failed; check the stage and HTTP status above",
         "Guest token grant: HTTP 429"]) == (
        "guest token grant rate-limited (429)")
    generic = squad_runner.auth_backoff_label(
        ["NGGL login failed; check the stage and HTTP status above"])
    assert "MajorLogin 400" in generic and "guest-token 429" in generic
    assert squad_runner.auth_backoff_label([]).startswith("login failing")


# --- 2. Launch-gate clarity --------------------------------------

def test_cap_message_names_owner_tasks_and_remedy():
    msg = db.format_squad_cap_message(
        "TERMUX",
        [{"id": 12, "status": "running"},
         {"id": 15, "status": "pending"},
         {"id": 18, "status": "joining"}])
    assert "3 active squads" in msg
    assert "TERMUX" in msg
    assert "#12 running" in msg
    assert "#15 pending" in msg
    assert "#18 joining" in msg
    assert "menu option 12" in msg
    assert "Clear Stale Squads" in msg


def test_cap_message_handles_missing_owner_or_tasks():
    msg = db.format_squad_cap_message(None, [])
    assert "3 active squads" in msg
    assert "unknown tasks" in msg


def test_cap_refusal_names_owner_and_stuck_tasks(tmp_path, monkeypatch):
    """The DB gate (atomic, cap 3) refuses the 4th launch with the
    owner, the stuck ids + statuses — and takes no token, creates
    no task."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("cap-user", "password123", initial_tokens=10)
    tasks = _fill_cap(db_path, user["id"])
    assert db.get_user_by_id(user["id"])["tokens"] == 7
    with pytest.raises(ValueError) as excinfo:
        db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                        "ANIMEHUN")
    msg = str(excinfo.value)
    assert "3 active squads" in msg
    assert "cap-user" in msg
    for t in tasks:
        assert f"#{t['id']} {t['status']}" in msg
    assert "menu option 12" in msg
    assert "Clear Stale Squads" in msg
    # Atomic: no token taken, no 4th task created.
    assert db.get_user_by_id(user["id"])["tokens"] == 7
    assert len(db.get_user_squad_tasks(user["id"])) == 3


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_launch_endpoint_cap_message(tmp_path, monkeypatch, client):
    """Both Hub launch routes refuse at the cap with the same
    detailed message (fast-path pre-check, not just the DB gate)."""
    import safe_mode  # noqa: E402

    db_path = _use_tmp_db(tmp_path, monkeypatch)
    monkeypatch.setattr(safe_mode, "can_start", lambda: (True, "test"))
    user = db.create_user("hub-cap", "password123", initial_tokens=10)
    tasks = _fill_cap(db_path, user["id"])
    r = client.post(
        "/api/client/launch-squad",
        json={"region": "BD", "guild_id": "3092262952", "mode": "BR"},
        headers={"Authorization": f"Bearer {user['session_token']}"})
    assert r.status_code == 400
    detail = _body(r).get("detail") or _body(r).get("message") or ""
    assert "3 active squads" in detail
    assert "hub-cap" in detail
    for t in tasks:
        assert f"#{t['id']} {t['status']}" in detail
    assert "Clear Stale Squads" in detail
    # The refused launch took no token.
    assert db.get_user_by_id(user["id"])["tokens"] == 7


# --- 3. Hub startup sweep first ----------------------------------

def test_resume_sweeps_before_listing_active(tmp_path, monkeypatch):
    """ORDER pin: resume calls sweep_stale_squads() BEFORE it reads
    the active list — a dead row is failed before any pipeline can
    be started for it."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("order", "password123", initial_tokens=10)
    stale = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                            "ANIMEHUN")
    live = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    old = (datetime.now(timezone.utc) - timedelta(minutes=30)
           ).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "UPDATE squad_tasks SET last_heartbeat = ?, worker_pid = ?, "
        "updated_at = ? WHERE id = ?",
        (time.time() - 30 * 60, _dead_pid(), old, stale["id"]))
    conn.commit()
    conn.close()
    _freshen_row(db_path, live["id"])

    calls = []
    real_sweep = db.sweep_stale_squads
    real_list = db.get_all_active_squad_tasks

    def _sweep(*args, **kwargs):
        calls.append("sweep")
        return real_sweep(*args, **kwargs)

    def _list(*args, **kwargs):
        calls.append("list")
        return real_list(*args, **kwargs)

    monkeypatch.setattr(db, "sweep_stale_squads", _sweep)
    monkeypatch.setattr(db, "get_all_active_squad_tasks", _list)
    started = []

    async def _fake_pipeline(task_id):
        started.append(task_id)

    monkeypatch.setattr(squad_runner, "execute_squad_pipeline",
                        _fake_pipeline)
    monkeypatch.setattr(squad_runner, "_RESUME_STARTED", False)
    try:
        async def _run():
            await squad_runner.resume_all_active_squads()
            await asyncio.sleep(0.1)

        asyncio.run(_run())
    finally:
        monkeypatch.setattr(squad_runner, "_RESUME_STARTED", False)
    assert calls[0] == "sweep", f"sweep must run first, got {calls}"
    assert calls[1] == "list"
    assert started == [live["id"]]
    assert db.get_squad_task(stale["id"])["status"] == "failed"


def test_flask_startup_schedules_resume(tmp_path, monkeypatch):
    """web_flask._startup() schedules resume_all_active_squads —
    the sweep-first resume, not a bare pipeline start."""
    _use_tmp_db(tmp_path, monkeypatch)
    ran = []
    captured = {}

    async def _fake_resume():
        ran.append("resume")

    def _capture(coro):
        captured["coro"] = coro
        return None

    monkeypatch.setattr(squad_runner, "resume_all_active_squads",
                        _fake_resume)
    monkeypatch.setattr(web_flask, "schedule", _capture)
    web_flask._startup()
    assert "coro" in captured
    asyncio.run(captured["coro"])
    assert ran == ["resume"]


def test_fastapi_lifespan_schedules_resume(tmp_path, monkeypatch):
    """web_server lifespan schedules resume_all_active_squads on
    startup (same sweep-first resume as Flask)."""
    _use_tmp_db(tmp_path, monkeypatch)
    ran = []

    async def _fake_resume():
        ran.append("resume")

    monkeypatch.setattr(squad_runner, "resume_all_active_squads",
                        _fake_resume)

    async def _run():
        async with web_server.lifespan(web_server.app):
            await asyncio.sleep(0.2)

    asyncio.run(_run())
    assert ran == ["resume"]
