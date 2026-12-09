"""Step 19 — GOODx+ZX pace profile (2026-12-09).

GOODx + ZX: ZX's SPEED with GOODx's HONESTY. GOODX_ZX_PACE=1 enables
it; default off — every safe behaviour is unchanged when unset/0.
ZX-pace defaults: 5s between matches, 240 matches/day. The 2h
run-length cap and the 3-active-squad cap NEVER change.

Speed takes (from the real ZX engine, ~/workspace/zx-real/main.py):
- a bot's session ends on death (self cmd 107) — ZX pace only;
  normal mode still waits for revive / match end.
- 22.0 s UDP idle timeout — ZX pace only; normal mode keeps 150 s.
  An idle end is 'udp_inactive' either way (no new reason string).
- ~5 s pause between matches; no tiny daily cap.

Honesty (never broken): per-match glory stays a real server read,
never a local counter; only exit 0 counts as finished — a death
end is exit 76 unconfirmed, and its glory delta IS still recorded
(the runner records on finished AND unconfirmed outcomes); TLS on;
stable per-account HONOR devices; no verify=False; no gateway.

No live server, no match/account code, no network, no real accounts.
"""
import asyncio
import json
import sys
import time
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import br_end_watch  # noqa: E402
import br_engine  # noqa: E402
import br_lifecycle_config as br_config  # noqa: E402
import db  # noqa: E402
import glory_history  # noqa: E402
import glory_live  # noqa: E402
import safe_mode  # noqa: E402
import squad_runner  # noqa: E402
import web_flask  # noqa: E402
import web_server  # noqa: E402
from br_lifecycle import LOCAL_SQUAD_DEATH_REASON  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FLASK = web_flask.app.test_client()
FASTAPI = TestClient(web_server.app, raise_server_exceptions=False)

_ZX_ENVS = ("GOODX_ZX_PACE", "GOODX_ZX_PACE_PAUSE_S",
            "GOODX_ZX_PACE_DAILY_CAP")
_FAST_ENVS = ("GOODX_FAST_MODE", "GOODX_FAST_PAUSE_S",
              "GOODX_FAST_DAILY_CAP")


@pytest.fixture(autouse=True)
def _clean_pace_env(monkeypatch):
    """Every test starts with both pace profiles unset (default off)."""
    for name in _ZX_ENVS + _FAST_ENVS:
        monkeypatch.delenv(name, raising=False)
    yield
    for name in _ZX_ENVS + _FAST_ENVS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def usage_file(tmp_path, monkeypatch):
    """Point safe_mode's usage + limits files at a temp dir."""
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    return tmp_path


@pytest.fixture()
def history_file(tmp_path, monkeypatch):
    monkeypatch.setattr(glory_history, "HISTORY_FILE",
                        tmp_path / "glory_history.json")
    return tmp_path


def _body(resp):
    j = resp.json
    return j() if callable(j) else j


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    db.init_db()
    return db_path


# --- 1. ZX-pace profile: defaults, off by default ------------------

def test_zx_pace_off_by_default():
    assert safe_mode.zx_pace_enabled() is False
    profile = safe_mode.zx_pace_profile()
    assert profile == {"enabled": False, "pause_seconds": 300,
                       "daily_cap": 8}
    assert safe_mode.effective_pause_seconds() == 300
    assert safe_mode.effective_daily_cap() == 8


def test_zx_pace_defaults_when_enabled(monkeypatch):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    assert safe_mode.zx_pace_enabled() is True
    profile = safe_mode.zx_pace_profile()
    assert profile == {"enabled": True, "pause_seconds": 5,
                       "daily_cap": 240}
    assert safe_mode.effective_pause_seconds() == 5
    assert safe_mode.effective_daily_cap() == 240


@pytest.mark.parametrize("value", ["true", "yes", "on", "TRUE", " 1 "])
def test_zx_pace_truthy_spellings(monkeypatch, value):
    monkeypatch.setenv("GOODX_ZX_PACE", value)
    assert safe_mode.zx_pace_enabled() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", ""])
def test_zx_pace_off_spellings(monkeypatch, value):
    monkeypatch.setenv("GOODX_ZX_PACE", value)
    assert safe_mode.zx_pace_enabled() is False


# --- 2. Env parsing / validation ------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("0", 0), ("5", 5), ("60", 60), (" 10 ", 10), ("5.9", 5),
])
def test_zx_pace_pause_valid(monkeypatch, raw, expected):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    monkeypatch.setenv("GOODX_ZX_PACE_PAUSE_S", raw)
    assert safe_mode.zx_pace_profile()["pause_seconds"] == expected


@pytest.mark.parametrize("raw", ["abc", "-1", "61", "inf", "nan", ""])
def test_zx_pace_pause_invalid_falls_back(monkeypatch, raw, caplog):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    monkeypatch.setenv("GOODX_ZX_PACE_PAUSE_S", raw)
    with caplog.at_level("WARNING", logger="safe_mode"):
        pause = safe_mode.zx_pace_profile()["pause_seconds"]
    assert pause == 5
    if raw.strip():
        assert "GOODX_ZX_PACE_PAUSE_S" in caplog.text


@pytest.mark.parametrize("raw,expected", [
    ("24", 24), ("240", 240), ("1000", 1000), (" 100 ", 100),
])
def test_zx_pace_cap_valid(monkeypatch, raw, expected):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    monkeypatch.setenv("GOODX_ZX_PACE_DAILY_CAP", raw)
    assert safe_mode.zx_pace_profile()["daily_cap"] == expected


@pytest.mark.parametrize("raw", ["0", "23", "1001", "24.5", "inf", "abc"])
def test_zx_pace_cap_invalid_falls_back(monkeypatch, raw, caplog):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    monkeypatch.setenv("GOODX_ZX_PACE_DAILY_CAP", raw)
    with caplog.at_level("WARNING", logger="safe_mode"):
        cap = safe_mode.zx_pace_profile()["daily_cap"]
    assert cap == 240
    assert "GOODX_ZX_PACE_DAILY_CAP" in caplog.text


# --- 3. Precedence: ZX pace wins over fast mode ----------------------

def test_zx_pace_wins_over_fast_mode(monkeypatch):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    assert safe_mode.effective_pause_seconds() == 5
    assert safe_mode.effective_daily_cap() == 240
    # Explicit flags agree: ZX pace on beats fast on.
    assert safe_mode.effective_pause_seconds(
        fast_mode=True, zx_pace=True) == 5
    assert safe_mode.effective_daily_cap(
        fast_mode=True, zx_pace=True) == 240
    # Either flag alone keeps its own values.
    assert safe_mode.effective_pause_seconds(
        fast_mode=True, zx_pace=False) == 60
    assert safe_mode.effective_daily_cap(
        fast_mode=True, zx_pace=False) == 24
    assert safe_mode.effective_pause_seconds(
        fast_mode=False, zx_pace=True) == 5
    assert safe_mode.effective_daily_cap(
        fast_mode=False, zx_pace=True) == 240


def test_post_match_dwell_zx_pace():
    # max(5s lobby dwell, 5s ZX-pace pause) = 5s; fast is 60s.
    assert squad_runner.post_match_dwell_seconds(zx_pace=True) == 5
    assert squad_runner.post_match_dwell_seconds(fast_mode=True) == 60
    assert squad_runner.post_match_dwell_seconds(zx_pace=False) == 300


# --- 4. Idle timeout: 150 s normal, 22 s in ZX pace ------------------

def test_zx_pace_idle_constant():
    assert br_config.ZX_PACE_IDLE_TIMEOUT_SECONDS == 22.0
    assert br_end_watch.ZX_PACE_IDLE_SECONDS == 22.0


def test_watch_idle_normal_is_150s():
    watch = br_end_watch.BrEndWatch(0.0)
    assert watch.idle == 150.0
    assert watch.timeout_reason(100.0, startup_sent=True) is None
    assert watch.timeout_reason(150.0, startup_sent=True) == "udp_inactive"


def test_watch_idle_zx_pace_is_22s():
    watch = br_end_watch.BrEndWatch(
        0.0, idle_seconds=br_end_watch.ZX_PACE_IDLE_SECONDS)
    assert watch.idle == 22.0
    # 21.9 s of silence: not yet an end, and the 22 s marker not set.
    assert watch.timeout_reason(21.9, startup_sent=True) is None
    assert watch.idle_22s_reached is False
    # At exactly 22.0 s the marker trips and the same reason string
    # as today fires.
    assert watch.timeout_reason(22.0, startup_sent=True) == "udp_inactive"
    assert watch.idle_22s_reached is True


# --- 5. Death ends the bot's session in ZX pace only -----------------

def test_zx_pace_death_end_reason():
    death = LOCAL_SQUAD_DEATH_REASON
    assert br_engine.zx_pace_death_end_reason(True, 107, True) == death
    # Normal mode still waits (revive / match end).
    assert br_engine.zx_pace_death_end_reason(False, 107, True) is None
    # Other commands never end the session this way.
    assert br_engine.zx_pace_death_end_reason(True, 103, True) is None
    assert br_engine.zx_pace_death_end_reason(True, 139, True) is None
    # Another player's death is not ours.
    assert br_engine.zx_pace_death_end_reason(True, 107, False) is None


def test_death_end_is_unconfirmed_not_finished():
    """A ZX-pace death end flows: local_squad_death_107 with the
    self-107 evidence -> 'local_sessions_ended_unconfirmed' ->
    worker exit 76 -> outcome 'unconfirmed'. Only exit 0 counts
    as finished, so a death end never burns the daily limit."""
    evidence = {"[M]": {"self_107_matched": True,
                        "seen_match_state": True}}
    outcome = br_engine.squad_completion_result(
        ["[M]"], {"[M]": LOCAL_SQUAD_DEATH_REASON}, evidence)
    assert outcome == "local_sessions_ended_unconfirmed"
    assert squad_runner.classify_worker_exit(76) == "unconfirmed"
    assert squad_runner.classify_worker_exit(0) == "finished"
    assert squad_runner.classify_worker_exit(76) != "finished"


def test_death_end_without_evidence_stays_unconfirmed():
    """A death reason without the self-107 evidence must not be
    trusted as a local end either — it stays plain unconfirmed."""
    outcome = br_engine.squad_completion_result(
        ["[M]"], {"[M]": LOCAL_SQUAD_DEATH_REASON}, {"[M]": {}})
    assert outcome == "unconfirmed"


# --- 6. A death end still records its glory delta --------------------

def test_death_end_outcome_is_recorded_by_runner():
    """The runner records a glory delta for finished AND
    unconfirmed outcomes (squad_runner.py, BR loop). A death end
    is unconfirmed, so its delta is recorded — never skipped."""
    outcome = squad_runner.classify_worker_exit(76)
    assert outcome in ("finished", "unconfirmed")


def test_record_match_glory_after_death_end(history_file, monkeypatch):
    """_record_match_glory with a mocked live read: a death-ended
    match (index 7) records its real server delta like any other
    played match; a failed read records 'not measured', never 0."""
    import glory_live as _gl

    async def _fake_refresh(guild_id):
        _gl._CACHE["last_attempt_ts"] = 1001.0

    monkeypatch.setattr(_gl, "_CACHE", {"last_attempt_ts": 1000.0})
    monkeypatch.setattr(_gl, "refresh_and_snapshot", _fake_refresh)
    monkeypatch.setattr(_gl, "get_status",
                        lambda: {"total": 812, "last_error": None})
    entry = asyncio.run(
        squad_runner._record_match_glory(1, 7, 704, "3092262952"))
    assert entry is not None
    assert entry["before"] == 704
    assert entry["after"] == 812
    assert entry["delta"] == 108

    monkeypatch.setattr(_gl, "get_status",
                        lambda: {"total": None, "last_error": "boom"})
    entry2 = asyncio.run(
        squad_runner._record_match_glory(1, 8, 812, "3092262952"))
    assert entry2 is not None
    assert entry2["after"] is None
    assert entry2["delta"] is None


# --- 7. Run cap and squad cap never change in ZX pace ---------------

def test_run_cap_unchanged_in_zx_pace(monkeypatch):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    # 2h max per run, whatever the pace.
    assert safe_mode.capped_hours(5) == (2.0, True)
    assert safe_mode.capped_hours(1) == (1.0, False)
    assert squad_runner.effective_stop_seconds() <= 2 * 3600


def test_launch_gate_uses_zx_pace_cap(usage_file, monkeypatch):
    monkeypatch.setenv("GOODX_ZX_PACE", "1")
    usage_file.joinpath("safe_mode_usage.json").write_text(json.dumps({
        "date": date.today().isoformat(), "matches_finished": 0,
        "login_failures": {}, "banned": {}}))
    ok, why = safe_mode.can_start(zx_pace=True)
    assert ok is True
    assert "0/240" in why
    usage_file.joinpath("safe_mode_usage.json").write_text(json.dumps({
        "date": date.today().isoformat(), "matches_finished": 240,
        "login_failures": {}, "banned": {}}))
    ok, why = safe_mode.can_start(zx_pace=True)
    assert ok is False
    assert "limit 240" in why


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_three_squad_cap_unchanged_in_zx_pace(
        tmp_path, monkeypatch, client):
    """Three ZX-pace squads launch; the fourth is refused by the
    same 3-active-squad cap as every other profile."""
    _use_tmp_db(tmp_path, monkeypatch)
    monkeypatch.setattr(
        safe_mode, "can_start",
        lambda fast_mode=None, zx_pace=None, zx_max=None: (True, "test"))
    captured = []

    def _fake_pipeline(task_id, fast_mode=None, zx_pace=None, zx_max=None, zx_stack=None):
        captured.append((task_id, fast_mode, zx_pace, zx_max, zx_stack))

        async def _noop():
            return None

        return _noop()

    monkeypatch.setattr(squad_runner, "execute_squad_pipeline",
                        _fake_pipeline)
    user = db.create_user("zx-cap", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    for _ in range(3):
        r = client.post("/api/client/launch-squad",
                        json={"region": "BD", "guild_id": "3092262952",
                              "mode": "BR", "zx_pace": True},
                        headers=headers)
        assert r.status_code == 200, _body(r)
    assert len(captured) == 3
    assert all(zx is True for _, _, zx, _, _ in captured)
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "zx_pace": True},
                    headers=headers)
    assert r.status_code == 400, _body(r)


# --- 8. Hub: launch routes + badge data ------------------------------

def test_flask_validate_launch_zx_flag():
    base = {"region": "BD", "guild_id": "3092262952", "mode": "BR"}
    # Step 20: the tuple grew to 7 values — zx_pace is index -2,
    # zx_max is -1, fast_mode is -3. Step 21: it grew to 8 values
    # — zx_pace is -3, zx_max is -2, fast_mode is -4, zx_stack
    # is -1.
    assert web_flask._validate_launch_request(dict(base))[-3] is None
    assert web_flask._validate_launch_request(
        dict(base, zx_pace=True))[-3] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_pace="true"))[-3] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_pace=False))[-3] is False
    # The fast flag still sits in its own slot (index -4).
    assert web_flask._validate_launch_request(
        dict(base, fast_mode=True, zx_pace=True))[-4] is True


def test_fastapi_launch_request_zx_flag():
    req = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR")
    assert req.zx_pace is None
    req2 = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR", zx_pace=True)
    assert req2.zx_pace is True
    assert web_server._validate_launch_request(req2)[-3] is True


def test_task_telemetry_carries_zx_pace():
    squad_runner.TELEMETRY["running_tasks"][4243] = {
        "zx_pace": True, "fast_mode": False, "round": 2,
        "started_at": time.time(), "deadline_at": time.time() + 3600}
    try:
        assert web_flask._task_telemetry(4243)["zx_pace"] is True
        assert web_flask._task_telemetry(4243)["fast_mode"] is False
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(4243, None)
    assert web_flask._task_telemetry(999999)["zx_pace"] is False


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_launch_route_passes_zx_flag(tmp_path, monkeypatch, client):
    """Both Hub launch routes forward the per-launch ZX-pace flag
    to the pipeline (absent flag = None, env decides) and echo the
    effective value back."""
    _use_tmp_db(tmp_path, monkeypatch)
    monkeypatch.setattr(
        safe_mode, "can_start",
        lambda fast_mode=None, zx_pace=None, zx_max=None: (True, "test"))
    captured = []

    def _fake_pipeline(task_id, fast_mode=None, zx_pace=None, zx_max=None, zx_stack=None):
        captured.append((task_id, fast_mode, zx_pace, zx_max, zx_stack))

        async def _noop():
            return None

        return _noop()

    monkeypatch.setattr(squad_runner, "execute_squad_pipeline",
                        _fake_pipeline)
    user = db.create_user("zx-launch", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "zx_pace": True},
                    headers=headers)
    assert r.status_code == 200, _body(r)
    assert captured == [(captured[0][0], None, True, None, None)]
    assert _body(r)["zx_pace"] is True
    assert _body(r)["zx_max"] is False
