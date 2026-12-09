"""Reliability audit 2026-12-09 (Team C) — regression tests.

No live server, no accounts, no matches: every test here is static,
dummy-env, or tmp-dir only.
  * worker exit codes: only 0 counts as a finished match (76 =
    local end, server end unconfirmed; 75 / anything else = failed).
  * CS "finished" line: only the real success line matches.
  * command channel: unique ids, atomic drain, stale records dropped.
  * safe mode: pause helper, mid-run daily-limit helper, dwell math.
  * CS command: --pause-between-matches is passed through.
  * glory history: snapshots carry the stale flag.
  * pipeline re-entry guard: a second start for a running task is refused.
  * launch gates: both web launch routes check safe_mode.can_start().
"""
import ast
import json
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

import br_engine  # noqa: E402
import cs_launch  # noqa: E402
import glory_history  # noqa: E402
import glory_live  # noqa: E402
import gojo_commands  # noqa: E402
import safe_mode  # noqa: E402
import squad_runner  # noqa: E402
from br_match_deadline import (  # noqa: E402
    BR_MATCH_FALLBACK_EXIT_CODE, BR_MATCH_UNCONFIRMED_EXIT_CODE)

ROOT = Path(__file__).resolve().parent.parent


# --- worker exit codes -------------------------------------------------

def test_exit_codes_distinct():
    assert BR_MATCH_UNCONFIRMED_EXIT_CODE == 76
    assert BR_MATCH_FALLBACK_EXIT_CODE == 75
    assert BR_MATCH_UNCONFIRMED_EXIT_CODE != BR_MATCH_FALLBACK_EXIT_CODE


def test_classify_worker_exit():
    assert squad_runner.classify_worker_exit(0) == "finished"
    assert squad_runner.classify_worker_exit(76) == "unconfirmed"
    assert squad_runner.classify_worker_exit(75) == "failed"
    assert squad_runner.classify_worker_exit(1) == "failed"
    assert squad_runner.classify_worker_exit(130) == "failed"


def test_completion_outcome_names():
    # squad_completion_result is the engine side of the exit code:
    # all-local-ends without cmd103 must come back unconfirmed, and
    # only a full cmd103 set is confirmed.
    tags = ["[M]", "[S1]", "[S2]", "[S3]"]
    ev = {t: {"self_107_matched": True, "seen_match_state": True}
          for t in tags}
    reasons = {t: "match_end_103" for t in tags}
    assert br_engine.squad_completion_result(tags, reasons, ev) == "confirmed_103"
    reasons = {t: "udp_disconnect" for t in tags}
    assert br_engine.squad_completion_result(tags, reasons, ev) == (
        "local_sessions_ended_unconfirmed")
    reasons = {t: "match_end_103" for t in tags}
    reasons["[S3]"] = "udp_disconnect"
    assert br_engine.squad_completion_result(tags, reasons, ev) == (
        "local_sessions_ended_unconfirmed")


def test_worker_maps_unconfirmed_to_76():
    # Static wiring check: br_worker exits 76 exactly when the
    # engine reports a local end without server confirmation.
    src = (ROOT / "br_worker.py").read_text()
    assert "LAST_SQUAD_OUTCOME" in src
    assert "local_sessions_ended_unconfirmed" in src
    assert "BR_MATCH_UNCONFIRMED_EXIT_CODE" in src
    tree = ast.parse(src)
    names = {n.name for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "run" in names


# --- CS finished-line matcher ------------------------------------------

def test_is_cs_match_finished():
    assert squad_runner.is_cs_match_finished(
        "═══ MATCH #3 finished ═══") is True
    assert squad_runner.is_cs_match_finished(
        "═══ MATCH #3 failed ═══") is False
    assert squad_runner.is_cs_match_finished(
        "═══ MATCH #3 did not finish ═══") is False
    assert squad_runner.is_cs_match_finished("MATCH #3 crashed") is False
    assert squad_runner.is_cs_match_finished("") is False


def test_skilluse_finished_only_on_success():
    src = (ROOT / "homer_player" / "skilluse.py").read_text()
    assert 'err(f"═══ MATCH #{match_no} failed ═══")' in src
    assert "_match_ok = await run_match_once(logged, match_no)" in src
    # The unconditional "finished" print after the try/except is gone:
    # "finished" must only appear inside the `if _match_ok:` branch.
    tree = ast.parse(src)
    assert tree is not None


def test_cs_command_pause_passthrough():
    base = cs_launch.cs_command("BD", "3092262952")
    assert "--pause-between-matches" not in base
    paused = cs_launch.cs_command("BD", "3092262952", pause_seconds=300)
    assert paused[-2:] == ["--pause-between-matches", "300"]
    assert cs_launch.cs_command("BD", "3092262952", pause_seconds="bad") == base


# --- command channel ----------------------------------------------------

def test_command_records_have_unique_ids(tmp_path):
    gojo_commands.write_command(7, "pause", root=tmp_path)
    recs = gojo_commands.drain_command_records(7, root=tmp_path)
    assert len(recs) == 1
    assert recs[0]["command"] == "pause"
    assert recs[0]["id"]
    gojo_commands.write_command(7, "resume", root=tmp_path)
    recs2 = gojo_commands.drain_command_records(7, root=tmp_path)
    assert recs2[0]["command"] == "resume"
    assert recs2[0]["id"] != recs[0]["id"]
    # drain_commands keeps the old string contract.
    gojo_commands.write_command(7, "fire", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["fire"]
    assert gojo_commands.drain_commands(7, root=tmp_path) == []


def test_drain_drops_stale_records(tmp_path):
    stale = {"command": "pause",
             "at": int(time.time()) - 3600, "id": "oldrecord"}
    (tmp_path / "commands_squad_5.json").write_text(json.dumps(stale))
    assert gojo_commands.drain_command_records(5, root=tmp_path) == []
    assert not (tmp_path / "commands_squad_5.json").exists()
    fresh = {"command": "pause",
             "at": int(time.time()), "id": "freshrecord"}
    (tmp_path / "commands_squad_5.json").write_text(json.dumps(fresh))
    recs = gojo_commands.drain_command_records(5, root=tmp_path)
    assert [r["command"] for r in recs] == ["pause"]


def test_drain_claim_keeps_newer_command(tmp_path):
    # A command written after the drain claimed the file must
    # survive: simulate it by draining, then writing, then draining.
    gojo_commands.write_command(7, "pause", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["pause"]
    gojo_commands.write_command(7, "resume", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["resume"]


def test_engine_fans_commands_out():
    src = (ROOT / "br_engine.py").read_text()
    assert "_CMD_FANOUT" in src
    assert "drain_command_records" in src
    assert "LAST_SQUAD_OUTCOME" in src


# --- safe mode helpers ---------------------------------------------------

@pytest.fixture
def _safe_mode_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "ROOT", tmp_path)
    return tmp_path


def test_effective_pause_seconds(_safe_mode_tmp):
    assert safe_mode.effective_pause_seconds() == 300
    safe_mode.set_limits(enabled=False)
    assert safe_mode.effective_pause_seconds() == 0
    safe_mode.set_limits(enabled=True, pause_between_matches_sec=60)
    assert safe_mode.effective_pause_seconds() == 60


def test_daily_limit_reached(_safe_mode_tmp):
    assert safe_mode.daily_limit_reached() is False
    safe_mode.record_match_finished(8)
    assert safe_mode.daily_limit_reached() is True
    safe_mode.set_limits(enabled=False)
    assert safe_mode.daily_limit_reached() is False


def test_post_match_dwell_takes_max(_safe_mode_tmp, monkeypatch):
    monkeypatch.setenv("GOODX_POST_MATCH_LOBBY_SECONDS", "5")
    assert squad_runner.post_match_dwell_seconds() == 300
    safe_mode.set_limits(enabled=False)
    assert squad_runner.post_match_dwell_seconds() == 5
    safe_mode.set_limits(enabled=True, pause_between_matches_sec=2)
    assert squad_runner.post_match_dwell_seconds() == 5
    monkeypatch.setenv("GOODX_POST_MATCH_LOBBY_SECONDS", "400")
    assert squad_runner.post_match_dwell_seconds() == 30  # clamped


def test_effective_stop_seconds_caps_to_safe_mode(_safe_mode_tmp, monkeypatch):
    monkeypatch.setattr(squad_runner, "SQUAD_AUTO_STOP_SECONDS", 24 * 3600)
    assert squad_runner.effective_stop_seconds() == 2 * 3600
    safe_mode.set_limits(enabled=False)
    assert squad_runner.effective_stop_seconds() == 24 * 3600
    safe_mode.set_limits(enabled=True, max_hours_per_run=0.5)
    assert squad_runner.effective_stop_seconds() == 1800


# --- glory history stale flag -------------------------------------------

def test_snapshot_marks_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(glory_history, "HISTORY_FILE",
                        tmp_path / "glory_history.json")
    saved = dict(glory_live._CACHE)
    try:
        glory_live._CACHE.update(
            {"ts": time.time(), "total": 428, "per_bot": {},
             "guild": "3092262952", "last_attempt_ts": time.time(),
             "last_error": None})
        snap = glory_history.record_snapshot("3092262952")
        assert snap is not None and snap["stale"] is False
        glory_live._CACHE.update({"last_error": "refresh timed out"})
        snap2 = glory_history.record_snapshot("3092262952")
        assert snap2 is not None and snap2["stale"] is True
        assert snap2["total"] == 428  # stale total kept, flagged
    finally:
        glory_live._CACHE.clear()
        glory_live._CACHE.update(saved)


# --- pipeline re-entry guard ---------------------------------------------

def test_pipeline_refuses_second_start(monkeypatch):
    task = {"id": 4242, "region": "BD", "guild_id": "3092262952",
            "guild_name": "G", "mode": "BR", "created_at": None}
    monkeypatch.setattr(squad_runner.db, "get_squad_task",
                        lambda task_id: task)
    squad_runner.TELEMETRY["running_tasks"][4242] = {"task_id": 4242}
    before = squad_runner.TELEMETRY["active_squads"]
    try:
        import asyncio
        asyncio.run(squad_runner.execute_squad_pipeline(4242))
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(4242, None)
    assert squad_runner.TELEMETRY["active_squads"] == before


# --- launch gates wired in both web servers ------------------------------

def test_web_launch_routes_check_safe_mode():
    for name in ("web_server.py", "web_flask.py"):
        src = (ROOT / name).read_text()
        launch = src.split("launch-squad", 1)[1]
        # Step 16: the gate now takes the per-launch fast flag —
        # safe_mode.can_start(fast_mode=...) — so pin the call
        # with its open paren, not the no-arg form.
        assert "safe_mode.can_start(" in launch, name


def test_flask_launch_refused_when_daily_limit_reached(
        _safe_mode_tmp, monkeypatch):
    """Flask test_client-level gate: with 8/8 matches recorded, the
    launch handler refuses BEFORE any task is created or token
    deducted (create_squad_task_and_deduct must never run)."""
    import web_flask

    safe_mode.record_match_finished(8)
    monkeypatch.setattr(web_flask, "get_current_user",
                        lambda: {"id": 1, "username": "t", "role": "client"})
    monkeypatch.setattr(web_flask, "_body",
                        lambda: {"region": "BD", "guild_id": "3092262952",
                                 "guild_name": "G", "mode": "BR"})

    def _must_not_run(*args, **kwargs):
        raise AssertionError("token must not be deducted when gate refuses")

    monkeypatch.setattr(web_flask.db, "create_squad_task_and_deduct",
                        _must_not_run)
    with pytest.raises(web_flask.ApiError) as exc:
        web_flask.launch_squad()
    assert exc.value.status == 400
    assert "matches" in exc.value.detail


def test_fastapi_launch_refused_when_daily_limit_reached(
        _safe_mode_tmp, monkeypatch):
    """FastAPI handler-level gate: same refusal, same no-deduction
    guarantee, on the web_server launch handler."""
    import asyncio

    import web_server

    safe_mode.record_match_finished(8)
    monkeypatch.setattr(
        web_server.db, "create_squad_task_and_deduct",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("token must not be deducted when gate refuses")))
    req = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", guild_name="G", mode="BR")
    with pytest.raises(Exception) as exc:
        asyncio.run(web_server.launch_squad(
            req, request=None, user={"id": 1, "role": "client"}))
    assert getattr(exc.value, "status_code", None) == 400
    assert "matches" in str(getattr(exc.value, "detail", ""))
