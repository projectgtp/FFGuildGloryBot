"""Glory ticker honesty: "no match yet" until a match has run.

Phone proof 2026-12-09: the ticker showed 535 while no team had
formed and no match had run, as a plain number — it read as live
glory. It was a leftover total from before the run. Until a match
has run in this process, format_total() must say "no match yet",
with the leftover total only as a labelled last-known number.
After a match (refresh_and_snapshot, the post-match hook), the
normal text returns: the fresh number, or the number marked stale.

Tests use a monkeypatched _fetch — no live server, no login, no
real accounts.
"""
import asyncio
import sys
import time

import pytest

import glory_live


@pytest.fixture(autouse=True)
def _reset_cache():
    saved_cache = dict(glory_live._CACHE)
    saved_auth = dict(glory_live._AUTH)
    glory_live._CACHE.update({"ts": 0.0, "total": None, "per_bot": {},
                              "guild": None, "last_attempt_ts": 0.0,
                              "last_error": None, "match_played": False})
    glory_live._AUTH.update({"jwt": None, "base_url": None})
    yield
    glory_live._CACHE.clear()
    glory_live._CACHE.update(saved_cache)
    glory_live._AUTH.clear()
    glory_live._AUTH.update(saved_auth)


def _run(coro):
    return asyncio.run(coro)


def test_no_read_yet_says_no_match_yet():
    assert glory_live.get_total() is None
    assert glory_live.has_played_match() is False
    assert glory_live.format_total() == "no match yet"
    assert glory_live.get_status()["match_played"] is False


def test_fresh_total_before_any_match_is_last_known_only(monkeypatch):
    """The 535 case: a live read landed, but no team formed and no
    match ran — the number must not pose as live glory."""
    async def fake_fetch(guild_id):
        return 535, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch)
    _run(glory_live.refresh("3092262952"))
    assert glory_live.get_total() == 535
    assert glory_live.format_total() == "no match yet (last known 535)"
    assert glory_live.get_status()["match_played"] is False


def test_after_a_match_the_number_is_shown_plain(monkeypatch):
    async def fake_fetch(guild_id):
        return 535, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch)
    _run(glory_live.refresh("3092262952"))
    glory_live.note_match_played()
    assert glory_live.format_total() == "535"
    assert glory_live.get_status()["match_played"] is True


def test_post_match_hook_marks_a_match_played(monkeypatch):
    """refresh_and_snapshot is only ever called on the match-end
    path, so it marks the match itself — the ticker flips to the
    live number even if this particular read fails."""
    seen = {}

    async def fake_fetch(guild_id):
        return 704, {"8543680430": 107}

    class _FakeHistory:
        def record_snapshot(self, guild_id):
            seen["guild"] = guild_id

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch)
    monkeypatch.setitem(sys.modules, "glory_history", _FakeHistory())
    _run(glory_live.refresh_and_snapshot("3092262952"))
    assert glory_live.has_played_match() is True
    assert glory_live.format_total() == "704"
    assert seen.get("guild") == "3092262952"


def test_stale_after_a_match_still_says_stale(monkeypatch):
    async def fake_fetch(guild_id):
        return 535, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch)
    _run(glory_live.refresh("3092262952"))
    glory_live.note_match_played()
    glory_live._CACHE["ts"] = time.time() - (glory_live.STALE_AFTER + 60)
    assert glory_live.get_status()["stale"] is True
    assert glory_live.format_total() == "535 (stale)"
