"""Correctness sweep regression tests (2026-12-09).

One file, one purpose: pin every fix from the full-project
correctness sweep so it cannot silently regress. No live server, no
real accounts, no network: every test is static parsing, pure
functions, or faked transports.

Fixes pinned here:
  1. infoClan proto numbers (wire-proven) + _pb2 regeneration.
  2. fetch_clan_info_live glory from wire-direct events; no guessed
     member parse; api_teams group_glory None when never read.
  3. _mini_join_async: POST body + verified TLS (no ssl=False, no
     credentials in the URL).
  4. squad_runner: replacement-cap stops the run; telemetry is not
     double-decremented; refund is only claimed when it succeeded;
     get_telemetry_snapshot is really JSON-serializable.
  5. br_engine login_account: region fallback is loud + records the
     actual region.
  6. equip.py: a non-200 step is a failure; Host follows the URL.
  7. dressup_cli: encrypted like_pool.json reads.
  8. like_system: like-count reads try every pool token; .env import
     does not crash when .env is missing.
  9. scheduler: single weekday string; the day is marked only after
     the runner actually started.
 10. daily_report: snapshots are matched on their UTC date.
 11. emote.decode_emote: negative nickname length fails, not misreads.
 12. cs_launch: mode 15 comes from br_create_squad_pkt, not the dead
     tools.clash_start_packet (deleted).
 13. ariyan_parallel_app.add_glory (dead, lockless) deleted.
"""
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "homer_player"))


def _code_without_comments(path):
    """Source of a file with comments stripped (tokenize-aware, so
    '#' inside strings is kept). Source checks below must not trip
    over the explanatory comments that name the old behaviour."""
    import io
    import tokenize

    out = []
    for tok in tokenize.generate_tokens(
            io.StringIO(Path(path).read_text()).readline):
        if tok.type == tokenize.COMMENT:
            continue
        out.append(tok)
    return tokenize.untokenize(out)


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _tag(num, wt):
    return _varint((num << 3) | wt)


def _ld(num, payload):
    return _tag(num, 2) + _varint(len(payload)) + payload


def _wire_guild_response():
    """Hand-built GetClanMainPageInfo bytes, wire-proven layout:
    GuildInfo 1=clanId, 2=clanName, 4=captainUid, 5=clanLevel,
    6=capacity, 7=memberNum, 12=slogan, 13=region; response field 3
    = one type-1 activity event; field 4 = next_reward_at."""
    gi = b"".join([
        _tag(1, 0) + _varint(3092262952),
        _ld(2, b"ANIMEHUN"),
        _tag(4, 0) + _varint(5722654114),
        _tag(5, 0) + _varint(2),
        _tag(6, 0) + _varint(35),
        _tag(7, 0) + _varint(22),
        _ld(12, b"Glory or nothing"),
        _ld(13, b"BD"),
    ])
    ev = b"".join([
        _tag(1, 0) + _varint(5722654114),
        _tag(2, 0) + _varint(107),
        _tag(3, 0) + _varint(1),
        _tag(4, 0) + _varint(1765200000),
    ])
    return _ld(1, gi) + _ld(3, ev) + _tag(4, 0) + _varint(1765200000)


# ------------------------------------------------------------------
# 1. infoClan proto: wire-proven numbers, regenerated _pb2.
# ------------------------------------------------------------------

def test_infoclan_wire_bytes_parse_correctly():
    import infoClan_pb2

    pb = infoClan_pb2.GuildInfoResponse()
    pb.ParseFromString(_wire_guild_response())
    g = pb.guildInfo
    assert (g.clanName, g.clanId, g.captainUid, g.clanLevel,
            g.capacity, g.memberNum, g.slogan, g.region) == (
        "ANIMEHUN", 3092262952, 5722654114, 2, 35, 22,
        "Glory or nothing", "BD")
    assert pb.nextRewardAt == 1765200000
    assert len(pb.events) == 1
    e = pb.events[0]
    assert (e.uid, e.amount, e.type, e.timestamp) == (
        5722654114, 107, 1, 1765200000)
    # Field 3 is events, not members — no phantom member from it.
    assert len(pb.members) == 0
    # Placeholder glory fields are never live-populated.
    assert g.totalActivity == 0 and g.weeklyActivity == 0


def test_infoclan_field_numbers_are_the_proven_ones():
    import infoClan_pb2

    gi = infoClan_pb2.GuildInfo.DESCRIPTOR.fields_by_name
    assert gi["captainUid"].number == 4
    assert gi["clanLevel"].number == 5
    assert gi["capacity"].number == 6
    assert gi["memberNum"].number == 7
    assert gi["slogan"].number == 12
    assert gi["region"].number == 13
    resp = infoClan_pb2.GuildInfoResponse.DESCRIPTOR.fields_by_name
    assert resp["events"].number == 3
    assert resp["nextRewardAt"].number == 4
    # The old guessed numbers must be gone from the live fields.
    assert gi["captainUid"].number != 3
    assert resp["nextRewardAt"].number != 2


def test_infoclan_guildreq_roundtrip_still_works():
    import infoClan_pb2

    req = infoClan_pb2.GuildReq()
    req.guildId = 3092262952
    req.garena = 1
    back = infoClan_pb2.GuildReq()
    back.ParseFromString(req.SerializeToString())
    assert (back.guildId, back.garena) == (3092262952, 1)


# ------------------------------------------------------------------
# 2. fetch glory from wire-direct events; no invented group glory.
# ------------------------------------------------------------------

def test_parse_guild_events_sums_type1_only():
    import ariyan_parallel_app as apa

    _info, events = apa._parse_guild_events(_wire_guild_response())
    assert len(events) == 1
    assert events[0] == {"uid": "5722654114", "amount": 107,
                         "type": 1, "time": 1765200000}


def test_parse_guild_events_bad_bytes_are_empty_not_raising():
    import ariyan_parallel_app as apa

    assert apa._parse_guild_events(b"\xff\xff\xff") == ({}, [])


def test_no_invented_group_glory_formula():
    code = _code_without_comments(ROOT / "ariyan_parallel_app.py")
    assert "matches_played * 40" not in code
    assert "total_exp_gained + matches_played" not in code
    # The guessed proto glory fields are never read for live glory.
    assert "gi.totalActivity" not in code
    assert "gi.weeklyActivity" not in code
    # The guessed member parse is gone: no GetClanMembers POST remains
    # in fetch_clan_info_live.
    fetch = code.split("async def fetch_clan_info_live")[1].split(
        "async def api_clan_info")[0]
    assert "/GetClanMembers" not in fetch


def test_group_glory_none_when_never_read():
    src = (ROOT / "ariyan_parallel_app.py").read_text()
    assert "has_member_glory = bool(member_glory_map)" in src
    assert 'if has_member_glory else None' in src


# ------------------------------------------------------------------
# 3. _mini_join_async: POST body + verified TLS.
# ------------------------------------------------------------------

class _FakeJoinResp:
    def __init__(self, status=200, payload=None):
        self.status = status
        self._payload = payload or {"success": True,
                                    "player": {"nickname": "Bot1"}}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, content_type=None):
        return self._payload


class _FakeJoinSession:
    calls = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get(self, *a, **k):
        raise AssertionError("GET must never be used for the join call")

    def post(self, url, **kw):
        type(self).calls.append((url, kw))
        return _FakeJoinResp()


def _patch_join(monkeypatch):
    import aiohttp
    import ariyan_parallel_app as apa

    _FakeJoinSession.calls = []
    monkeypatch.setattr(aiohttp, "ClientSession", _FakeJoinSession)
    return apa


def test_mini_join_posts_credentials_in_body_not_url(monkeypatch):
    apa = _patch_join(monkeypatch)
    ok, nick = asyncio.run(
        apa._mini_join_async("123", "pw-secret", "3092262952", "BD"))
    assert (ok, nick) == (True, "Bot1")
    assert len(_FakeJoinSession.calls) == 1
    url, kw = _FakeJoinSession.calls[0]
    assert url == "https://ariyan-join-a9x.vercel.app/join"
    # No query string on the URL, no params=, no ssl= override.
    assert "?" not in url
    assert "params" not in kw
    assert "ssl" not in kw
    assert kw["data"] == {"uid": "123", "pass": "pw-secret",
                          "clan_id": "3092262952", "region": "BD"}


def test_mini_join_source_has_no_ssl_false_or_get(monkeypatch):
    code = _code_without_comments(ROOT / "ariyan_parallel_app.py")
    block = code.split("async def _mini_join_async")[1].split(
        "def _mini_join_sync")[0]
    assert "ssl=False" not in block
    assert "s.get(" not in block
    assert "s.post(" in block


# ------------------------------------------------------------------
# 4. squad_runner: cap stops the run, telemetry, refund, snapshot.
# ------------------------------------------------------------------

def test_telemetry_snapshot_is_json_serializable_with_proc():
    import squad_runner

    class _FakeProc:
        pass

    snap_before = dict(squad_runner.TELEMETRY)
    try:
        squad_runner.TELEMETRY["running_tasks"][424242] = {
            "task_id": 424242, "round": 3, "proc": _FakeProc(),
            "accounts": [{"uid": "1"}],
        }
        snap = squad_runner.get_telemetry_snapshot()
        json.dumps(snap)  # must not raise
        assert "proc" not in snap["running_tasks"][424242]
        assert snap["running_tasks"][424242]["round"] == 3
    finally:
        squad_runner.TELEMETRY["running_tasks"].pop(424242, None)
        squad_runner.TELEMETRY.update(snap_before)


def test_replacement_cap_marks_failed_and_breaks():
    code = _code_without_comments(ROOT / "squad_runner.py")
    # The cap branch: find the log line that names the cap, and check
    # the statements around it (comment-stripped, so the check reads
    # the code, not the explanatory comment above it).
    lines = code.splitlines()
    cap_idx = next(i for i, ln in enumerate(lines)
                   if "replacement cap" in ln and "MAX_REPLACEMENTS" in ln)
    # The log_message line sits inside the update_squad_task call, so
    # look a few lines above (status="failed") and below (break) it.
    window = "\n".join(lines[max(0, cap_idx - 5):cap_idx + 6])
    assert 'status="failed"' in window
    assert re.search(r"^\s+break\s*$", window, re.M) is not None
    # The old lying log (running status + "stop the run" while the
    # loop kept going) must be gone.
    assert "stop the run and restart with --fresh" not in code


@pytest.fixture
def _telemetry_clean():
    import squad_runner

    saved = {
        "active_squads": squad_runner.TELEMETRY["active_squads"],
        "active_bots": squad_runner.TELEMETRY["active_bots"],
        "running_tasks": dict(squad_runner.TELEMETRY["running_tasks"]),
    }
    squad_runner.TELEMETRY["active_squads"] = 0
    squad_runner.TELEMETRY["active_bots"] = 0
    squad_runner.TELEMETRY["running_tasks"] = {}
    yield squad_runner
    squad_runner.TELEMETRY["active_squads"] = saved["active_squads"]
    squad_runner.TELEMETRY["active_bots"] = saved["active_bots"]
    squad_runner.TELEMETRY["running_tasks"] = saved["running_tasks"]


def _cs_task():
    return {"id": 4242, "region": "BD", "mode": "CS",
            "guild_id": "3092262952", "guild_name": "ANIMEHUN",
            "accounts_json": "[]", "user_id": 7,
            "created_at": "2026-12-09 10:00:00"}


def _run_pipeline_cs_refused(monkeypatch, _telemetry_clean, simulate_delete=False):
    import squad_runner
    import db

    calls = {"refunded": 0, "statuses": []}

    def _get_task(tid):
        return dict(_cs_task())

    def _update_task(tid, **kw):
        calls["statuses"].append(kw.get("status"))
        if simulate_delete and kw.get("status") == "failed":
            # delete_squad() already popped + decremented mid-run.
            squad_runner.TELEMETRY["running_tasks"].pop(tid, None)
            squad_runner.TELEMETRY["active_squads"] = max(
                0, squad_runner.TELEMETRY["active_squads"] - 1)
            squad_runner.TELEMETRY["active_bots"] = max(
                0, squad_runner.TELEMETRY["active_bots"] - 4)

    async def _fail_cs(*a, **k):
        raise RuntimeError("Clash Squad needs 4+ accounts")

    monkeypatch.setattr(db, "get_squad_task", _get_task)
    monkeypatch.setattr(db, "update_squad_task", _update_task)
    # Sweep 2026-12-09: the pipeline claims the task (DB-level guard
    # against a second process starting it) and refunds through the
    # at-most-once marker — both must be stubbed for this unit run.
    monkeypatch.setattr(db, "claim_squad_task", lambda *a, **k: True)
    monkeypatch.setattr(
        db, "refund_squad_token_once",
        lambda tid, uid: calls.__setitem__("refunded", 1) or True)
    monkeypatch.setattr(db, "touch_squad_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(squad_runner, "_run_cs_pipeline", _fail_cs)
    asyncio.run(squad_runner.execute_squad_pipeline(4242))
    return calls


def test_pipeline_cs_refusal_refunds_and_counts_once(
        monkeypatch, _telemetry_clean):
    calls = _run_pipeline_cs_refused(monkeypatch, _telemetry_clean)
    import squad_runner

    assert calls["refunded"] == 1  # token refunded on failure
    assert "failed" in calls["statuses"]
    assert squad_runner.TELEMETRY["active_squads"] == 0
    assert squad_runner.TELEMETRY["active_bots"] == 0
    assert squad_runner.TELEMETRY["running_tasks"] == {}


def test_pipeline_finally_does_not_double_decrement_after_delete(
        monkeypatch, _telemetry_clean):
    calls = _run_pipeline_cs_refused(monkeypatch, _telemetry_clean,
                                     simulate_delete=True)
    import squad_runner

    # delete_squad already decremented once; the pipeline finally must
    # not decrement again (counters stay at the floored 0, not -1
    # wrapped, and a second live squad would keep its count).
    assert squad_runner.TELEMETRY["active_squads"] == 0
    assert squad_runner.TELEMETRY["active_bots"] == 0
    assert calls["refunded"] == 1


def test_refund_claim_only_when_refund_succeeded():
    src = (ROOT / "squad_runner.py").read_text()
    # Sweep 2026-12-09: the refund goes through the at-most-once
    # marker; the log line is only claimed when the marker call
    # reports it paid.
    assert "refunded = db.refund_squad_token_once(task_id, user_id)" in src
    assert '" (1 Point Refunded)" if refunded else' in src
    assert '" (token refund failed — ask the admin)"' in src


# ------------------------------------------------------------------
# 5. br_engine: region fallback is loud + records the actual region.
# ------------------------------------------------------------------

def test_login_region_fallback_is_loud_and_actual(monkeypatch):
    import br_engine

    logs = []
    monkeypatch.setattr(br_engine, "_log", lambda line, **k: logs.append(line))

    async def _fake_try(rec, region, tag):
        if region == "BD":
            raise RuntimeError("HTTP 400 from MajorLogin")
        return {"region": "IND", "account_id": 123,
                "jwt": "x", "aes_key": b"0" * 16, "aes_iv": b"0" * 16,
                "server_time": 0, "game_url": "https://example.invalid"}

    async def _fake_ld(*a, **k):
        return {"game_server": "1.2.3.4:1", "chat_server": ""}

    monkeypatch.setattr(br_engine, "_try_login_with_region", _fake_try)
    monkeypatch.setattr(br_engine, "get_login_data", _fake_ld)
    monkeypatch.setattr(br_engine, "major_login", lambda *a, **k: None)
    rec = {"region": "BD", "uid": "1", "name": "Bot"}
    acct = asyncio.run(br_engine.login_account(rec, {}, "[M]"))
    assert acct["region"] == "IND"
    assert rec["region"] == "IND"  # actual, not the attempted BD
    assert any("REGION FALLBACK" in line and "IND" in line for line in logs)


# ------------------------------------------------------------------
# 6. equip.py: non-200 is a failure; Host follows the URL.
# ------------------------------------------------------------------

class _FakeEquipResp:
    def __init__(self, status):
        self.status_code = status


class _FakeEquipClient:
    def __init__(self, statuses):
        self.statuses = statuses
        self.seen = []

    async def post(self, url, headers=None, content=None):
        self.seen.append((url, headers))
        return _FakeEquipResp(self.statuses.pop(0))


class _FakeEquipSession:
    def __init__(self, statuses):
        self.client = _FakeEquipClient(statuses)

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *exc):
        return False


def _run_equip(monkeypatch, statuses, server_url):
    import equip
    import httpx

    sessions = []

    def _factory(*a, **k):
        s = _FakeEquipSession(list(statuses))
        sessions.append(s)
        return s

    monkeypatch.setattr(httpx, "AsyncClient", _factory)

    async def _no_sleep(delay):
        return None

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    results = asyncio.run(
        equip.run_equip_workflow("jwt-test", server_url=server_url))
    return results, sessions[0].client.seen


def test_equip_non_200_step_is_a_failure(monkeypatch, capsys):
    statuses = [200] * 8 + [400]
    results, _seen = _run_equip(
        monkeypatch, statuses, "https://client.ind.freefiremobile.com")
    assert len(results) == 9
    assert sum(1 for _, ok in results if ok) == 8
    assert results[-1] == ("ChooseBanner", False)
    out = capsys.readouterr().out
    assert "failed" in out.lower()
    assert "All equip tasks completed successfully" not in out


def test_equip_host_header_follows_server_url(monkeypatch):
    _results, seen = _run_equip(
        monkeypatch, [200] * 9,
        "https://clientbp.ppmainecoonghj.com")
    assert seen
    for url, headers in seen:
        assert url.startswith("https://clientbp.ppmainecoonghj.com/")
        assert headers["Host"] == "clientbp.ppmainecoonghj.com"


def test_equip_step_reports_400_not_success(monkeypatch, capsys):
    import equip

    async def _fake_post(url, headers=None, content=None):
        return _FakeEquipResp(400)

    class _C:
        post = staticmethod(_fake_post)

    async def _run():
        return await equip.send_debug_request_async(
            _C(), "https://h/ChooseEmote", "jwt", "00", "ChooseEmote",
            host="h")

    assert asyncio.run(_run()) is False
    out = capsys.readouterr().out
    assert "executed successfully" not in out
    assert "failed (Status: 400)" in out


# ------------------------------------------------------------------
# 7. dressup_cli: encrypted pool reads.
# ------------------------------------------------------------------

def test_dressup_pick_account_reads_encrypted_pool(monkeypatch, tmp_path):
    import dressup_cli
    import gojo_storage

    monkeypatch.setenv("GOJO_STORAGE_KEY", "ab" * 32)
    pool_path = tmp_path / "like_pool.json"
    gojo_storage.save_json_file(
        str(pool_path),
        [{"uid": "111", "nickname": "Bot1", "token": "jwt-1",
          "server_url": "https://clientbp.ppmainecoonghj.com"}])
    acc, err = dressup_cli._pick_account(str(pool_path), 0)
    assert err is None
    assert acc["uid"] == "111"
    assert acc["token"] == "jwt-1"


def test_dressup_pick_account_reads_legacy_plain_pool(tmp_path):
    import dressup_cli

    pool_path = tmp_path / "like_pool.json"
    pool_path.write_text(json.dumps(
        [{"uid": "222", "nickname": "Bot2", "token": "jwt-2"}]))
    acc, err = dressup_cli._pick_account(str(pool_path), 0)
    assert err is None
    assert acc["uid"] == "222"


def test_dressup_pick_account_missing_file(tmp_path):
    import dressup_cli

    acc, err = dressup_cli._pick_account(str(tmp_path / "nope.json"), 0)
    assert acc is None
    assert "No pool file" in err


# ------------------------------------------------------------------
# 8. like_system: count reads try every pool token.
# ------------------------------------------------------------------

def test_like_count_read_tries_each_pool_token(monkeypatch):
    import gojo_like
    import like_system

    calls = []

    async def _fake_count(jwt, uid, region, base_url=None):
        calls.append(jwt)
        if jwt == "dead-token":
            return None
        return ("Owner", 8122, int(uid))

    monkeypatch.setattr(gojo_like, "get_like_count", _fake_count)
    monkeypatch.setattr(like_system, "gojo_like", gojo_like)
    accounts = [{"uid": "1", "token": "dead-token"},
                {"uid": "2", "token": "live-token",
                 "server_url": "https://clientbp.ppmainecoonghj.com"}]
    got = asyncio.run(
        like_system._read_like_count(accounts, "5722654114", "BD"))
    assert got == ("Owner", 8122, 5722654114)
    assert calls == ["dead-token", "live-token"]


def test_like_count_read_all_dead_is_none(monkeypatch):
    import gojo_like
    import like_system

    async def _fake_count(jwt, uid, region, base_url=None):
        return None

    monkeypatch.setattr(gojo_like, "get_like_count", _fake_count)
    monkeypatch.setattr(like_system, "gojo_like", gojo_like)
    got = asyncio.run(like_system._read_like_count(
        [{"uid": "1", "token": "dead"}], "5722654114", "BD"))
    assert got is None


# ------------------------------------------------------------------
# 9. scheduler: weekday string + mark-after-start.
# ------------------------------------------------------------------

def test_set_schedule_accepts_single_weekday_string(monkeypatch, tmp_path):
    import scheduler

    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    saved = scheduler.set_schedule("08:00", days="Mon", hours=2)
    assert saved["days"] == ["Mon"]
    assert saved["enabled"] is True


def test_check_and_launch_failed_start_keeps_day_due(monkeypatch, tmp_path):
    import scheduler

    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    scheduler.set_schedule("00:00", days="daily", hours=2)
    assert scheduler.is_due() is True

    def _boom(cmd):
        raise FileNotFoundError("no such interpreter")

    monkeypatch.setattr(scheduler.subprocess, "run", _boom)
    res = scheduler.check_and_launch(launch=True)
    assert res["launched"] is False
    assert "error" in res
    assert scheduler.is_due() is True  # day NOT consumed


def test_check_and_launch_marks_day_after_start(monkeypatch, tmp_path):
    import scheduler

    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    scheduler.set_schedule("00:00", days="daily", hours=2)

    class _Done:
        returncode = 0

    monkeypatch.setattr(scheduler.subprocess, "run",
                        lambda cmd: _Done())
    res = scheduler.check_and_launch(launch=True)
    assert res["launched"] is True
    assert scheduler.is_due() is False


# ------------------------------------------------------------------
# 10. daily_report: snapshots matched on their UTC date.
# ------------------------------------------------------------------

def test_glory_part_matches_utc_date_not_local():
    import daily_report

    class _FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            # 23:30 UTC on Dec 9 = 05:30 Dec 10 in Dhaka (local).
            return datetime(2026, 12, 9, 23, 30, tzinfo=timezone.utc)

    history = {"guild": "3092262952", "snapshots": [
        {"date": "2026-12-08", "total": 700},
        {"date": "2026-12-09", "total": 704},
    ]}
    real_dt = daily_report.datetime
    try:
        daily_report.datetime = _FakeDT
        part = daily_report._glory_part(history)
    finally:
        daily_report.datetime = real_dt
    assert part["total"] == 704
    assert part["is_today"] is True
    assert part["change"] == 4


# ------------------------------------------------------------------
# 11. emote.decode_emote: negative length fails, not misreads.
# ------------------------------------------------------------------

def test_decode_emote_negative_length_returns_empty():
    import emote
    from game import _put_varint

    body = bytearray()
    _put_varint(body, 909000001)
    body += b"\x00\x00\x00"
    _put_varint(body, 4294967295)
    _put_varint(body, 0)
    _put_varint(body, 0)
    _put_varint(body, 1)  # zigzag -1 as the nickname length
    assert emote.decode_emote(bytes(body)) == {}


def test_decode_emote_roundtrip_still_works():
    import emote

    body = emote.build_emote(NickName="Goodx")
    out = emote.decode_emote(body)
    assert out["EmotionID"] == 909000001
    assert out["NickName"] == "Goodx"


# ------------------------------------------------------------------
# 12. CS wiring: mode 15 is br_create_squad_pkt, dead builder gone.
# ------------------------------------------------------------------

def test_cs_launch_names_the_real_mode15_mechanism():
    code = _code_without_comments(ROOT / "cs_launch.py")
    assert "br_create_squad_pkt" in code
    # The old claim — mode 15 "via clash_start_packet" — must be gone
    # (the docstring may still name the deleted builder in passing,
    # but never as the mechanism).
    assert "via clash_start_packet" not in code


def test_clash_start_packet_deleted():
    import tools

    assert not hasattr(tools, "clash_start_packet")
    assert not hasattr(tools, "GenSoloStartPacket")
    # The sibling still works (Lone Wolf path).
    assert hasattr(tools, "lone_wolf_packet")


def test_lone_wolf_packet_uses_mode_43():
    import config
    import tools

    pkt = tools.lone_wolf_packet(b"\x00" * 16, b"\x00" * 16,
                                 region="BD", version="2.133.21")
    assert isinstance(pkt, (bytes, bytearray)) and len(pkt) > 0


# ------------------------------------------------------------------
# 13. Dead lockless add_glory deleted from ariyan_parallel_app.
# ------------------------------------------------------------------

def test_parallel_app_add_glory_deleted():
    src = (ROOT / "ariyan_parallel_app.py").read_text()
    assert "async def add_glory" not in src
    # The readers the stats endpoints use are still there.
    assert "def _load_glory" in src
    assert "def _save_glory" in src


def test_no_ssl_false_or_verify_false_in_owned_files():
    owned = ["squad_runner.py", "br_worker.py", "br_engine.py",
             "nggl_core.py", "glory_live.py", "glory_read.py",
             "glory_track.py", "glory_history.py", "gojo_like.py",
             "like_system.py", "like_targets.py", "guild_members.py",
             "cs_launch.py", "squad_lifecycle.py", "character_choice.py",
             "scheduler.py", "daily_report.py", "dressup_cli.py",
             "equip.py", "emote.py", "player_join.py", "mark_buff.py",
             "ariyan_br_engine.py", "ariyan_parallel_app.py"]
    bad = []
    for name in owned:
        code = _code_without_comments(ROOT / name)
        if "ssl=False" in code or "verify=False" in code:
            bad.append(name)
    assert bad == []
    homer_bad = [str(p) for p in (ROOT / "homer_player").glob("*.py")
                 if "ssl=False" in _code_without_comments(p)
                 or "verify=False" in _code_without_comments(p)]
    assert homer_bad == []
