"""Live glory for the runner ticker (cached, never raises).

The ticker in termux_runner.py shows the guild glory live, read
from the server (GetClanMainPageInfo). The value is cached for 60
seconds so the 1-second ticker never hammers the server, and the
login (JWT) is cached too - it is only redone when a fetch fails.

Nothing here ever raises: on any failure the ticker keeps the last
known number (or "--" if none was ever read).

Glory ticker fix (2026-12-09, phone proof): the ticker froze at
428 across Rounds 1-3 while the in-game guild screen showed the
bots' weekly glory much higher (S2QH92 413, 7A5FE5 321, J4SO5Y 291,
EPMXQ7 107). Three causes, all fixed here or in the callers:
  1. Silent failure: refresh() swallowed every failure and the
     ticker showed the last good total with no hint it was stale.
     Now every attempt is recorded (last_error, last_attempt_ts)
     and get_status()/format_total() mark a stale total as such.
  2. Hung refresh jams the lock: refresh() held _LOCK while
     awaiting _fetch, and the login inside _fetch has no timeout,
     so one hung login froze every later refresh forever (the
     lock check returns early). Now _fetch runs under
     asyncio.wait_for (REFRESH_TIMEOUT), so the lock is always
     released and the next refresh can run.
  3. No refresh on match end: the only trigger was the monitor's
     60s cadence. squad_runner now schedules a post-match refresh
     (refresh_and_snapshot) on the "Match Done" path, and the
     monitor triggers one when the round number increases.
Honest limit (unchanged): the total is the sum of type-1 events
in the GetClanMainPageInfo response. That response carries a
bounded recent-events list, so the sum can plateau while the
in-game weekly total keeps growing (old events fall out of the
window as new ones arrive). The GuildInfo totalActivity /
weeklyActivity field numbers in infoClan_pb2 are UNVERIFIED
guesses (the wire dump proved the old GuildInfo numbers wrong),
so the total is NOT switched to them - that would be guessing.
If the ticker still plateaus after a match while the in-game
weekly rises, the event window is the cause, and the next step
is a members-based total from /GetClanMembers.

No-match rule (2026-12-09, phone proof): the ticker showed 535
while no team had formed and no match had run, as if it were live.
A total read before any match in this process is a leftover, so
format_total() says "no match yet" (with the leftover only as a
labelled last-known number) until refresh_and_snapshot — the
post-match hook — marks a match played. "match_played" is tracked
in _CACHE; get_status() reports it.
"""

import asyncio
import time

from gojo_logging import get_logger

import glory_read as _gr
import probe_clan_glory as _p

logger = get_logger(__name__)

_CACHE = {"ts": 0.0, "total": None, "per_bot": {}, "guild": None,
          "last_attempt_ts": 0.0, "last_error": None,
          # No match has run yet in this process. A total read before
          # any match is a leftover from an earlier run/day, not a
          # live number — the ticker must say so (see format_total).
          "match_played": False}
_AUTH = {"jwt": None, "base_url": None}
_LOCK = asyncio.Lock()
TTL = 60.0
REFRESH_TIMEOUT = 45.0
# A total older than this, or one whose last refresh attempt failed
# after the last good read, is shown as stale, never as fresh.
STALE_AFTER = 180.0


async def _fetch(guild_id):
    """One live read. Returns (total, per-bot dict) or None."""
    import httpx

    jwt = _AUTH.get("jwt")
    base_url = _AUTH.get("base_url")
    if not jwt:
        _name, jwt, base_url = await _p.login_first_bot(None)
        if not jwt:
            return None
        _AUTH["jwt"] = jwt
        _AUTH["base_url"] = base_url
    base_url = (base_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
    payload = _p.encrypt_req(guild_id)
    for attempt in range(2):
        try:
            # Audit B: game traffic goes direct (see equip.py).
            async with httpx.AsyncClient(timeout=15.0, trust_env=False) as hc:
                r = await hc.post(
                    f"{base_url}/GetClanMainPageInfo",
                    headers=_p.headers(jwt, base_url), content=payload)
        except Exception:
            return None
        if r.status_code == 200 and len(r.content) >= 10:
            _info, events = _gr.parse_guild(r.content)
            glory = {}
            for ev in events:
                if ev.get("type", 1) != 1:
                    continue
                uid = ev["uid"]
                glory[uid] = glory.get(uid, 0) + int(ev.get("amount", 0))
            return sum(glory.values()), glory
        # Bad/empty answer: drop the login and retry once with a fresh one.
        _AUTH["jwt"] = None
        _name, jwt, base_url = await _p.login_first_bot(None)
        if not jwt:
            return None
        _AUTH["jwt"] = jwt
        _AUTH["base_url"] = base_url
        base_url = (base_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
    return None


async def refresh(guild_id, timeout=None):
    """Background refresh: updates the cache, never raises.

    A hung login/fetch can no longer jam the lock: the fetch runs
    under asyncio.wait_for, so the lock is always released and the
    next refresh can run. Failures are recorded (last_error) instead
    of swallowed silently; the old total is kept, marked stale.
    """
    if _LOCK.locked():
        return
    async with _LOCK:
        _CACHE["last_attempt_ts"] = time.time()
        try:
            got = await asyncio.wait_for(
                _fetch(str(guild_id)),
                timeout=REFRESH_TIMEOUT if timeout is None else timeout)
        except asyncio.TimeoutError:
            _CACHE["last_error"] = "refresh timed out"
            logger.debug("glory refresh timed out for guild %s", guild_id)
            return
        except Exception as exc:  # never raise into the ticker
            _CACHE["last_error"] = f"{type(exc).__name__}"
            logger.debug("glory refresh failed for guild %s: %s",
                         guild_id, type(exc).__name__)
            return
        if got is None:
            _CACHE["last_error"] = "live read returned nothing"
            logger.debug("glory refresh returned nothing for guild %s",
                         guild_id)
            return
        total, per_bot = got
        _CACHE.update({"ts": time.time(), "total": total,
                       "per_bot": per_bot, "guild": str(guild_id),
                       "last_error": None})
        logger.debug("glory refreshed: total %s for guild %s",
                     total, guild_id)


async def refresh_and_snapshot(guild_id):
    """Post-match refresh: fresh server read, then save the day's
    snapshot (glory_history). Best-effort, never raises. Called
    from the squad runner's "Match Done" path so the ticker shows
    the new total instead of the pre-match one.

    This is also the moment the ticker learns a match has run: it
    marks match_played BEFORE the refresh, so even if this read
    fails, the old total is shown as a stale post-match number —
    never again as "no match yet". This hook is only ever called
    on the match-end path, so the flag means a match ran in this
    process (a team formed and a worker ran); it does not mean the
    match credited glory — only the server total says that.
    """
    note_match_played()
    await refresh(guild_id)
    try:
        import glory_history
        glory_history.record_snapshot(str(guild_id))
    except Exception:
        pass


def note_match_played():
    """Record that a match has run in this process.

    Called by refresh_and_snapshot (the post-match hook). Also
    public so a future caller that knows a match ran (team formed,
    worker ran) can mark it directly instead of waiting for the
    post-match refresh.
    """
    _CACHE["match_played"] = True


def has_played_match():
    """True once a match has run in this process, else False."""
    return bool(_CACHE.get("match_played"))


def get_total():
    """Last known live glory total, or None if never read."""
    return _CACHE.get("total")


def get_per_bot():
    """Last known per-bot glory map (account id -> glory)."""
    return dict(_CACHE.get("per_bot") or {})


def get_status():
    """Cache status for the ticker: total, age, stale flag, error.

    stale is True when no total was ever read, when the last
    refresh attempt failed after the last good read, or when the
    last good read is older than STALE_AFTER. A stale total is
    still the last real server number - it is never a guess - it
    is just old, and the ticker says so.
    """
    total = _CACHE.get("total")
    ts = _CACHE.get("ts") or 0.0
    last_attempt = _CACHE.get("last_attempt_ts") or 0.0
    last_error = _CACHE.get("last_error")
    age = max(0.0, time.time() - ts) if ts else None
    stale = (
        total is None
        or last_error is not None
        or (age is not None and age > STALE_AFTER)
        or (ts == 0.0 and last_attempt > 0.0)
    )
    return {"total": total, "per_bot": dict(_CACHE.get("per_bot") or {}),
            "guild": _CACHE.get("guild"), "age_seconds": age,
            "stale": bool(stale), "last_error": last_error,
            "match_played": bool(_CACHE.get("match_played"))}


def format_total():
    """Ticker text.

    Phone proof 2026-12-09: the ticker sat at 535 while no team had
    formed and no match had run, shown as a plain number — it read
    as live glory. It was not: it was a leftover total from before
    this run. So until a match has run in this process the ticker
    says "no match yet", with the leftover total only as a clearly
    labelled last-known number. After a match, the normal text
    returns: the fresh number, or the number marked (stale).
    """
    status = get_status()
    if not status["match_played"]:
        if status["total"] is None:
            return "no match yet"
        return f"no match yet (last known {status['total']})"
    if status["total"] is None:
        return "no match yet"
    if status["stale"]:
        return f"{status['total']} (stale)"
    return str(status["total"])
