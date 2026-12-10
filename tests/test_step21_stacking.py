"""Step 21 — concurrent match stacking tests.

While a squad's match is live, the runner starts the next round
(team formation + match) for the same 4 accounts without waiting
for the current match to end — the ZX shape, rebuilt in GOODx's
own code (br_engine run_stacked_squad, br_worker stacked branch,
squad_runner _run_stacked_br_pipeline).

No live network, no real accounts, no real logins: fake
prepare/start functions only, as in Steps 16/19/20. Glory is
never asserted as a number here — only that per-match outcomes
are reported on [STACK-...] lines and parsed mid-run, that the
daily cap is checked per match, and that a server rejection falls
back to sequential instead of spinning.
"""

import asyncio
import inspect
import json
import os
import time
from datetime import date
from pathlib import Path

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


# --- shared harness (same shape as Steps 16/19/20) -----------------

@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("GOODX_FAST_MODE", "GOODX_ZX_PACE", "GOODX_ZX_MAX",
                "GOODX_ZX_STACK", "GOODX_ZX_MAX_PAUSE_S",
                "GOODX_ZX_MAX_DAILY_CAP"):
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


# --- 1. Flag: stacking needs ZX MAX --------------------------------

def test_zx_stack_flag_defaults_off(monkeypatch):
    """With no env set: off — and an explicit True/True still
    activates (per-launch flags win over env)."""
    assert safe_mode.zx_stack_enabled() is False
    assert safe_mode.zx_stack_active() is False
    assert safe_mode.zx_stack_active(True, True) is True
    assert safe_mode.zx_stack_active(True, False) is False
    assert safe_mode.zx_stack_active(False, True) is False


def test_zx_stack_needs_zx_max(monkeypatch):
    """GOODX_ZX_STACK=1 alone does NOT stack: stacking without
    ZX MAX is off, never half-on. With MAX on it activates; an
    explicit per-launch False wins over the env."""
    monkeypatch.setenv("GOODX_ZX_STACK", "1")
    assert safe_mode.zx_stack_enabled() is True
    assert safe_mode.zx_stack_active() is False
    monkeypatch.setenv("GOODX_ZX_MAX", "1")
    assert safe_mode.zx_stack_active() is True
    assert safe_mode.zx_stack_active(False, True) is False
    assert safe_mode.zx_stack_active(True, False) is False


def test_run_caps_unchanged_under_stacking(monkeypatch):
    """The 2h run cap never changes under stacking (same as ZX MAX)."""
    monkeypatch.setenv("GOODX_ZX_STACK", "1")
    monkeypatch.setenv("GOODX_ZX_MAX", "1")
    assert safe_mode.capped_hours(5) == (2.0, True)
    assert safe_mode.capped_hours(1) == (1.0, False)
    assert squad_runner.effective_stop_seconds() <= 2 * 3600


# --- 2. [STACK-...] line parser ------------------------------------

def test_parse_stack_line_all_kinds():
    """Every line the engine prints parses back to its event."""
    assert squad_runner.parse_stack_line(
        "[STACK-ATTEMPT] m1 forming") == {
        "kind": "attempt", "match_id": "m1"}
    assert squad_runner.parse_stack_line(
        "[STACK-ATTEMPT-FAILED] m2 assignment") == {
        "kind": "attempt_failed", "match_id": "m2",
        "reason": "assignment"}
    start = squad_runner.parse_stack_line(
        "[STACK-MATCH-START] m1 (2 live)")
    assert start["kind"] == "match_start" \
        and start["match_id"] == "m1" and start["live"] == 2
    end = squad_runner.parse_stack_line(
        "[STACK-MATCH-END] m1 confirmed_103 match_end_103")
    assert end["kind"] == "match_end" and end["match_id"] == "m1" \
        and end["outcome"] == "confirmed_103" \
        and end["reason"] == "match_end_103"
    rej = squad_runner.parse_stack_line(
        "[STACK-REJECTED] assignment — second team formation failed "
        "while 1 match(es) live")
    assert rej == {"kind": "rejected", "reason": "assignment"}
    assert squad_runner.parse_stack_line(
        "[STACK-FALLBACK] sequential — stacking disabled for this run") \
        == {"kind": "fallback"}


def test_parse_stack_line_ignores_engine_lines():
    """Ordinary engine stdout is not a stack event."""
    for line in ("Tcp Connected", "  Match Post",
                 "[M] assignment: mode=1 match_mode=2", "",
                 "  Team Leader => X", "[STACK-UNKNOWN] m1"):
        assert squad_runner.parse_stack_line(line) is None
    # ATTEMPT-FAILED must not be misread as ATTEMPT (prefix overlap).
    ev = squad_runner.parse_stack_line("[STACK-ATTEMPT-FAILED] m2 team")
    assert ev["kind"] == "attempt_failed" and ev["match_id"] == "m2"


def test_stack_event_lines_round_trip(capsys):
    """The engine's [STACK-...] stdout lines parse back to the same
    events the runner understands — the worker/runner contract."""
    br_engine._emit_stack_event({"type": "attempt", "match_id": "m1"})
    br_engine._emit_stack_event(
        {"type": "match_start", "match_id": "m1", "live": 1})
    br_engine._emit_stack_event(
        {"type": "match_end", "match_id": "m1",
         "outcome": "confirmed_103", "reason": "match_end_103"})
    br_engine._emit_stack_event(
        {"type": "rejected", "reason": "assignment", "live": 1})
    br_engine._emit_stack_event({"type": "fallback", "mode": "sequential"})
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 5
    parsed = [squad_runner.parse_stack_line(line) for line in out]
    assert parsed[0] == {"kind": "attempt", "match_id": "m1"}
    assert parsed[1]["kind"] == "match_start" \
        and parsed[1]["match_id"] == "m1" and parsed[1]["live"] == 1
    assert parsed[2]["kind"] == "match_end" \
        and parsed[2]["match_id"] == "m1" \
        and parsed[2]["outcome"] == "confirmed_103"
    assert parsed[3] == {"kind": "rejected", "reason": "assignment"}
    assert parsed[4] == {"kind": "fallback"}


# --- 3. Engine: stacked lifecycle with fake prepare/start ---------

class _FakeHandle:
    """Minimal SquadAttemptHandle stand-in for run_stacked_squad's
    test seams: ok + the fields _close_attempt_lobby touches."""

    def __init__(self, ok=True, failure_reason=None):
        self.ok = ok
        self.failure_reason = failure_reason
        self.tcp_tasks = []
        self.slave_stop = None
        # One logged-in account per UDP task, exactly like the real
        # handle — _abort_stacked_match cancels tasks by zipping
        # these two lists, so an empty logged_in would cancel
        # nothing and the fake matches would run to completion.
        self.logged_in = [{"tag": t} for t in ("[M]", "[S1]", "[S2]", "[S3]")]
        self.squad_done = None
        self.match_deadline = None


def _fake_stacked_match(match_id, deadline, handle, duration=0.4,
                        confirmed=True):
    """A StackedMatch whose UDP tasks finish after `duration`. Each
    task records its own cmd103 reason when it finishes — exactly
    like the real receiver — so a match cut short by a stop has no
    reasons and classifies unconfirmed, never finished."""
    tags = ["[M]", "[S1]", "[S2]", "[S3]"]
    squad_done = {"reasons": {}, "end_evidence": {},
                  "event": asyncio.Event(), "count": 0, "total": 4,
                  "started_at": time.time()}

    async def _session(tag):
        await asyncio.sleep(duration)
        if confirmed:
            squad_done["reasons"][tag] = "match_end_103"
        return None

    tasks = [asyncio.create_task(_session(t)) for t in tags]
    return br_engine.StackedMatch(
        match_id, tags, tasks, squad_done, [], deadline, handle=handle)


def _make_fake_prepare(script, calls):
    """prepare_fn playing a script: a list of ("ok", duration,
    confirmed) or ("fail", reason) per call. `calls` records each
    call's monotonic time. Past the end of the script the last
    entry repeats, so the run keeps cycling until stopped."""
    state = {"n": 0}

    async def _prepare(batch, region_hint=None, match_mode="BR", **kwargs):
        calls.append(time.monotonic())
        step = script[min(state["n"], len(script) - 1)]
        state["n"] += 1
        if step[0] == "fail":
            return _FakeHandle(ok=False, failure_reason=step[1])
        handle = _FakeHandle(ok=True)
        handle.match_deadline = kwargs.get("match_deadline")
        handle.script_step = step
        return handle

    return _prepare


def _make_fake_start(calls):
    """start_fn: builds a fake StackedMatch from the handle's script
    step, recording (match_id, start time)."""

    def _start(handle, match_id):
        _ok, duration, confirmed = handle.script_step
        calls.append((match_id, time.monotonic()))
        return _fake_stacked_match(
            match_id, handle.match_deadline, handle,
            duration=duration, confirmed=confirmed)

    return _start


def test_second_formation_starts_while_first_match_live():
    """The core of Step 21: the second attempt's prepare runs while
    the first match is still live — match_start m2 lands before
    match_end m1, and both matches report confirmed ends."""
    events = []
    stop = asyncio.Event()

    async def _main():
        async def _stopper():
            await asyncio.sleep(1.0)
            stop.set()

        stopper = asyncio.create_task(_stopper())
        result = await br_engine.run_stacked_squad(
            [{"ingame_id": 1}], max_live=2,
            on_event=events.append, stop_event=stop,
            prepare_fn=_make_fake_prepare(
                [("ok", 0.4, True)], []),
            start_fn=_make_fake_start([]))
        await stopper
        return result

    assert asyncio.run(_main()) is True
    kinds = [(e["type"], e.get("match_id")) for e in events]
    assert ("match_start", "m1") in kinds
    assert ("match_start", "m2") in kinds
    start2 = kinds.index(("match_start", "m2"))
    end1 = kinds.index(("match_end", "m1"))
    assert start2 < end1, "m2 must start before m1 ends (overlap)"
    ends = [e for e in events if e["type"] == "match_end"]
    assert len([e for e in ends if e["outcome"] == "confirmed_103"]) >= 2


def test_server_rejection_falls_back_to_sequential():
    """A second formation that fails at the assignment stage while
    a match is live emits [STACK-REJECTED] + [STACK-FALLBACK], and
    after the fallback no second match starts while one is live.
    (The stop is late enough for the post-failure 1.2s backoff to
    pass and the next sequential match to start.)"""
    events = []
    stop = asyncio.Event()

    async def _main():
        async def _stopper():
            await asyncio.sleep(2.5)
            stop.set()

        stopper = asyncio.create_task(_stopper())
        result = await br_engine.run_stacked_squad(
            [{"ingame_id": 1}], max_live=2,
            on_event=events.append, stop_event=stop,
            prepare_fn=_make_fake_prepare(
                [("ok", 0.4, True), ("fail", "assignment"),
                 ("ok", 0.4, True)], []),
            start_fn=_make_fake_start([]))
        await stopper
        return result

    assert asyncio.run(_main()) is True
    assert any(e["type"] == "rejected"
               and e.get("reason") == "assignment" for e in events)
    assert any(e["type"] == "fallback" for e in events)
    fb = next(i for i, e in enumerate(events) if e["type"] == "fallback")
    after = events[fb + 1:]
    starts = [i for i, e in enumerate(after) if e["type"] == "match_start"]
    ends = [i for i, e in enumerate(after) if e["type"] == "match_end"]
    # The live match (m1) must end before any new match starts.
    assert starts and ends and ends[0] < starts[0]


def test_three_consecutive_failed_attempts_stop_worker():
    """One rejected stacked attempt must not spin the loop: 3
    failed formations in a row stop the worker (prepare called
    exactly 3 times, run returns False). With nothing live, an
    assignment failure is NOT a stack rejection (no [STACK-REJECTED])."""
    events = []
    calls = []
    start = time.monotonic()
    result = asyncio.run(br_engine.run_stacked_squad(
        [{"ingame_id": 1}], max_live=2,
        on_event=events.append,
        prepare_fn=_make_fake_prepare([("fail", "assignment")], calls),
        start_fn=_make_fake_start([])))
    elapsed = time.monotonic() - start
    assert result is False
    assert len(calls) == 3
    assert elapsed < 10  # two 1.2s backoffs, not a spin
    assert not any(e["type"] == "match_start" for e in events)
    assert not any(e["type"] == "rejected" for e in events)


def test_stop_aborts_live_matches_as_unconfirmed():
    """Setting the stop event while matches are live aborts them
    and reports them as unconfirmed (never as a finish)."""
    events = []
    stop = asyncio.Event()

    async def _main():
        async def _stopper():
            await asyncio.sleep(0.2)
            stop.set()

        stopper = asyncio.create_task(_stopper())
        result = await br_engine.run_stacked_squad(
            [{"ingame_id": 1}], max_live=2,
            on_event=events.append, stop_event=stop,
            prepare_fn=_make_fake_prepare([("ok", 60.0, True)], []),
            start_fn=_make_fake_start([]))
        await stopper
        return result

    assert asyncio.run(_main()) is True
    ends = [e for e in events if e["type"] == "match_end"]
    assert len(ends) == 2  # both live matches aborted
    assert all(e["outcome"] == "unconfirmed" for e in ends)
    assert all(e["reason"] == "aborted" for e in ends)


def test_max_live_clamped_to_two():
    """max_live outside 1..10 clamps to 2: with max_live=0 the run
    still stacks a second match, and with max_live=99 it never
    holds more than 2 live at once."""
    for bad in (0, 99):
        events = []
        stop = asyncio.Event()

        async def _main():
            async def _stopper():
                await asyncio.sleep(0.8)
                stop.set()

            stopper = asyncio.create_task(_stopper())
            await br_engine.run_stacked_squad(
                [{"ingame_id": 1}], max_live=bad,
                on_event=events.append, stop_event=stop,
                prepare_fn=_make_fake_prepare([("ok", 0.4, True)], []),
                start_fn=_make_fake_start([]))
            await stopper

        asyncio.run(_main())
        live_counts = [e["live"] for e in events
                       if e["type"] == "match_start"]
        assert live_counts and max(live_counts) == 2


def test_classify_match_attempt_outcomes():
    """_classify_match_attempt: all-cmd103 reasons → confirmed_103
    (True) and LAST_SQUAD_OUTCOME follows it; missing reasons →
    unconfirmed (False). The sequential worker's exit-code source
    is unchanged by the Step 21 split."""
    old_outcome = br_engine.LAST_SQUAD_OUTCOME
    try:
        async def _main():
            tags = ["[M]", "[S1]", "[S2]", "[S3]"]
            deadline = br_engine.BrMatchEndDeadline(60)
            confirmed = br_engine.StackedMatch(
                "m1", tags, [],
                {"reasons": {t: "match_end_103" for t in tags},
                 "end_evidence": {}},
                [], deadline)
            outcome, result = br_engine._classify_match_attempt(
                confirmed, [None, None, None, None])
            assert (outcome, result) == ("confirmed_103", True)
            assert br_engine.LAST_SQUAD_OUTCOME == "confirmed_103"
            empty = br_engine.StackedMatch(
                "m2", tags, [],
                {"reasons": {}, "end_evidence": {}}, [], deadline)
            outcome2, result2 = br_engine._classify_match_attempt(
                empty, [None, None, None, None])
            assert (outcome2, result2) == ("unconfirmed", False)
            deadline.close()

        asyncio.run(_main())
    finally:
        br_engine.LAST_SQUAD_OUTCOME = old_outcome


# --- 4. Runner: env, per-match cap, flag-off = sequential --------

def test_br_worker_env_stack_flag():
    """The worker env carries GOODX_ZX_STACK explicitly ("1"/"0"),
    defaulting to off for old two-arg callers."""
    env = squad_runner.br_worker_env(True, True, True)
    assert env["GOODX_ZX_STACK"] == "1"
    assert env["GOODX_ZX_MAX"] == "1"
    assert squad_runner.br_worker_env(True, True, False)[
        "GOODX_ZX_STACK"] == "0"
    assert squad_runner.br_worker_env(True, True)[
        "GOODX_ZX_STACK"] == "0"


def test_stacked_cap_checked_per_match(usage_file, monkeypatch):
    """The stacked pipeline's cap check honours the MAX cap
    (10000): one more finished match at 9999 does not stop the
    run, at 10000 it does — and the check never raises."""
    os.environ["GOODX_ZX_MAX"] = "1"
    _write_usage(usage_file, 9999)
    assert squad_runner._stacked_cap_reached(zx_max=True) is False
    _write_usage(usage_file, 10000)
    assert squad_runner._stacked_cap_reached(zx_max=True) is True
    _write_usage(usage_file, 0)
    assert squad_runner._stacked_cap_reached() is False
    monkeypatch.setattr(
        safe_mode, "daily_limit_reached",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    assert squad_runner._stacked_cap_reached(zx_max=True) is False


def test_flag_off_means_sequential():
    """Flag off means purely sequential: the stacked pipeline is
    only entered when the resolved _zx_stack flag is on (and the
    flag resolves off without MAX — see section 1). The sequential
    STEP 3 loop below the branch is untouched."""
    src = inspect.getsource(squad_runner.execute_squad_pipeline)
    assert "if _zx_stack:" in src
    assert "_run_stacked_br_pipeline" in src
    assert safe_mode.zx_stack_active(None, False) is False
    assert safe_mode.zx_stack_active(False, True) is False


# --- 5. Web: validate, launch, Hub -------------------------------

def test_flask_validate_launch_zx_stack_flag():
    base = {"region": "BD", "guild_id": "3092262952", "mode": "BR"}
    # The tuple is 8 values: fast_mode -4, zx_pace -3, zx_max -2,
    # zx_stack -1.
    assert web_flask._validate_launch_request(dict(base))[-1] is None
    assert web_flask._validate_launch_request(
        dict(base, zx_stack=True))[-1] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_stack="true"))[-1] is True
    assert web_flask._validate_launch_request(
        dict(base, zx_stack=False))[-1] is False
    out = web_flask._validate_launch_request(
        dict(base, fast_mode=True, zx_pace=True, zx_max=True,
             zx_stack=True))
    assert out[-4:] == (True, True, True, True)


def test_fastapi_launch_request_zx_stack_flag():
    req = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR")
    assert req.zx_stack is None
    req2 = web_server.LaunchSquadRequest(
        region="BD", guild_id="3092262952", mode="BR",
        zx_max=True, zx_stack=True)
    assert req2.zx_stack is True
    assert web_server._validate_launch_request(req2)[-1] is True


@pytest.mark.parametrize("client", [FLASK, FASTAPI])
def test_launch_passes_zx_stack_to_pipeline(
        tmp_path, monkeypatch, client):
    """A launch with zx_max + zx_stack hands the flag to the
    pipeline and echoes zx_stack True; stacking without MAX echoes
    False (stacking needs MAX)."""
    _use_tmp_db(tmp_path, monkeypatch)
    monkeypatch.setattr(web_flask, "_ACTION_RATE_LIMITS", {})
    monkeypatch.setattr(web_server, "_ACTION_RATE_LIMITS", {})
    monkeypatch.setattr(
        safe_mode, "can_start",
        lambda fast_mode=None, zx_pace=None, zx_max=None: (True, "test"))
    captured = []

    def _fake_pipeline(task_id, fast_mode=None, zx_pace=None,
                       zx_max=None, zx_stack=None):
        captured.append((task_id, fast_mode, zx_pace, zx_max, zx_stack))

        async def _noop():
            return None

        return _noop()

    monkeypatch.setattr(squad_runner, "execute_squad_pipeline",
                        _fake_pipeline)
    user = db.create_user("st-cap", "password123", initial_tokens=5)
    headers = {"Authorization": f"Bearer {user['session_token']}"}
    r = client.post("/api/client/launch-squad",
                    json={"region": "BD", "guild_id": "3092262952",
                          "mode": "BR", "zx_max": True, "zx_stack": True},
                    headers=headers)
    assert r.status_code == 200, _body(r)
    assert len(captured) == 1
    assert captured[0][3] is True and captured[0][4] is True
    assert _body(r)["zx_stack"] is True
    r2 = client.post("/api/client/launch-squad",
                     json={"region": "BD", "guild_id": "3092262952",
                           "mode": "BR", "zx_stack": True},
                     headers=headers)
    assert r2.status_code == 200, _body(r2)
    assert _body(r2)["zx_stack"] is False


def test_hub_has_zx_stack_checkbox_and_badge():
    """The Hub has the ZX STACK checkbox, sends zx_stack on launch,
    and shows a ZX STACK badge on squad cards."""
    html = (Path(__file__).resolve().parent.parent
            / "static" / "index.html").read_text()
    assert 'id="squad-zx-stack"' in html
    assert "zx_stack" in html
    assert "ZX STACK" in html


# --- 21. Phone-found fix (2026-12-10 23:42): the stacked pipeline
# crashed at its first worker spawn with NameError: name '_zx_pace'
# is not defined. The spawn line used execute_squad_pipeline's
# locals (_zx_pace/_zx_max) instead of this function's own
# parameters (zx_pace/zx_max). The 23:41 phone run died on it before
# any match (1 Point refunded). This test drives the real pipeline
# with a fake worker that exits at once, so the spawn line must run
# cleanly three times (anti-spin stops the run after 3 worker
# lifetimes without a match). ---

class _FakeStackStdin:
    def __init__(self):
        self.written = []

    def write(self, data):
        self.written.append(data)

    async def drain(self):
        return None

    def close(self):
        return None


class _FakeStackStdout:
    async def readline(self):
        return b""  # EOF at once: worker exits without a match


class _FakeStackProc:
    def __init__(self):
        self.stdin = _FakeStackStdin()
        self.stdout = _FakeStackStdout()

    async def wait(self):
        return 0


def test_stacked_pipeline_spawns_worker_with_resolved_env(
        tmp_path, monkeypatch, usage_file):
    """Regression for the 23:42 phone crash: _run_stacked_br_pipeline
    must build the worker env from its own zx_pace/zx_max parameters
    (not the caller's _zx_* locals) and spawn the worker."""
    _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("stack-fix", "password123", initial_tokens=5)
    task = db.create_squad_task(user["id"], "BD", 3092262952,
                                "ANIMEHUN", "BR")
    task_id = task["id"]
    accounts = [
        {"uid": "85514879%d" % i, "name": "Goodx_T%d" % i,
         "password": "x"}
        for i in range(61, 65)
    ]

    async def _fake_auth(acc, tid, reasons, slot=0):
        return dict(acc)

    monkeypatch.setattr(squad_runner, "_auth_one_account", _fake_auth)
    spawned_envs = []

    async def _fake_spawn(*args, **kwargs):
        spawned_envs.append(kwargs.get("env") or {})
        return _FakeStackProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_spawn)
    deadline = time.time() + 3600
    # Must not raise NameError (the phone crash).
    asyncio.run(squad_runner._run_stacked_br_pipeline(
        task_id, "BD", 3092262952, "ANIMEHUN", deadline,
        fast_mode=False, zx_pace=False, zx_max=True, accounts=accounts))
    assert spawned_envs, "no stacked worker was spawned"
    assert spawned_envs[0].get("GOODX_ZX_MAX") == "1"
    assert spawned_envs[0].get("GOODX_ZX_STACK") == "1"
    assert spawned_envs[0].get("GOODX_ZX_PACE") == "0"
    final = db.get_squad_task(task_id)
    assert final["status"] == "failed"
    assert "3 times in a row" in (final.get("log_message") or "")
