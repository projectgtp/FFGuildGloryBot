#!/usr/bin/env python3
"""Squad lifecycle rebuild — Step 14 (2026-12-09).

The user's words (2026-12-09 17:01 Dhaka): "Need fix. Man. Because
when I run first time only first time I get Glory. Like a always
online. Hold for a second in lobby. New match team leader create
group invite others. 1+3=4. If one player missing. Add custom
inviting on guild members/uid to random player. Play, match end go
to lobby check team player. If 4 start. If 3 invite one / create
one or missing account relogin. If 2/1 you know.. I need really
good thing not something"

The lifecycle this module implements, in order:

  1. ALWAYS ONLINE / LOBBY HOLD — after all 4 lobby TCPs are up,
     the leader holds in the lobby (LOBBY_HOLD_SECONDS, default 5)
     BEFORE creating the team. The lobby presence IS the live,
     authed TCP sessions + keepalives: no presence packet exists
     anywhere in this project (presence-investigation-2026-12-09.md),
     so nothing is invented here — the hold is real time spent in
     the lobby with 4 open sessions.
  2. TEAM FORMATION 1+3=4 — the leader creates the group
     (br_engine.nggl_create_team, field 1: 1), the 3 slaves join by
     team code (br_engine.br_join_team_pkt, field 1: 4). The match
     only starts when the team is 4/4: master_loop.start_watcher
     already refuses to start until every slave's team response is
     seen, and now logs "Team 4/4".
  3. POST-MATCH LOBBY CHECK — after a match ends, back to the
     lobby (POST_MATCH_LOBBY_SECONDS dwell, default 5, instead of
     the old 1.2s instant re-join) and count the team:
       4/4 -> start the next match.
       3/4 -> relogin the missing bot once, right now; if it comes
              back, 4/4 and start. If it stays down, the existing
              ban-replace path (squad_runner, after its thresholds)
              generates a fresh bot.
       2/4 or 1/4 -> rebuild: relogin every missing bot, and if
              they stay down, ban-replace / fresh generation — never
              start a match short-handed on purpose.
  4. GLORY AFTER EVERY MATCH — the live total is read at match end
     and again at the next round start; glory_delta() reports
     whether it moved. No glory number is ever invented: a total
     that did not move is logged as "no new glory credited",
     never as a guessed +X.

What is NOT here (honest limits):
  * Custom invite to a RANDOM guild member UID is To build.
    pick_invite_uid() can already pick the candidate (the missing
    bot first, then a guild-member UID not in the team), but
    sending the invite needs the leader's LIVE lobby TCP inside
    the worker (nggl_core.invite_player_in_team exists as a
    builder only), and the worker's match flow expects all 4
    match assignments to be our own bots — a random human in the
    team would break it (their assignment never arrives through
    our code, so _run_one_squad would refuse to join). So the
    runner only ever invites / relogins OUR OWN bots.
  * The post-match dwell is a pause between matches, NOT a live
    lobby session: the br_worker subprocess (and its lobby TCPs)
    is gone when a match ends. The next round re-opens 4 lobby
    sessions and holds in the lobby before team create — that is
    the real lobby hold. The log says which is which.
  * If the server closes the lobby TCP when a match starts
    (the presence hypothesis), this module does not stop it —
    but br_engine now LOGS a server-closed lobby TCP instead of
    dropping it silently, so a phone run proves or kills the
    hypothesis.

This module is pure logic + settings: stdlib only at import time,
so br_engine.py can import it without a circular import.
guild_members is imported lazily, only when a guild-member
candidate list is actually needed.
"""

import asyncio
import inspect
import os
import time

SQUAD_SIZE = 4
DEFAULT_LOBBY_HOLD_SECONDS = 5
DEFAULT_POST_MATCH_LOBBY_SECONDS = 5
# Step 16 Team A (2026-12-09): seconds to wait out a member drop
# before deciding rebuild / relogin. A member that rejoins inside
# the grace never triggers a rebuild.
DEFAULT_MEMBER_DROP_GRACE_SECONDS = 8
DEFAULT_MEMBER_DROP_GRACE_POLL_SECONDS = 2.0
_MAX_HOLD_SECONDS = 30


def _seconds_from_env(name, default):
    """Seconds from an env var, clamped to 0..30; bad values -> default."""
    try:
        value = int(str(os.environ.get(name, "")).strip())
    except (TypeError, ValueError):
        return default
    if value < 0:
        return 0
    if value > _MAX_HOLD_SECONDS:
        return _MAX_HOLD_SECONDS
    return value


def lobby_hold_seconds():
    """Seconds to hold in the lobby (all 4 TCPs up) before the leader
    creates the team. GOODX_LOBBY_HOLD_SECONDS, default 5, 0..30."""
    return _seconds_from_env(
        "GOODX_LOBBY_HOLD_SECONDS", DEFAULT_LOBBY_HOLD_SECONDS)


def post_match_lobby_seconds():
    """Seconds to dwell in the lobby after a match ends, before the
    next round starts. GOODX_POST_MATCH_LOBBY_SECONDS, default 5,
    0..30. Replaces the old fixed 1.2s instant re-join."""
    return _seconds_from_env(
        "GOODX_POST_MATCH_LOBBY_SECONDS", DEFAULT_POST_MATCH_LOBBY_SECONDS)


def member_drop_grace_seconds():
    """Seconds to wait out a member drop before deciding rebuild /
    relogin. GOODX_MEMBER_DROP_GRACE_SECONDS, default 8, 0..30.
    A team that drops to 3/4 or fewer mid-lifecycle is re-checked
    for this long; only a team still short when the grace expires
    is rebuilt / relogged."""
    return _seconds_from_env(
        "GOODX_MEMBER_DROP_GRACE_SECONDS",
        DEFAULT_MEMBER_DROP_GRACE_SECONDS)


async def await_settled_team(present_fn, expected_uids,
                             grace_seconds=None,
                             poll_seconds=DEFAULT_MEMBER_DROP_GRACE_POLL_SECONDS):
    """Wait out a member drop and return the settled team_status().

    Call when the team just dropped short of full: `present_fn`
    (sync, or async returning the same) is called immediately and
    then every `poll_seconds` for up to `grace_seconds` (default
    member_drop_grace_seconds(), 8s). Returns the FIRST status whose
    action is "start" (a member rejoined inside the grace — no
    rebuild / relogin is ever decided for it), or the last short
    status when the grace expires, so the caller decides exactly
    once on the settled team. A 0s grace checks once and returns.
    Never raises for a short team; a `present_fn` failure
    propagates to the caller.
    """
    if grace_seconds is None:
        grace_seconds = member_drop_grace_seconds()
    try:
        grace = max(0.0, float(grace_seconds))
    except (TypeError, ValueError):
        grace = float(DEFAULT_MEMBER_DROP_GRACE_SECONDS)
    try:
        poll = max(0.1, float(poll_seconds))
    except (TypeError, ValueError):
        poll = float(DEFAULT_MEMBER_DROP_GRACE_POLL_SECONDS)
    deadline = time.monotonic() + grace
    while True:
        present = present_fn()
        if inspect.isawaitable(present):
            present = await present
        status = team_status(present, expected_uids)
        if status["action"] == "start":
            return status
        if time.monotonic() >= deadline:
            return status
        await asyncio.sleep(min(poll, max(0.0, deadline - time.monotonic())))


def drop_grace_log(status, grace_seconds):
    """Log line for a member drop that is being waited out."""
    count = status["count"]
    expected = status["expected"]
    missing = ", ".join(status["missing"]) or "none"
    return (f"Member drop — Team {count}/{expected}, missing "
            f"UID {missing} — waiting {grace_seconds:g}s grace "
            f"before rebuild / relogin")


def team_status(present_uids, expected_uids):
    """Count the team: who is here, who is missing, what to do.

    present_uids / expected_uids are UID strings (or ints — both
    are stringified). Duplicates in `present` count once.
    Returns {"count", "expected", "present", "missing", "action"}:
      action "start"      — 4/4, start the next match.
      action "invite_one" — 3/4, invite / relogin exactly one.
      action "rebuild"    — 2/4 or fewer, rebuild the team first.
    Never raises, never invents a UID: present/missing are taken
    only from the two lists given.
    """
    expected = []
    for uid in expected_uids or []:
        uid = str(uid).strip()
        if uid and uid not in expected:
            expected.append(uid)
    present_set = set()
    for uid in present_uids or []:
        uid = str(uid).strip()
        if uid:
            present_set.add(uid)
    present = [uid for uid in expected if uid in present_set]
    missing = [uid for uid in expected if uid not in present_set]
    count = len(present)
    if count >= SQUAD_SIZE and count == len(expected):
        action = "start"
    elif count == SQUAD_SIZE - 1:
        action = "invite_one"
    else:
        action = "rebuild"
    return {
        "count": count,
        "expected": len(expected),
        "present": present,
        "missing": missing,
        "action": action,
    }


def action_label(action):
    """Plain words for a team_status action (log text, never a lie)."""
    return {
        "start": "start next match",
        "invite_one": "invite / relogin one",
        "rebuild": "rebuild team first",
    }.get(str(action), "rebuild team first")


def lobby_hold_log(count, expected, hold_seconds):
    """Log line for the lobby hold before team create."""
    return (f"Lobby hold — Team {count}/{expected} in lobby, "
            f"holding {hold_seconds}s before team create")


def lobby_check_log(status):
    """Log line for the post-match lobby check. `status` is a
    team_status() result."""
    count = status["count"]
    expected = status["expected"]
    missing = ", ".join(status["missing"]) or "none"
    if status["action"] == "start":
        return f"Lobby check — Team {count}/{expected}, starting next match"
    if status["action"] == "invite_one":
        return (f"Lobby check — Team {count}/{expected}, missing "
                f"UID {missing} — relogin")
    return (f"Lobby check — Team {count}/{expected}, missing "
            f"UIDs {missing} — rebuilding team")


def pick_invite_uid(present_uids, expected_uids, guild_member_uids=()):
    """Who to invite next: the missing bot first, else a guild member.

    Returns (uid, source): source "missing_bot" when the pick is one
    of OUR OWN expected squad bots that is missing; "guild_member"
    when the pick is a guild-member UID not already in the team;
    (None, None) when there is nobody to invite.

    The guild-member pick is a CANDIDATE only: sending that invite
    needs the leader's live lobby TCP inside the worker and the
    worker expects all 4 assignments to be our bots (see the module
    docstring). The runner acts only on "missing_bot" picks.
    """
    status = team_status(present_uids, expected_uids)
    if status["missing"]:
        return (status["missing"][0], "missing_bot")
    if status["action"] == "start":
        # Team is full — nobody needs inviting.
        return (None, None)
    # Team is short but no expected UID is missing (the expected
    # list is unknown or incomplete) — a guild member is the only
    # candidate left.
    present_set = {str(u).strip() for u in (present_uids or []) if str(u).strip()}
    for uid in guild_member_uids or []:
        uid = str(uid).strip()
        if uid and uid.isdigit() and uid not in present_set:
            return (uid, "guild_member")
    return (None, None)


def load_guild_member_uids(guild_id=None):
    """Saved guild-member UIDs from the last live GetClanMembers read
    (guild_members.py, Step 12). Read-only, never logs in, never
    raises — an empty list when no live read has ever landed."""
    try:
        import guild_members
        data = guild_members.load_members(guild_id) if guild_id else guild_members.load_members()
        return [str(m["uid"]) for m in data.get("members", [])]
    except Exception:
        return []


def glory_delta(before, after):
    """Did the live glory total move between two reads?

    Returns {"moved": True/False/None, "delta": int/None}:
      moved None — one of the reads never happened (no total yet),
        so nothing can be said; never treated as 0.
      moved False — the total is the same: the last match credited
        no new glory (yet).
      moved True — the total changed by `delta` (which may be
        negative: the live reader sums a bounded recent-events
        window, so old events falling out can lower the sum).
    """
    if before is None or after is None:
        return {"moved": None, "delta": None}
    try:
        delta = int(after) - int(before)
    except (TypeError, ValueError):
        return {"moved": None, "delta": None}
    return {"moved": delta != 0, "delta": delta}


def glory_check_log(before, after):
    """Plain log line for a glory comparison between two live reads."""
    result = glory_delta(before, after)
    if result["moved"] is None:
        return "Glory check — no live total yet, nothing to compare"
    if result["moved"]:
        sign = "+" if result["delta"] >= 0 else ""
        return (f"Glory check — live total {after} (was {before}, "
                f"{sign}{result['delta']} after last match)")
    return (f"Glory check — live total still {after}: last match "
            f"credited no new glory yet")
