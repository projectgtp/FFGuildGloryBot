"""Glory ticker fix (2026-12-09) — post-match refresh + stale marker.

The phone showed the ticker frozen at 428 across Rounds 1-3 while
the in-game weekly rose. Causes fixed:
  (a) refresh() swallowed failures silently, ticker showed the last
      good total as if fresh;
  (b) a hung login inside _fetch held _LOCK forever, freezing every
      later refresh;
  (c) nothing refreshed on match end.
Tests use a monkeypatched _fetch (no live server, no login, no
real accounts) and the project .venv pytest (conftest sets the
dummy GOJO_* env vars).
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


def test_refresh_success_updates_cache_and_clears_error(monkeypatch):
    async def fake_fetch(guild_id):
        return 1132, {"8543680430": 413, "8543680585": 321}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch)
    _run(glory_live.refresh("3092262952"))
    assert glory_live.get_total() == 1132
    assert glory_live.get_per_bot()["8543680430"] == 413
    assert glory_live.get_status()["stale"] is False
    assert glory_live.get_status()["last_error"] is None
    # No match has run yet in this process: the fresh total is shown
    # only as a labelled last-known number, never as live glory.
    assert glory_live.format_total() == "no match yet (last known 1132)"


def test_refresh_failure_keeps_old_total_and_marks_stale(monkeypatch):
    async def fake_fetch_ok(guild_id):
        return 428, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch_ok)
    _run(glory_live.refresh("3092262952"))
    assert glory_live.get_total() == 428

    async def fake_fetch_fail(guild_id):
        return None

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch_fail)
    _run(glory_live.refresh("3092262952"))
    # Old total is kept (never a guessed number), but marked stale.
    assert glory_live.get_total() == 428
    status = glory_live.get_status()
    assert status["stale"] is True
    assert status["last_error"] is not None
    # Still no match played: stale is folded into the no-match text.
    assert glory_live.format_total() == "no match yet (last known 428)"


def test_refresh_timeout_releases_lock(monkeypatch):
    async def fake_fetch_hang(guild_id):
        await asyncio.sleep(10)
        return 999, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch_hang)
    start = time.monotonic()
    _run(glory_live.refresh("3092262952", timeout=0.2))
    elapsed = time.monotonic() - start
    assert elapsed < 2.0, "a hung login must not block the ticker"
    assert glory_live._LOCK.locked() is False
    assert glory_live.get_status()["last_error"] == "refresh timed out"
    # The next refresh can run (lock was released), not skipped.
    async def fake_fetch_ok(guild_id):
        return 500, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch_ok)
    _run(glory_live.refresh("3092262952", timeout=5.0))
    assert glory_live.get_total() == 500
    assert glory_live.get_status()["stale"] is False


def test_format_total_never_read():
    assert glory_live.get_total() is None
    assert glory_live.format_total() == "no match yet"
    assert glory_live.get_status()["stale"] is True


def test_old_total_is_stale(monkeypatch):
    async def fake_fetch_ok(guild_id):
        return 428, {}

    monkeypatch.setattr(glory_live, "_fetch", fake_fetch_ok)
    _run(glory_live.refresh("3092262952"))
    assert glory_live.format_total() == "no match yet (last known 428)"
    # Age the cache past STALE_AFTER: same number, now stale — but
    # still no match played, so the no-match text stays.
    glory_live._CACHE["ts"] = time.time() - (glory_live.STALE_AFTER + 60)
    assert glory_live.get_status()["stale"] is True
    assert glory_live.format_total() == "no match yet (last known 428)"
    # Once a match has played, the stale marker returns.
    glory_live.note_match_played()
    assert glory_live.format_total() == "428 (stale)"


def test_post_match_hook_schedules_refresh(monkeypatch):
    """squad_runner._trigger_post_match_glory_refresh() schedules
    glory_live.refresh_and_snapshot without blocking the caller.
    The real refresh is faked; the hook must return a task that
    completes and records the guild id."""
    import squad_runner

    called = {}

    class FakeGloryLive:
        async def refresh_and_snapshot(self, guild_id):
            called["guild"] = guild_id

    monkeypatch.setitem(sys.modules, "glory_live", FakeGloryLive())

    async def driver():
        task = squad_runner._trigger_post_match_glory_refresh("3092262952")
        assert task is not None
        await task

    _run(driver())
    assert called.get("guild") == "3092262952"
