"""Audit B — delete_squad must not leak the cancel flag forever.

CANCELLED_TASKS used to keep every deleted task id for the life of
the process (one entry per deleted squad, never removed). The flag is
now discarded once the task row is gone; the pipeline also breaks on
the missing DB row, so a still-running worker still stops.
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import squad_runner


def test_delete_squad_discards_cancel_flag(monkeypatch):
    refunded = []
    task = {"id": 4242, "user_id": 7, "status": "pending",
            "region": "BD", "guild_id": "3092262952"}
    monkeypatch.setattr(squad_runner.db, "get_squad_task",
                        lambda task_id: task if task_id == 4242 else None)
    monkeypatch.setattr(squad_runner.db, "delete_squad_task",
                        lambda task_id: True)
    # Sweep 2026-12-09: refunds go through the at-most-once marker
    # (db.refund_squad_token_once), not update_user_tokens.
    monkeypatch.setattr(
        squad_runner.db, "refund_squad_token_once",
        lambda task_id, user_id: refunded.append((task_id, user_id)) or True)
    squad_runner.TELEMETRY["running_tasks"].pop(4242, None)
    try:
        assert asyncio.run(squad_runner.delete_squad(4242)) is True
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(4242, None)
    assert 4242 not in squad_runner.CANCELLED_TASKS
    assert refunded == [(4242, 7)]  # early-status refund still happens, once


def test_delete_squad_unknown_task_still_discards(monkeypatch):
    monkeypatch.setattr(squad_runner.db, "get_squad_task", lambda task_id: None)
    monkeypatch.setattr(squad_runner.db, "delete_squad_task",
                        lambda task_id: False)
    assert asyncio.run(squad_runner.delete_squad(9999)) is False
    assert 9999 not in squad_runner.CANCELLED_TASKS
