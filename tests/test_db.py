"""DB checks on a temporary database: session expiry, logout, rate
limit persistence, and atomic squad-task + token deduction.

Uses a temp gojo.db only. No network, no bot, no real accounts.
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def test_session_expiry_and_logout(tmp_path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("alice", "password123", initial_tokens=0)
    token = user["session_token"]
    assert db.get_user_by_session_token(token) is not None
    assert db.invalidate_user_session(user["id"]) is True
    assert db.get_user_by_session_token(token) is None


def test_expired_session_token_returns_none(tmp_path, monkeypatch):
    """Audit L5: session expiry itself (not just logout) must be
    enforced — a token whose session_expires_at is in the past must
    not authenticate, even though the token string is still stored."""
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("dave", "password123", initial_tokens=0)
    token = user["session_token"]
    assert db.get_user_by_session_token(token) is not None
    # Expire the session directly in the DB (past timestamp, same
    # "%Y-%m-%d %H:%M:%S" format db.py writes).
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "UPDATE users SET session_expires_at = ? WHERE id = ?",
        ("2000-01-01 00:00:00", user["id"]),
    )
    conn.commit()
    conn.close()
    assert db.get_user_by_session_token(token) is None


def test_rate_limit_persists_in_db(tmp_path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    ip = "203.0.113.9"
    for _ in range(4):
        assert db.record_failed_login_db(ip) is False
    assert db.record_failed_login_db(ip) is True
    locked, remaining = db.check_login_rate_limit_db(ip)
    assert locked and remaining > 0
    db.clear_failed_login_db(ip)
    assert db.check_login_rate_limit_db(ip) == (False, 0)


def test_atomic_task_and_deduct(tmp_path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("bob", "password123", initial_tokens=1)
    task = db.create_squad_task_and_deduct(user["id"], "IND", "12345", "Test Guild")
    assert task["guild_id"] == "12345"
    assert db.get_user_by_id(user["id"])["tokens"] == 0
    try:
        db.create_squad_task_and_deduct(user["id"], "IND", "12345", "Test Guild")
    except ValueError:
        pass
    else:
        raise AssertionError("second launch with 0 tokens should fail")
    assert len(db.get_user_squad_tasks(user["id"])) == 1
    assert db.get_user_by_id(user["id"])["tokens"] == 0


def test_three_squad_cap_enforced_in_transaction(tmp_path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("carol", "password123", initial_tokens=10)
    for _ in range(3):
        db.create_squad_task_and_deduct(user["id"], "IND", "12345", "Test Guild")
    assert db.get_user_by_id(user["id"])["tokens"] == 7
    try:
        db.create_squad_task_and_deduct(user["id"], "IND", "12345", "Test Guild")
    except ValueError as exc:
        assert "3 active squads" in str(exc)
    else:
        raise AssertionError("4th launch with 3 active squads should fail")
    # Refused launch must not create a task or deduct a token.
    assert len(db.get_user_squad_tasks(user["id"])) == 3
    assert db.get_user_by_id(user["id"])["tokens"] == 7
