"""Step 16 — fast-cycle profile + glory-per-match proof (2026-12-09).

1. Fast profile (safe_mode.py, env-driven, default off):
   GOODX_FAST_MODE=1 -> 60s between matches, 24 matches/day.
   Run-length cap stays 2h, 3-active-squad cap stays. Overrides
   GOODX_FAST_PAUSE_S / GOODX_FAST_DAILY_CAP, validated — never
   uncapped (cap 1..100, pause positive), invalid values fall back
   with one log line.
2. Glory per match (glory_history.py + squad_runner.py +
   daily_report.py): {match_index, before, after, delta} per
   match; a failed read is 'not measured' (delta None), never 0.
3. Hub: both launch routes accept a per-launch fast_mode flag
   (absent = env decides), squad cards carry the fast_mode badge
   data, static/index.html renders a 'Fast mode' badge + toggle.

No live server, no match/account code, no network, no real accounts.
"""
import asyncio
import logging
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import daily_report  # noqa: E402
import glory_history  # noqa: E402
import glory_live  # noqa: E402
import safe_mode  # noqa: E402
import squad_runner  # noqa: E402
import web_flask  # noqa: E402
import web_server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FLASK = web_flask.app.test_client()
FASTAPI = TestClient(web_server.app, raise_server_exceptions=False)

_FAST_ENVS = ("GOODX_FAST_MODE", "GOODX_FAST_PAUSE_S",
              "GOODX_FAST_DAILY_CAP")


@pytest.fixture(autouse=True)
def _clean_fast_env(monkeypatch):
    """Every test starts with fast mode unset (default off)."""
    for name in _FAST_ENVS:
        monkeypatch.delenv(name, raising=False)
    yield
    for name in _FAST_ENVS:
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


# --- 1. Fast profile: defaults, off by default ----------------------

def test_fast_mode_off_by_default():
    assert safe_mode.fast_mode_enabled() is False
    profile = safe_mode.fast_profile()
    assert profile == {"enabled": False, "pause_seconds": 300,
                       "daily_cap": 8}
    assert safe_mode.effective_pause_seconds() == 300
    assert safe_mode.effective_daily_cap() == 8


def test_fast_mode_defaults_when_enabled(monkeypatch):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    assert safe_mode.fast_mode_enabled() is True
    profile = safe_mode.fast_profile()
    assert profile == {"enabled": True, "pause_seconds": 60,
                       "daily_cap": 24}
    assert safe_mode.effective_pause_seconds() == 60
    assert safe_mode.effective_daily_cap() == 24


@pytest.mark.parametrize("value", ["true", "yes", "on", "TRUE", " 1 "])
def test_fast_mode_truthy_spellings(monkeypatch, value):
    monkeypatch.setenv("GOODX_FAST_MODE", value)
    assert safe_mode.fast_mode_enabled() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "", "2"])
def test_fast_mode_off_spellings(monkeypatch, value):
    monkeypatch.setenv("GOODX_FAST_MODE", value)
    assert safe_mode.fast_mode_enabled() is False


def test_fast_env_overrides(monkeypatch):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    monkeypatch.setenv("GOODX_FAST_PAUSE_S", "45")
    monkeypatch.setenv("GOODX_FAST_DAILY_CAP", "12")
    profile = safe_mode.fast_profile()
    assert profile["pause_seconds"] == 45
    assert profile["daily_cap"] == 12
    assert safe_mode.effective_pause_seconds() == 45
    assert safe_mode.effective_daily_cap() == 12


# --- 2. Fast profile: validation + fallbacks ------------------------

@pytest.mark.parametrize("bad_cap", ["0", "-3", "101", "1000", "abc",
                                     "24.5", "inf", "nan"])
def test_invalid_fast_cap_falls_back_to_safe_cap(monkeypatch, bad_cap,
                                                 caplog):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    monkeypatch.setenv("GOODX_FAST_DAILY_CAP", bad_cap)
    with caplog.at_level(logging.WARNING, logger="safe_mode"):
        profile = safe_mode.fast_profile()
    # Never uncapped: back to the safe cap (8), fast stays on.
    assert profile["enabled"] is True
    assert profile["daily_cap"] == 8
    assert safe_mode.effective_daily_cap() == 8
    assert any("GOODX_FAST_DAILY_CAP" in r.message
               for r in caplog.records)


@pytest.mark.parametrize("bad_pause", ["0", "-5", "abc", "inf", "nan"])
def test_invalid_fast_pause_falls_back_to_60s(monkeypatch, bad_pause,
                                              caplog):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    monkeypatch.setenv("GOODX_FAST_PAUSE_S", bad_pause)
    with caplog.at_level(logging.WARNING, logger="safe_mode"):
        profile = safe_mode.fast_profile()
    assert profile["enabled"] is True
    assert profile["pause_seconds"] == 60
    assert safe_mode.effective_pause_seconds() == 60
    assert any("GOODX_FAST_PAUSE_S" in r.message
               for r in caplog.records)


def test_valid_cap_boundary_100_accepted(monkeypatch):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    monkeypatch.setenv("GOODX_FAST_DAILY_CAP", "100")
    assert safe_mode.fast_profile()["daily_cap"] == 100


def test_per_squad_flag_beats_env(monkeypatch):
    """An explicit per-squad flag wins; None reads the env."""
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    assert safe_mode.effective_pause_seconds(fast_mode=False) == 300
    assert safe_mode.effective_daily_cap(fast_mode=False) == 8
    monkeypatch.delenv("GOODX_FAST_MODE")
    assert safe_mode.effective_pause_seconds(fast_mode=True) == 60
    assert safe_mode.effective_daily_cap(fast_mode=True) == 24


# --- 3. Safe caps unchanged when fast mode is off -------------------

def test_safe_caps_unchanged_when_fast_off(usage_file):
    assert safe_mode.capped_hours(24) == (2.0, True)
    assert safe_mode.effective_pause_seconds() == 300
    assert safe_mode.effective_daily_cap() == 8
    assert safe_mode.daily_limit_reached() is False
    safe_mode.record_match_finished(8)
    assert safe_mode.daily_limit_reached() is True
    ok, why = safe_mode.can_start()
    assert ok is False and "limit 8" in why


def test_fast_cap_moves_the_daily_gate(usage_file, monkeypatch):
    monkeypatch.setenv("GOODX_FAST_MODE", "1")
    safe_mode.record_match_finished(8)
    # 8 is the safe limit but not the fast one (24).
    assert safe_mode.daily_limit_reached() is False
    assert safe_mode.can_start()[0] is True
    safe_mode.record_match_finished(16)
    assert safe_mode.daily_limit_reached() is True
    ok, why = safe_mode.can_start()
    assert ok is False and "limit 24" in why


def test_post_match_dwell_uses_fast_pause():
    assert squad_runner.post_match_dwell_seconds() == 300
    assert squad_runner.post_match_dwell_seconds(fast_mode=True) == 60
    assert squad_runner.post_match_dwell_seconds(fast_mode=False) == 300


# --- 4. Glory per match: recording ----------------------------------

def test_record_match_glory_positive_delta(history_file):
    entry = glory_history.record_match_glory(1, 704, 812)
    assert entry == {"date": entry["date"], "match_index": 1,
                     "before": 704, "after": 812, "delta": 108,
                     "recorded_at": entry["recorded_at"]}
    assert glory_history.matches_for_date(entry["date"]) == [entry]
    summary = glory_history.match_deltas_summary(entry["date"])
    assert summary["measured"] == 1
    assert summary["total_delta"] == 108


def test_record_match_glory_zero_delta_is_measured(history_file):
    entry = glory_history.record_match_glory(2, 812, 812)
    assert entry["delta"] == 0  # a real read that did not move: 0, measured
    summary = glory_history.match_deltas_summary(entry["date"])
    assert summary["total_delta"] == 0
    assert summary["measured"] == 1


def test_record_match_glory_failed_read_is_not_measured(history_file):
    # No post-match read: before + 'not measured', never 0.
    entry = glory_history.record_match_glory(3, 812, None)
    assert entry["before"] == 812
    assert entry["after"] is None
    assert entry["delta"] is None
    summary = glory_history.match_deltas_summary(entry["date"])
    assert summary["measured"] == 0
    assert summary["unmeasured"] == 1
    assert summary["total_delta"] is None


def test_record_match_glory_nothing_read_records_nothing(history_file):
    assert glory_history.record_match_glory(4, None, None) is None
    assert glory_history.load_history()["matches"] == []


def test_record_match_glory_re_record_replaces(history_file):
    first = glory_history.record_match_glory(1, 704, 800)
    assert first["delta"] == 96
    second = glory_history.record_match_glory(1, 704, 812)
    assert second["delta"] == 108
    assert len(glory_history.matches_for_date(first["date"])) == 1


def test_snapshots_survive_match_records(history_file):
    """record_snapshot and record_match_glory share the file
    without clobbering each other."""
    glory_history.record_match_glory(1, 704, 812)
    # Fake a live total in the glory_live cache for the snapshot.
    saved = dict(glory_live._CACHE)
    glory_live._CACHE.update({"total": 812, "per_bot": {},
                              "guild": "3092262952"})
    try:
        snap = glory_history.record_snapshot("3092262952")
    finally:
        glory_live._CACHE.clear()
        glory_live._CACHE.update(saved)
    assert snap is not None and snap["total"] == 812
    history = glory_history.load_history()
    assert len(history["snapshots"]) == 1
    assert len(history["matches"]) == 1


# --- 5. Glory per match: the runner's post-match hook --------------

class _FakeLive:
    """Stand-in glory_live: refresh either lands a total or fails."""

    def __init__(self, after=None, fail=False):
        self._CACHE = {"last_attempt_ts": 1000.0}
        self.after = after
        self.fail = fail

    async def refresh_and_snapshot(self, guild_id):
        self._CACHE["last_attempt_ts"] = 1001.0

    def get_status(self):
        if self.fail:
            return {"last_error": "live read returned nothing",
                    "total": None}
        return {"last_error": None, "total": self.after}

    def get_total(self):
        return None if self.fail else self.after


def _run_record(fake, history_file, monkeypatch, before=704):
    monkeypatch.setitem(sys.modules, "glory_live", fake)
    return asyncio.run(squad_runner._record_match_glory(
        4242, 1, before, "3092262952"))


def test_record_hook_positive_delta(history_file, monkeypatch):
    entry = _run_record(_FakeLive(after=812), history_file, monkeypatch)
    assert entry is not None and entry["delta"] == 108


def test_record_hook_failed_read_is_not_measured(history_file, monkeypatch):
    entry = _run_record(_FakeLive(fail=True), history_file, monkeypatch)
    assert entry is not None
    assert entry["before"] == 704 and entry["after"] is None
    assert entry["delta"] is None


def test_record_hook_never_raises(history_file, monkeypatch):
    class _Boom:
        _CACHE = {}

        async def refresh_and_snapshot(self, guild_id):
            raise RuntimeError("boom")

        def get_status(self):
            raise RuntimeError("boom")

    monkeypatch.setitem(sys.modules, "glory_live", _Boom())
    entry = asyncio.run(squad_runner._record_match_glory(
        4242, 1, 704, "3092262952"))
    # The refresh blew up, so after is not measured — but the
    # before value is still recorded, and nothing raised.
    assert entry is not None and entry["delta"] is None
    assert entry["before"] == 704


def test_no_match_yet_wording_intact():
    """The ticker wording from the 2026-12-09 phone proof is
    untouched by the per-match recording."""
    saved = dict(glory_live._CACHE)
    glory_live._CACHE.update({"ts": 0.0, "total": 535, "per_bot": {},
                              "guild": None, "last_attempt_ts": 0.0,
                              "last_error": None, "match_played": False})
    try:
        assert glory_live.format_total() == "no match yet (last known 535)"
    finally:
        glory_live._CACHE.clear()
        glory_live._CACHE.update(saved)


# --- 6. Daily report: per-match deltas ------------------------------

def test_daily_report_lists_per_match_deltas(history_file, monkeypatch):
    glory_history.record_match_glory(1, 704, 812)
    glory_history.record_match_glory(2, 812, None)
    report = daily_report.build_daily_report()
    gm = report["glory_matches"]
    assert gm is not None and len(gm["matches"]) == 2
    assert gm["total_delta"] == 108
    text = daily_report.render_markdown(report)
    assert "Match #1: glory 704 -> 812 (+108)." in text
    assert "Match #2: glory not measured" in text
    assert "Glory per match total: +108 over 1 measured match(es)." in text


def test_daily_report_no_matches_says_not_recorded(history_file):
    report = daily_report.build_daily_report()
    assert report["glory_matches"] is None
    text = daily_report.render_markdown(report)
    assert "Glory per match: not recorded yet" in text


# --- 7. Hub: launch routes + badge data -----------------------------

def test_flask_validate_launch_fast_flag():
    base = {"region": "BD", "guild_id": "3092262952", "mode": "BR"}
    # Step 19: the tuple grew to 6 values — fast_mode is now
    # index -2, zx_pace is -1. Step 20: it grew to 7 values —
    # fast_mode is -3, zx_pace is -2, zx_max is -1. Step 21: it
    # grew to 8 values — fast_mode is -4, zx_pace is -3, zx_max
    # is -2, zx_stack is -1.
    assert web_flask._validate_launch_request(dict(base))[-4] is None
    assert web_flask._validate_launch_request(dict(base))[-3] is None
    assert web_flask._validate_launch_request(
        dict(base, fast_mode=True))[-4] is True
    assert web_flask._validate_launch_request(
        dict(base, fast_mode="true"))[-4] is True
    assert web_flask._validate_launch_request(
        dict(base, fast_mode=False))[-4] is False


def test_fastapi_launch_request_fast_flag():
    req = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR")
    assert req.fast_mode is None
    req2 = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR", fast_mode=True)
    assert req2.fast_mode is True
    # Step 19: the tuple grew to 6 values — fast_mode is now
    # index -2, zx_pace is -1. Step 20: it grew to 7 values —
    # fast_mode is -3, zx_pace is -2, zx_max is -1. Step 21: it
    # grew to 8 values — fast_mode is -4, zx_pace is -3, zx_max
    # is -2, zx_stack is -1.
    assert web_server._validate_launch_request(req2)[-4] is True
    assert web_server._validate_launch_request(req2)[-3] is None


def test_task_telemetry_carries_fast_mode():
    squad_runner.TELEMETRY["running_tasks"][4242] = {
        "fast_mode": True, "round": 2, "started_at": time.time(),
        "deadline_at": time.time() + 3600}
    try:
        assert web_flask._task_telemetry(4242)["fast_mode"] is True
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(4242, None)
    assert web_flask._task_telemetry(999999)["fast_mode"] is False


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_launch_route_passes_fast_flag(tmp_path, monkeypatch, client):
    """Both Hub launch routes forward the per-launch flag to the
    pipeline (absent flag = None, env decides) and echo the
    effective value back."""
    _use_tmp_db(tmp_path, monkeypatch)
    # Step 19: the launch route now also passes zx_pace to the gate
    # and the pipeline, so the fakes accept it. Step 20: same for
    # zx_max. Step 21: same for zx_stack.
    monkeypatch.setattr(safe_mode, "can_start",
                        lambda fast_mode=None, zx_pace=None, zx_max=None: (True, "test"))
    captured = []

    def _fake_pipeline(task_id, fast_mode=None, zx_pace=None, zx_max=None, zx_stack=None):
        captured.append((task_id, fast_mode, zx_pace, zx_max, zx_stack))

        async def _noop():
            return None

        return _noop()

    monkeypatch.setattr(squad_runner, "execute_squad_pipeline",
                        _fake_pipeline)
    user = db.create_user("fast-launch", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "fast_mode": True},
                    headers=headers)
    assert r.status_code == 200, _body(r)
    assert captured == [(captured[0][0], True, None, None, None)]
    assert _body(r)["fast_mode"] is True
    assert _body(r)["zx_pace"] is False
    assert _body(r)["zx_max"] is False
    assert _body(r)["zx_stack"] is False
    r2 = client.post("/api/client/launch-squad",
                     json={"region": "BD", "guild_id": "3092262952",
                           "mode": "BR"},
                     headers=headers)
    assert r2.status_code == 200, _body(r2)
    assert captured[-1][1] is None
    assert _body(r2)["fast_mode"] is False


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_client_status_badge_data(tmp_path, monkeypatch, client):
    """A fast squad's /api/client/status task carries
    telemetry.fast_mode=True — what the Hub badge reads."""
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("fast-badge", "password123", initial_tokens=5)
    task = db.create_squad_task_and_deduct(
        user["id"], "BD", "3092262952", "ANIMEHUN")
    squad_runner.TELEMETRY["running_tasks"][task["id"]] = {
        "fast_mode": True, "round": 1, "started_at": time.time(),
        "deadline_at": time.time() + 3600}
    try:
        r = client.get("/api/client/status", headers={
            "Authorization": f"Bearer {user['session_token']}"})
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(task["id"], None)
    assert r.status_code == 200
    tasks = _body(r)["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["telemetry"]["fast_mode"] is True


def test_hub_html_has_fast_toggle_and_badge():
    html = (ROOT / "static" / "index.html").read_text()
    assert 'id="squad-fast-mode"' in html
    assert "Fast mode" in html
    # The launch form sends the flag, and the squad card renders
    # the badge from telemetry.fast_mode.
    assert "fast_mode" in html
    assert "telem.fast_mode" in html
    assert "Fast mode — faster cycling" in html
