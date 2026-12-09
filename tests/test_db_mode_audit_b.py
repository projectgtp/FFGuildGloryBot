"""Audit B — db must refuse an unknown squad mode, never coerce it to BR.

Both create_squad_task_and_deduct() and create_squad_task() used to
rewrite any mode that was not BR/CS to "BR" silently — the same class
of lie as the Step 15 CS→BR fallback. The web launch routes already
reject other modes with 400, so a bad mode here is a caller bug.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db


@pytest.fixture()
def user(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    return db.create_user("u1", "password123", initial_tokens=5)


def test_create_squad_task_rejects_unknown_mode(user):
    with pytest.raises(ValueError, match="mode must be BR or CS"):
        db.create_squad_task(user["id"], "BD", "3092262952", mode="LW")
    with pytest.raises(ValueError, match="mode must be BR or CS"):
        db.create_squad_task(user["id"], "BD", "3092262952", mode="RANKED")


def test_create_squad_task_and_deduct_rejects_unknown_mode(user):
    with pytest.raises(ValueError, match="mode must be BR or CS"):
        db.create_squad_task_and_deduct(
            user["id"], "BD", "3092262952", mode="LW")
    # No token was deducted and no task was created by the refusal.
    assert db.get_user_by_id(user["id"])["tokens"] == 5
    assert db.get_user_squad_tasks(user["id"]) == []


def test_valid_modes_still_work(user):
    t1 = db.create_squad_task(user["id"], "BD", "3092262952", mode="BR")
    assert t1["mode"] == "BR"
    t2 = db.create_squad_task(user["id"], "BD", "3092262952", mode="cs")
    assert t2["mode"] == "CS"
