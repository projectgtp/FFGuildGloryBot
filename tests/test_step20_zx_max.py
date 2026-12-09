"""Step 20 — ZX MAX pace profile tests.

ZX MAX is the fastest pace profile: 0s between matches, up to
10000 matches/day, with the same fast ends as ZX pace (a bot's
session ends on death and on 22s of UDP silence). The 2h run cap
and the 3-active-squad cap never change, and glory stays the
honest live server read — this file asserts only pace/plumbing
behaviour, never glory numbers.

No live network, no real accounts, no real logins: fake
login/measurement functions only, as in Steps 16/19.
"""

import inspect
import json
import os
import time
from datetime import date

import pytest

import safe_mode  # noqa: E402
import squad_runner  # noqa: E402
import br_engine  # noqa: E402
import web_flask  # noqa: E402
import web_server  # noqa: E402
import db  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FLASK = web_flask.app.test_client()
FASTAPI = TestClient(web_server.app, raise_server_exceptions=False)


# --- shared harness (same shape as Step 16/19) -------------------

@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("GOODX_FAST_MODE", "GOODX_ZX_PACE", "GOODX_ZX_MAX",
                "GOODX_ZX_MAX_PAUSE_S", "GOODX_ZX_MAX_DAILY_CAP"):
        monkeypatch.delenv(key, raising=False)
    yield


@pytest.fixture()
def usage_file(tmp_path, monkeypatch):
    """Point safe_mode's usage + limits files at a temp dir."""
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    return tmp_path


def _body(resp):
    j = resp.json
    return j() if callable(j) else j


def _use_tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gojo.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    db.init_db()
    return db_path


def _write_usage(usage_file, matches_finished):
    usage_file.joinpath("safe_mode_usage.json").write_text(json.dumps({
        "date": date.today().isoformat(),
        "matches_finished": matches_finished,
        "login_failures": {}, "banned": {}}))


# --- 1. Profile defaults and validation --------------------------

def test_zx_max_profile_defaults():
    """With no env set: off — and the profile reports the safe
    limits (300s pause, 8/day cap), so callers can use this one
    dict either way. With the flag on: 0s pause, 10000/day cap."""
    prof = safe_mode.zx_max_profile()
    assert prof["enabled"] is False
    assert prof["pause_seconds"] == 300
    assert prof["daily_cap"] == 8
    os.environ["GOODX_ZX_MAX"] = "1"
    prof = safe_mode.zx_max_profile()
    assert prof["enabled"] is True
    assert prof["pause_seconds"] == 0
    assert prof["daily_cap"] == 10000


def test_zx_max_enabled_flag():
    assert safe_mode.zx_max_enabled() is False
    os.environ["GOODX_ZX_MAX"] = "1"
    assert safe_mode.zx_max_enabled() is True
    os.environ["GOODX_ZX_MAX"] = "0"
    assert safe_mode.zx_max_enabled() is False
    os.environ["GOODX_ZX_MAX"] = "yes"
    assert safe_mode.zx_max_enabled() is True


def test_zx_max_pause_validation():
    """GOODX_ZX_MAX_PAUSE_S: 0–60 accepted, bad values fall back
    to 0 with one log line (no exception, no crash)."""
    os.environ["GOODX_ZX_MAX"] = "1"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 0
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "30"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 30
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "60"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 60
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "61"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 0
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "-1"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 0
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "abc"
    assert safe_mode.zx_max_profile()["pause_seconds"] == 0
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = ""
    assert safe_mode.zx_max_profile()["pause_seconds"] == 0


def test_zx_max_cap_validation():
    """GOODX_ZX_MAX_DAILY_CAP: 1000–100000 accepted, bad values
    fall back to 10000 with one log line."""
    os.environ["GOODX_ZX_MAX"] = "1"
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "5000"
    assert safe_mode.zx_max_profile()["daily_cap"] == 5000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "1000"
    assert safe_mode.zx_max_profile()["daily_cap"] == 1000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "100000"
    assert safe_mode.zx_max_profile()["daily_cap"] == 100000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "999"
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "100001"
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "abc"
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = ""
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000
    os.environ["GOODX_ZX_MAX_DAILY_CAP"] = "10.5"
    assert safe_mode.zx_max_profile()["daily_cap"] == 10000


def test_zx_max_env_flag_wins_over_others():
    """The env flag alone is enough to enable the profile — the
    pause and cap envs only tune it, they do not gate it."""
    os.environ["GOODX_ZX_MAX"] = "1"
    os.environ["GOODX_ZX_MAX_PAUSE_S"] = "5"
    prof = safe_mode.zx_max_profile()
    assert prof["enabled"] is True
    assert prof["pause_seconds"] == 5
    assert prof["daily_cap"] == 10000


# --- 2. Precedence: ZX MAX > ZX pace > fast mode -----------------

def test_precedence_zx_max_over_zx_pace_and_fast():
    """All three profiles on: ZX MAX wins — 0s pause, 10000 cap."""
    os.environ["GOODX_FAST_MODE"] = "1"
    os.environ["GOODX_ZX_PACE"] = "1"
    os.environ["GOODX_ZX_MAX"] = "1"
    assert safe_mode.effective_pause_seconds() == 0
    assert safe_mode.effective_daily_cap() == 10000
    assert squad_runner.post_match_dwell_seconds() == 0


def test_precedence_zx_pace_over_fast_when_max_off():
    """ZX pace on, ZX MAX off: ZX pace wins — 5s pause, 240 cap."""
    os.environ["GOODX_FAST_MODE"] = "1"
    os.environ["GOODX_ZX_PACE"] = "1"
    assert safe_mode.effective_pause_seconds() == 5
    assert safe_mode.effective_daily_cap() == 240


def test_precedence_flag_wins_over_env():
    """A per-launch zx_max=True beats a ZX-pace env; a per-launch
    zx_max=False forces ZX pace even when the MAX env is on."""
    os.environ["GOODX_ZX_PACE"] = "1"
    assert safe_mode.effective_daily_cap(zx_max=True) == 10000
    assert safe_mode.effective_pause_seconds(zx_max=True) == 0
    os.environ["GOODX_ZX_MAX"] = "1"
    assert safe_mode.effective_daily_cap(zx_max=False) == 240
    assert safe_mode.effective_pause_seconds(zx_max=False) == 5
    assert safe_mode.effective_daily_cap(zx_max=True) == 10000


def test_launch_gate_uses_zx_max_cap(usage_file):
    """The gate's refusal names the ZX MAX limit (10000) when MAX
    is the active profile."""
    os.environ["GOODX_ZX_MAX"] = "1"
    _write_usage(usage_file, 0)
    ok, why = safe_mode.can_start(zx_max=True)
    assert ok is True
    assert "0/10000" in why
    _write_usage(usage_file, 10000)
    ok, why = safe_mode.can_start(zx_max=True)
    assert ok is False
    assert "limit 10000" in why


# --- 3. Caps that never change -----------------------------------

def test_run_cap_unchanged_under_zx_max(monkeypatch):
    """The 2h run cap is the same under ZX MAX as under safe mode."""
    monkeypatch.setenv("GOODX_ZX_MAX", "1")
    assert safe_mode.capped_hours(5) == (2.0, True)
    assert safe_mode.capped_hours(1) == (1.0, False)
    assert squad_runner.effective_stop_seconds() <= 2 * 3600


def test_daily_limit_reached_zx_max(usage_file):
    """daily_limit_reached honours the MAX cap (10000), not the
    safe-mode cap (8) or the ZX-pace cap (240)."""
    os.environ["GOODX_ZX_MAX"] = "1"
    _write_usage(usage_file, 9999)
    assert safe_mode.daily_limit_reached(zx_max=True) is False
    _write_usage(usage_file, 10000)
    assert safe_mode.daily_limit_reached(zx_max=True) is True
    _write_usage(usage_file, 240)
    assert safe_mode.daily_limit_reached(zx_max=True) is False


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_three_squad_cap_unchanged_in_zx_max(
        tmp_path, monkeypatch, client):
    """Three ZX MAX squads launch; the fourth is refused by the
    same 3-active-squad cap as every other profile."""
    _use_tmp_db(tmp_path, monkeypatch)
    # The launch rate limiter (10/hour/IP, in-process) is shared
    # with the Step 16/19 launch tests that ran before this one
    # in the same process — reset it so this test measures the
    # squad cap, not the leftover rate budget.
    monkeypatch.setattr(web_flask, "_ACTION_RATE_LIMITS", {})
    monkeypatch.setattr(web_server, "_ACTION_RATE_LIMITS", {})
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
    user = db.create_user("mx-cap", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    for _ in range(3):
        r = client.post("/api/client/launch-squad",
                        json={"region": "BD", "guild_id": "3092262952",
                              "mode": "BR", "zx_max": True},
                        headers=headers)
        assert r.status_code == 200, _body(r)
    assert len(captured) == 3
    assert all(mx is True for _, _, _, mx, _ in captured)
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "zx_max": True},
                    headers=headers)
    assert r.status_code == 400, _body(r)


# --- 4. Post-match dwell: true 0s ---------------------------------

def test_post_match_dwell_zero_under_zx_max():
    """ZX MAX returns a 0s dwell — no lobby hold, no breather."""
    assert squad_runner.post_match_dwell_seconds(zx_max=True) == 0
    assert squad_runner.post_match_dwell_seconds(
        fast_mode=True, zx_pace=True, zx_max=True) == 0
    # Without MAX the old values stand.
    assert squad_runner.post_match_dwell_seconds(zx_pace=True) == 5
    assert squad_runner.post_match_dwell_seconds(fast_mode=True) == 60


# --- 5. Engine: ZX MAX fast ends ---------------------------------

def test_engine_zx_max_death_end_reason():
    """ZX MAX death end: self cmd 107 ends the session (same
    reason as ZX pace); anything else is not a death end."""
    assert br_engine.zx_max_death_end_reason(True, 107, True) == \
        br_engine.LOCAL_SQUAD_DEATH_REASON
    assert br_engine.zx_max_death_end_reason(True, 107, False) is None
    assert br_engine.zx_max_death_end_reason(True, 103, True) is None
    assert br_engine.zx_max_death_end_reason(False, 107, True) is None


def test_engine_zx_max_idle_timeout_is_22s():
    """play_game_idle under ZX MAX uses the 22s idle timeout
    (same as ZX pace), not the 150s default — the fast-end switch
    is on under ZX MAX, so the idle path resolves to the
    ZX-pace idle constant."""
    from br_lifecycle_config import ZX_PACE_IDLE_TIMEOUT_SECONDS
    assert ZX_PACE_IDLE_TIMEOUT_SECONDS == 22.0
    assert br_engine.zx_max_death_end_reason(True, 107, True) is not None
    # The engine's play_game_idle resolves zx_max the same way
    # the ZX-pace path does (flag wins, else GOODX_ZX_MAX env),
    # and feeds the 22s idle bound to BrEndWatch when either fast
    # end is on (fast_end_on covers ZX pace OR ZX MAX).
    src = inspect.getsource(br_engine.play_game_idle)
    assert "zx_max_on" in src
    assert "fast_end_on" in src
    assert "ZX_PACE_IDLE_SECONDS" in src


# --- 6. Hub: validate, routes, telemetry, badge ------------------

def test_flask_validate_launch_zx_max_flag():
    base = {"region": "BD", "guild_id": "3092262952", "mode": "BR"}
    # The tuple is 8 values: fast_mode -4, zx_pace -3, zx_max -2,
    # zx_stack -1. (Step 20: it was 7 values — zx_max -1.)
    assert web_flask._validate_launch_request(dict(base))[-2] is None
    assert web_flask._validate_launch_request(
        dict(base, zx_max=True))[-2] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_max="true"))[-2] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_max=False))[-2] is False
    # The other flags still sit in their own slots.
    assert web_flask._validate_launch_request(
        dict(base, fast_mode=True, zx_pace=True, zx_max=True))[-4] is True
    assert web_flask._validate_launch_request(
        dict(base, fast_mode=True, zx_pace=True, zx_max=True))[-3] is True


def test_fastapi_launch_request_zx_max_flag():
    req = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR")
    assert req.zx_max is None
    req2 = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR", zx_max=True)
    assert req2.zx_max is True
    assert web_server._validate_launch_request(req2)[-2] is True


def test_task_telemetry_carries_zx_max():
    squad_runner.TELEMETRY["running_tasks"][4244] = {
        "zx_max": True, "zx_pace": False, "fast_mode": False,
        "round": 2, "started_at": time.time(),
        "deadline_at": time.time() + 3600}
    try:
        assert web_flask._task_telemetry(4244)["zx_max"] is True
        assert web_flask._task_telemetry(4244)["zx_pace"] is False
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(4244, None)
    assert web_flask._task_telemetry(999999)["zx_max"] is False


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_launch_route_passes_zx_max_flag(tmp_path, monkeypatch, client):
    """Both Hub launch routes forward the per-launch ZX MAX flag
    to the pipeline (absent flag = None, env decides) and echo the
    effective value back."""
    _use_tmp_db(tmp_path, monkeypatch)
    # Same rate-limiter reset as the cap test above (shared
    # in-process 10/hour/IP budget with the Step 16/19 launch
    # tests).
    monkeypatch.setattr(web_flask, "_ACTION_RATE_LIMITS", {})
    monkeypatch.setattr(web_server, "_ACTION_RATE_LIMITS", {})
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
    user = db.create_user("mx-launch", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "zx_max": True},
                    headers=headers)
    assert r.status_code == 200, _body(r)
    assert captured == [(captured[0][0], None, None, True, None)]
    assert _body(r)["zx_max"] is True
    assert _body(r)["zx_pace"] is False
    r2 = client.post("/api/client/launch-squad",
                     json={"region": "BD", "guild_id": "3092262952",
                           "mode": "BR"},
                     headers=headers)
    assert r2.status_code == 200, _body(r2)
    assert captured[-1][3] is None
    assert _body(r2)["zx_max"] is False


def test_hub_html_has_zx_max_controls():
    """The Hub page has the ZX MAX checkbox, sends zx_max in the
    launch JSON, and renders a distinct ZX MAX badge on squad
    cards (both render sites)."""
    import pathlib
    html = pathlib.Path(__file__).parent.parent.joinpath(
        "static", "index.html").read_text()
    assert 'id="squad-zx-max"' in html
    assert "zx_max:" in html
    assert "ZX MAX" in html
    # Distinct styling from the fuchsia ZX-pace badge.
    assert "bg-rose-100" in html
    assert html.count("ZX MAX") >= 3  # checkbox + two badge sites


# --- 7. Pipeline plumbing: worker env -----------------------------

def test_pipeline_sets_worker_env_zx_max():
    """br_worker_env writes GOODX_ZX_MAX="1"/"0" explicitly —
    never inherited blindly. An unchecked Hub box (False) must
    turn the child's ZX MAX off even when the env says on, and a
    checked box (True) must turn it on even when the env says off.
    The BR loop builds the worker env through this helper."""
    os.environ["GOODX_ZX_MAX"] = "1"
    os.environ["GOODX_ZX_PACE"] = "1"
    env = squad_runner.br_worker_env(False, False)
    assert env["GOODX_ZX_MAX"] == "0"
    assert env["GOODX_ZX_PACE"] == "0"
    env = squad_runner.br_worker_env(True, True)
    assert env["GOODX_ZX_MAX"] == "1"
    assert env["GOODX_ZX_PACE"] == "1"
    os.environ["GOODX_ZX_MAX"] = "0"
    os.environ["GOODX_ZX_PACE"] = "0"
    env = squad_runner.br_worker_env(True, True)
    assert env["GOODX_ZX_MAX"] == "1"
    assert env["GOODX_ZX_PACE"] == "1"
    # The BR loop actually uses the helper for the worker spawn.
    src = inspect.getsource(squad_runner.execute_squad_pipeline)
    assert "br_worker_env(_zx_pace, _zx_max)" in src


# --- 8. Death / idle ends: unconfirmed, never finished -----------

def test_death_end_is_unconfirmed_not_finished():
    """A death end (LOCAL_SQUAD_DEATH_REASON) classifies as
    unconfirmed (or local-sessions-ended-unconfirmed with full
    evidence), never as a confirmed finish — under ZX MAX as
    under ZX pace. Glory is still recorded from the server read
    by the caller, never from this classification."""
    reasons = {0: br_engine.LOCAL_SQUAD_DEATH_REASON}
    evidence = {0: {"self_107_matched": True, "seen_match_state": True}}
    result = br_engine.squad_completion_result((0,), reasons, evidence)
    assert result != "confirmed_103"
    assert result == "local_sessions_ended_unconfirmed"
    # Without the self-107 evidence it is plain unconfirmed.
    result2 = br_engine.squad_completion_result(
        (0,), reasons, {0: {"seen_match_state": True}})
    assert result2 == "unconfirmed"


def test_idle_22s_end_is_unconfirmed_not_finished():
    """A 22s UDP-silence end classifies as unconfirmed (or
    local-sessions-ended-unconfirmed with a seen match), never
    as a confirmed finish."""
    reasons = {0: "udp_inactive"}
    evidence = {0: {"seen_match_state": True}}
    result = br_engine.squad_completion_result((0,), reasons, evidence)
    assert result != "confirmed_103"
    assert result == "local_sessions_ended_unconfirmed"
    # Without a seen match state it is plain unconfirmed.
    result2 = br_engine.squad_completion_result(
        (0,), reasons, {0: {}})
    assert result2 == "unconfirmed"
