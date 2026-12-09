#!/usr/bin/env python3
"""Safe mode / ban guard — Step 13 (2026-12-09).

What already existed before this module (checked, not invented):
  * A 24-hour auto-stop: squad_runner.SQUAD_AUTO_STOP_SECONDS
    (24h) and termux_runner.py --hours (default 24) — a run
    already stops itself. Safe mode only caps that number down,
    it never extends it.
  * One run per day: scheduler.py marks a day as run, so a
    scheduled launch fires once per day max.
  * Staggered guest registration: br_engine.py staggers new
    accounts "to reduce rate limits" — no numbers are enforced.
  * A real ban signal: MajorLogin returns a blacklist with a
    ban_msg, and br_engine.py raises
    RuntimeError("MajorLogin rejected: <ban_msg>") when it
    arrives. That exact string is the only ban signal used here.
  * app.py already says it plainly, and it still holds: "A login
    error does not by itself prove a ban." A failed login is a
    warning, never a ban verdict.

What this module adds:
  * Limits (safe_mode.json): max matches per day (default 8),
    max hours per run (default 2), pause between matches in
    seconds (default 300), max login failures per bot per day
    (default 3). Safe mode is ON by default.
  * A launch gate: can_start() is False when a bot is recorded
    banned, when a bot hit the login-failure limit, or when the
    day's match limit is reached. termux_runner.py checks it
    before launching a squad and refuses to start, printing the
    reason. It never auto-restarts anything.
  * A guard: check_guard() reads ONLY recorded signals — the
    usage file (ban messages, login failures, matches recorded
    today), the saved guild member list (guild_members.py, from
    the last live GetClanMembers read), and the run log
    (glory_track.parse_log, finished-match count). It never
    logs in and never calls the server itself.

Honest limits — what is NOT here:
  * No ban-detection endpoint exists: the server sends no
    "banned" flag except the MajorLogin blacklist ban_msg, and
    that only arrives when a bot logs in. A bot banned mid-run
    is only caught at the next login or when it disappears from
    the guild member list.
  * The member-list check is only as good as its parse:
    infoClan_pb2 field numbers are UNVERIFIED guesses (Step 12),
    so a bot "missing" from the list is a warning to check in
    the game, never proof of a kick.
  * pause_between_matches_sec is a setting only: matches run
    inside the br_worker subprocess, and no hook into its
    match loop exists yet, so nothing enforces the pause
    mid-run. Same for the daily match limit mid-run: it is
    enforced at launch from recorded counts, and
    record_match_finished() is the counter — the BR squad path
    prints no "Match done" line (only the parallel engine does,
    ariyan_br_engine.py), so there is no in-process hook to
    count squad matches automatically yet. The menu offers a
    manual "record matches finished" entry and says so.

Reliability audit 2026-12-09 — the two "setting only" gaps above
are now closed, so the paragraph above is history, kept for the
record:
  * The pause IS enforced now: squad_runner's post-match dwell is
    max(lobby dwell, effective_pause_seconds()), and the CS
    runner takes the same pause via --pause-between-matches.
    Behaviour change, declared: with the default 300s pause a
    squad waits 5 minutes between matches instead of 5 seconds.
  * The daily limit IS enforced mid-run now: the BR loop checks
    it at the top of every round and the CS loop after every
    counted match, and stops the run (completed, "daily match
    limit reached") instead of playing past it. The BR counter
    finally has a real in-process hook: a worker exit code 0
    (confirmed end) records one finished match; exit 76
    (local sessions ended, server end unconfirmed) and any
    nonzero exit do NOT count.
"""

import json
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIMITS_FILE = ROOT / "safe_mode.json"
USAGE_FILE = ROOT / "safe_mode_usage.json"

DEFAULT_LIMITS = {
    "enabled": True,
    "max_matches_per_day": 8,
    "max_hours_per_run": 2.0,
    "pause_between_matches_sec": 300,
    "max_login_failures": 3,
}

BAN_PREFIX = "MajorLogin rejected:"


def load_limits():
    """Saved limits, or the defaults. Never raises; a missing or
    corrupt file is 'defaults'."""
    limits = dict(DEFAULT_LIMITS)
    try:
        data = json.loads(LIMITS_FILE.read_text())
        if isinstance(data, dict):
            for key in DEFAULT_LIMITS:
                if key in data:
                    limits[key] = data[key]
    except Exception:
        pass
    return limits


def _save_limits(limits):
    tmp = LIMITS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(limits, indent=2) + "\n")
    tmp.replace(LIMITS_FILE)
    return limits


def set_limits(**kwargs):
    """Save new limits. Raises ValueError on a bad value —
    nothing is saved then."""
    limits = load_limits()
    for key, value in kwargs.items():
        if key not in DEFAULT_LIMITS:
            raise ValueError(f"unknown limit: {key}")
        if key == "enabled":
            limits[key] = bool(value)
        elif key == "max_hours_per_run":
            value = float(value)
            if not 0.5 <= value <= 24:
                raise ValueError("max_hours_per_run must be 0.5-24")
            limits[key] = value
        elif key in ("max_matches_per_day", "pause_between_matches_sec"):
            value = int(value)
            if value < 0:
                raise ValueError(f"{key} must be 0 or more")
            limits[key] = value
        elif key == "max_login_failures":
            value = int(value)
            if value < 1:
                raise ValueError("max_login_failures must be 1 or more")
            limits[key] = value
    return _save_limits(limits)


def _empty_usage(today=None):
    return {"date": today or _date.today().isoformat(),
            "matches_finished": 0,
            "login_failures": {},
            "banned": {}}


def _load_usage():
    """Today's usage, or a fresh day. Never raises; a missing or
    corrupt file, or a stale date, is a fresh day."""
    today = _date.today().isoformat()
    try:
        data = json.loads(USAGE_FILE.read_text())
        if isinstance(data, dict) and data.get("date") == today:
            usage = _empty_usage(today)
            usage.update({k: v for k, v in data.items()
                          if k in usage})
            if not isinstance(usage["login_failures"], dict):
                usage["login_failures"] = {}
            if not isinstance(usage["banned"], dict):
                usage["banned"] = {}
            usage["matches_finished"] = int(usage["matches_finished"] or 0)
            return usage
    except Exception:
        pass
    return _empty_usage(today)


def _save_usage(usage):
    tmp = USAGE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(usage, indent=2) + "\n")
    tmp.replace(USAGE_FILE)
    return usage


def parse_ban_message(error_text):
    """The ban message out of a MajorLogin failure, or None.
    Only the exact string br_engine.py raises is recognised:
    'MajorLogin rejected: <ban_msg>'. Any other login error is
    NOT a ban — app.py says so, and this keeps it that way."""
    text = str(error_text or "")
    if BAN_PREFIX not in text:
        return None
    msg = text.split(BAN_PREFIX, 1)[1].strip()
    return msg or None


def record_login_failure(uid, error_text=""):
    """One failed login for a bot. Returns the record. If the
    error carries a MajorLogin ban_msg, the bot is recorded
    banned — that is the one real ban signal in the project."""
    usage = _load_usage()
    uid = str(uid)
    ban_msg = parse_ban_message(error_text)
    if ban_msg:
        usage["banned"][uid] = ban_msg
    else:
        failures = usage["login_failures"]
        failures[uid] = int(failures.get(uid, 0) or 0) + 1
    _save_usage(usage)
    return {"uid": uid,
            "failures": int(usage["login_failures"].get(uid, 0)),
            "banned": uid in usage["banned"],
            "ban_message": usage["banned"].get(uid)}


def record_login_success(uid):
    """A good login clears that bot's failure count for today.
    A recorded ban is NOT cleared by this — a ban message is a
    server verdict, only a fresh day or a manual clear removes
    it (clear_ban)."""
    usage = _load_usage()
    usage["login_failures"].pop(str(uid), None)
    _save_usage(usage)
    return usage


def clear_ban(uid):
    """Remove a recorded ban for a bot — manual only, for when
    the user checked in the game and the bot is fine. Returns
    True when something was cleared."""
    usage = _load_usage()
    removed = bool(usage["banned"].pop(str(uid), None))
    usage["login_failures"].pop(str(uid), None)
    if removed:
        _save_usage(usage)
    return removed


def record_match_finished(count=1):
    """Record finished matches for today (the daily-limit
    counter). Returns today's total."""
    usage = _load_usage()
    usage["matches_finished"] = int(usage["matches_finished"] or 0) \
        + max(0, int(count))
    _save_usage(usage)
    return usage["matches_finished"]


def matches_today():
    return int(_load_usage()["matches_finished"] or 0)


def reset_today_matches():
    """Clear ONLY today's recorded match count — for the 2026-12-09
    counting-bug clean-up. Before the deep audit (finding C2), EVERY
    worker exit — crash, unconfirmed end, fallback timer — was
    counted as a finished match, so the stored count is inflated
    with matches that never earned glory and the launch gate locks
    the user out on bad data. The audit fixed counting going
    forward (only rc 0 counts), but it could not repair the count
    already stored. This clears that count so the user can run
    again today.

    Only ``matches_finished`` is touched. Login failures, recorded
    bans, limits and every other day are left exactly as they are.
    Returns {"date", "cleared", "matches_today"} — cleared is how
    many inflated matches were removed."""
    usage = _load_usage()
    cleared = int(usage["matches_finished"] or 0)
    usage["matches_finished"] = 0
    _save_usage(usage)
    return {"date": usage["date"],
            "cleared": cleared,
            "matches_today": 0}


def can_start():
    """Launch gate. Returns (ok, reason). Safe mode off means
    'ok, safe mode off' — the 24h auto-stop still applies, that
    limit is not safe mode's. A recorded ban, a bot at the
    login-failure limit, or the daily match limit all refuse
    with the exact reason."""
    limits = load_limits()
    if not limits.get("enabled"):
        return True, "safe mode off — launch gate not applied"
    usage = _load_usage()
    if usage["banned"]:
        uid, msg = sorted(usage["banned"].items())[0]
        return False, (f"STOP: bot {uid} is recorded banned "
                       f"({msg}). Check in the game; clear it "
                       f"with safe_mode.clear_ban() only when "
                       f"the bot is fine.")
    max_fail = int(limits["max_login_failures"])
    for uid, count in sorted(usage["login_failures"].items()):
        if int(count or 0) >= max_fail:
            return False, (f"STOP: bot {uid} failed to log in "
                           f"{count} times today (limit {max_fail}). "
                           f"A login failure does not prove a ban — "
                           f"check the account before running again.")
    max_matches = int(limits["max_matches_per_day"])
    if int(usage["matches_finished"] or 0) >= max_matches:
        return False, (f"STOP: {usage['matches_finished']} matches "
                       f"already recorded today (limit {max_matches}).")
    return True, (f"ok — {usage['matches_finished']}/{max_matches} "
                  f"matches today, no bans, no login-failure stop")


def capped_hours(requested_hours):
    """The run length safe mode allows: min(requested, limit)
    when enabled, else the requested hours. The 24h auto-stop
    is a separate, harder ceiling and is untouched."""
    limits = load_limits()
    if not limits.get("enabled"):
        return float(requested_hours), False
    limit = float(limits["max_hours_per_run"])
    if float(requested_hours) > limit:
        return limit, True
    return float(requested_hours), False


def effective_pause_seconds():
    """Seconds to wait between matches (reliability audit
    2026-12-09): the configured pause when safe mode is enabled,
    else 0. The BR runner waits max(lobby dwell, this) after every
    match; the CS runner takes it as --pause-between-matches."""
    limits = load_limits()
    if not limits.get("enabled"):
        return 0
    try:
        return max(0, int(limits["pause_between_matches_sec"]))
    except (TypeError, ValueError):
        return int(DEFAULT_LIMITS["pause_between_matches_sec"])


def daily_limit_reached():
    """True when safe mode is on and today's recorded finished
    matches hit the daily limit (reliability audit 2026-12-09).
    The runners check this mid-run and stop instead of playing
    past the limit. Never raises."""
    try:
        limits = load_limits()
        if not limits.get("enabled"):
            return False
        return matches_today() >= int(limits["max_matches_per_day"])
    except Exception:
        return False


def _bot_uids_from_accounts():
    """Saved bot UIDs from account_bd.json (the file the runner
    already reads), best effort. No login, no new accounts.
    Audit A10 (2026-12-09): read through gojo_storage so an encrypted
    account file still parses (the old raw json.loads failed on
    encrypted files and silently reported no bots)."""
    try:
        import gojo_storage
        data = gojo_storage.load_json_file(ROOT / "account_bd.json", default=[])
        uids = []
        for acc in (data if isinstance(data, list) else []):
            uid = str((acc or {}).get("uid") or "")
            if uid.isdigit() and uid not in uids:
                uids.append(uid)
        return uids
    except Exception:
        return []


def check_guard(bot_uids=None, guild_id=None):
    """The guard check. Reads recorded signals only — it never
    logs in and never calls the server. Returns
    {"status": "ok"|"warn"|"stop", "checks": [...], "reasons":
    [...]}. Never raises.

    Checks, in order: recorded bans, login failures, matches
    today vs limit, guild membership (a bot missing from the
    last live member read is a warning, never proof of a kick —
    the member parse is unverified, Step 12), and the run log's
    finished-match count as a cross-check (informational only:
    the log is cumulative, not per-day)."""
    import gojo_guild
    import guild_members

    limits = load_limits()
    usage = _load_usage()
    checks, reasons = [], []
    status = "ok"
    uids = [str(u) for u in (bot_uids or _bot_uids_from_accounts())]
    guild = str(guild_id or gojo_guild.get_guild())

    if usage["banned"]:
        status = "stop"
        for uid, msg in sorted(usage["banned"].items()):
            reasons.append(f"bot {uid} recorded banned ({msg})")
        checks.append(("banned bots", f"{len(usage['banned'])} recorded"))
    else:
        checks.append(("banned bots", "none recorded"))

    max_fail = int(limits["max_login_failures"])
    worst = [(u, int(c or 0)) for u, c in
             usage["login_failures"].items() if int(c or 0) > 0]
    if worst:
        uid, count = sorted(worst, key=lambda t: -t[1])[0]
        if count >= max_fail:
            status = "stop"
            reasons.append(f"bot {uid} failed to log in {count} "
                           f"times today (limit {max_fail})")
        elif status == "ok":
            status = "warn"
            reasons.append(f"bot {uid} failed to log in {count} "
                           f"time(s) today — not a ban by itself")
        checks.append(("login failures",
                       f"worst bot {uid}: {count} today"))
    else:
        checks.append(("login failures", "none today"))

    max_matches = int(limits["max_matches_per_day"])
    done = int(usage["matches_finished"] or 0)
    checks.append(("matches today", f"{done}/{max_matches} recorded"))
    if done >= max_matches:
        status = "stop"
        reasons.append(f"daily match limit reached ({done}/{max_matches})")

    members = guild_members.load_members(guild)
    saved = [m["uid"] for m in members.get("members", [])]
    if not saved:
        checks.append(("guild membership",
                       "unknown — no live member read has landed yet"))
    elif uids:
        missing = [u for u in uids if u not in saved]
        if missing:
            if status == "ok":
                status = "warn"
            reasons.append(
                f"bot(s) {', '.join(missing)} missing from the saved "
                f"guild member list — may be kicked, or the member "
                f"parse is wrong (infoClan numbers unverified). "
                f"Check in the game.")
            checks.append(("guild membership",
                           f"{len(missing)} of {len(uids)} bots missing"))
        else:
            checks.append(("guild membership",
                           f"all {len(uids)} bots in the saved list"))
    else:
        checks.append(("guild membership",
                       f"{len(saved)} members saved, no bot UIDs to check"))

    try:
        import glory_track
        log = glory_track.find_log()
        if log.exists():
            stats = glory_track.parse_log(log)
            checks.append(("run log",
                           f"{stats['done']} matches finished, "
                           f"{stats['failed_total']} failed (all time, "
                           f"not per day)"))
        else:
            checks.append(("run log", "no run log found"))
    except Exception:
        checks.append(("run log", "could not be read"))

    if status == "ok":
        reasons.append("no ban, no login-failure stop, no missing bots")
    return {"status": status, "checks": checks, "reasons": reasons,
            "guild": guild, "limits": limits,
            "matches_today": done}


def status_summary():
    """One-line summary for the menu / Hub."""
    limits = load_limits()
    usage = _load_usage()
    guard = check_guard()
    return {"enabled": bool(limits.get("enabled")),
            "status": guard["status"],
            "matches_today": usage["matches_finished"],
            "max_matches_per_day": limits["max_matches_per_day"],
            "max_hours_per_run": limits["max_hours_per_run"],
            "pause_between_matches_sec":
                limits["pause_between_matches_sec"],
            "banned": len(usage["banned"]),
            "reasons": guard["reasons"]}
