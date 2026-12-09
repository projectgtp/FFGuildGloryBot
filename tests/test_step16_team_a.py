"""Step 16 Team A — roster-first, 8s drop grace, 45s search timeout,
token-grant ban mapping, dirty-name retry, per-region Play Store
lookup, nggl_core.get_device_for_account deletion.

Pure-logic / faked-transport tests only: no live server, no match
run, no real accounts, no network. Transports are faked in-process
(fake httpx client, fake aiohttp session, fake requests.post).
"""

import asyncio
import ast
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import br_engine  # noqa: E402
import nggl_core  # noqa: E402
import squad_lifecycle as lc  # noqa: E402
import squad_runner as sr  # noqa: E402

BOTS = ["8543680430", "8543680585", "8543680733", "8543680849"]
FIXED_CANDIDATES = ["Goodx¹²³⁴", "Goodx_AB12", "GoodxCD34"]


# --- touched files parse clean -------------------------------------------

def test_touched_files_parse_clean():
    for name in ("squad_runner.py", "squad_lifecycle.py",
                 "br_engine.py", "nggl_core.py"):
        source = (ROOT / name).read_text(encoding="utf-8")
        ast.parse(source)


# --- item 1: roster-first membership (br_engine squad path) --------------

def _roster_frame(uids, cmd=1):
    """Raw 0x05 team-state frame built with br_engine's own proto
    builders: field 5 -> repeated field 6 member entries -> field 1
    UID (the member shape ariyan_br_engine._parse_team_roster reads)."""
    members = b"".join(
        br_engine.f_bytes(6, br_engine.f_vint(1, int(uid)))
        for uid in uids)
    return br_engine.f_vint(4, cmd) + br_engine.f_bytes(5, members)


def test_roster_uids_from_payload_both_members():
    uids = br_engine._team_roster_uids_from_payload(
        _roster_frame(["5722654114", "8543680430"]))
    assert uids == {"5722654114", "8543680430"}


def test_roster_uids_from_payload_subcmd12_shape():
    payload = (br_engine.f_vint(4, 12) + br_engine.f_bytes(
        5, br_engine.f_vint(1, 5722654114)
        + br_engine.f_vint(1, 8543680430)))
    assert br_engine._team_roster_uids_from_payload(payload) == {
        "5722654114", "8543680430"}


def test_roster_uids_empty_for_other_frames():
    # No field 5 / field 6 member shape: nothing is invented.
    assert br_engine._team_roster_uids_from_payload(b"\x08\x01") == set()
    assert br_engine._team_roster_uids_from_payload(b"") == set()
    assert br_engine._team_roster_uids_from_payload(None) == set()
    assert br_engine._team_roster_uids_from_payload(b"\xff\xff\xff") == set()


def test_roster_uids_ignores_team_code_and_small_ints():
    # A 7-digit team code is a STRING (field 11), never an int UID;
    # a small int is not a UID either.
    payload = (br_engine.f_vint(4, 1) + br_engine.f_bytes(
        5, br_engine.f_str(11, "1234567")
        + br_engine.f_bytes(6, br_engine.f_vint(1, 42))))
    assert br_engine._team_roster_uids_from_payload(payload) == set()


def test_record_team_roster_confirms_before_accept_and_dedupes(capsys):
    holder = {"slave_joined": set()}
    frame = _roster_frame(["5722654114", "8543680430"])
    new = br_engine._record_team_roster(holder, frame)
    assert new == {"5722654114", "8543680430"}
    assert holder["roster_confirmed"] == {"5722654114", "8543680430"}
    # Second sighting of the same roster: nothing new, no re-log.
    assert br_engine._record_team_roster(holder, frame) == set()
    assert "Team roster confirms UID 5722654114" in capsys.readouterr().out
    # A bad frame never raises and records nothing.
    assert br_engine._record_team_roster(holder, b"\xff") == set()
    assert holder["roster_confirmed"] == {"5722654114", "8543680430"}


# --- item 2: 8s member-drop grace (squad_lifecycle) -----------------------

def test_drop_grace_default_8_and_env(monkeypatch):
    monkeypatch.delenv("GOODX_MEMBER_DROP_GRACE_SECONDS", raising=False)
    assert lc.member_drop_grace_seconds() == 8
    assert lc.DEFAULT_MEMBER_DROP_GRACE_SECONDS == 8
    monkeypatch.setenv("GOODX_MEMBER_DROP_GRACE_SECONDS", "3")
    assert lc.member_drop_grace_seconds() == 3
    monkeypatch.setenv("GOODX_MEMBER_DROP_GRACE_SECONDS", "99")
    assert lc.member_drop_grace_seconds() == 30  # clamped to 0..30
    monkeypatch.setenv("GOODX_MEMBER_DROP_GRACE_SECONDS", "nope")
    assert lc.member_drop_grace_seconds() == 8


def test_await_settled_team_returns_at_once_when_full():
    calls = []

    def present():
        calls.append(1)
        return BOTS

    started = time.monotonic()
    status = asyncio.run(lc.await_settled_team(
        present, BOTS, grace_seconds=8, poll_seconds=2.0))
    assert status["action"] == "start"
    assert len(calls) == 1
    assert time.monotonic() - started < 1.0  # no waiting on a full team


def test_await_settled_team_member_returns_inside_grace():
    seen = {"n": 0}

    def present():
        seen["n"] += 1
        # Short twice, then the missing bot is back.
        return BOTS[:3] if seen["n"] <= 2 else BOTS

    status = asyncio.run(lc.await_settled_team(
        present, BOTS, grace_seconds=8, poll_seconds=0.05))
    assert status["action"] == "start"
    assert status["count"] == 4
    assert seen["n"] == 3


def test_await_settled_team_still_short_after_grace_rebuilds():
    seen = {"n": 0}

    def present():
        seen["n"] += 1
        return BOTS[:3]

    started = time.monotonic()
    status = asyncio.run(lc.await_settled_team(
        present, BOTS, grace_seconds=0.3, poll_seconds=0.1))
    elapsed = time.monotonic() - started
    assert status["action"] == "invite_one"
    assert status["missing"] == ["8543680849"]
    assert seen["n"] >= 2  # re-checked, not decided once
    assert 0.25 <= elapsed < 2.0  # waited out ~the grace, no longer


def test_await_settled_team_zero_grace_checks_once():
    seen = {"n": 0}

    def present():
        seen["n"] += 1
        return BOTS[:2]

    status = asyncio.run(lc.await_settled_team(
        present, BOTS, grace_seconds=0, poll_seconds=0.05))
    assert status["action"] == "rebuild"
    assert seen["n"] == 1


def test_await_settled_team_async_present_fn():
    async def present():
        return BOTS

    status = asyncio.run(lc.await_settled_team(
        present, BOTS, grace_seconds=8, poll_seconds=0.05))
    assert status["action"] == "start"


def test_drop_grace_log_names_missing_and_seconds():
    status = lc.team_status(BOTS[:3], BOTS)
    line = lc.drop_grace_log(status, 8)
    assert "8543680849" in line and "8s" in line
    assert "rebuild" in line


# --- item 3: 45s search-timeout squad restart (squad_runner) -------------

def test_search_timeout_is_45s():
    assert sr.SEARCH_TIMEOUT_SECONDS == 45


def test_search_progress_lines():
    for line in (
            "  Tcp Connected => Goodx_AB12",
            "  Lobby hold — all 4 in lobby, holding 5s before team create...",
            "  Team create packet sent",
            "  Teamcode => 1234567",
            "  Team response observed => Goodx_AB12 (membership inferred)",
            "  Team 4/4 — all slaves joined; starting Match...",
    ):
        assert sr.is_search_progress_line(line), line
    for line in (
            "  Match ended",
            "  UDP keepalive",
            "",
            "  Waiting for all 4 TCP connections...",
    ):
        assert not sr.is_search_progress_line(line), line


def test_match_started_lines_stop_the_timeout():
    assert sr.is_match_started_line("  Match Started")
    assert sr.is_match_started_line("  [S1] assignment: mode=1 match_mode=2")
    # "assignment modes validated" has no colon: not a match.
    assert not sr.is_match_started_line(
        "  BR RANK assignment modes validated: game_mode=1 match_mode=2.")
    assert not sr.is_match_started_line("  Team 4/4 — all slaves joined")


def test_search_timeout_log_is_plain():
    line = sr.search_timeout_log(45)
    assert "45s" in line
    assert "restart" in line.lower()
    assert "rebuild" in line.lower()


# --- item 4a: token-grant ban-code mapping (nggl_core) --------------------

@pytest.mark.parametrize("code", [1013, 1014, 1015, 10013, 10014,
                                  10015, 4026531857])
def test_is_token_grant_banned_all_codes(code):
    assert nggl_core.is_token_grant_banned(403, "", code) is True
    assert nggl_core.is_token_grant_banned(403, "{}", code) is True


@pytest.mark.parametrize("word", ["banned", "suspended", "frozen",
                                   "ranking_banned", "account banned"])
def test_is_token_grant_banned_words(word):
    assert nggl_core.is_token_grant_banned(
        403, f"error: account {word}", None) is True


def test_is_token_grant_banned_needs_403_and_signal():
    assert nggl_core.is_token_grant_banned(403, "", None) is False
    assert nggl_core.is_token_grant_banned(403, "oops", 9999) is False
    # A ban code/word on any other status is NOT a token-grant ban.
    assert nggl_core.is_token_grant_banned(200, "", 1013) is False
    assert nggl_core.is_token_grant_banned(429, "banned", 1013) is False
    assert nggl_core.is_token_grant_banned(401, "banned", None) is False
    assert nggl_core.is_token_grant_banned("403", "", 1014) is True
    assert nggl_core.is_token_grant_banned(None, "banned", 1013) is False


def test_token_grant_error_code_keys():
    assert nggl_core.token_grant_error_code({"code": 1013}) == 1013
    assert nggl_core.token_grant_error_code({"error_code": "10014"}) == 10014
    assert nggl_core.token_grant_error_code({"errno": 999}) == 999
    assert nggl_core.token_grant_error_code({}) is None
    assert nggl_core.token_grant_error_code({"code": "abc"}) is None
    assert nggl_core.token_grant_error_code("nope") is None


def test_token_grant_banned_sentinel_is_banned_string():
    assert nggl_core.TOKEN_GRANT_BANNED == "BANNED"


class _FakeHttpxResp:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return dict(self._payload)


class _FakeHttpxClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    async def post(self, url, headers=None, data=None):
        self.calls += 1
        return self._responses.pop(0)


def test_get_access_token_403_ban_code_returns_banned(monkeypatch):
    fake = _FakeHttpxClient([
        _FakeHttpxResp(403, {"code": 1014}, text='{"code": 1014}')])
    monkeypatch.setattr(nggl_core, "client", fake)
    assert asyncio.run(
        nggl_core.get_access_token("123", "pw")) == "BANNED"
    assert fake.calls == 1  # no retry: a ban never clears


def test_get_access_token_403_ban_word_returns_banned(monkeypatch):
    fake = _FakeHttpxClient([
        _FakeHttpxResp(403, None, text="account banned")])
    monkeypatch.setattr(nggl_core, "client", fake)
    assert asyncio.run(
        nggl_core.get_access_token("123", "pw")) == "BANNED"


def test_get_access_token_403_without_ban_signal_stays_none(monkeypatch):
    fake = _FakeHttpxClient([
        _FakeHttpxResp(403, {"code": 1}, text='{"code": 1}')])
    monkeypatch.setattr(nggl_core, "client", fake)
    assert asyncio.run(nggl_core.get_access_token("123", "pw")) is None
    assert fake.calls == 1


def test_get_access_token_success_and_429_retry_unchanged(monkeypatch):
    fake = _FakeHttpxClient([
        _FakeHttpxResp(429, None, text="slow down"),
        _FakeHttpxResp(200, {"open_id": "oid", "access_token": "at",
                             "platform": 4}),
    ])
    monkeypatch.setattr(nggl_core, "client", fake)
    assert asyncio.run(
        nggl_core.get_access_token("123", "pw")) == ("oid", "at", 4)
    assert fake.calls == 2


class _FakeAiohttpResp:
    def __init__(self, status, text):
        self.status = status
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def text(self):
        return self._text


class _FakeAiohttpSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, headers=None, data=None, timeout=None):
        self.posts.append(url)
        return _FakeAiohttpResp(*self._responses.pop(0))


class _FakeAiohttpModule:
    """Stand-in for nggl_core.aiohttp with only what grant_token /
    major_register use (ClientSession + TCPConnector + ClientTimeout)."""

    def __init__(self, responses):
        self.session = _FakeAiohttpSession(responses)

    def TCPConnector(self, *args, **kwargs):
        return object()

    def ThreadedResolver(self, *args, **kwargs):
        return object()

    def ClientTimeout(self, *args, **kwargs):
        return object()

    def ClientSession(self, *args, **kwargs):
        return self.session


def test_grant_token_403_ban_code_returns_banned(monkeypatch):
    fake_mod = _FakeAiohttpModule(
        [(403, '{"code": 1013, "message": "banned"}')])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    assert asyncio.run(
        nggl_core.grant_token("123", "pw", "https://gop", "1.0",
                              max_attempts=5)) == "BANNED"
    # One POST only: the second URL is never tried for a ban.
    assert len(fake_mod.session.posts) == 1


def test_grant_token_403_ban_word_returns_banned(monkeypatch):
    fake_mod = _FakeAiohttpModule([(403, "account suspended")])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    assert asyncio.run(
        nggl_core.grant_token("123", "pw", "https://gop", "1.0",
                              max_attempts=5)) == "BANNED"


def test_grant_token_other_failures_stay_none(monkeypatch):
    fake_mod = _FakeAiohttpModule([
        (403, '{"code": 1}'), (500, "boom")])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    assert asyncio.run(
        nggl_core.grant_token("123", "pw", "https://gop", "1.0",
                              max_attempts=1)) is None
    assert len(fake_mod.session.posts) == 2  # both URLs tried once


def test_grant_token_success_unchanged(monkeypatch):
    fake_mod = _FakeAiohttpModule([
        (200, json.dumps({"code": 0, "data": {"open_id": "oid",
                                              "access_token": "at"}}))])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    assert asyncio.run(
        nggl_core.grant_token("123", "pw", "https://gop", "1.0",
                              max_attempts=1)) == {
        "open_id": "oid", "access_token": "at"}


# --- item 4b: dirty-name retry (nggl_core + br_engine) --------------------

def test_dirty_name_candidates_shape():
    first = nggl_core.dirty_name_candidates()
    assert len(first) == 3
    sup, with_us, plain = first
    assert sup.startswith("Goodx") and len(sup) == 9
    assert all(c in "⁰¹²³⁴⁵⁶⁷⁸⁹" for c in sup[5:])
    assert re.fullmatch(r"Goodx_[A-Z0-9]{4}", with_us)
    assert re.fullmatch(r"Goodx[A-Z0-9]{4}", plain)
    assert len(set(first)) == 3
    assert "ZX" not in "".join(first)


def test_is_dirty_name_rejection():
    assert nggl_core.is_dirty_name_rejection(b"dirty name not allowed")
    assert nggl_core.is_dirty_name_rejection(b"DIRTY") is True
    assert nggl_core.is_dirty_name_rejection(b"ok") is False
    assert nggl_core.is_dirty_name_rejection(b"", {"4": "Dirty name"})
    assert nggl_core.is_dirty_name_rejection(
        b"", {"1": {"data": "clean"}}) is False
    assert nggl_core.is_dirty_name_rejection(b"", None) is False
    assert nggl_core.is_dirty_name_rejection(
        b"", {"3": 123, "4": {"data": "nickname is dirty"}}) is True


def _proto_varint(field, value):
    out = bytearray()
    key = (field << 3) | 0
    while True:
        b = key & 0x7F
        key >>= 7
        if key:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _proto_str(field, text):
    raw = text.encode("utf-8")
    return bytes([(field << 3) | 2]) + _encode_len(len(raw)) + raw


def _encode_len(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _major_register_success_body(account_id=5722654114):
    return _proto_varint(3, account_id)


def _major_register_dirty_body():
    # Field 4 carries the dirty message; no field 3 (no account id).
    return _proto_str(4, "dirty name not allowed")


def _nggl_sent_names(session):
    """Names sent in each recorded MajorRegister POST (AES payloads
    decrypted with nggl_core's own key/iv)."""
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    names = []
    for data in session.sent:
        plain = unpad(AES.new(nggl_core.AES_KEY, AES.MODE_CBC,
                              nggl_core.AES_IV).decrypt(data), 16)
        names.append(nggl_core.decode_protobuf_2(plain)[1])
    return names


class _FakeMajorResp:
    """aiohttp response stand-in for major_register: .read() bytes."""

    def __init__(self, status, body):
        self.status = status
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def read(self):
        return self._body


class _FakeMajorSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, headers=None, data=None, ssl=None):
        self.sent.append(data)
        status, body = self._responses.pop(0)
        return _FakeMajorResp(status, body)


def _fake_major_module(responses):
    session = _FakeMajorSession(responses)

    class _Mod:
        def TCPConnector(self, *a, **k):
            return object()

        def ThreadedResolver(self, *a, **k):
            return object()

        def ClientTimeout(self, *a, **k):
            return object()

        def ClientSession(self, *a, **k):
            return session

    return _Mod(), session


def test_nggl_major_register_dirty_then_success(monkeypatch):
    monkeypatch.setattr(nggl_core, "dirty_name_candidates",
                        lambda: list(FIXED_CANDIDATES))
    fake_mod, session = _fake_major_module([
        (200, _major_register_dirty_body()),
        (200, _major_register_success_body()),
    ])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    out = asyncio.run(nggl_core.major_register(
        "OB55", "at", "oid", "Goodx_BAD1", "2.133.21",
        "https://login/", "en"))
    assert out is not None and out["3"]["data"] == 5722654114
    assert out["name_used"] == FIXED_CANDIDATES[0]
    assert _nggl_sent_names(session) == ["Goodx_BAD1", FIXED_CANDIDATES[0]]


def test_nggl_major_register_gives_up_after_3_candidates(monkeypatch):
    monkeypatch.setattr(nggl_core, "dirty_name_candidates",
                        lambda: list(FIXED_CANDIDATES))
    fake_mod, session = _fake_major_module([
        (200, _major_register_dirty_body()),
    ] * 4)
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    out = asyncio.run(nggl_core.major_register(
        "OB55", "at", "oid", "Goodx_BAD1", "2.133.21",
        "https://login/", "en"))
    assert out is None
    assert _nggl_sent_names(session) == ["Goodx_BAD1"] + FIXED_CANDIDATES


def test_nggl_major_register_non_dirty_failure_single_attempt(monkeypatch):
    fake_mod, session = _fake_major_module([
        (200, _proto_varint(1, 2)),  # no field 3, no dirty word
    ])
    monkeypatch.setattr(nggl_core, "aiohttp", fake_mod)
    out = asyncio.run(nggl_core.major_register(
        "OB55", "at", "oid", "Goodx_BAD1", "2.133.21",
        "https://login/", "en"))
    assert out is None
    assert len(session.sent) == 1


class _FakeRequestsResp:
    def __init__(self, content):
        self.content = content


def _br_sent_names(posts):
    names = []
    for kwargs in posts:
        plain = br_engine.dec_aes(kwargs["data"])
        fields = br_engine.parse_proto(plain)
        names.append(br_engine.first_value(fields, 1, "string"))
    return names


def test_br_major_register_dirty_then_success(monkeypatch):
    monkeypatch.setattr(nggl_core, "dirty_name_candidates",
                        lambda: list(FIXED_CANDIDATES))
    posts = []
    responses = [
        _proto_varint(1, 0) + _proto_str(4, "dirty name"),
        _proto_varint(1, 1),
    ]

    def fake_post(url, data=None, headers=None, timeout=None):
        posts.append({"data": data})
        return _FakeRequestsResp(responses.pop(0))

    monkeypatch.setattr(br_engine.requests, "post", fake_post)
    cfg = {"server_url": "https://login/", "lang": "en",
           "latest_release_version": "OB55"}
    out = br_engine.major_register(
        "[T]", "oid", "at", "Goodx_BAD1", "pw", cfg)
    assert out == FIXED_CANDIDATES[0]
    assert _br_sent_names(posts) == ["Goodx_BAD1", FIXED_CANDIDATES[0]]


def test_br_major_register_gives_up_after_3_candidates(monkeypatch):
    monkeypatch.setattr(nggl_core, "dirty_name_candidates",
                        lambda: list(FIXED_CANDIDATES))
    posts = []
    dirty = _proto_varint(1, 0) + _proto_str(4, "dirty name")

    def fake_post(url, data=None, headers=None, timeout=None):
        posts.append({"data": data})
        return _FakeRequestsResp(dirty)

    monkeypatch.setattr(br_engine.requests, "post", fake_post)
    cfg = {"server_url": "https://login/", "lang": "en",
           "latest_release_version": "OB55"}
    assert br_engine.major_register(
        "[T]", "oid", "at", "Goodx_BAD1", "pw", cfg) is False
    assert _br_sent_names(posts) == ["Goodx_BAD1"] + FIXED_CANDIDATES


def test_br_major_register_non_dirty_failure_single_attempt(monkeypatch):
    posts = []

    def fake_post(url, data=None, headers=None, timeout=None):
        posts.append({"data": data})
        return _FakeRequestsResp(_proto_varint(1, 2))

    monkeypatch.setattr(br_engine.requests, "post", fake_post)
    cfg = {"server_url": "https://login/", "lang": "en",
           "latest_release_version": "OB55"}
    assert br_engine.major_register(
        "[T]", "oid", "at", "Goodx_BAD1", "pw", cfg) is False
    assert len(posts) == 1


def test_br_major_register_first_try_success(monkeypatch):
    posts = []

    def fake_post(url, data=None, headers=None, timeout=None):
        posts.append({"data": data})
        return _FakeRequestsResp(_proto_varint(1, 1))

    monkeypatch.setattr(br_engine.requests, "post", fake_post)
    cfg = {"server_url": "https://login/", "lang": "en",
           "latest_release_version": "OB55"}
    assert br_engine.major_register(
        "[T]", "oid", "at", "Goodx_BAD1", "pw", cfg) == "Goodx_BAD1"
    assert len(posts) == 1


# --- item 4c: per-region Play Store lookup (nggl_core) --------------------

def test_playstore_package_for_region():
    assert nggl_core.playstore_package_for_region("IND") == \
        "com.garena.game.ffi"
    assert nggl_core.playstore_package_for_region("ind") == \
        "com.garena.game.ffi"
    for region in ("BD", "ID", "BR", "", None):
        assert nggl_core.playstore_package_for_region(region) == \
            "com.dts.freefireth"


def test_get_playstore_version_per_region(monkeypatch):
    seen = []

    def fake_scraper(pkg, lang=None, country=None):
        seen.append(pkg)
        return {"version": "9.9.9"}

    monkeypatch.setattr(nggl_core, "play_scraper", fake_scraper)
    assert asyncio.run(nggl_core.get_playstore_version("IND")) == "9.9.9"
    assert asyncio.run(nggl_core.get_playstore_version("BD")) == "9.9.9"
    assert seen == ["com.garena.game.ffi", "com.dts.freefireth"]


def test_get_app_version_per_region(monkeypatch):
    seen = []

    def fake_scraper(pkg, *args, **kwargs):
        seen.append(pkg)
        return {"version": "9.9.9"}

    monkeypatch.setattr(nggl_core, "play_scraper", fake_scraper)
    assert nggl_core.get_app_version("IND") == "9.9.9"
    assert nggl_core.get_app_version("ID") == "9.9.9"
    assert seen == ["com.garena.game.ffi", "com.dts.freefireth"]


def test_version_config_uses_region_package_and_live_version(monkeypatch):
    nggl_core._VERSION_CONFIG_CACHE.clear()
    seen_pkg = []
    seen_url = []

    async def fake_playstore_version(region="IND"):
        seen_pkg.append(region)
        return "1.134.14"

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "server_url": "https://login/",
                "latest_release_version": "OB55",
                "gop_url": "https://gop/",
                "remote_version": "2.133.21",
            }

    class _Client:
        async def get(self, url):
            seen_url.append(url)
            return _Resp()

    monkeypatch.setattr(nggl_core, "get_playstore_version",
                        fake_playstore_version)
    monkeypatch.setattr(nggl_core, "client", _Client())
    release, remote, _su, _gop, app_version = asyncio.run(
        nggl_core.version_config("IND"))
    # Live remote_version wins — the Play Store version is only the
    # version= query parameter, never the client version.
    assert remote == "2.133.21"
    assert app_version == "1.134.14"
    assert seen_pkg == ["IND"]
    assert "version=1.134.14" in seen_url[0]
    nggl_core._VERSION_CONFIG_CACHE.clear()


# --- item 5: dead get_device_for_account deleted --------------------------

def test_get_device_for_account_is_gone():
    assert not hasattr(nggl_core, "get_device_for_account")
    assert not hasattr(nggl_core, "DEVICES_FILE")
