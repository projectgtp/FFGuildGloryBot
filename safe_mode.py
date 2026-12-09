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

import contextlib
import json
import logging
import os
import secrets
import threading
from datetime import date as _date
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
LIMITS_FILE = ROOT / "safe_mode.json"
USAGE_FILE = ROOT / "safe_mode_usage.json"

try:
    import fcntl as _fcntl
except ImportError:  # non-POSIX (never Termux): in-process lock only
    _fcntl = None

# Reliability sweep 2026-12-09: the usage/limits files are written by
# both the web Hub and the Termux runner, so load-modify-save under no
# lock lost updates (two processes read the same count, both add one,
# last writer wins). _file_lock() serialises processes with
# fcntl.flock on a sidecar lock file; _THREAD_LOCK serialises threads
# in this process. Without fcntl this degrades to the in-process lock.
_THREAD_LOCK = threading.RLock()


@contextlib.contextmanager
def _file_lock(lock_path):
    """Cross-process exclusive lock for one safe-mode file.

    Re-entrant per thread: _save_usage()/_save_limits() take the
    same lock their record_* callers already hold, and a second
    fcntl.flock on a new fd for the same file would block forever
    (flock locks live on the open file description, not the
    process), so a thread that already holds the lock just bumps a
    depth counter instead of flocking again.
    """
    import os
    lock_path = str(lock_path)
    held = getattr(_thread_state, "locks", None)
    if held is None:
        held = _thread_state.locks = {}
    if lock_path in held:
        held[lock_path][1] += 1
        try:
            yield
        finally:
            held[lock_path][1] -= 1
            if held[lock_path][1] <= 0:
                _release_lock_fd(lock_path, held)
        return
    fd = None
    if _fcntl is not None:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            _fcntl.flock(fd, _fcntl.LOCK_EX)
        except OSError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            fd = None
    _THREAD_LOCK.acquire()
    held[lock_path] = [fd, 1]
    try:
        yield
    finally:
        held[lock_path][1] -= 1
        if held[lock_path][1] <= 0:
            _release_lock_fd(lock_path, held)


def _release_lock_fd(lock_path, held):
    """Drop one held file lock: unlock + close fd, release RLock."""
    import os
    entry = held.pop(lock_path, None)
    fd = entry[0] if entry else None
    if fd is not None and _fcntl is not None:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
    _THREAD_LOCK.release()


_thread_state = threading.local()


def _atomic_write_json(path, obj):
    """Unique tmp name + fsync + atomic replace, mode 0600.

    The old fixed ".json.tmp" name let two writers clobber each
    other's tmp file, and the write was never fsynced, so a crash
    could leave a half-written usage file behind.
    """
    import os
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

DEFAULT_LIMITS = {
    "enabled": True,
    "max_matches_per_day": 8,
    "max_hours_per_run": 2.0,
    "pause_between_matches_sec": 300,
    "max_login_failures": 3,
}

BAN_PREFIX = "MajorLogin rejected:"

# --- Fast-cycle profile (Step 16, 2026-12-09) ---------------------------
# The user ordered faster cycling than ZX. GOODX_FAST_MODE=1 enables
# it; default off — every safe behaviour is unchanged when unset/0.
# Fast defaults: 60s between matches (was 300s), 24 matches/day
# (was 8). The run-length cap STAYS 2h (capped_hours, untouched)
# and the 3-active-squad cap STAYS (db / web routes, untouched).
# Overrides: GOODX_FAST_PAUSE_S, GOODX_FAST_DAILY_CAP.
# Validation — never uncapped: the daily cap must be a finite
# positive integer 1..100; an invalid value falls back to the safe
# daily cap with one log line. The pause must be a positive number;
# an invalid value falls back to 60s in fast mode / 300s in safe
# mode with one log line. Env is read through gojo_env so .env
# loading works (gojo_env.load_dotenv, once per process; real
# environment values always win over .env).
FAST_MODE_ENV = "GOODX_FAST_MODE"
FAST_PAUSE_ENV = "GOODX_FAST_PAUSE_S"
FAST_CAP_ENV = "GOODX_FAST_DAILY_CAP"
FAST_DEFAULT_PAUSE_S = 60
FAST_DEFAULT_DAILY_CAP = 24
FAST_MAX_DAILY_CAP = 100
_FAST_TRUTHY = ("1", "true", "yes", "on")
_DOTENV_LOADED = False


def _ensure_dotenv():
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    _DOTENV_LOADED = True
    try:
        from gojo_env import load_dotenv
        load_dotenv()
    except Exception:
        pass


def _parse_fast_cap(raw):
    """A fast daily cap from env, or None when it is not a finite
    positive integer 1..FAST_MAX_DAILY_CAP. Strings like 'inf',
    'nan', '24.5' and '0' are all invalid — never uncapped."""
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    # int("24.5") raises, but int(" 24 ") is fine; reject anything
    # that does not round-trip as a plain integer string.
    if str(raw).strip() not in (str(value), f"+{value}"):
        return None
    if not 1 <= value <= FAST_MAX_DAILY_CAP:
        return None
    return value


def _parse_fast_pause(raw):
    """A fast pause (seconds) from env, or None when it is not a
    finite positive number."""
    if raw is None:
        return None
    try:
        import math
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return int(value)


def _fast_values():
    """The fast pause (seconds) and daily cap parsed from the env
    overrides, with validation + fallbacks. Independent of whether
    fast mode is enabled, so a per-squad fast flag can use these
    values even when GOODX_FAST_MODE is unset. Invalid values fall
    back (pause -> 60s, cap -> safe cap) with one log line each;
    a missing override is just the fast default, no log line."""
    limits = load_limits()
    safe_cap = int(limits.get("max_matches_per_day",
                              DEFAULT_LIMITS["max_matches_per_day"]))
    pause_raw = os.environ.get(FAST_PAUSE_ENV)
    if pause_raw is None or str(pause_raw).strip() == "":
        pause = FAST_DEFAULT_PAUSE_S
    else:
        pause = _parse_fast_pause(pause_raw)
        if pause is None:
            logger.warning(
                "GOODX_FAST_PAUSE_S=%r is not a positive number — "
                "falling back to %ss between matches (fast default)",
                pause_raw, FAST_DEFAULT_PAUSE_S)
            pause = FAST_DEFAULT_PAUSE_S
    cap_raw = os.environ.get(FAST_CAP_ENV)
    if cap_raw is None or str(cap_raw).strip() == "":
        cap = FAST_DEFAULT_DAILY_CAP
    else:
        cap = _parse_fast_cap(cap_raw)
        if cap is None:
            logger.warning(
                "GOODX_FAST_DAILY_CAP=%r is not a finite positive "
                "integer 1-%s — falling back to the safe daily cap "
                "(%s matches/day)", cap_raw, FAST_MAX_DAILY_CAP, safe_cap)
            cap = safe_cap
    return int(pause), int(cap)


def fast_profile():
    """The resolved fast-cycle profile.

    Returns {"enabled", "pause_seconds", "daily_cap"} — the pause
    and cap in force for a fast squad when enabled, else the safe
    limits (pause from safe_mode.json, default 300s; cap from
    safe_mode.json, default 8), so callers can use this one dict
    either way. Invalid env values fall back (cap -> safe cap,
    pause -> 60s) with exactly one log line each; a missing
    override is just the fast default, no log line."""
    _ensure_dotenv()
    limits = load_limits()
    safe_pause = int(limits.get("pause_between_matches_sec",
                                DEFAULT_LIMITS["pause_between_matches_sec"]))
    safe_cap = int(limits.get("max_matches_per_day",
                              DEFAULT_LIMITS["max_matches_per_day"]))
    enabled = os.environ.get(FAST_MODE_ENV, "").strip().lower() \
        in _FAST_TRUTHY
    if not enabled:
        return {"enabled": False, "pause_seconds": safe_pause,
                "daily_cap": safe_cap}
    pause, cap = _fast_values()
    return {"enabled": True, "pause_seconds": int(pause),
            "daily_cap": int(cap)}


def fast_mode_enabled():
    """True only when GOODX_FAST_MODE enables the fast profile."""
    return bool(fast_profile()["enabled"])


def _resolve_fast(fast_mode):
    """A per-squad fast flag wins over env; None means 'read env'."""
    if fast_mode is not None:
        return bool(fast_mode)
    return fast_mode_enabled()


# --- ZX-pace profile (Step 19, 2026-12-09) ---------------------------
# GOODx+ZX: ZX's SPEED with GOODx's HONESTY. GOODX_ZX_PACE=1 enables
# it; default off — every safe behaviour is unchanged when unset/0.
# ZX-pace defaults: 5s between matches, 240 matches/day. The
# run-length cap STAYS 2h (capped_hours, untouched) and the
# 3-active-squad cap STAYS (db / web routes, untouched). ZX pace
# wins over fast mode when both are on — it is the faster profile.
# Overrides: GOODX_ZX_PACE_PAUSE_S (0..60, 0 = no wait),
# GOODX_ZX_PACE_DAILY_CAP (24..1000). Validation — never uncapped:
# an invalid pause falls back to 5s, an invalid cap to 240, each
# with one log line. Env is read through gojo_env like fast mode.
ZX_PACE_ENV = "GOODX_ZX_PACE"
ZX_PACE_PAUSE_ENV = "GOODX_ZX_PACE_PAUSE_S"
ZX_PACE_CAP_ENV = "GOODX_ZX_PACE_DAILY_CAP"
ZX_PACE_DEFAULT_PAUSE_S = 5
ZX_PACE_DEFAULT_DAILY_CAP = 240
ZX_PACE_MIN_DAILY_CAP = 24
ZX_PACE_MAX_DAILY_CAP = 1000
ZX_PACE_MAX_PAUSE_S = 60


def _parse_zx_pace_pause(raw):
    """A ZX-pace pause (seconds) from env, or None when it is not a
    finite number 0..ZX_PACE_MAX_PAUSE_S. 0 is valid (no wait); the
    real ZX engine re-searches in ~5 ms, we keep a 5 s default."""
    if raw is None:
        return None
    try:
        import math
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0 or value > ZX_PACE_MAX_PAUSE_S:
        return None
    return int(value)


def _parse_zx_pace_cap(raw):
    """A ZX-pace daily cap from env, or None when it is not a finite
    positive integer ZX_PACE_MIN_DAILY_CAP..ZX_PACE_MAX_DAILY_CAP."""
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if str(raw).strip() not in (str(value), f"+{value}"):
        return None
    if not ZX_PACE_MIN_DAILY_CAP <= value <= ZX_PACE_MAX_DAILY_CAP:
        return None
    return value


def _zx_pace_values():
    """The ZX-pace pause (seconds) and daily cap parsed from the env
    overrides, with validation + fallbacks. Independent of whether
    ZX pace is enabled, so a per-squad ZX-pace flag can use these
    values even when GOODX_ZX_PACE is unset. Invalid values fall
    back (pause -> 5s, cap -> 240) with one log line each; a
    missing override is just the ZX-pace default, no log line."""
    pause_raw = os.environ.get(ZX_PACE_PAUSE_ENV)
    if pause_raw is None or str(pause_raw).strip() == "":
        pause = ZX_PACE_DEFAULT_PAUSE_S
    else:
        pause = _parse_zx_pace_pause(pause_raw)
        if pause is None:
            logger.warning(
                "GOODX_ZX_PACE_PAUSE_S=%r is not a number 0-%s — "
                "falling back to %ss between matches (ZX-pace default)",
                pause_raw, ZX_PACE_MAX_PAUSE_S, ZX_PACE_DEFAULT_PAUSE_S)
            pause = ZX_PACE_DEFAULT_PAUSE_S
    cap_raw = os.environ.get(ZX_PACE_CAP_ENV)
    if cap_raw is None or str(cap_raw).strip() == "":
        cap = ZX_PACE_DEFAULT_DAILY_CAP
    else:
        cap = _parse_zx_pace_cap(cap_raw)
        if cap is None:
            logger.warning(
                "GOODX_ZX_PACE_DAILY_CAP=%r is not a finite positive "
                "integer %s-%s — falling back to %s matches/day "
                "(ZX-pace default)", cap_raw, ZX_PACE_MIN_DAILY_CAP,
                ZX_PACE_MAX_DAILY_CAP, ZX_PACE_DEFAULT_DAILY_CAP)
            cap = ZX_PACE_DEFAULT_DAILY_CAP
    return int(pause), int(cap)


def zx_pace_profile():
    """The resolved ZX-pace profile.

    Returns {"enabled", "pause_seconds", "daily_cap"} — the pause
    and cap in force for a ZX-pace squad when enabled, else the safe
    limits (pause from safe_mode.json, default 300s; cap from
    safe_mode.json, default 8), so callers can use this one dict
    either way. Invalid env values fall back (pause -> 5s, cap ->
    240) with exactly one log line each; a missing override is just
    the ZX-pace default, no log line."""
    _ensure_dotenv()
    limits = load_limits()
    safe_pause = int(limits.get("pause_between_matches_sec",
                                DEFAULT_LIMITS["pause_between_matches_sec"]))
    safe_cap = int(limits.get("max_matches_per_day",
                              DEFAULT_LIMITS["max_matches_per_day"]))
    enabled = os.environ.get(ZX_PACE_ENV, "").strip().lower() \
        in _FAST_TRUTHY
    if not enabled:
        return {"enabled": False, "pause_seconds": safe_pause,
                "daily_cap": safe_cap}
    pause, cap = _zx_pace_values()
    return {"enabled": True, "pause_seconds": int(pause),
            "daily_cap": int(cap)}


def zx_pace_enabled():
    """True only when GOODX_ZX_PACE enables the ZX-pace profile."""
    return bool(zx_pace_profile()["enabled"])


def _resolve_zx_pace(zx_pace):
    """A per-squad ZX-pace flag wins over env; None means 'read env'."""
    if zx_pace is not None:
        return bool(zx_pace)
    return zx_pace_enabled()


# --- ZX MAX profile (Step 20, 2026-12-10) ---------------------------
# Glory is PROVEN (~100 real server glory per bot per match, phone
# 2026-12-10 01:16), so volume is now THE multiplier: ZX MAX takes
# ZX's speed to the limit the user ordered. GOODX_ZX_MAX=1 enables
# it; default off — every safe behaviour is unchanged when unset/0.
# ZX MAX defaults: 0s between matches, 10000 matches/day. The
# run-length cap STAYS 2h (capped_hours, untouched) and the
# 3-active-squad cap STAYS (db / web routes, untouched). ZX MAX
# wins over ZX pace (Step 19) and fast mode (Step 16) when more
# than one is on — it is the fastest profile. Overrides:
# GOODX_ZX_MAX_PAUSE_S (0..60, 0 = no wait),
# GOODX_ZX_MAX_DAILY_CAP (1000..100000). Validation — never
# uncapped: an invalid pause falls back to 0s, an invalid cap to
# 10000, each with one log line. Env is read through gojo_env
# like fast mode / ZX pace. Concurrent stacking (early re-queue)
# is NOT part of this profile: it needs a restructure of
# squad_runner/br_worker/br_engine — see step20-zx-max-NOTES.md.
ZX_MAX_ENV = "GOODX_ZX_MAX"
ZX_STACK_ENV = "GOODX_ZX_STACK"
ZX_MAX_PAUSE_ENV = "GOODX_ZX_MAX_PAUSE_S"
ZX_MAX_CAP_ENV = "GOODX_ZX_MAX_DAILY_CAP"
ZX_MAX_DEFAULT_PAUSE_S = 0
ZX_MAX_DEFAULT_DAILY_CAP = 10000
ZX_MAX_MIN_DAILY_CAP = 1000
ZX_MAX_MAX_DAILY_CAP = 100000
ZX_MAX_MAX_PAUSE_S = 60


def _parse_zx_max_pause(raw):
    """A ZX MAX pause (seconds) from env, or None when it is not a
    finite number 0..ZX_MAX_MAX_PAUSE_S. 0 is valid (no wait) and
    is the default — MAX re-queues immediately."""
    if raw is None:
        return None
    try:
        import math
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0 or value > ZX_MAX_MAX_PAUSE_S:
        return None
    return int(value)


def _parse_zx_max_cap(raw):
    """A ZX MAX daily cap from env, or None when it is not a finite
    positive integer ZX_MAX_MIN_DAILY_CAP..ZX_MAX_MAX_DAILY_CAP."""
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if str(raw).strip() not in (str(value), f"+{value}"):
        return None
    if not ZX_MAX_MIN_DAILY_CAP <= value <= ZX_MAX_MAX_DAILY_CAP:
        return None
    return value


def _zx_max_values():
    """The ZX MAX pause (seconds) and daily cap parsed from the env
    overrides, with validation + fallbacks. Independent of whether
    ZX MAX is enabled, so a per-squad ZX MAX flag can use these
    values even when GOODX_ZX_MAX is unset. Invalid values fall
    back (pause -> 0s, cap -> 10000) with one log line each; a
    missing override is just the ZX MAX default, no log line."""
    pause_raw = os.environ.get(ZX_MAX_PAUSE_ENV)
    if pause_raw is None or str(pause_raw).strip() == "":
        pause = ZX_MAX_DEFAULT_PAUSE_S
    else:
        pause = _parse_zx_max_pause(pause_raw)
        if pause is None:
            logger.warning(
                "GOODX_ZX_MAX_PAUSE_S=%r is not a number 0-%s — "
                "falling back to %ss between matches (ZX MAX default)",
                pause_raw, ZX_MAX_MAX_PAUSE_S, ZX_MAX_DEFAULT_PAUSE_S)
            pause = ZX_MAX_DEFAULT_PAUSE_S
    cap_raw = os.environ.get(ZX_MAX_CAP_ENV)
    if cap_raw is None or str(cap_raw).strip() == "":
        cap = ZX_MAX_DEFAULT_DAILY_CAP
    else:
        cap = _parse_zx_max_cap(cap_raw)
        if cap is None:
            logger.warning(
                "GOODX_ZX_MAX_DAILY_CAP=%r is not a finite positive "
                "integer %s-%s — falling back to %s matches/day "
                "(ZX MAX default)", cap_raw, ZX_MAX_MIN_DAILY_CAP,
                ZX_MAX_MAX_DAILY_CAP, ZX_MAX_DEFAULT_DAILY_CAP)
            cap = ZX_MAX_DEFAULT_DAILY_CAP
    return int(pause), int(cap)


def zx_max_profile():
    """The resolved ZX MAX profile.

    Returns {"enabled", "pause_seconds", "daily_cap"} — the pause
    and cap in force for a ZX MAX squad when enabled, else the safe
    limits (pause from safe_mode.json, default 300s; cap from
    safe_mode.json, default 8), so callers can use this one dict
    either way. Invalid env values fall back (pause -> 0s, cap ->
    10000) with exactly one log line each; a missing override is
    just the ZX MAX default, no log line."""
    _ensure_dotenv()
    limits = load_limits()
    safe_pause = int(limits.get("pause_between_matches_sec",
                                DEFAULT_LIMITS["pause_between_matches_sec"]))
    safe_cap = int(limits.get("max_matches_per_day",
                              DEFAULT_LIMITS["max_matches_per_day"]))
    enabled = os.environ.get(ZX_MAX_ENV, "").strip().lower() \
        in _FAST_TRUTHY
    if not enabled:
        return {"enabled": False, "pause_seconds": safe_pause,
                "daily_cap": safe_cap}
    pause, cap = _zx_max_values()
    return {"enabled": True, "pause_seconds": int(pause),
            "daily_cap": int(cap)}


def zx_max_enabled():
    """True only when GOODX_ZX_MAX enables the ZX MAX profile."""
    return bool(zx_max_profile()["enabled"])


def _resolve_zx_max(zx_max):
    """A per-squad ZX MAX flag wins over env; None means 'read env'."""
    if zx_max is not None:
        return bool(zx_max)
    return zx_max_enabled()


def zx_stack_enabled():
    """True only when GOODX_ZX_STACK enables concurrent match stacking."""
    _ensure_dotenv()
    return os.environ.get(ZX_STACK_ENV, "").strip().lower() in _FAST_TRUTHY


def _resolve_zx_stack(zx_stack):
    """A per-squad ZX-stack flag wins over env; None means 'read env'."""
    if zx_stack is not None:
        return bool(zx_stack)
    return zx_stack_enabled()


def zx_stack_active(zx_stack=None, zx_max=None):
    """True only when stacking is on AND ZX MAX is on: stacking is a
    ZX MAX-only mode (it chains matches with 0s pause and fast ends).
    A per-squad flag uses the env for the other half when None."""
    return _resolve_zx_stack(zx_stack) and _resolve_zx_max(zx_max)


def effective_daily_cap(fast_mode=None, zx_pace=None, zx_max=None):
    """Daily match cap in force: the ZX MAX cap (default 10000)
    when ZX MAX is on, else the ZX-pace cap (default 240) when ZX
    pace is on, else the fast cap (default 24) when fast mode is
    on, else the safe cap (default 8). A per-squad flag uses its cap
    even when the env is off. ZX MAX wins over ZX pace wins over
    fast mode — MAX is the fastest profile."""
    _ensure_dotenv()
    if _resolve_zx_max(zx_max):
        return int(_zx_max_values()[1])
    if _resolve_zx_pace(zx_pace):
        return int(_zx_pace_values()[1])
    if _resolve_fast(fast_mode):
        return int(_fast_values()[1])
    return int(load_limits()["max_matches_per_day"])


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
    with _file_lock(ROOT / "safe_mode.json.lock"):
        _atomic_write_json(LIMITS_FILE, limits)
    return limits


def set_limits(**kwargs):
    """Save new limits. Raises ValueError on a bad value —
    nothing is saved then."""
    # Read-validate-write under the limits lock so two callers
    # cannot interleave (2026-12-09).
    with _file_lock(ROOT / "safe_mode.json.lock"):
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
            # Reliability sweep 2026-12-09: a hand-edited or corrupt
            # counter (e.g. "matches_finished": "abc") used to raise
            # ValueError out of record_login_failure() /
            # record_match_finished() and crash the caller. Coerce
            # every stored value here so later int() calls cannot fail.
            try:
                usage["matches_finished"] = max(
                    0, int(usage["matches_finished"] or 0))
            except (TypeError, ValueError):
                usage["matches_finished"] = 0
            clean_failures = {}
            for uid, count in usage["login_failures"].items():
                try:
                    clean_failures[str(uid)] = max(0, int(count or 0))
                except (TypeError, ValueError):
                    continue
            usage["login_failures"] = clean_failures
            usage["banned"] = {str(uid): str(msg)
                               for uid, msg in usage["banned"].items()}
            return usage
    except Exception:
        pass
    return _empty_usage(today)


def _save_usage(usage):
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
        _atomic_write_json(USAGE_FILE, usage)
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
    # The whole read-modify-write runs under the usage file lock so
    # a web + Termux race cannot lose a failure count (2026-12-09).
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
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
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
        usage = _load_usage()
        usage["login_failures"].pop(str(uid), None)
        _save_usage(usage)
    return usage


def clear_ban(uid):
    """Remove a recorded ban for a bot — manual only, for when
    the user checked in the game and the bot is fine. Returns
    True when something was cleared."""
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
        usage = _load_usage()
        removed = bool(usage["banned"].pop(str(uid), None))
        usage["login_failures"].pop(str(uid), None)
        if removed:
            _save_usage(usage)
    return removed


def record_match_finished(count=1):
    """Record finished matches for today (the daily-limit
    counter). Returns today's total."""
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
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
    with _file_lock(ROOT / "safe_mode_usage.json.lock"):
        usage = _load_usage()
        cleared = int(usage["matches_finished"] or 0)
        usage["matches_finished"] = 0
        _save_usage(usage)
    return {"date": usage["date"],
            "cleared": cleared,
            "matches_today": 0}


def can_start(fast_mode=None, zx_pace=None, zx_max=None):
    """Launch gate. Returns (ok, reason). Safe mode off means
    'ok, safe mode off' — the 24h auto-stop still applies, that
    limit is not safe mode's. A recorded ban, a bot at the
    login-failure limit, or the daily match limit all refuse
    with the exact reason. fast_mode=True applies the fast daily
    cap (default 24) to the gate; zx_pace=True applies the ZX-pace
    cap (default 240); zx_max=True applies the ZX MAX cap (default
    10000); None reads the env. ZX MAX wins over ZX pace wins over
    fast mode."""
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
    max_matches = effective_daily_cap(
        fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max)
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


def effective_pause_seconds(fast_mode=None, zx_pace=None, zx_max=None):
    """Seconds to wait between matches (reliability audit
    2026-12-09): the configured pause when safe mode is enabled,
    else 0. The BR runner waits max(lobby dwell, this) after every
    match; the CS runner takes it as --pause-between-matches.

    Step 16: fast mode (per-squad flag, else GOODX_FAST_MODE env)
    returns the fast pause (default 60s, GOODX_FAST_PAUSE_S
    override); an invalid fast pause falls back to 60s with one
    log line (fast_profile). Step 19: ZX pace (per-squad flag,
    else GOODX_ZX_PACE env) returns the ZX-pace pause (default
    5s, GOODX_ZX_PACE_PAUSE_S override 0..60); an invalid ZX-pace
    pause falls back to 5s with one log line. Step 20: ZX MAX
    (per-squad flag, else GOODX_ZX_MAX env) returns the ZX MAX
    pause (default 0s, GOODX_ZX_MAX_PAUSE_S override 0..60); an
    invalid ZX MAX pause falls back to 0s with one log line.
    ZX MAX wins over ZX pace wins over fast mode. Safe mode off
    still leaves 0."""
    _ensure_dotenv()
    if _resolve_zx_max(zx_max):
        return int(_zx_max_values()[0])
    if _resolve_zx_pace(zx_pace):
        return int(_zx_pace_values()[0])
    if _resolve_fast(fast_mode):
        return int(_fast_values()[0])
    limits = load_limits()
    if not limits.get("enabled"):
        return 0
    try:
        return max(0, int(limits["pause_between_matches_sec"]))
    except (TypeError, ValueError):
        return int(DEFAULT_LIMITS["pause_between_matches_sec"])


def daily_limit_reached(fast_mode=None, zx_pace=None, zx_max=None):
    """True when safe mode is on and today's recorded finished
    matches hit the daily limit (reliability audit 2026-12-09).
    The runners check this mid-run and stop instead of playing
    past the limit. Never raises. Step 16: fast_mode=True checks
    against the fast daily cap (default 24); None reads env.
    Step 19: zx_pace=True checks against the ZX-pace cap
    (default 240); ZX pace wins over fast mode. Step 20:
    zx_max=True checks against the ZX MAX cap (default 10000);
    ZX MAX wins over ZX pace wins over fast mode."""
    try:
        limits = load_limits()
        if not limits.get("enabled"):
            return False
        return matches_today() >= effective_daily_cap(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max)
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
    # Reliability sweep 2026-12-09: the "Never raises" promise did
    # not hold — the gojo_guild / guild_members imports at the top
    # of this function raised when either module was missing. Degrade
    # to a warning instead of crashing the caller (menu / Hub).
    try:
        import gojo_guild
        import guild_members
    except Exception:
        return {"status": "warn", "checks": [("guard", "unavailable — guild modules could not be imported")],
                "reasons": ["safe-mode guard could not load its guild helpers; launch gate still applies"],
                "guild": None, "limits": load_limits(),
                "matches_today": matches_today()}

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
    profile = fast_profile()
    return {"enabled": bool(limits.get("enabled")),
            "status": guard["status"],
            "matches_today": usage["matches_finished"],
            "max_matches_per_day": limits["max_matches_per_day"],
            "max_hours_per_run": limits["max_hours_per_run"],
            "pause_between_matches_sec":
                limits["pause_between_matches_sec"],
            "banned": len(usage["banned"]),
            "reasons": guard["reasons"],
            # Step 16: the fast profile in force (off by default).
            "fast_mode": bool(profile["enabled"]),
            "effective_daily_cap": int(profile["daily_cap"]),
            "effective_pause_seconds": int(profile["pause_seconds"])}
