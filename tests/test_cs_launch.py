"""Clash Squad Hub launch must run the real CS runner, never BR (Step 15).

User report 2026-12-09: he created 2 squads — 1 CS, 1 BR — but ALL
were BR. Both showed "BR Ranked - Bermuda" in the Hub. Cause:
squad_runner.py accepted mode CS and silently rewrote it to BR
("CS matchmaking not verified yet, running BR Ranked fallback").

Step 15: the fallback is gone. A CS launch runs the real Squad CS
Bot (homer_player/skilluse.py, game_mode 15) as a subprocess, or is
refused with the missing prerequisite named — at the endpoint before
any task/token is touched, and in the pipeline (task failed + token
refunded) as defence in depth. The squad card shows the real mode.

No live server run, no match/account code run, no real accounts:
the CS runner itself is never executed here — only the refusal path,
the command shape, and the launch endpoint with a stubbed scheduler.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

import cs_launch  # noqa: E402
import db  # noqa: E402
import squad_runner  # noqa: E402
import web_flask  # noqa: E402


# --- Pure prerequisite checks -------------------------------------------

def test_cs_prerequisites_missing_file(tmp_path):
    ok, message, count = cs_launch.check_cs_prerequisites(
        path=tmp_path / "accounts.json")
    assert ok is False
    assert count == 0
    assert "homer_player/accounts.json" in message
    assert "4+" in message
    assert "not account_bd.json" in message
    assert "no token was used" in message.lower()


def test_cs_prerequisites_too_few_accounts(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps([
        {"uid": "111", "name": "Bot1"},
        {"uid": "222", "name": "Bot2"},
    ]))
    ok, message, count = cs_launch.check_cs_prerequisites(path=path)
    assert ok is False
    assert count == 2
    assert "(has 2)" in message


def test_cs_prerequisites_ok_with_four_accounts(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps([
        {"uid": str(1000 + i), "name": f"Bot{i}"} for i in range(4)
    ]))
    ok, message, count = cs_launch.check_cs_prerequisites(path=path)
    assert ok is True
    assert message == ""
    assert count == 4


def test_cs_roster_region_priority_and_no_secrets(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps([
        {"uid": "1", "name": "PKBot", "region": "PK",
         "password": "secret-pk"},
        {"uid": "2", "name": "BDBot1", "region": "BD",
         "password": "secret-bd1"},
        {"uid": "3", "name": "NoRegion", "password": "secret-nr"},
        {"uid": "4", "name": "BDBot2", "region": "BD",
         "password": "secret-bd2"},
    ]))
    roster = cs_launch.cs_roster_accounts("BD", path=path)
    # Region-matching (BD, then no region) first, in file order, then PK.
    assert [r["uid"] for r in roster] == ["2", "3", "4", "1"]
    for r in roster:
        assert set(r) == {"uid", "name"}
        assert "secret" not in json.dumps(r)


def test_cs_command_shape():
    cmd = cs_launch.cs_command("BD", "3092262952")
    assert cmd[0] == "homer_player/skilluse.py"
    assert "--region" in cmd and cmd[cmd.index("--region") + 1] == "BD"
    assert "--squads" in cmd and cmd[cmd.index("--squads") + 1] == "1"
    assert "--clan" in cmd and cmd[cmd.index("--clan") + 1] == "3092262952"
    # --matches 0: keep playing until the runner's own 8h limit.
    assert "--matches" in cmd and cmd[cmd.index("--matches") + 1] == "0"
    assert cs_launch.CS_GAME_MODE == 15


def test_no_br_fallback_left_in_runner():
    src = (ROOT / "squad_runner.py").read_text()
    assert "running BR Ranked fallback" not in src
    assert "CS matchmaking not verified yet" not in src


# --- Launch endpoint (Flask test_client, stubbed scheduler) -------------

def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db_path


def _authed_client(tmp_path, monkeypatch, tokens=5):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("csuser", "password123", initial_tokens=tokens)
    token = db.create_user_session(user["id"])
    calls = []

    def _fake_schedule(coro):
        calls.append(coro)
        coro.close()
        return None

    monkeypatch.setattr(web_flask, "schedule", _fake_schedule)
    client = web_flask.app.test_client()
    headers = {"Authorization": f"Bearer {token}"}
    return client, headers, user, calls


def test_live_snapshot_carries_mode(monkeypatch):
    import goodx_features
    monkeypatch.setitem(
        squad_runner.TELEMETRY["running_tasks"], 99,
        {"task_id": 99, "region": "BD", "mode": "CS",
         "guild_id": "3092262952", "guild_name": "ANIMEHUN",
         "round": 1, "started_at": 0, "deadline_at": 0})
    snap = goodx_features.build_live_snapshot()
    task = [t for t in snap["running_tasks"] if t["task_id"] == 99][0]
    assert task["mode"] == "CS"


def test_features_page_task_line_shows_mode():
    import goodx_features
    html = goodx_features.render_features_html()
    assert "t.mode==='CS'?'Clash Squad':'BR Ranked'" in html


def test_cs_launch_refused_without_accounts(tmp_path, monkeypatch):
    client, headers, user, calls = _authed_client(tmp_path, monkeypatch)
    # The real accounts file does not exist in this repo: refusal.
    assert not cs_launch.CS_ACCOUNTS_PATH.exists()
    r = client.post("/api/client/launch-squad", json={
        "region": "BD", "guild_id": "3092262952",
        "guild_name": "ANIMEHUN", "mode": "CS",
    }, headers=headers)
    assert r.status_code == 400
    body = r.get_json()
    assert "homer_player/accounts.json" in (body.get("detail") or "")
    # Refused launch: no task created, no token deducted, no pipeline.
    assert db.get_user_squad_tasks(user["id"]) == []
    assert db.get_user_by_id(user["id"])["tokens"] == 5
    assert calls == []


def test_cs_launch_accepted_with_accounts(tmp_path, monkeypatch):
    client, headers, user, calls = _authed_client(tmp_path, monkeypatch)
    accounts = tmp_path / "accounts.json"
    accounts.write_text(json.dumps([
        {"uid": str(2000 + i), "name": f"CSBot{i}", "region": "BD"}
        for i in range(4)
    ]))
    monkeypatch.setattr(cs_launch, "CS_ACCOUNTS_PATH", accounts)
    r = client.post("/api/client/launch-squad", json={
        "region": "BD", "guild_id": "3092262952",
        "guild_name": "ANIMEHUN", "mode": "CS",
    }, headers=headers)
    assert r.status_code == 200, r.get_data(as_text=True)
    tasks = db.get_user_squad_tasks(user["id"])
    assert len(tasks) == 1
    assert tasks[0]["mode"] == "CS"
    assert db.get_user_by_id(user["id"])["tokens"] == 4
    assert len(calls) == 1  # pipeline scheduled


def test_br_launch_still_works(tmp_path, monkeypatch):
    client, headers, user, calls = _authed_client(tmp_path, monkeypatch)
    r = client.post("/api/client/launch-squad", json={
        "region": "BD", "guild_id": "3092262952",
        "guild_name": "ANIMEHUN", "mode": "BR",
    }, headers=headers)
    assert r.status_code == 200, r.get_data(as_text=True)
    tasks = db.get_user_squad_tasks(user["id"])
    assert len(tasks) == 1
    assert tasks[0]["mode"] == "BR"
    assert db.get_user_by_id(user["id"])["tokens"] == 4
    assert len(calls) == 1


def test_launch_form_and_card_show_real_mode():
    client = web_flask.app.test_client()
    r = client.get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Clash Squad (mode 15)" in html
    assert "runs BR fallback for now" not in html
    # The card renders the mode from t.mode, never a hardcoded BR.
    assert "t.mode === 'CS'" in html
    assert "Clash Squad" in html


# --- Pipeline refusal (defence in depth) --------------------------------

def test_cs_pipeline_refuses_without_accounts_and_refunds(tmp_path,
                                                         monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("csrefuse", "password123", initial_tokens=1)
    task = db.create_squad_task_and_deduct(
        user["id"], "BD", "3092262952", "ANIMEHUN", mode="CS")
    assert db.get_user_by_id(user["id"])["tokens"] == 0
    monkeypatch.setattr(cs_launch, "CS_ACCOUNTS_PATH",
                        tmp_path / "no-such-accounts.json")
    asyncio.run(squad_runner.execute_squad_pipeline(task["id"]))
    after = db.get_squad_task(task["id"])
    assert after["status"] == "failed"
    assert "homer_player/accounts.json" in (after.get("log_message") or "")
    # No BR match was started instead, and the token came back.
    assert "BR" not in (after.get("log_message") or "").replace(
        "homer_player/accounts.json", "")
    assert db.get_user_by_id(user["id"])["tokens"] == 1
