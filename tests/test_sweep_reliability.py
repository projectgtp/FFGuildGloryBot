"""Reliability-sweep regression tests (2026-12-09).

One file, one purpose: every fix from the reliability sweep gets a
test here so a later change cannot silently re-open it. No live
network, no live server, no real accounts — all network/process
partners are faked or dummy-env only.
"""
import asyncio
import json
import os
import stat
from types import SimpleNamespace

import pytest

import app
import br_end_watch
import br_lifecycle
import cs_homer_lifecycle
import gojo_guild
import gojox_gen
import guest_generator
import safe_mode
import termux_runner
from br_lifecycle import BrSquadLifecycle


# ---------------------------------------------------------------- app.py

def test_match_profile_self_heals_when_rotation_entry_missing(tmp_path, monkeypatch):
    """match_profile()/match_reported_ip() used to raise KeyError when
    the rotation file had no entry for the account (deleted/reset
    between calls). They now resolve the identity first."""
    monkeypatch.setattr(app, "DEVICE_ROTATION_FILE", tmp_path / "device_rotation.json")
    rec = {"uid": "123456789", "name": "TestBot"}
    profile = app.match_profile(rec)
    assert profile in app.PROFILES.values()
    ip = app.match_reported_ip(rec)
    assert isinstance(ip, str) and ip.count(".") == 3
    # Stable: a second resolution returns the same identity.
    assert app.match_device(rec) == app.match_device(rec)
    assert app.match_profile(rec) == profile
    assert app.match_reported_ip(rec) == ip


def test_save_rotation_atomic_no_tmp_leftovers(tmp_path, monkeypatch):
    """_save_rotation writes a unique tmp + fsync + replace; no .tmp
    file may be left behind, and the file must stay valid JSON."""
    monkeypatch.setattr(app, "DEVICE_ROTATION_FILE", tmp_path / "device_rotation.json")
    app._save_rotation({"k": {"device_id": "Google|x"}})
    app._save_rotation({"k": {"device_id": "Google|y"}})
    assert json.loads((tmp_path / "device_rotation.json").read_text())["k"]["device_id"] == "Google|y"
    assert list(tmp_path.glob("*.tmp")) == []


def test_select_accounts_eof_returns_empty(monkeypatch):
    """A closed stdin must end the prompt cleanly, not crash the menu."""
    monkeypatch.setattr(app, "_load_saved_accounts",
                        lambda preserve_slots=False: [{"uid": "1", "region": "IND"}])
    monkeypatch.setattr("builtins.input", lambda *a, **k: (_ for _ in ()).throw(EOFError()))
    assert app.select_accounts() == []


def test_start_matches_eof_returns_cleanly(monkeypatch):
    monkeypatch.setattr(app, "_load_saved_accounts",
                        lambda preserve_slots=False: [
                            {"uid": str(i), "region": "IND"} for i in range(1, 5)])
    monkeypatch.setattr("builtins.input", lambda *a, **k: (_ for _ in ()).throw(EOFError()))
    assert asyncio.run(app.start_matches()) is None


def test_parallel_squad_attempt_cap(monkeypatch):
    """A worker failing instantly used to retry every 5s forever. The
    per-round attempt cap now stops the squad as 'skipped'."""
    monkeypatch.setattr(app, "MAX_ATTEMPTS_PER_ROUND", 3)
    monkeypatch.setattr(app, "FAILED_RETRY_DELAY", 0)
    calls = []

    async def fake_login(rec, **kw):
        return {
            "uid": rec["uid"], "account_id": int(rec["uid"]) + 1000,
            "open_id": "oid" + rec["uid"], "access_token": "tok",
            "token": "tok", "server_time": 0,
            "aes_ak": b"\x00" * 16, "iv_i": b"\x00" * 16,
            "functional_addrs": "1.2.3.4:1", "region": "IND",
            "nickname": "Bot", "clan_id": 0, "clan_compiled_data": "",
            "client_version": "", "release_version": "", "server_url": "",
        }

    async def fake_launch(data, match_mode=None, squad_no=None):
        calls.append(1)
        return 1

    monkeypatch.setattr(app, "login", fake_login)
    monkeypatch.setattr(app, "launch_worker", fake_launch)
    squad = [{"uid": "111", "region": "IND"}, {"uid": "222", "region": "IND"}]
    outcome = asyncio.run(app._run_parallel_squad(1, squad, 1, "BR_RANK", app._SquadReservations()))
    assert outcome == "skipped"
    assert len(calls) == 3


def test_launch_worker_timeout_kills_wedged_worker(tmp_path, monkeypatch):
    """A worker that never exits used to hang launch_worker() forever.
    It is now killed after WORKER_WAIT_TIMEOUT_SECONDS and the
    failure propagates as a normal error."""
    script = tmp_path / "_sweep_sleepy_worker.py"
    script.write_text("import sys, time\nsys.stdin.read()\ntime.sleep(60)\n")
    monkeypatch.setattr(app, "WORKER_FILE", script.name)
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "WORKER_WAIT_TIMEOUT_SECONDS", 0.5)
    data = [{"uid": "1", "account_id": 1, "open_id": "", "access_token": "",
             "token": "t", "server_time": 0, "aes_ak": "00", "iv_i": "00",
             "functional_addrs": "", "region": "IND", "nickname": "B",
             "clan_id": 0, "clan_compiled_data": "", "client_version": "",
             "release_version": "", "server_url": ""}]
    with pytest.raises(RuntimeError, match="timed out"):
        asyncio.run(app.launch_worker(data, squad_no=None))


# ------------------------------------------------------- br_lifecycle.py

def test_squad_lifecycle_ignores_unknown_account_ids():
    """seen/dead_107/revived/ended used to raise KeyError for an id
    outside the expected set, killing the worker loop."""
    life = BrSquadLifecycle([11, 22])
    life.seen(999, 0.0)
    life.dead_107(999, 0.0)
    assert life.revived(999, 0.0) is False
    life.ended(999, "match_end_103", 0.0)
    assert life.should_close(0.0) is False


# ------------------------------------------------------- br_end_watch.py

def test_end_watch_summary_tolerates_bad_counters():
    """summary() used to raise inside int() on a non-numeric counter
    value, crashing the worker loop it was logging from."""
    watch = br_end_watch.BrEndWatch(0.0)
    life = SimpleNamespace(join_identity=None, echo_identity=None,
                           inactive_107=False, knocked=False)
    squad = SimpleNamespace(members={1: {"dead": False, "ended": None}})
    text = watch.summary(10.0, tag="[M]", phase="ready_to_send_thunder",
                         startup_sent=True, seen_match_state=True, life=life,
                         squad_lifecycle=squad,
                         udp_counts={"received": "not-a-number", "wrong_source": None})
    assert "rx=0" in text


# --------------------------------------------------- cs_homer_lifecycle.py

def test_cs_observe_frame_tolerates_bad_phase(monkeypatch):
    """A malformed 1901 frame used to raise out of get_match_phase()
    into the worker loop."""
    life = cs_homer_lifecycle.CSHomerLife(SimpleNamespace(state=SimpleNamespace()))
    monkeypatch.setattr(cs_homer_lifecycle.ff_udp, "get_match_phase",
                        lambda body: (_ for _ in ()).throw(ValueError("bad frame")))
    life.observe_frame(1901, b"\x00\x01", 1.0)  # must not raise
    assert life.phase_marker is None


def test_cs_observe_frame_tolerates_broken_session():
    """A half-torn session (snapshot raises) must not kill the loop."""
    session = SimpleNamespace(state=SimpleNamespace(snapshot=lambda: (_ for _ in ()).throw(RuntimeError("torn"))))
    life = cs_homer_lifecycle.CSHomerLife(session)
    life.observe_frame(107, b"\x08\x01", 1.0)  # must not raise


def test_cs_allows_tolerates_partial_snapshot():
    """allows() used to raise AttributeError on a snapshot without
    the expected fields. Unreadable state means 'not ready'."""
    life = cs_homer_lifecycle.CSHomerLife(SimpleNamespace(own_fields={"slot": 1}))
    assert life.allows(SimpleNamespace(), 1.0) is False
    assert life.gate == "error"


# ------------------------------------------------------------ safe_mode.py

@pytest.fixture()
def _safe_mode_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_mode, "ROOT", tmp_path)
    monkeypatch.setattr(safe_mode, "USAGE_FILE", tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "LIMITS_FILE", tmp_path / "safe_mode.json")
    return tmp_path


def test_safe_mode_usage_sanitizes_corrupt_values(_safe_mode_tmp):
    """A corrupt counter (e.g. 'matches_finished': 'abc') used to
    raise ValueError out of record_login_failure() and crash the
    caller. Corrupt values are now coerced/dropped on load."""
    (safe_mode.USAGE_FILE).write_text(json.dumps({
        "date": safe_mode._date.today().isoformat(),
        "matches_finished": "abc",
        "login_failures": {"u1": "xyz", "u2": 2},
        "banned": {"u3": 5},
    }))
    rec = safe_mode.record_login_failure("u1")
    assert rec["failures"] == 1
    assert safe_mode.matches_today() == 0
    usage = safe_mode._load_usage()
    assert usage["login_failures"] == {"u1": 1, "u2": 2}
    assert usage["banned"] == {"u3": "5"}


def test_safe_mode_writes_are_atomic_and_private(_safe_mode_tmp):
    safe_mode.record_match_finished(2)
    assert safe_mode.matches_today() == 2
    assert list(_safe_mode_tmp.glob("*.tmp")) == []
    mode = stat.S_IMODE(os.stat(safe_mode.USAGE_FILE).st_mode)
    assert mode == 0o600


def test_safe_mode_set_limits_round_trip(_safe_mode_tmp):
    out = safe_mode.set_limits(max_matches_per_day=5)
    assert out["max_matches_per_day"] == 5
    assert safe_mode.load_limits()["max_matches_per_day"] == 5
    with pytest.raises(ValueError):
        safe_mode.set_limits(max_matches_per_day=-1)


# ----------------------------------------------------------- gojo_guild.py

def test_set_guild_atomic_no_tmp_leftovers(tmp_path, monkeypatch):
    """set_guild used a fixed '.json.tmp' name two writers could
    clobber; it now writes a unique tmp + fsync + replace."""
    monkeypatch.setattr(gojo_guild, "GUILD_FILE", tmp_path / "guild.json")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    gojo_guild.set_guild("123456789")
    assert json.loads((tmp_path / "guild.json").read_text()) == {"guild": "123456789"}
    assert gojo_guild.get_guild() == "123456789"
    assert list(tmp_path.glob("*.tmp")) == []


# ------------------------------------------------------------ gojox_gen.py

def test_first_varint_tolerates_truncated_input():
    """_first_varint read past the end of a truncated server reply
    and raised IndexError. Malformed input now returns None."""
    assert gojox_gen._first_varint(b"\x08\x80", 1) is None
    assert gojox_gen._first_varint(b"\x08", 1) is None
    assert gojox_gen._first_varint(b"", 1) is None
    assert gojox_gen._first_varint(bytes([0x08, 0x2A]), 1) == 42
    assert gojox_gen._first_varint(bytes([0x10, 0x07, 0x08, 0x2A]), 1) == 42


def test_generate_squad_failure_cap(monkeypatch):
    """generate_squad() used to loop `while len(accounts) < count`
    forever on persistent failure. After MAX_FAILED_SLOT_ROUNDS
    failed rounds it now raises so the pipeline fails cleanly."""
    async def _never_generate(*a, **k):
        return None

    async def _no_sleep(*a, **k):
        return None

    monkeypatch.setattr(gojox_gen, "generate_one", _never_generate)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(gojox_gen, "MAX_FAILED_SLOT_ROUNDS", 2)
    for name in ("REGION", "LANG", "JSON_FILE", "TXT_FILE", "LOGIN_HOST",
                 "MAJOR_LOGIN_URL", "BIO_URL", "DEFAULT_CLIENT_URL"):
        monkeypatch.setattr(gojox_gen, name, getattr(gojox_gen, name))
    with pytest.raises(RuntimeError, match="giving up instead of retrying forever"):
        asyncio.run(gojox_gen.generate_squad(region="IND", count=4))


def test_save_safe_appends_from_two_calls(tmp_path, monkeypatch):
    """_save_safe() load-append-save used to race across processes
    (last writer lost the other's account). Two sequential saves
    must both persist; the cross-process lock must not deadlock a
    single-process run."""
    monkeypatch.setenv("GOJO_STORAGE_KEY", "00" * 32)
    monkeypatch.setattr(gojox_gen, "DIR_PATH", str(tmp_path))
    monkeypatch.setattr(gojox_gen, "JSON_FILE", str(tmp_path / "account_ind.json"))

    async def _run():
        await gojox_gen._save_safe({"uid": "1"})
        await gojox_gen._save_safe({"uid": "2"})

    asyncio.run(_run())
    import gojo_storage
    saved = gojo_storage.load_json_file(tmp_path / "account_ind.json", default=[])
    assert [a["uid"] for a in saved] == ["1", "2"]
    assert list(tmp_path.glob("*.tmp")) == []


# --------------------------------------------------------- guest_generator.py

def test_device_pool_get_never_divides_by_zero(monkeypatch):
    """DevicePool.get() used to raise ZeroDivisionError on an empty
    pool. It now re-initialises the pool instead."""
    monkeypatch.setattr(guest_generator.DevicePool, "_devices", [])
    dev = guest_generator.DevicePool.get()
    assert dev["model"]
    assert len(guest_generator.DevicePool._devices) == 32


# --------------------------------------------------------- termux_runner.py

def test_safe_glory_refresh_never_raises(monkeypatch):
    """A background glory refresh that raised used to surface as an
    unretrieved task exception. _safe_glory_refresh swallows it."""
    class _BadLive:
        async def refresh(self, guild_id):
            raise RuntimeError("boom")

    monkeypatch.setattr(termux_runner, "glory_live", _BadLive())
    asyncio.run(termux_runner._safe_glory_refresh("3092262952"))


def test_scheduled_glory_refresh_is_reaped(monkeypatch):
    """Scheduled refresh tasks are tracked and discarded on done,
    not left dangling."""
    class _GoodLive:
        async def refresh(self, guild_id):
            return None

    monkeypatch.setattr(termux_runner, "glory_live", _GoodLive())

    async def _run():
        termux_runner._schedule_glory_refresh("3092262952")
        assert len(termux_runner._refresh_tasks) == 1
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert len(termux_runner._refresh_tasks) == 0

    asyncio.run(_run())
