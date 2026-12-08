"""Live glory for the runner ticker (cached, never raises).

The ticker in termux_runner.py shows the guild glory live, read
from the server (GetClanMainPageInfo). The value is cached for 60
seconds so the 1-second ticker never hammers the server, and the
login (JWT) is cached too - it is only redone when a fetch fails.

Nothing here ever raises: on any failure the ticker keeps the last
known number (or "--" if none was ever read).
"""

import asyncio
import time

import glory_read as _gr
import probe_clan_glory as _p

_CACHE = {"ts": 0.0, "total": None, "per_bot": {}, "guild": None}
_AUTH = {"jwt": None, "base_url": None}
_LOCK = asyncio.Lock()
TTL = 60.0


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
            async with httpx.AsyncClient(timeout=15.0) as hc:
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


async def refresh(guild_id):
    """Background refresh: updates the cache, never raises."""
    if _LOCK.locked():
        return
    async with _LOCK:
        try:
            got = await _fetch(str(guild_id))
        except Exception:
            return
        if got is None:
            return
        total, per_bot = got
        _CACHE.update({"ts": time.time(), "total": total,
                       "per_bot": per_bot, "guild": str(guild_id)})


def get_total():
    """Last known live glory total, or None if never read."""
    return _CACHE.get("total")


def get_per_bot():
    """Last known per-bot glory map (account id -> glory)."""
    return dict(_CACHE.get("per_bot") or {})
