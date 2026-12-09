"""Stale-squad cleanup (2026-12-09).

The user's phone proved the bug: the Hub monitor said "No active
squads running" while the menu launch gate refused with "You already
have 3 active squads - stop/delete one first to launch another."
The rows were dead — their workers died (Ctrl+C, crash, phone
reboot, Hub restart) and nothing ever flipped them to
completed/failed — while the monitor reads in-memory TELEMETRY,
which is empty in a fresh process.

The fix: the pipeline records its pid + a heartbeat every 60s
(db.worker_pid / last_heartbeat); db.sweep_stale_squads() marks a
row failed when its heartbeat is older than 10 minutes (or its pid
is dead), refunds the token only for early statuses (same rule as
squad_runner.delete_squad), and frees the slot. The sweep runs
before the launch cap count, at Hub startup before resume, and on
demand (menu option 12 item 10, Hub admin button).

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


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def _dead_pid():
    """A pid that is certainly dead (a reaped `true` process)."""
    proc = subprocess.Popen(["true"])
    pid = proc.pid
    proc.wait()
    assert proc.returncode == 0
    return pid


def _age_row(db_path, task_id, minutes=30, pid=None, status=None):
    """Backdate a row's last sign of life so the sweep sees it stale."""
    old = (datetime.now(timezone.utc) - timedelta(minutes=minutes)
           ).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(str(db_path))
    if status is not None:
        conn.execute("UPDATE squad_tasks SET status = ? WHERE id = ?",
                     (status, task_id))
    conn.execute(
        "UPDATE squad_tasks SET last_heartbeat = ?, worker_pid = ?, "
        "updated_at = ? WHERE id = ?",
        (time.time() - minutes * 60,
         pid if pid is not None else _dead_pid(), old, task_id))
    conn.commit()
    conn.close()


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


def test_stale_rows_do_not_count_toward_cap(tmp_path, monkeypatch):
    """Three dead squads must not block a launch: the sweep inside
    create_squad_task_and_deduct clears them first."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("stale-cap", "password123", initial_tokens=10)
    tasks = [db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                             "ANIMEHUN")
             for _ in range(3)]
    assert db.get_user_by_id(user["id"])["tokens"] == 7
    for t in tasks:
        _age_row(db_path, t["id"], minutes=30)
    fourth = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                             "ANIMEHUN")
    assert fourth["guild_id"] == "3092262952"
    # The 3 stale early-status squads were refunded (+3), then the
    # new launch deducted 1: 7 + 3 - 1 = 9.
    assert db.get_user_by_id(user["id"])["tokens"] == 9
    old = [db.get_squad_task(t["id"]) for t in tasks]
    assert all(t["status"] == "failed" for t in old)
    # Sweep marks rows failed — it never deletes them.
    assert len(db.get_user_squad_tasks(user["id"])) == 4


def test_live_rows_still_count_toward_cap(tmp_path, monkeypatch):
    """Three squads with a fresh heartbeat and a live pid still fill
    the cap: the 4th launch is refused, truthfully."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("live-cap", "password123", initial_tokens=10)
    for _ in range(3):
        t = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                            "ANIMEHUN")
        _freshen_row(db_path, t["id"])
    with pytest.raises(ValueError, match="3 active squads"):
        db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                        "ANIMEHUN")
    assert db.get_user_by_id(user["id"])["tokens"] == 7
    assert len(db.get_user_squad_tasks(user["id"])) == 3


def test_sweep_refunds_only_early_statuses(tmp_path, monkeypatch):
    """Same refund rule as delete_squad(): pending/generating/
    joining/matching get the token back; a squad that reached
    "running" does not — its token was spent."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("refund", "password123", initial_tokens=10)
    early = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                            "ANIMEHUN")
    late = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    assert db.get_user_by_id(user["id"])["tokens"] == 8
    _age_row(db_path, early["id"], minutes=30)
    _age_row(db_path, late["id"], minutes=30, status="running")
    result = db.sweep_stale_squads()
    assert result["cleared"] == 2
    assert result["refunded"] == 1
    assert {d["task_id"] for d in result["details"]} == {early["id"],
                                                         late["id"]}
    assert {d["refunded"] for d in result["details"]
            if d["task_id"] == early["id"]} == {True}
    assert {d["refunded"] for d in result["details"]
            if d["task_id"] == late["id"]} == {False}
    # Only the early token came back: 8 + 1 = 9.
    assert db.get_user_by_id(user["id"])["tokens"] == 9
    assert db.get_squad_task(early["id"])["status"] == "failed"
    assert db.get_squad_task(late["id"])["status"] == "failed"
    assert "no refund" in db.get_squad_task(late["id"])["log_message"]
    # Sweeping again finds nothing — it is idempotent.
    assert db.sweep_stale_squads()["cleared"] == 0
    assert db.get_user_by_id(user["id"])["tokens"] == 9


def test_sweep_ignores_fresh_and_completed(tmp_path, monkeypatch):
    """A just-launched row (no heartbeat yet, fresh updated_at) and
    a completed row are never swept."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("fresh", "password123", initial_tokens=10)
    fresh = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                            "ANIMEHUN")
    done = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    db.update_squad_task(done["id"], status="completed")
    _age_row(db_path, done["id"], minutes=600)
    result = db.sweep_stale_squads()
    assert result["cleared"] == 0
    assert db.get_squad_task(fresh["id"])["status"] == "pending"
    assert db.get_squad_task(done["id"])["status"] == "completed"


def test_heartbeat_updates_while_alive(tmp_path, monkeypatch):
    """touch_squad_heartbeat records the pid and a fresh timestamp,
    and a later touch advances it without losing the pid."""
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("hb", "password123", initial_tokens=5)
    task = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    assert db.touch_squad_heartbeat(task["id"], pid=os.getpid()) is True
    row = db.get_squad_task(task["id"])
    assert row["worker_pid"] == os.getpid()
    first = row["last_heartbeat"]
    assert first is not None and time.time() - first < 5
    time.sleep(0.05)
    assert db.touch_squad_heartbeat(task["id"]) is True
    row = db.get_squad_task(task["id"])
    assert row["last_heartbeat"] >= first
    assert row["worker_pid"] == os.getpid()
    assert db.touch_squad_heartbeat(999999) is False


def test_migration_adds_columns_to_old_db(tmp_path, monkeypatch):
    """A DB created before the fix (no worker_pid / last_heartbeat)
    keeps working: init_db() adds the columns, no rows touched."""
    db_path = tmp_path / "gojo.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, "
        "role TEXT NOT NULL DEFAULT 'client', "
        "tokens INTEGER NOT NULL DEFAULT 0, "
        "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    conn.execute(
        "CREATE TABLE squad_tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "user_id INTEGER NOT NULL, region TEXT NOT NULL, "
        "guild_id TEXT NOT NULL, guild_name TEXT DEFAULT '', "
        "mode TEXT NOT NULL DEFAULT 'BR', status TEXT NOT NULL "
        "DEFAULT 'pending', log_message TEXT DEFAULT '', "
        "accounts_json TEXT DEFAULT '[]', glory_start INTEGER DEFAULT 0, "
        "glory_current INTEGER DEFAULT 0, glory_gained INTEGER DEFAULT 0, "
        "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
        "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    conn.execute(
        "INSERT INTO users (username, password_hash, tokens) "
        "VALUES ('old', 'pbkdf2$200000$salt$00', 5)")
    conn.execute(
        "INSERT INTO squad_tasks (user_id, region, guild_id, status) "
        "VALUES (1, 'BD', '3092262952', 'running')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    conn = sqlite3.connect(str(db_path))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(squad_tasks)")}
    assert "worker_pid" in cols and "last_heartbeat" in cols
    row = conn.execute("SELECT status FROM squad_tasks WHERE id = 1"
                       ).fetchone()
    assert row[0] == "running"  # the old row survived the migration
    conn.close()
    # The old row has no heartbeat and an old updated_at, so the
    # sweep treats it as stale — and the launch cap is free again.
    result = db.sweep_stale_squads(stale_seconds=0)
    assert result["cleared"] == 1


def test_resume_never_restarts_stale_row(tmp_path, monkeypatch):
    """Hub startup resume must skip dead rows (the user's old CS
    squad auto-resumed today) and only start live ones."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("resume", "password123", initial_tokens=10)
    stale = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                            "ANIMEHUN")
    live = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    _age_row(db_path, stale["id"], minutes=30)
    _freshen_row(db_path, live["id"])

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
    assert started == [live["id"]]
    assert db.get_squad_task(stale["id"])["status"] == "failed"


def test_heartbeat_loop_touches_while_alive(tmp_path, monkeypatch):
    """The pipeline's heartbeat loop refreshes the row on its own
    interval — proving a live pipeline keeps itself out of the
    sweep. Uses a 0.05s interval so the test stays fast."""
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("loop", "password123", initial_tokens=5)
    task = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    assert db.get_squad_task(task["id"])["last_heartbeat"] is None

    async def _run():
        loop_task = asyncio.create_task(
            squad_runner._heartbeat_loop(task["id"]))
        # The loop sleeps HEARTBEAT_INTERVAL_SECONDS first; shrink
        # it for the test via monkeypatch on the module constant.
        await asyncio.sleep(0.2)
        loop_task.cancel()
        try:
            await loop_task
        except asyncio.CancelledError:
            pass

    monkeypatch.setattr(squad_runner, "HEARTBEAT_INTERVAL_SECONDS", 0.05)
    asyncio.run(_run())
    row = db.get_squad_task(task["id"])
    assert row["last_heartbeat"] is not None
    assert time.time() - row["last_heartbeat"] < 5
    # Fresh heartbeat: the sweep leaves it alone.
    assert db.sweep_stale_squads()["cleared"] == 0


def test_admin_sweep_endpoint(tmp_path, monkeypatch):
    """POST /api/admin/squads/sweep-stale (Flask): admin clears a
    dead squad; a non-admin is refused."""
    import web_flask  # noqa: E402

    db_path = _use_tmp_db(tmp_path, monkeypatch)
    admin = db.create_user("sweep-admin", "password123", role="admin",
                           initial_tokens=0)
    user = db.create_user("sweep-user", "password123", initial_tokens=10)
    task = db.create_squad_task_and_deduct(user["id"], "BD", "3092262952",
                                           "ANIMEHUN")
    _age_row(db_path, task["id"], minutes=30)
    client = web_flask.app.test_client()
    r = client.post("/api/admin/squads/sweep-stale",
                    headers={"Authorization":
                             f"Bearer {user['session_token']}"})
    assert r.status_code == 403
    r = client.post("/api/admin/squads/sweep-stale",
                    headers={"Authorization":
                             f"Bearer {admin['session_token']}"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["cleared"] == 1
    assert body["refunded"] == 1
    assert body["task_ids"] == [task["id"]]
    assert db.get_squad_task(task["id"])["status"] == "failed"
    r = client.post("/api/admin/squads/sweep-stale",
                    headers={"Authorization":
                             f"Bearer {admin['session_token']}"})
    assert r.get_json()["cleared"] == 0


def test_feature_list_has_stale_cleanup():
    """goodx_features.py carries the new entry, so the counts stay
    honest (total 67, In code 46)."""
    import goodx_features  # noqa: E402

    items = {name: (status, proof)
             for _t, entries in goodx_features.SECTIONS
             for name, status, proof in entries}
    assert items["Stale squad cleanup"][0] == "In code"
    assert "10 minutes" in items["Stale squad cleanup"][1]
    summary = goodx_features.features_summary()
    assert summary["total"] == 82  # Step 21 (2026-12-10): +1 In code (concurrent match stacking)
    assert summary["counts"]["In code"] == 62  # Step 21 (2026-12-10): +1 In code (concurrent match stacking)
