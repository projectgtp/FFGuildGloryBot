"""Step 16 Team B — ZX audit: UDP match-loop protocol items.

No live server, no accounts, no matches: every test here is local,
with fake sockets / fake HTTP senders and the real build_packet /
decode_packet path.

  * inbound 407/3500 = match end exactly like cmd 103: reply cmd 861
    with body b"\\x08\\x01", wait 0.8s, mark complete (confirmed finish,
    exit 0); 103 behaviour unchanged.
  * cmd 899 (LOADING_END) sent at match startup, on inbound cmd 130
    and on JOIN_MATCH.
  * C2S clock tick cmd 2000 every ~1.85s, body = uleb(tick), tick 0, += 60.
  * HTTP /Ping keepalive every 20s with uid + now_ms and Bearer token,
    reusing nggl_core.send_ping (TLS-verified httpx, never verify=False).

Each item is PHONE-UNPROVEN: the code sends/answers it so the phone
log proves whether the server uses it; nothing here claims the server
accepts it.
"""
import asyncio
import inspect
import os
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import br_engine  # noqa: E402
import br_end_watch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
MASK = "01234"


def _run(coro):
    return asyncio.run(coro)


async def _nr():
    return (await br_engine.layouts_from_mask(MASK))[1]


async def _decode(pkt):
    frame = await br_engine.decode_packet(pkt, KEY, MASK)
    assert frame is not None, "packet did not decode on the real path"
    assert frame.get("crcOk") is True
    return frame


# --- constants -----------------------------------------------------------

def test_step16_constants():
    assert br_engine.CMD_MATCH_RESULT_SHOW == 407
    assert br_engine.CMD_MATCH_RESULT_FE == 3500
    assert br_engine.CMD_DROP_MATCH_RESULT == 861
    assert br_engine.CMD_LOADING_END == 899
    assert br_engine.CMD_CLOCK_TICK == 2000
    assert br_engine.ZX_MATCH_END_861_BODY == b"\x08\x01"
    assert br_engine.C2S_CLOCK_TICK_SECONDS == 1.85
    assert br_engine.C2S_CLOCK_TICK_STEP == 60
    assert br_engine.HTTP_PING_INTERVAL_SECONDS == 20.0


# --- item 1: 407/3500 -> 861 reply + confirmed end ------------------------

def test_861_reply_packet_round_trips():
    async def _t():
        nr = await _nr()
        pkt = await br_engine.build_packet(
            0x68, nr, 0, br_engine.CMD_DROP_MATCH_RESULT, None, 1,
            br_engine.ZX_MATCH_END_861_BODY, KEY)
        frame = await _decode(pkt)
        assert frame["cmd"] == 861
        assert frame["content"] == b"\x08\x01"
    _run(_t())


def test_103_branch_untouched_and_407_3500_branch_present():
    src = (ROOT / "br_engine.py").read_text()
    # The existing 103 end marker is byte-identical in shape.
    assert "if cmd in (4, 103):" in src
    assert 'end_reason = "match_end_103"' in src
    # The new branch sits next to it, with the same guards.
    assert "if cmd in (CMD_MATCH_RESULT_SHOW, CMD_MATCH_RESULT_FE):" in src
    assert "CMD_DROP_MATCH_RESULT" in src
    assert "ZX_MATCH_END_861_BODY" in src
    assert "await asyncio.sleep(0.8)" in src
    assert 'end_reason = ("match_end_407" if cmd == CMD_MATCH_RESULT_SHOW' in src
    assert '"match_end_3500"' in src
    # Same deadline disarm as a 103 end.
    assert src.count("match_deadline.accepted_end_103(tag)") >= 2
    # Phone-unproven is marked at the branch.
    assert "PHONE-UNPROVEN" in src


def test_407_3500_count_as_confirmed_finish():
    tags = ["[M]", "[S1]", "[S2]", "[S3]"]
    ev = {t: {"self_107_matched": True, "seen_match_state": True}
          for t in tags}
    # All-407 and all-3500 confirm exactly like all-103.
    assert br_engine.squad_completion_result(
        tags, {t: "match_end_407" for t in tags}, ev) == "confirmed_103"
    assert br_engine.squad_completion_result(
        tags, {t: "match_end_3500" for t in tags}, ev) == "confirmed_103"
    # Mixed 103/407/3500 ends are the same confirmed outcome.
    mixed = {"[M]": "match_end_103", "[S1]": "match_end_407",
             "[S2]": "match_end_3500", "[S3]": "match_end_103"}
    assert br_engine.squad_completion_result(tags, mixed, ev) == "confirmed_103"


def test_103_behaviour_unchanged():
    tags = ["[M]", "[S1]", "[S2]", "[S3]"]
    ev = {t: {"self_107_matched": True, "seen_match_state": True}
          for t in tags}
    # All-103 still confirms.
    assert br_engine.squad_completion_result(
        tags, {t: "match_end_103" for t in tags}, ev) == "confirmed_103"
    # A 407 end mixed with a local-only end stays unconfirmed.
    reasons = {t: "match_end_407" for t in tags}
    reasons["[S3]"] = "udp_disconnect"
    assert br_engine.squad_completion_result(tags, reasons, ev) == (
        "local_sessions_ended_unconfirmed")
    # A 407 end mixed with an unknown reason stays unconfirmed.
    reasons = {t: "match_end_407" for t in tags}
    reasons["[S3]"] = "weird_reason"
    assert br_engine.squad_completion_result(tags, reasons, ev) == "unconfirmed"


def test_end_watch_names_new_reasons():
    src = (ROOT / "br_end_watch.py").read_text()
    assert "'match_end_407'" in src
    assert "'match_end_3500'" in src


# --- item 2: cmd 899 at all three points ---------------------------------

def test_899_packet_round_trips():
    async def _t():
        nr = await _nr()
        pkt = await br_engine.build_packet(
            0x68, nr, 0, br_engine.CMD_LOADING_END, None, 1,
            br_engine.ZX_LOADING_END_BODY, KEY)
        frame = await _decode(pkt)
        assert frame["cmd"] == 899
        assert frame["content"] == b""
    _run(_t())


class _FakeLoop:
    def __init__(self):
        self.sent = []

    async def sock_sendto(self, sock, pkt, addr):
        self.sent.append((pkt, addr))


def test_send_loading_end_once_per_point():
    async def _t():
        nr = await _nr()
        loop = _FakeLoop()
        sent_points = set()
        logs = []
        orig_log = br_engine._log
        br_engine._log = lambda line, **kw: logs.append(line)
        try:
            assert await br_engine._send_loading_end(
                loop, None, ("1.2.3.4", 1234), nr, KEY, "[M]",
                "startup", sent_points) is True
            # Same point twice: second call sends nothing.
            assert await br_engine._send_loading_end(
                loop, None, ("1.2.3.4", 1234), nr, KEY, "[M]",
                "startup", sent_points) is False
            assert len(loop.sent) == 1
            frame = await _decode(loop.sent[0][0])
            assert frame["cmd"] == 899
            assert frame["content"] == b""
            # A different point sends again.
            assert await br_engine._send_loading_end(
                loop, None, ("1.2.3.4", 1234), nr, KEY, "[M]",
                "cmd130", sent_points) is True
            assert len(loop.sent) == 2
            # One log line per send point.
            assert [l for l in logs if "cmd899" in l and "startup" in l]
            assert [l for l in logs if "cmd899" in l and "cmd130" in l]
        finally:
            br_engine._log = orig_log
    _run(_t())


def test_899_wired_at_all_three_points():
    src = (ROOT / "br_engine.py").read_text()
    # Startup (inside send_startup), inbound cmd 130, JOIN_MATCH.
    assert '"startup", loading_end_points' in src
    assert '"cmd130", loading_end_points' in src
    assert '"join_match", loading_end_points' in src
    # The cmd 130 branch still does its original work first.
    assert "elif cmd == 130:" in src
    # No other 899 sender exists: one helper, three call sites.
    assert src.count("_send_loading_end(") == 4  # def + 3 calls


# --- item 3: C2S clock tick cmd 2000 --------------------------------------

def test_tick_body_encoding():
    async def _t():
        assert await br_engine.uleb_encode(0) == b"\x00"
        assert await br_engine.uleb_encode(60) == b"\x3c"
        assert await br_engine.uleb_encode(120) == b"\x78"
        assert await br_engine.uleb_encode(180) == bytes([0xB4, 0x01])
        assert await br_engine.uleb_encode(60 * 25) == bytes([0xDC, 0x0B])
    _run(_t())


def test_clock_tick_loop_sends_0_60_120_on_cadence(monkeypatch):
    import time as _time

    async def _t():
        sent = []
        stop = asyncio.Event()
        logs = []
        monkeypatch.setattr(
            br_engine, "_log", lambda line, **kw: logs.append(line))
        nr = await _nr()

        async def fake_send(pkt):
            sent.append((_time.monotonic(), pkt))
            if len(sent) >= 3:
                stop.set()

        await br_engine.c2s_clock_tick_loop(
            None, ("1.2.3.4", 1234), KEY, MASK, stop, "[M]",
            interval=0.05, send=fake_send)
        assert len(sent) == 3
        bodies = []
        for _ts, pkt in sent:
            frame = await _decode(pkt)
            assert frame["cmd"] == 2000
            bodies.append(frame["content"])
        assert bodies == [b"\x00", b"\x3c", b"\x78"]
        # Cadence: gaps near the 0.05s test interval, never a burst.
        gaps = [sent[i + 1][0] - sent[i][0] for i in range(2)]
        assert all(0.03 <= g <= 0.5 for g in gaps), gaps
        # One start line, no per-tick spam.
        starts = [l for l in logs if "cmd2000 started" in l]
        assert len(starts) == 1
        assert "cadence=0.05s" in starts[0]
        assert not [l for l in logs if "tick=" in l and "cmd2000" in l
                    and "started" not in l]
    _run(_t())


def test_tick_and_ping_tasks_tied_to_match_lifetime():
    src = (ROOT / "br_engine.py").read_text()
    # Both start in send_startup and are cancelled in the finally block.
    assert "c2s_clock_tick_loop(sock, remote, udp_key_b, match_code" in src
    assert "http_ping_loop(account_id, login_jwt, _OB_VERSION" in src
    assert ("tasks = [t for t in (ping_task, homer_task, tick_task, "
            "http_ping_task) if t]") in src


# --- item 4: HTTP /Ping keepalive -----------------------------------------

def test_ping_url_for():
    import gojo_endpoints as _ep
    assert br_engine._ping_url_for("https://clientbp.example.com") == (
        "https://clientbp.example.com/Ping")
    assert br_engine._ping_url_for("https://clientbp.example.com/") == (
        "https://clientbp.example.com/Ping")
    assert br_engine._ping_url_for("https://clientbp.example.com/Ping") == (
        "https://clientbp.example.com/Ping")
    assert br_engine._ping_url_for("") == _ep.PING_URL
    assert br_engine._ping_url_for(None) == _ep.PING_URL


def test_http_ping_loop_interval_body_auth(monkeypatch):
    import time as _time

    async def _t():
        calls = []
        stop = asyncio.Event()
        logs = []
        monkeypatch.setattr(
            br_engine, "_log", lambda line, **kw: logs.append(line))

        async def fake_send_ping(account_id, token, release_version, ping_url):
            calls.append((_time.monotonic(), account_id, token,
                          release_version, ping_url))
            if len(calls) >= 3:
                stop.set()
            return True

        await br_engine.http_ping_loop(
            123456789, "jwt-token", "OB55",
            "https://clientbp.example.com/Ping", stop, "[M]",
            interval=0.05, send_ping=fake_send_ping)
        assert len(calls) == 3
        for _ts, uid, token, rel, url in calls:
            assert uid == "123456789"
            assert token == "jwt-token"  # Bearer token passed through
            assert rel == "OB55"
            assert url == "https://clientbp.example.com/Ping"
        gaps = [calls[i + 1][0] - calls[i][0] for i in range(2)]
        assert all(0.03 <= g <= 0.5 for g in gaps), gaps
        starts = [l for l in logs if "/Ping keepalive started" in l]
        assert len(starts) == 1
        assert "interval=0.05s" in starts[0]
    _run(_t())


def test_http_ping_failure_logged_at_most_once(monkeypatch):
    async def _t():
        calls = []
        stop = asyncio.Event()
        logs = []
        monkeypatch.setattr(
            br_engine, "_log", lambda line, **kw: logs.append(line))

        async def failing_ping(*args):
            calls.append(args)
            if len(calls) >= 3:
                stop.set()
            return False

        await br_engine.http_ping_loop(
            1, "jwt", "OB55", "https://x.example/Ping", stop, "[M]",
            interval=0.02, send_ping=failing_ping)
        assert len(calls) == 3
        fails = [l for l in logs if "/Ping failed" in l]
        assert len(fails) == 1, fails
    _run(_t())


def test_http_ping_uses_tls_verified_sender():
    # The production sender is nggl_core.send_ping: httpx with default
    # verification. No verify=False / CERT_NONE in the new ping code
    # (http_ping_loop) or in the reused sender.
    import inspect as _inspect

    import nggl_core
    loop_src = _inspect.getsource(br_engine.http_ping_loop)
    assert "verify=False" not in loop_src
    assert "CERT_NONE" not in loop_src
    assert "send_ping" in loop_src
    assert "send_ping" in dir(nggl_core)
    ping_src = _inspect.getsource(nggl_core.send_ping)
    assert "Bearer" in ping_src
    assert "verify=False" not in ping_src
    # Body is uid + now_ms as two little-endian uint64s.
    assert 'struct.pack("<Q"' in ping_src


def test_play_game_idle_accepts_login_credentials():
    sig = inspect.signature(br_engine.play_game_idle)
    assert "login_jwt" in sig.parameters
    assert "login_base_url" in sig.parameters
    assert sig.parameters["login_jwt"].default == ""
    assert sig.parameters["login_base_url"].default == ""


def test_run_one_squad_passes_login_credentials():
    src = (ROOT / "br_engine.py").read_text()
    assert "login_jwt=a.get('jwt', '')" in src
    assert "login_base_url=a.get('server_url', '')" in src


# --- touched files parse clean --------------------------------------------

def test_touched_files_parse_clean():
    import ast
    for name in ("br_engine.py", "br_end_watch.py", __file__):
        ast.parse(Path(name).read_text())
