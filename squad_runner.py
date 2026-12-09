"""GOJO Squad Runner Pipeline — Real Execution Engine.
No simulated data, no fake UIDs.
1. Real Garena Account Generation via GOJOXGEN (GOJO Paid Generator)
2. Real Guild Joining via skilluse / danger API & br_engine
3. Real 4-Man Squad Matchmaking & Homer Skill Execution via br_worker
"""

import os
import re
import sys
import json
import time
import asyncio
import traceback
from gojo_logging import get_logger

logger = get_logger(__name__)
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

try:
    import crypto_compat
    crypto_compat.ensure_crypto()
except Exception:
    pass

import db
import gojox_gen
import skilluse
import app
import br_engine
import homer_config
from br_match_deadline import (
    BR_MATCH_FALLBACK_EXIT_CODE, BR_MATCH_UNCONFIRMED_EXIT_CODE)

# Reliability audit 2026-12-09 — worker exit codes, and what the
# runner may claim about a match from each one:
#   0  — run_one_squad returned True with a server-confirmed end
#        (cmd103 for every member). The ONE code that counts as a
#        finished match.
#   76 — local sessions ended but the server end is unconfirmed
#        (br_match_deadline.BR_MATCH_UNCONFIRMED_EXIT_CODE). The
#        match is NOT counted, and the log must say "unconfirmed",
#        never "Match Done". Glory is still read from the server
#        (ticker refresh), never credited from this exit.
#   75 — the match-end fallback timer expired (server end
#        unconfirmed, local cleanup done). Not a finished match.
#   anything else nonzero — the worker failed (login, team, crash).
#        Not a finished match.
# Before this fix EVERY worker exit counted as a finished match in
# safe_mode (and logged "Match Done"), so failed and unconfirmed
# matches burned the daily limit and looked like played rounds.


def classify_worker_exit(rc):
    """What a br_worker exit code means: "finished", "unconfirmed"
    or "failed". Only "finished" may be counted as a played match."""
    if rc == 0:
        return "finished"
    if rc == BR_MATCH_UNCONFIRMED_EXIT_CODE:
        return "unconfirmed"
    return "failed"


# Search timeout (Step 16 Team A, 2026-12-09): a worker that is
# stuck searching — no team formed, no match found — for this long
# with no team/match progress is restarted (same path as a rebuild)
# instead of waiting for the 10-min stale sweep. The clock resets
# on any team/match progress line and stops entirely once a match
# has started, so a slow-but-moving search and a running match are
# never cut off.
SEARCH_TIMEOUT_SECONDS = 45
SEARCH_PROGRESS_MARKERS = (
    "Tcp Connected",
    "Lobby hold",
    "Team create packet sent",
    "Teamcode",
    "Team response observed",
    "Team 4/4",
)
SEARCH_MATCH_MARKERS = (
    "Match Started",
    "assignment:",
)


def is_search_progress_line(line):
    """True when a worker stdout line proves the search is moving
    (a TCP connected, the team is forming, a member joined)."""
    text = str(line or "")
    return any(m in text for m in SEARCH_PROGRESS_MARKERS)


def is_match_started_line(line):
    """True when a worker stdout line proves a match exists, so the
    search phase is over and the search timeout no longer applies."""
    text = str(line or "")
    return any(m in text for m in SEARCH_MATCH_MARKERS)


def search_timeout_log(elapsed_seconds):
    """Plain log line for a search-timeout restart."""
    return (f"[Search timeout] No team/match for {elapsed_seconds:g}s — "
            f"restarting the search cycle (same as a rebuild).")


def parse_stack_line(line):
    """Parse one br_worker [STACK-...] stdout line into an event
    dict, or None when the line is not a stack event. Pure function
    (tested). The engine (br_engine._emit_stack_event) prints one
    line per stacked event; the runner parses them mid-run so it can
    record a glory delta per match while the worker stays alive.
    Shapes:
      [STACK-ATTEMPT] m1 forming
      [STACK-ATTEMPT-FAILED] m1 assignment
      [STACK-MATCH-START] m1 (2 live)
      [STACK-MATCH-END] m1 confirmed_103 match_end_103
      [STACK-REJECTED] assignment — second team formation failed ...
      [STACK-FALLBACK] sequential — stacking disabled for this run"""
    text = str(line or "").strip()
    if text.startswith("[STACK-ATTEMPT-FAILED]"):
        parts = text[len("[STACK-ATTEMPT-FAILED]"):].strip().split(None, 1)
        return {"kind": "attempt_failed",
                "match_id": parts[0] if parts else None,
                "reason": parts[1] if len(parts) > 1 else None}
    if text.startswith("[STACK-ATTEMPT]"):
        parts = text[len("[STACK-ATTEMPT]"):].strip().split()
        return {"kind": "attempt",
                "match_id": parts[0] if parts else None}
    if text.startswith("[STACK-MATCH-START]"):
        rest = text[len("[STACK-MATCH-START]"):].strip()
        parts = rest.split()
        live = None
        m = re.search(r"\((\d+) live\)", rest)
        if m:
            live = int(m.group(1))
        return {"kind": "match_start",
                "match_id": parts[0] if parts else None,
                "live": live}
    if text.startswith("[STACK-MATCH-END]"):
        parts = text[len("[STACK-MATCH-END]"):].strip().split(None, 2)
        return {"kind": "match_end",
                "match_id": parts[0] if parts else None,
                "outcome": parts[1] if len(parts) > 1 else None,
                "reason": parts[2] if len(parts) > 2 else None}
    if text.startswith("[STACK-REJECTED]"):
        rest = text[len("[STACK-REJECTED]"):].strip()
        return {"kind": "rejected",
                "reason": rest.split()[0] if rest.split() else None}
    if text.startswith("[STACK-FALLBACK]"):
        return {"kind": "fallback"}
    return None


# Fast-queue auth backoff (2026-12-09): the 24/7 loop used to retry
# a failed parallel session auth every 1.2s forever, hammering the
# login endpoint while it was rate-limiting us (MajorLogin HTTP 400 /
# guest-token grant HTTP 429). The wait now grows with consecutive
# failed-auth rounds: 1.2 -> 5 -> 15 -> 30 -> 60s (cap). The first
# retry is still 1.2s (happy path unchanged); a full 4/4 login
# resets the streak to zero.
AUTH_BACKOFF_LADDER = (1.2, 5.0, 15.0, 30.0, 60.0)


def auth_backoff_seconds(consecutive_failures):
    """Wait before the next fast-queue auth retry after this many
    consecutive failed-auth rounds. Pure function (tested):
    1 -> 1.2s, 2 -> 5s, 3 -> 15s, 4 -> 30s, 5+ -> 60s (cap)."""
    try:
        n = int(consecutive_failures)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return AUTH_BACKOFF_LADDER[0]
    return AUTH_BACKOFF_LADDER[min(n - 1, len(AUTH_BACKOFF_LADDER) - 1)]


def classify_auth_rate_limit(reason):
    """Plain label when a login-failure reason names a rate-limit /
    MajorLogin-400 cause, else None.

    The login layer (nggl_core) prints the HTTP status but raises
    only a generic LoginFailure, so a 400/429 usually arrives here
    as the generic 'NGGL login failed...' text — that text is
    login-shaped (see is_login_shaped_failure), not labelled here;
    this only labels reasons that actually name the cause."""
    text = str(reason or "").lower()
    if "429" in text or "rate limit" in text or "too many requests" in text:
        return "guest token grant rate-limited (429)"
    if "400" in text or "majorlogin" in text:
        return "MajorLogin rejected (HTTP 400)"
    return None


def is_login_shaped_failure(reason):
    """True when a failure reason looks like a login-endpoint
    refusal (rate-limit / MajorLogin / guest-token) rather than a
    ban: ban-shaped reasons go to the replacement path at full
    speed, everything login-shaped backs off. The generic NGGL
    failure text counts — it is the observable form of a 400/429
    here, because nggl_core returns None on both and app.login
    raises the same generic LoginFailure for either."""
    text = str(reason or "").lower()
    if not text:
        return False
    if any(k in text for k in ("banned", "suspended", "frozen",
                               "ranking_banned", "protection bypass",
                               "account banned")):
        return False
    return ("nggl login failed" in text or "login failed" in text
            or "majorlogin" in text or "guest token" in text
            or "429" in text or "400" in text
            or "rate limit" in text or "too many requests" in text)


def auth_backoff_label(reasons):
    """One plain label for this round's failures: the exact cause
    when a reason names 400/429, else the honest generic wording
    (the login layer reports only a generic failure for those)."""
    for reason in (reasons or []):
        label = classify_auth_rate_limit(reason)
        if label:
            return label
    return ("login failing — MajorLogin 400 / guest-token 429 "
            "are the usual causes")


def is_cs_match_finished(line):
    """True only for the CS runner's real success line,
    "═══ MATCH #N finished ═══". A failed match prints
    "═══ MATCH #N failed ═══" (skilluse.py) and must not match:
    the old substring check ("MATCH #" and "finished") would also
    have matched a "did not finish" wording."""
    return "MATCH #" in line and " finished " in line


def br_worker_env(zx_pace, zx_max, zx_stack=False):
    """Env for the br_worker subprocess: the squad's resolved pace
    flags are set explicitly, "1" or "0", never inherited blindly
    — an unchecked Hub box must turn the child's ZX pace / ZX MAX
    off even when the env says on. The engine inside the child
    reads GOODX_ZX_PACE / GOODX_ZX_MAX when its zx_pace / zx_max
    argument is None, which is how the worker gets them
    (br_worker passes no pace flags). Step 21: same rule for the
    GOODX_ZX_STACK flag (the runner, not the engine, decides to
    spawn a stacked worker — the env only keeps the child's view
    honest)."""
    env = dict(os.environ)
    env["GOODX_ZX_PACE"] = "1" if zx_pace else "0"
    env["GOODX_ZX_MAX"] = "1" if zx_max else "0"
    env["GOODX_ZX_STACK"] = "1" if zx_stack else "0"
    return env


def post_match_dwell_seconds(fast_mode=None, zx_pace=None, zx_max=None):
    """Seconds to hold between matches (reliability audit
    2026-12-09): the longer of the squad-lifecycle lobby dwell and
    safe mode's pause between matches. Safe mode off (or unset)
    leaves the lifecycle dwell alone. Step 16: fast_mode=True (or
    GOODX_FAST_MODE env when None) uses the fast pause (60s). Step
    19: zx_pace=True (or GOODX_ZX_PACE env when None) uses the
    ZX-pace pause (5s); ZX pace wins over fast mode. Step 20:
    zx_max=True (or GOODX_ZX_MAX env when None) returns 0 — MAX
    skips the lobby dwell too, so the squad re-queues immediately
    (the next round still re-opens lobby sessions and holds in the
    lobby before team create inside the worker; the dwell sleep
    itself checks nothing, it is only a pause). ZX MAX wins over
    ZX pace wins over fast mode."""
    try:
        import safe_mode as _sm
        if _sm._resolve_zx_max(zx_max):
            return 0
    except Exception:
        if zx_max:
            return 0
    try:
        import squad_lifecycle as _lc
        dwell = _lc.post_match_lobby_seconds()
    except Exception:
        dwell = 5
    try:
        import safe_mode as _sm
        dwell = max(dwell, _sm.effective_pause_seconds(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max))
    except Exception:
        pass
    return dwell


async def _record_match_glory(task_id, match_index, before, guild_id):
    """Record one match's live glory delta (Step 16): await a fresh
    post-match live read (the same refresh_and_snapshot the ticker
    uses), then store {match_index, before, after, delta} in
    glory_history.json. before is the last known live total at
    match start; after is None ('not measured', never 0) when the
    refresh did not land a fresh read — a failed refresh, or a
    refresh that never ran because its lock was held, records
    before + 'not measured'. Returns the entry dict, or None when
    nothing could be recorded. Never raises into the match loop."""
    after = None
    try:
        import glory_live
        cache = getattr(glory_live, "_CACHE", None)
        attempt_before = cache.get("last_attempt_ts") \
            if isinstance(cache, dict) else None
        await glory_live.refresh_and_snapshot(str(guild_id))
        try:
            status = glory_live.get_status()
        except Exception:
            status = {}
        attempt_after = cache.get("last_attempt_ts") \
            if isinstance(cache, dict) else None
        fresh_attempt = (attempt_before is None
                         or attempt_after is None
                         or attempt_after > attempt_before)
        if (status.get("last_error") is None
                and status.get("total") is not None
                and fresh_attempt):
            after = status["total"]
    except Exception:
        after = None
    try:
        import glory_history
        return glory_history.record_match_glory(
            match_index, before, after, str(guild_id))
    except Exception:
        return None


def effective_stop_seconds():
    """Run length this pipeline enforces (reliability audit
    2026-12-09): min(SQUAD_AUTO_STOP_SECONDS, safe mode's
    max-hours cap). Centralised here so the web launches get the
    cap too — before this fix only termux_runner applied it and
    the web path always ran the full 24h."""
    seconds = SQUAD_AUTO_STOP_SECONDS
    try:
        import safe_mode as _sm
        capped_h, _was = _sm.capped_hours(seconds / 3600.0)
        seconds = int(capped_h * 3600)
    except Exception:
        pass
    return max(1, int(seconds))

# Global telemetry for live admin dashboard
CANCELLED_TASKS = set()

# ══════════════════════════════════════════════════════════════════════════════
# 24-HOUR AUTO-STOP: har squad launch/resume ke 24 ghante baad apne aap band ho jayega
# ══════════════════════════════════════════════════════════════════════════════
SQUAD_AUTO_STOP_SECONDS = 24 * 60 * 60  # 24 hours
SKIP_LIKE = False  # set by --no-like: skip STEP 1.5 (bots already liked)


def _task_started_at(task):
    """Task ka DB created_at (UTC) epoch seconds mein; warna current time."""
    raw = (task or {}).get("created_at")
    if raw:
        try:
            from datetime import datetime, timezone
            dt = datetime.strptime(str(raw), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            pass
    return time.time()


def _format_duration(seconds):
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _trigger_post_match_glory_refresh(guild_id):
    """Schedule a fresh live glory read after a match ends, so the
    ticker shows the new server total instead of the pre-match one
    (glory ticker fix 2026-12-09: the ticker froze at 428 across
    Rounds 1-3 because nothing ever refreshed on match end).

    Fire-and-forget: the refresh runs in the background and never
    blocks the 1.2s re-join, and never raises into the match loop.
    Returns the task, or None when no loop is running / refresh
    could not be scheduled. The match's own glory is still NOT
    measured from worker stdout (audit C7) - the refresh reads the
    server (GetClanMainPageInfo) and the ticker shows what it
    returns, nothing invented.
    """
    try:
        import glory_live
    except Exception:
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    try:
        return loop.create_task(
            glory_live.refresh_and_snapshot(str(guild_id)))
    except Exception:
        return None


async def _terminate_running_worker(task_id):
    """Running br_worker subprocess ko gracefully terminate/kill karo.

    Reliability audit 2026-12-09: always wait() after the kill so
    the child is reaped — the old code left a zombie behind (the
    event loop only reaps a subprocess when somebody awaits its
    wait())."""
    info = TELEMETRY.get("running_tasks", {}).get(task_id) or {}
    proc = info.get("proc")
    if proc is not None:
        try:
            if proc.returncode is None:
                proc.terminate()
                await asyncio.sleep(0.3)
                if proc.returncode is None:
                    proc.kill()
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except Exception:
                    pass
        except Exception:
            pass
    return proc

TELEMETRY = {
    "active_bots": 0,
    "active_squads": 0,
    "guilds_boosted": set(),
    # Audit C7: glory is NOT measured anywhere in the code. The old
    # counter was fabricated (+100 per match from stdout/exit code).
    # It is None (unknown) until a server-parsed glory value exists.
    "total_glory_farmed": None,
    "running_tasks": {}
}


# v7 multi-user: one account-generation at a time. account_<region>.json is
# a single shared file per region - two concurrent generations would mix
# accounts from two different users/guilds into it.
_GEN_LOCK = asyncio.Lock()

try:
    import fcntl
except ImportError:  # e.g. Windows: no fcntl; degrade with a warning
    fcntl = None  # type: ignore


class _RegionFileLock:
    """Cross-process lock (audit M12) for the shared per-region account
    file. The asyncio lock above only serialises coroutines in THIS
    process; a concurrent Termux run, web run, or second process would
    still interleave writes. This lock uses fcntl.flock on a
    `account_<region>.lock` file, acquired non-blockingly in a loop so
    the event loop is never blocked. When fcntl is unavailable the
    lock degrades to a logged warning (in-process lock only) rather
    than crashing — the race is then unprotected, and the warning
    says so.
    """

    def __init__(self, region: str):
        self._path = Path(f"account_{str(region).lower()}.lock")
        self._fd = None

    async def __aenter__(self):
        if fcntl is None:
            logger.warning(
                "fcntl unavailable: per-region account file lock is "
                "in-process only; concurrent processes may interleave writes")
            return self
        self._fd = os.open(str(self._path), os.O_CREAT | os.O_RDWR, 0o600)
        while True:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                await asyncio.sleep(0.05)

    async def __aexit__(self, *exc):
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(self._fd)
            except Exception:
                pass
            self._fd = None
        return False


async def generate_real_squad_accounts(region: str, count: int = 4, task_id: int = None):
    """Generate 100% real Garena accounts using GOJOXGEN with live incremental database persistence."""
    saved_accounts = []

    async def on_gen_progress(status, acc_data, idx):
        if not task_id:
            return
        if status == "account_ready" and acc_data:
            if not any(a.get("uid") == acc_data.get("uid") for a in saved_accounts):
                acc_copy = dict(acc_data)
                acc_copy["slot"] = len(saved_accounts) + 1
                acc_copy["is_leader"] = (len(saved_accounts) == 0)
                saved_accounts.append(acc_copy)

                db.update_squad_task(
                    task_id,
                    status="generating",
                    accounts_json=json.dumps(saved_accounts),
                    log_message=f"[Garena Gen] [{len(saved_accounts)}/{count}] Real ID Created: UID {acc_data.get('uid')} ({acc_data.get('name')})"
                )
        elif status == "generating_bot":
            db.update_squad_task(
                task_id,
                status="generating",
                log_message=f"[Garena Gen] [{idx}/{count}] Generating Real Garena Bot #{idx}..."
            )

    # Both locks cover generation AND the per-task file write below:
    # the asyncio lock serialises this process, the file lock (M12)
    # serialises other processes sharing the per-region account file.
    async with _GEN_LOCK, _RegionFileLock(region):
        accounts = await gojox_gen.generate_squad(region=region, count=count, progress_cb=on_gen_progress)
        # v7: per-task backup, so one user's bots never overwrite another's.
        # Audit C10: written encrypted via gojo_storage when a storage key
        # is set (0600 atomic write either way); no live reader exists for
        # this file — read it back with gojo_storage.load_json_file.
        if task_id is not None and accounts:
            try:
                import gojo_storage
                gojo_storage.save_json_file(
                    f"account_{str(region).lower()}_task{task_id}.json", accounts)
            except Exception:
                logger.exception("Failed to write per-task account file")
    return accounts


async def _run_cs_pipeline(task_id, region, guild_id, guild_name,
                           squad_deadline, stop_seconds=None,
                           fast_mode=None, zx_pace=None, zx_max=None):
    """Clash Squad (mode 15) via the real Squad CS Bot — Step 15.

    Runs homer_player/skilluse.py ("Squad CS Bot — FINAL v3") as a
    subprocess with --matches 0 (keep playing until the runner's own
    8h RUN_TIME_LIMIT), streams its stdout into the task log, and
    monitors it until the 24h squad deadline, a delete, or the runner
    exiting on its own. The runner logs in and joins the clan itself
    from homer_player/accounts.json — no BR generation / like / join
    steps run for CS, and no BR match is ever started as a fallback.

    Finished matches are counted from the runner's own log lines
    ("MATCH #N finished"), each one recorded in safe_mode and followed
    by a live glory refresh, exactly like a finished BR match.

    Honest limits: the runner stops by itself after 8h and moves its
    accounts to used_accounts.json, so one CS launch plays at most
    ~8h — launch a fresh CS squad to play more. The 8h limit and the
    used-accounts move are the runner's own behaviour, not invented
    here, and this function does NOT relaunch it or move accounts back.
    """
    import cs_launch

    ok, message, count = cs_launch.check_cs_prerequisites()
    if not ok:
        # Refused: the execute_squad_pipeline handler marks the task
        # failed and refunds the token. No BR match was started.
        raise RuntimeError(message)

    roster = cs_launch.cs_roster_accounts(region)
    db.update_squad_task(
        task_id,
        status="running",
        accounts_json=json.dumps(roster),
        log_message=(
            f"Clash Squad (mode 15) — Squad CS Bot v3, {count} account(s) "
            f"in homer_player/accounts.json. The runner uses its own "
            f"accounts and joins Guild {guild_id} itself; no BR fallback."
        ),
    )
    if task_id in TELEMETRY["running_tasks"]:
        TELEMETRY["running_tasks"][task_id]["accounts"] = roster

    # Same env the menu launcher sets (gojo_menu._run): the protobuf
    # decoder needs the pure-Python implementation here.
    env = dict(os.environ)
    env.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
    # Reliability audit 2026-12-09: safe mode's pause between
    # matches is passed to the CS runner (--pause-between-matches);
    # before this fix CS re-queued after its own 10-20s no matter
    # what the pause setting said. Step 16: a fast squad passes
    # the fast pause (60s). Step 20: a ZX MAX squad passes the
    # ZX MAX pause (0s).
    try:
        import safe_mode as _sm_pause
        _cs_pause = _sm_pause.effective_pause_seconds(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max)
    except Exception:
        _cs_pause = 0
    cmd = [sys.executable, "-u"] + cs_launch.cs_command(
        region, guild_id, pause_seconds=_cs_pause)
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(ROOT),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    if task_id in TELEMETRY["running_tasks"]:
        TELEMETRY["running_tasks"][task_id]["proc"] = proc

    # The runner prints ANSI colours; strip them so the Hub log stays
    # readable. Lines are capped like the BR worker's (8192 bytes in,
    # 300 chars shown).
    _ansi = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
    matches_finished = 0
    auto_stopped = False
    cancelled = False
    limit_reached = False
    try:
        while True:
            if task_id in CANCELLED_TASKS:
                cancelled = True
                break
            fresh = db.get_squad_task(task_id)
            if not fresh or fresh.get("status") in ("deleted", "cancelled"):
                cancelled = True
                break
            remaining = squad_deadline - time.time()
            if remaining <= 0:
                auto_stopped = True
                await _terminate_running_worker(task_id)
                break
            try:
                line_bytes = await asyncio.wait_for(
                    proc.stdout.readline(), timeout=min(remaining, 5.0))
            except asyncio.TimeoutError:
                continue
            if not line_bytes:
                break
            line = _ansi.sub(
                "", line_bytes[:8192].decode("utf-8", errors="replace")
            ).strip()
            if not line:
                continue
            db.update_squad_task(
                task_id,
                status="running",
                log_message=f"[CS R#{matches_finished + 1}] {line[:300]}",
            )
            if is_cs_match_finished(line):
                matches_finished += 1
                if task_id in TELEMETRY["running_tasks"]:
                    TELEMETRY["running_tasks"][task_id]["round"] = (
                        matches_finished + 1)
                try:
                    import safe_mode as _sm
                    _sm.record_match_finished(1)
                except Exception:
                    pass
                # Step 16: glory per match. before is the last
                # known live total at this match's end (pre-refresh);
                # the recording runs in the background so the CS
                # stdout loop is never blocked by the live read,
                # and a failed read records before + 'not measured'.
                try:
                    import glory_live as _gl_cs
                    _cs_before = _gl_cs.get_total()
                except Exception:
                    _cs_before = None
                try:
                    asyncio.create_task(_record_match_glory(
                        task_id, matches_finished, _cs_before, guild_id))
                except Exception:
                    _trigger_post_match_glory_refresh(guild_id)
                # Reliability audit 2026-12-09: daily match limit,
                # enforced mid-run — the run stops here instead of
                # playing past it until the deadline.
                try:
                    import safe_mode as _sm2
                    if _sm2.daily_limit_reached(
                            fast_mode=fast_mode, zx_pace=zx_pace,
                            zx_max=zx_max):
                        limit_reached = True
                        await _terminate_running_worker(task_id)
                        break
                except Exception:
                    pass
    finally:
        # Safety net: the CS process must be gone before returning.
        # (Delete-squad already terminates it; this covers auto-stop
        # and the runner exiting on its own.) Wait after the kill so
        # no zombie is left behind (reliability audit 2026-12-09).
        try:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except Exception:
                    proc.kill()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5.0)
                    except Exception:
                        pass
        except Exception:
            pass

    if cancelled:
        # Delete-squad removes the task row; leave the status alone.
        return
    if limit_reached:
        try:
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except Exception:
            pass
        db.update_squad_task(
            task_id,
            status="completed",
            log_message=(
                "[Safe mode] Daily match limit reached — Clash Squad "
                f"run stopped after {matches_finished} match(es) "
                "today. (Glory: unknown — not measured in this build.)"
            ),
        )
        return
    if auto_stopped:
        try:
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except Exception:
            pass
        db.update_squad_task(
            task_id,
            status="completed",
            log_message=(
                f"[Auto-Stop] {_format_duration(stop_seconds or SQUAD_AUTO_STOP_SECONDS)} complete — Clash Squad run "
                f"stopped after {matches_finished} match(es). "
                "(Glory: unknown — not measured in this build.)"
            ),
        )
        return
    rc = proc.returncode
    if rc is None:
        try:
            rc = await asyncio.wait_for(proc.wait(), timeout=5.0)
        except Exception:
            rc = "?"
    # Reliability audit 2026-12-09: a nonzero exit is a failure, not
    # a clean end — the old code marked a crashed runner completed.
    _cs_status = "completed" if rc == 0 else "failed"
    db.update_squad_task(
        task_id,
        status=_cs_status,
        log_message=(
            f"Clash Squad run ended (exit code {rc}) after "
            f"{matches_finished} match(es). The CS runner stops by "
            f"itself after 8h (its own RUN_TIME_LIMIT) and moves its "
            f"accounts to used — launch a fresh CS squad to play more."
        ),
    )


# Stale-squad liveness (2026-12-09): while a pipeline is genuinely
# alive it refreshes its squad row's heartbeat every 60s (and records
# its own pid at start). A row whose heartbeat is older than 10
# minutes (db.STALE_SQUAD_HEARTBEAT_SECONDS) is treated as dead by
# db.sweep_stale_squads() — which runs before the launch cap count
# and before startup resume — so a killed worker never blocks a
# launch or gets re-resumed. The loop is a background task of the
# pipeline: it runs during CS too, and through every sleep/dwell.
HEARTBEAT_INTERVAL_SECONDS = 60


async def _heartbeat_loop(task_id: int):
    """Refresh this squad's DB heartbeat until cancelled.

    Cancelled from execute_squad_pipeline's finally block. A
    heartbeat failure (e.g. DB locked) is logged, never fatal: the
    pipeline keeps playing, and the worst case is the sweep treats
    a live squad as stale after 10 silent minutes — the same
    window a crashed worker needs to be cleared.
    """
    try:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
            try:
                db.touch_squad_heartbeat(task_id)
            except Exception:
                logger.exception(
                    "Heartbeat update failed for squad task %s", task_id)
    except asyncio.CancelledError:
        pass


def _stacked_cap_reached(fast_mode=None, zx_pace=None, zx_max=None):
    """Daily-cap check for the stacked pipeline, called once per
    finished match (Step 21): True when safe_mode says the daily
    match limit is reached. Never raises — a safe_mode error means
    'not reached' (the run continues; the launch gate and the
    per-round check are the backstops)."""
    try:
        import safe_mode as _sm_cap
        return bool(_sm_cap.daily_limit_reached(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max))
    except Exception:
        return False


async def _auth_one_account(acc, task_id, auth_fail_reason, slot=0):
    """One account's login for the stacked pipeline (Step 21): the
    same two-attempt login the sequential loop's _auth_one does
    (cached, then fresh), staggered 1s per slot, recording the
    failure reason by UID. Returns bridge_data, or None. The
    sequential loop keeps its own closure; this is the module-level
    twin for the stacked pipeline."""
    if slot:
        await asyncio.sleep(slot * 1.0)
    uid_lbl = acc.get("uid", "?")
    for force in (False, True):
        try:
            ad = await app.login(acc, force_fresh=force)
            return app.bridge_data(ad)
        except Exception as exc:
            if not force:
                continue
            auth_fail_reason[str(uid_lbl)] = str(exc)
            db.update_squad_task(
                task_id,
                status="running",
                log_message=f"[Auth] UID {uid_lbl} login failed ({type(exc).__name__}: {exc})"
            )
            return None


async def _run_stacked_br_pipeline(task_id, region, guild_id, guild_name, squad_deadline, stop_seconds=None, fast_mode=None, zx_pace=None, zx_max=None, accounts=None):
    """Stacked BR match loop (Step 21): one long-lived br_worker
    runs stacked matches for this squad; the runner streams its
    [STACK-...] lines, records a glory delta per match end, and
    enforces the daily cap per match.

    Auth windows: the worker's accounts are re-authenticated every
    ~40 min (2400s TTL, the sequential loop's cache window) or
    whenever the worker exits; a short auth (<4) backs off on the
    login ladder and, after 10 straight failed rounds, replaces
    ban-shaped bots — the same rules as the sequential loop, minus
    the member-drop grace and the 3/4 relogin (a stacked worker
    holds live matches; re-authing mid-window would re-form a
    second team under it). The worker holds ONE auth payload for
    its whole life: after the 40-min window it is restarted when
    no match is live, and a stale-token formation failure is a
    normal failed attempt (3 in a row stop the worker; the runner
    respawns it with fresh auth).

    Search timeout: the 45s clock runs only while NO match is live;
    a forming attempt that stalls while a match is live is left to
    the engine's own 180s assignment timeout (which reports the
    rejection and falls back). The worker is never killed while a
    match is live.

    Glory: one _record_match_glory per [STACK-MATCH-END] (finished
    + unconfirmed only — a failed worker exit records nothing).
    The 'before' is the last known live total; the delta is the
    server's own read, never a terminal count. A match whose worker
    is terminated mid-match (auto-stop / delete) gets no delta —
    its glory, if any, lands in the next recorded match's delta.

    Ends on: delete/cancel, the 2h deadline, the daily cap, or 3
    worker lifetimes in a row without any match starting (anti-spin).
    """
    worker_file = ROOT / "br_worker.py"
    stop_label = _format_duration(stop_seconds) if stop_seconds else "2h"
    accounts = list(accounts or [])
    last_glory_total = None
    stacked_match_no = 0
    cached_authenticated = None
    cached_auth_time = 0
    auth_fail_streak = {}
    auth_fail_reason = {}
    auth_backoff_rounds = 0
    BAN_FAIL_THRESHOLD = 10
    BAN_KEYWORDS = ("banned", "suspended", "frozen", "ranking_banned", "protection bypass", "account banned", "403")

    def _is_ban_error(_txt):
        _t = str(_txt or "").lower()
        return any(_k in _t for _k in BAN_KEYWORDS)

    replacements_made = 0
    MAX_REPLACEMENTS = 10
    worker_exits_without_match = 0

    while True:
        # Guards (same as the sequential loop): cancelled/deleted,
        # the 2h deadline, the daily cap.
        if task_id in CANCELLED_TASKS:
            break
        fresh_task = db.get_squad_task(task_id)
        if not fresh_task or fresh_task.get("status") in ("deleted", "cancelled"):
            break
        if fresh_task.get("guild_name"):
            guild_name = fresh_task["guild_name"]
        remaining = squad_deadline - time.time()
        if remaining <= 0:
            db.update_squad_task(
                task_id,
                status="completed",
                log_message=f"[Auto-Stop] {stop_label} complete — squad apne aap band ho gaya. (Glory: unknown — not measured in this build.)"
            )
            break
        if _stacked_cap_reached(
                fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max):
            db.update_squad_task(
                task_id,
                status="completed",
                log_message="[Safe mode] Daily match limit reached — squad stopped. (Glory: unknown — not measured in this build.)"
            )
            break

        # ---- Auth window (2400s TTL, same as the sequential loop) ----
        if not cached_authenticated or (time.time() - cached_auth_time > 2400):
            db.update_squad_task(
                task_id,
                status="running",
                log_message="[Stack] Parallel session auth for all 4 IDs..."
            )
            auth_results = await asyncio.gather(
                *[_auth_one_account(acc, task_id, auth_fail_reason, slot)
                  for slot, acc in enumerate(accounts)])
            authenticated = [a for a in auth_results if a is not None]
            if len(authenticated) >= 4:
                cached_authenticated = authenticated
                cached_auth_time = time.time()
                auth_backoff_rounds = 0
            else:
                cached_authenticated = None
                failed_accs = []
                ok_uids = set()
                try:
                    for _acc, _res in zip(accounts, auth_results):
                        if _res is None:
                            failed_accs.append(_acc)
                        else:
                            ok_uids.add(str(_res.get("uid") or _acc.get("uid") or ""))
                except Exception:
                    failed_accs = []
                for _acc in accounts:
                    _uid = str(_acc.get("uid") or "")
                    if _uid in ok_uids:
                        auth_fail_streak[_uid] = 0
                    elif _acc in failed_accs:
                        auth_fail_streak[_uid] = auth_fail_streak.get(_uid, 0) + 1
                dead = [_a for _a in failed_accs if auth_fail_streak.get(str(_a.get("uid") or ""), 0) >= BAN_FAIL_THRESHOLD or (auth_fail_streak.get(str(_a.get("uid") or ""), 0) >= 1 and _is_ban_error(auth_fail_reason.get(str(_a.get("uid") or ""), "")))]
                _fail_reasons = [
                    auth_fail_reason.get(str(_a.get("uid") or ""), "")
                    for _a in failed_accs]
                if any(is_login_shaped_failure(_r) for _r in _fail_reasons):
                    auth_backoff_rounds += 1
                    _auth_wait = auth_backoff_seconds(auth_backoff_rounds)
                else:
                    auth_backoff_rounds = 0
                    _auth_wait = AUTH_BACKOFF_LADDER[0]
                if dead and replacements_made < MAX_REPLACEMENTS:
                    for dead_acc in dead:
                        dead_uid = str(dead_acc.get("uid") or "?")
                        dead_name = dead_acc.get("name") or dead_uid
                        _why = "banned (smart detection)" if _is_ban_error(auth_fail_reason.get(dead_uid, "")) else f"failed login {BAN_FAIL_THRESHOLD} rounds in a row"
                        db.update_squad_task(
                            task_id,
                            status="running",
                            log_message=f"[Stack] [Ban-Replace] {dead_name} (UID {dead_uid}) {_why} - replacing only this bot, keeping the other 3."
                        )
                        try:
                            new_accs = await generate_real_squad_accounts(region, count=1, task_id=task_id)
                        except Exception as exc:
                            db.update_squad_task(task_id, log_message=f"[Stack] [Ban-Replace] Replacement generation failed ({exc}) - will retry next round.")
                            new_accs = []
                        if new_accs:
                            repl = new_accs[0]
                            try:
                                ok, status, _resp = await skilluse.request_join_clan_via_danger(guild_id, repl.get("uid"), repl.get("password") or repl.get("pass"))
                                try:
                                    await br_engine.join_clan_for_account(repl, guild_id)
                                except Exception:
                                    pass
                                db.update_squad_task(task_id, log_message=f"[Stack] [Ban-Replace] Replacement {repl.get('name')} (UID {repl.get('uid')}) join request sent (HTTP {status}).")
                            except Exception as exc:
                                db.update_squad_task(task_id, log_message=f"[Stack] [Ban-Replace] Replacement join failed ({exc}) - continuing with it in the squad anyway.")
                            accounts = [a for a in accounts if str(a.get("uid") or "") != dead_uid]
                            accounts.append(repl)
                            for _idx, _a in enumerate(accounts, start=1):
                                _a["slot"] = _idx
                                _a["is_leader"] = (_idx == 1)
                            replacements_made += 1
                            auth_fail_streak.pop(dead_uid, None)
                            db.update_squad_task(
                                task_id,
                                accounts_json=json.dumps(accounts),
                                log_message=f"[Stack] [Ban-Replace] Squad restored to 4 bots ({replacements_made}/{MAX_REPLACEMENTS} replacements used).",
                            )
                        await asyncio.sleep(0.5)
                    await asyncio.sleep(_auth_wait)
                    continue
                if dead:
                    db.update_squad_task(
                        task_id,
                        status="failed",
                        log_message=f"[Stack] {len(authenticated)}/4 ready, replacement cap ({MAX_REPLACEMENTS}) reached — stopping the run. Restart with --fresh if a bot is banned."
                    )
                    break
                if _auth_wait > AUTH_BACKOFF_LADDER[0]:
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[Stack] Waiting for full 4-bot team ({len(authenticated)}/4 ready). Backing off {_auth_wait:g}s — {auth_backoff_label(_fail_reasons)}, attempt {auth_backoff_rounds}."
                    )
                else:
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[Stack] Waiting for full 4-bot team ({len(authenticated)}/4 ready). Fast retry in 1.2s..."
                    )
                await asyncio.sleep(_auth_wait)
                continue
        else:
            authenticated = cached_authenticated

        # Lobby glory check (Step 14/16): the live total at this
        # worker's start is the 'before' of its first match's delta.
        try:
            import glory_live as _gl
            _now_total = _gl.get_total()
        except Exception:
            _now_total = None
        if _now_total is not None:
            last_glory_total = _now_total
        match_before_glory = last_glory_total

        # ---- Spawn the stacked worker (one per auth window) ----
        _worker_env = br_worker_env(_zx_pace, _zx_max, True)
        payload = {
            "accounts": authenticated[:4],
            "match_mode": "BR",
            "squad_no": task_id,
            "stacked": True,
        }
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-u", str(worker_file),
            cwd=str(ROOT),
            env=_worker_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT
        )
        if task_id in TELEMETRY["running_tasks"]:
            TELEMETRY["running_tasks"][task_id]["proc"] = proc

        proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()

        db.update_squad_task(
            task_id,
            status="running",
            log_message="[Stack] Stacked worker started — next match starts while one is live; per-match glory deltas recorded below."
        )
        auth_window_until = time.monotonic() + 2400
        live_matches = {}
        pending_attempts = {}
        pending_warned = set()
        last_search_progress_at = time.monotonic()
        worker_saw_match = False
        auto_stopped = False
        cap_reached = False
        worker_done = False

        while True:
            remaining = squad_deadline - time.time()
            if remaining <= 0:
                auto_stopped = True
                await _terminate_running_worker(task_id)
                break
            if time.monotonic() >= auth_window_until and not live_matches:
                # Auth window expired and nothing is live: restart
                # the worker so the next window re-auths (fresh
                # tokens). A live match is never cut for a token
                # refresh.
                await _terminate_running_worker(task_id)
                break
            # A forming attempt stuck while a match is live: leave
            # it to the engine's own 180s assignment timeout — the
            # runner never kills a worker while a match is live.
            for _mid, _at in list(pending_attempts.items()):
                if _mid not in pending_warned and time.monotonic() - _at > SEARCH_TIMEOUT_SECONDS:
                    pending_warned.add(_mid)
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[Stack] Attempt {_mid} still forming with a match live — leaving it to the engine's own assignment timeout (no worker kill while a match is live)."
                    )
            try:
                line_bytes = await asyncio.wait_for(
                    proc.stdout.readline(), timeout=min(remaining, 5.0)
                )
            except asyncio.TimeoutError:
                if (not live_matches
                        and time.monotonic() - last_search_progress_at
                        > SEARCH_TIMEOUT_SECONDS):
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=search_timeout_log(
                            time.monotonic() - last_search_progress_at),
                    )
                    await _terminate_running_worker(task_id)
                    break
                continue
            if not line_bytes:
                worker_done = True
                break
            line = line_bytes[:8192].decode("utf-8", errors="replace").strip()
            if not line:
                continue
            event = parse_stack_line(line)
            if event is not None:
                kind = event.get("kind")
                if kind == "attempt":
                    pending_attempts[event.get("match_id")] = time.monotonic()
                    last_search_progress_at = time.monotonic()
                elif kind == "attempt_failed":
                    pending_attempts.pop(event.get("match_id"), None)
                    last_search_progress_at = time.monotonic()
                elif kind == "match_start":
                    pending_attempts.pop(event.get("match_id"), None)
                    live_matches[event.get("match_id")] = {"started_at": time.monotonic()}
                    worker_saw_match = True
                    worker_exits_without_match = 0
                    if task_id in TELEMETRY["running_tasks"]:
                        TELEMETRY["running_tasks"][task_id]["live_matches"] = len(live_matches)
                    last_search_progress_at = time.monotonic()
                elif kind == "match_end":
                    mid = event.get("match_id")
                    live_matches.pop(mid, None)
                    if task_id in TELEMETRY["running_tasks"]:
                        TELEMETRY["running_tasks"][task_id]["live_matches"] = len(live_matches)
                    outcome = event.get("outcome")
                    # One glory delta per match end (finished +
                    # unconfirmed only — a failed worker exit records
                    # nothing). The 'before' chains from the last
                    # recorded match's 'after', so overlapping
                    # matches never double-count: the running total
                    # is shared, one delta per end.
                    if outcome == "finished":
                        try:
                            import safe_mode as _sm2
                            _sm2.record_match_finished(1)
                        except Exception:
                            pass
                    if outcome in ("finished", "unconfirmed"):
                        stacked_match_no += 1
                        if task_id in TELEMETRY["running_tasks"]:
                            TELEMETRY["running_tasks"][task_id]["stacked_matches"] = stacked_match_no
                        entry = await _record_match_glory(
                            task_id, stacked_match_no, match_before_glory, guild_id)
                        if entry is not None and entry.get("after") is not None:
                            match_before_glory = entry["after"]
                            last_glory_total = entry["after"]
                        # Daily cap, checked per match (not per worker).
                        if _stacked_cap_reached(
                                fast_mode=fast_mode, zx_pace=zx_pace,
                                zx_max=zx_max):
                            cap_reached = True
                        if cap_reached:
                            db.update_squad_task(
                                task_id,
                                status="running",
                                log_message=f"[Stack] Match {mid} ended ({outcome}) — daily match limit reached, stopping after the live matches finish."
                            )
                    last_search_progress_at = time.monotonic()
                elif kind == "rejected":
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[Stack] Server rejected the second team formation ({event.get('reason')}) while a match was live — stacking off for this run, finishing live matches one at a time (sequential fallback)."
                    )
                    if task_id in TELEMETRY["running_tasks"]:
                        TELEMETRY["running_tasks"][task_id]["stack_fallback"] = True
                elif kind == "fallback":
                    if task_id in TELEMETRY["running_tasks"]:
                        TELEMETRY["running_tasks"][task_id]["stack_fallback"] = True
            else:
                if is_search_progress_line(line):
                    last_search_progress_at = time.monotonic()
                if is_match_started_line(line):
                    # Engine-level match marker (assignment lines);
                    # the stack line is the authority, this only
                    # keeps the search clock honest.
                    last_search_progress_at = time.monotonic()
            # The 45s search timeout, checked on every line too:
            # only when nothing is live.
            if (not live_matches
                    and time.monotonic() - last_search_progress_at
                    > SEARCH_TIMEOUT_SECONDS):
                db.update_squad_task(
                    task_id,
                    status="running",
                    log_message=search_timeout_log(
                        time.monotonic() - last_search_progress_at),
                )
                await _terminate_running_worker(task_id)
                break
            db.update_squad_task(
                task_id,
                status="running",
                log_message=f"[Stack] {line}"
            )
            if cap_reached and not live_matches:
                await _terminate_running_worker(task_id)
                break

        # Worker stream ended / was terminated: reap it.
        try:
            rc = await asyncio.wait_for(proc.wait(), timeout=5.0)
        except Exception:
            rc = None
        if task_id in TELEMETRY["running_tasks"]:
            TELEMETRY["running_tasks"][task_id]["proc"] = None
            TELEMETRY["running_tasks"][task_id]["live_matches"] = 0
        if live_matches:
            # Matches still live when the worker died: their outcomes
            # are unknown and no delta was recorded for them — the
            # next recorded match's delta will include any glory
            # they paid (its 'before' is still the last known total).
            db.update_squad_task(
                task_id,
                status="running",
                log_message=f"[Stack] Worker ended with {len(live_matches)} match(es) still live ({', '.join(live_matches)}) — outcomes unknown, no delta recorded for them."
            )
            live_matches = {}
        if auto_stopped:
            db.update_squad_task(
                task_id,
                status="completed",
                log_message=f"[Auto-Stop] {stop_label} complete — running match stop karke squad band kar diya. (Glory: unknown — not measured in this build.)"
            )
            break
        if cap_reached:
            db.update_squad_task(
                task_id,
                status="completed",
                log_message="[Safe mode] Daily match limit reached — squad stopped. (Glory: unknown — not measured in this build.)"
            )
            break
        # Anti-spin: a worker lifetime that started no match at all
        # (search timeout, 3 failed formations, window expiry with
        # nothing live) counts toward the stop; a lifetime that
        # started a match resets it.
        if not worker_saw_match:
            worker_exits_without_match += 1
            if worker_exits_without_match >= 3:
                db.update_squad_task(
                    task_id,
                    status="failed",
                    log_message="[Stack] Stacked worker ended 3 times in a row without starting a match — stopping the run instead of spinning. Check the worker log above."
                )
                break
        else:
            worker_exits_without_match = 0
        # Auth window expired (or search timeout): loop back, re-auth
        # if the TTL passed, and spawn a fresh stacked worker.
        if time.monotonic() >= auth_window_until:
            cached_authenticated = None
        await asyncio.sleep(1.2)


async def execute_squad_pipeline(task_id: int, fast_mode=None, zx_pace=None, zx_max=None, zx_stack=None):
    """Full real asynchronous squad workflow.

    fast_mode (Step 16): True runs this squad under the fast-cycle
    profile (60s between matches, 24 matches/day); False forces
    the safe profile; None reads GOODX_FAST_MODE from the env.
    The flag is resolved once at launch and stored on the squad's
    telemetry entry, so the Hub can show its 'Fast mode' badge
    and the runner keeps one profile for the whole run even if
    the env changes mid-run. The 2h run-length cap and the
    3-active-squad cap are unchanged by fast mode.

    zx_pace (Step 19): True runs this squad under the ZX-pace
    profile (5s between matches, 240 matches/day; a bot's session
    ends on death and on 22s of UDP silence); False forces the
    non-ZX-pace profile; None reads GOODX_ZX_PACE from the env.
    ZX pace wins over fast mode. The 2h run-length cap and the
    3-active-squad cap are unchanged by ZX pace too.

    zx_max (Step 20): True runs this squad under the ZX MAX
    profile (0s between matches — the lobby dwell is skipped too
    — 10000 matches/day; a bot's session ends on death and on 22s
    of UDP silence, same fast ends as ZX pace); False forces the
    non-MAX profile; None reads GOODX_ZX_MAX from the env. ZX MAX
    wins over ZX pace wins over fast mode. The 2h run-length cap
    and the 3-active-squad cap are unchanged by ZX MAX too.

    zx_stack (Step 21): True runs this squad under concurrent
    match stacking — while a match is live, the next match starts
    for the same 4 accounts (one long-lived br_worker, per-match
    glory deltas, daily cap checked per match). Only meaningful
    with ZX MAX on: stacking without MAX is off, never half-on
    (safe_mode.zx_stack_active enforces it); None reads
    GOODX_ZX_STACK from the env. If the server rejects the second
    team formation, the run falls back to sequential for the rest
    of the run. The 2h run-length cap and the 3-active-squad cap
    are unchanged by stacking too."""
    task = db.get_squad_task(task_id)
    if not task:
        return

    # Reliability audit 2026-12-09: re-entry guard. Two concurrent
    # starts for the same task (launch route + startup resume, or a
    # double resume) used to run two pipelines for one squad: two
    # br_worker subprocesses sharing one squad number (one command
    # file, one UDP log) and double telemetry. resume_all checks
    # this too, but the guard belongs here, at the single entry
    # point. The check and the registration below run with no await
    # between them, so one event loop cannot interleave two starts.
    if task_id in TELEMETRY["running_tasks"]:
        logger.warning(
            "Squad task %s is already running; refusing a second pipeline.",
            task_id)
        return

    # Sweep 2026-12-09: DB-level claim. The guard above is per-process
    # only; the Hub and Termux are different processes and could both
    # start this task. The claim is atomic: only the first process
    # owns the row, the second refuses and does nothing.
    try:
        if not db.claim_squad_task(task_id, os.getpid()):
            logger.warning(
                "Squad task %s is already claimed by another process; "
                "refusing a second pipeline.", task_id)
            return
    except Exception:
        logger.exception(
            "Squad task %s: claim failed; refusing to start.", task_id)
        return

    region = task["region"]
    mode = str(task.get("mode") or "BR").strip().upper()
    # Step 15: NO CS fallback any more. A CS launch either runs the
    # real Squad CS Bot (_run_cs_pipeline below) or is refused there
    # with the missing prerequisite named — it never silently becomes
    # a BR squad. (Before Step 15 this block rewrote mode to "BR",
    # which is exactly the lie the user proved on his phone.)
    guild_id = task["guild_id"]
    guild_name = task.get("guild_name") or f"Guild #{guild_id}"

    TELEMETRY["active_squads"] += 1
    TELEMETRY["active_bots"] += 4
    TELEMETRY["guilds_boosted"].add(guild_id)
    squad_started_at = _task_started_at(task)
    # Reliability audit 2026-12-09: the effective run length is
    # min(SQUAD_AUTO_STOP_SECONDS, safe mode's max-hours cap), so
    # the web launches get the cap too (only termux applied it
    # before). stop_label is what the auto-stop messages print —
    # the old hardcoded "24 hours" lied when the cap shortened it.
    stop_seconds = effective_stop_seconds()
    stop_label = _format_duration(stop_seconds)
    squad_deadline = squad_started_at + stop_seconds

    # Step 16: resolve this squad's fast-cycle profile once, at
    # launch — an explicit per-launch flag wins, else the env.
    # The 2h run cap above is NOT raised by fast mode.
    try:
        import safe_mode as _sm_fast
        _fast_mode = _sm_fast.fast_mode_enabled() \
            if fast_mode is None else bool(fast_mode)
    except Exception:
        _fast_mode = bool(fast_mode) if fast_mode is not None else False

    # Step 19: resolve this squad's ZX-pace profile once, at
    # launch — same rule (explicit flag wins, else the env).
    # ZX pace wins over fast mode for pause and cap.
    try:
        import safe_mode as _sm_zx
        _zx_pace = _sm_zx.zx_pace_enabled() \
            if zx_pace is None else bool(zx_pace)
    except Exception:
        _zx_pace = bool(zx_pace) if zx_pace is not None else False

    # Step 20: resolve this squad's ZX MAX profile once, at
    # launch — same rule (explicit flag wins, else the env).
    # ZX MAX wins over ZX pace wins over fast mode for pause
    # and cap.
    try:
        import safe_mode as _sm_mx
        _zx_max = _sm_mx.zx_max_enabled() \
            if zx_max is None else bool(zx_max)
    except Exception:
        _zx_max = bool(zx_max) if zx_max is not None else False

    # Step 21: resolve this squad's stacking profile once, at
    # launch — same rule (explicit flag wins, else the env), and
    # only meaningful with ZX MAX on (safe_mode.zx_stack_active
    # enforces that: stacking without MAX is off, never half-on).
    try:
        import safe_mode as _sm_st
        _zx_stack = _sm_st.zx_stack_active(zx_stack, _zx_max)
    except Exception:
        _zx_stack = bool(zx_stack) and bool(_zx_max)

    TELEMETRY["running_tasks"][task_id] = {
        "task_id": task_id,
        "region": region,
        "guild_id": guild_id,
        "guild_name": guild_name,
        "mode": mode,
        "started_at": squad_started_at,
        "deadline_at": squad_deadline,
        "round": 1,
        # Step 16: the fast-cycle profile resolved once at launch
        # (per-launch flag wins, else GOODX_FAST_MODE env). The
        # Hub reads this for the squad card's "Fast mode" badge.
        "fast_mode": bool(_fast_mode),
        # Step 19: the ZX-pace profile resolved once at launch
        # (per-launch flag wins, else GOODX_ZX_PACE env). The Hub
        # reads this for the squad card's "ZX pace" badge.
        "zx_pace": bool(_zx_pace),
        # Step 20: the ZX MAX profile resolved once at launch
        # (per-launch flag wins, else GOODX_ZX_MAX env). The Hub
        # reads this for the squad card's "ZX MAX" badge.
        "zx_max": bool(_zx_max),
        # Step 21: the stacking profile resolved once at launch
        # (per-launch flag wins, else GOODX_ZX_STACK env, only
        # with ZX MAX). The Hub reads "zx_stack" for the "ZX
        # STACK" badge; "stack_fallback" flips when the server
        # rejects the second formation; "live_matches" is the
        # current concurrent count; "stacked_matches" counts
        # recorded per-match ends.
        "zx_stack": bool(_zx_stack),
        "stack_fallback": False,
        "live_matches": 0,
        "stacked_matches": 0,
        "accounts": [],
        "last_log": "Initializing squad..."
    }

    # Step 20: say the pace plainly, once, at squad start — pace,
    # pause, cap. Only the winning profile logs: ZX MAX first,
    # else ZX pace. (When MAX is on, the ZX-pace line stays
    # silent so the log never claims two paces at once.)
    if _zx_max:
        try:
            import safe_mode as _sm_pace
            _pace_pause = _sm_pace.effective_pause_seconds(
                fast_mode=_fast_mode, zx_pace=_zx_pace, zx_max=True)
            _pace_cap = _sm_pace.effective_daily_cap(
                fast_mode=_fast_mode, zx_pace=_zx_pace, zx_max=True)
            if _zx_stack:
                _pace_msg = (
                    f"[Stack] Concurrent stacking ON — while a match "
                    f"is live, the next match starts for the same 4 "
                    f"accounts (max 2 live); falls back to sequential "
                    f"if the server rejects the second team formation. "
                    f"{_pace_pause}s between matches, up to "
                    f"{_pace_cap} matches/day. Run cap 2h and "
                    f"3-squad cap unchanged. Glory stays a real server "
                    f"read, one delta per match end.")
            else:
                _pace_msg = (
                    f"[Pace] ZX MAX ON — {_pace_pause}s between matches, "
                    f"up to {_pace_cap} matches/day. Run cap 2h and "
                    "3-squad cap unchanged. Glory stays a real server "
                    "read; a death/22s-idle end counts as played for "
                    "the glory delta, not as finished. Sequential "
                    "matches only — no concurrent stacking in this "
                    "launch (see step21-stacking-NOTES.md).")
            db.update_squad_task(
                task_id, status="running",
                log_message=_pace_msg)
        except Exception:
            pass
    elif _zx_pace:
        try:
            import safe_mode as _sm_pace
            _pace_pause = _sm_pace.effective_pause_seconds(
                fast_mode=_fast_mode, zx_pace=True)
            _pace_cap = _sm_pace.effective_daily_cap(
                fast_mode=_fast_mode, zx_pace=True)
            db.update_squad_task(
                task_id, status="running",
                log_message=(
                    f"[Pace] ZX pace ON — {_pace_pause}s between matches, "
                    f"up to {_pace_cap} matches/day. Run cap 2h and "
                    "3-squad cap unchanged. Glory stays a real server "
                    "read; a death/22s-idle end counts as played for "
                    "the glory delta, not as finished."))
        except Exception:
            pass

    # Stale-squad liveness (2026-12-09): record this process as the
    # squad's worker and start the 60s heartbeat loop. If this
    # process dies, the heartbeat stops with it and the sweep marks
    # the row failed after 10 silent minutes instead of leaving it
    # active forever.
    try:
        db.touch_squad_heartbeat(task_id, pid=os.getpid())
    except Exception:
        logger.exception(
            "Could not record worker heartbeat for squad task %s", task_id)
    heartbeat_task = asyncio.create_task(_heartbeat_loop(task_id))

    try:
        if mode == "CS":
            # Step 15: real Clash Squad path. The Squad CS Bot
            # (skilluse.py, game_mode 15) runs in its own subprocess,
            # uses homer_player/accounts.json and joins the clan
            # itself — so the BR steps below (generate / like / join /
            # br_worker) do NOT run for CS. Missing prerequisites
            # raise here: the handler below marks the task failed and
            # refunds the token. No BR match is ever started instead.
            await _run_cs_pipeline(
                task_id, region, guild_id, guild_name, squad_deadline,
                stop_seconds=stop_seconds, fast_mode=_fast_mode,
                zx_pace=_zx_pace, zx_max=_zx_max)
            return

        # ══════════════════════════════════════════════════════════
        # STEP 1: Real Account Generation (GOJOXGEN)
        # ══════════════════════════════════════════════════════════
        existing_accs = json.loads(task["accounts_json"]) if task.get("accounts_json") else []
        # Fix-all 2026-12-09: the like step must know (and say) whether
        # these are fresh or saved bots — like_squad cannot infer it.
        account_source = "saved"
        if existing_accs and len(existing_accs) >= 4:
            accounts = existing_accs
            db.update_squad_task(
                task_id,
                status="matching",
                log_message=f"Resumed 24/7 squad ({len(accounts)} IDs): " + ", ".join(f"UID:{a.get('uid')}" for a in accounts)
            )
        else:
            db.update_squad_task(
                task_id,
                status="generating",
                log_message=f"Starting real Garena guest generation for region {region} via GOJOXGEN..."
            )

            accounts = await generate_real_squad_accounts(region, count=4, task_id=task_id)
            if len(accounts) < 4:
                raise RuntimeError(f"Squad requires strictly 4 bots. Got {len(accounts)}. Retrying...")
            account_source = "fresh"

            for idx, acc in enumerate(accounts, start=1):
                acc["slot"] = idx
                acc["is_leader"] = (idx == 1)

            db.update_squad_task(
                task_id,
                accounts_json=json.dumps(accounts),
                log_message=f"Successfully generated all 4 real Garena accounts: " + ", ".join(f"UID:{a.get('uid')}" for a in accounts)
            )
            await asyncio.sleep(1.0)

        # ══════════════════════════════════════════════════════════
        # STEP 1.5: Like the owner's profile (gojo_like)
        # Flow: account creation, like, guild glory. Each bot likes
        # GOJO_LIKE_UID (default 5722654114, BD) with its own login.
        # Non-fatal: a failed like never stops the run.
        # ══════════════════════════════════════════════════════════
        if SKIP_LIKE:
            db.update_squad_task(task_id, log_message="[Like] skipped (already liked).")
        else:
            try:
                import gojo_like
                db.update_squad_task(
                    task_id,
                    status="generating",
                    log_message=f"Liking profile {gojo_like.TARGET_UID} ({gojo_like.TARGET_REGION}) with {len(accounts)} bots..."
                )
                like_results = await gojo_like.like_squad(
                    accounts, account_source=account_source)
                # Fix-all 2026-12-09: the DB line quotes the same honest
                # summary as the live log (who liked + measured count
                # delta), not just "4/4 OK" — a 200 never proves a like
                # landed (profile moved only 8121 -> 8122 for 4 OKs).
                db.update_squad_task(
                    task_id,
                    log_message=gojo_like.format_like_summary(
                        like_results, gojo_like.LAST_LIKE_SUMMARY,
                        gojo_like.TARGET_UID)
                )
            except Exception as e:
                db.update_squad_task(
                    task_id,
                    log_message=f"[Like] step failed (non-fatal): {type(e).__name__}: {e}"
                )
        await asyncio.sleep(1.0)

        # ══════════════════════════════════════════════════════════
        # STEP 2: Real Guild Joining (Danger / nggl / br_engine)
        # ══════════════════════════════════════════════════════════
        db.update_squad_task(
            task_id,
            status="joining",
            log_message=f"Sending official clan join requests to Guild ID: {guild_id}..."
        )

        for idx, acc in enumerate(accounts, start=1):
            uid = acc.get("uid")
            pw = acc.get("password") or acc.get("pass")
            ign = acc.get("name", f"Bot_{idx}")
            
            db.update_squad_task(
                task_id,
                log_message=f"[Guild Join] [{idx}/{len(accounts)}] Sending request for UID {uid} ({ign}) to Guild {guild_id}..."
            )

            ok, status, resp_txt = await skilluse.request_join_clan_via_danger(guild_id, uid, pw)
            try:
                await br_engine.join_clan_for_account(acc, guild_id)
            except Exception:
                pass

            join_msg = f"[Guild Join] UID {uid} -> Dispatched (HTTP {status})"
            if ok:
                join_msg = f"[Guild Join] UID {uid} -> Join request accepted (200 OK)"
            
            db.update_squad_task(task_id, log_message=join_msg)
            await asyncio.sleep(0.5)

        db.update_squad_task(
            task_id,
            log_message=f"All {len(accounts)} accounts submitted join requests to Guild {guild_id}."
        )
        await asyncio.sleep(1.0)

        # Step 21: stacked mode — one long-lived br_worker runs
        # concurrent matches (GOODX_ZX_STACK=1 + ZX MAX); the
        # sequential STEP 3 loop below never runs for this squad.
        if _zx_stack:
            await _run_stacked_br_pipeline(
                task_id, region, guild_id, guild_name, squad_deadline,
                stop_seconds=stop_seconds, fast_mode=_fast_mode,
                zx_pace=_zx_pace, zx_max=_zx_max, accounts=accounts)
            return

        # STEP 3: 24/7 Non-Stop Continuous Match Loop (Runs until Delete Squad)
        # ══════════════════════════════════════════════════════════
        worker_file = ROOT / "br_worker.py"
        # Audit C7: glory is not measured. There is no server-parsed
        # glory value anywhere in the code (grep "glory" br_engine.py
        # returns zero hits), so no glory total is kept here at all:
        # glory_gained stays NULL/unknown in the DB and the dashboard
        # reports null. Real measurement needs a server-parsed value
        # that does not exist yet — live behaviour UNVERIFIED.
        match_round = 0
        # Squad lifecycle (Step 14): last live glory total seen at
        # the end of a match (before the post-match refresh), so the
        # next round can say whether the last match credited any
        # glory. None until the first match ends.
        last_glory_total = None

        cached_authenticated = None
        cached_auth_time = 0
        # Ban replacement: consecutive failed-login rounds per UID. A bot is
        # only replaced after 3 straight failed rounds (each round already
        # tries login twice per bot), so a transient failure never kills a
        # healthy bot. Cap replacements so a broken generator cannot loop
        # creating accounts forever.
        auth_fail_streak = {}
        auth_fail_reason = {}
        # Step 16 Team A: True once a round has had a full 4/4 team.
        # The member-drop grace only applies to a MID-LIFECYCLE drop
        # (the team WAS full, then a round comes back short) — a
        # round that starts short never had a team to drop from.
        had_full_team = False
        # Fast-queue backoff (2026-12-09): consecutive rounds that
        # ended short of a 4-bot team because logins failed. Reset
        # to 0 on any full 4/4 login (fresh auth or 3/4 relogin).
        auth_backoff_rounds = 0
        # v6: ordinary login failures need 10 straight failed rounds before
        # replacement (was 3). A failure that itself says banned/suspended/
        # frozen/403/RANKING_BANNED replaces immediately - that IS the smart
        # ban check, via the login/token-grant response. No official public
        # Garena ban API exists, so do not invent one.
        BAN_FAIL_THRESHOLD = 10
        BAN_KEYWORDS = ("banned", "suspended", "frozen", "ranking_banned", "protection bypass", "account banned", "403")
        def _is_ban_error(_txt):
            _t = str(_txt or "").lower()
            return any(_k in _t for _k in BAN_KEYWORDS)
        replacements_made = 0
        MAX_REPLACEMENTS = 10

        async def _auth_one(acc, slot=0):
            # Device-identity fix (2026-12-09): the four logins used to
            # fire in the same second via asyncio.gather, on top of a
            # shared reported IP and likely-shared profile — one device
            # to Garena. Stagger 1s per slot so each login lands in its
            # own second, like four separate phones would.
            if slot:
                await asyncio.sleep(slot * 1.0)
            uid_lbl = acc.get("uid", "?")
            for force in (False, True):
                try:
                    ad = await app.login(acc, force_fresh=force)
                    return app.bridge_data(ad)
                except Exception as exc:
                    if not force:
                        continue
                    auth_fail_reason[str(uid_lbl)] = str(exc)
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[Auth] UID {uid_lbl} login failed ({type(exc).__name__}: {exc})"
                    )
                    return None

        while True:
            # 24/7 Guard: Only exit if user clicked Delete Squad
            if task_id in CANCELLED_TASKS:
                break
            fresh_task = db.get_squad_task(task_id)
            if not fresh_task or fresh_task.get("status") in ("deleted", "cancelled"):
                break
            if fresh_task.get("guild_name"):
                guild_name = fresh_task["guild_name"]

            # 24-hour auto-stop guard (length is stop_seconds: the
            # safe-mode cap may have shortened it — see stop_label).
            remaining = squad_deadline - time.time()
            if remaining <= 0:
                db.update_squad_task(
                    task_id,
                    status="completed",
                    log_message=f"[Auto-Stop] {stop_label} complete — squad apne aap band ho gaya. (Glory: unknown — not measured in this build.)"
                )
                break

            # Reliability audit 2026-12-09: daily match limit,
            # enforced mid-run at the top of every round — the run
            # stops here instead of playing past it until the
            # deadline. (The launch gate alone could not stop a run
            # that was already going.)
            try:
                import safe_mode as _sm_lim
                if _sm_lim.daily_limit_reached(
                        fast_mode=_fast_mode, zx_pace=_zx_pace,
                        zx_max=_zx_max):
                    db.update_squad_task(
                        task_id,
                        status="completed",
                        log_message="[Safe mode] Daily match limit reached — squad stopped. (Glory: unknown — not measured in this build.)"
                    )
                    break
            except Exception:
                pass

            match_round += 1
            # Squad lifecycle (Step 14): True once this round's
            # worker actually ran a match (used for the post-match
            # lobby dwell at the bottom of the loop).
            match_ran = False
            # Step 16: last known live glory total at this match's
            # start — the 'before' of the per-match delta. Set
            # just before the worker spawns, after the lobby glory
            # check above refreshed it.
            match_before_glory = None
            if task_id in TELEMETRY["running_tasks"]:
                TELEMETRY["running_tasks"][task_id]["round"] = match_round
                TELEMETRY["running_tasks"][task_id]["accounts"] = accounts
            try:
                # High-speed session reuse or parallel instant auth (max 40 min TTL)
                if not cached_authenticated or (time.time() - cached_auth_time > 2400):
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[24/7 Fast-Queue] Round #{match_round}: Parallel session auth for all 4 IDs..."
                    )
                    auth_results = await asyncio.gather(*[_auth_one(acc, slot) for slot, acc in enumerate(accounts)])
                    authenticated = [a for a in auth_results if a is not None]
                    if len(authenticated) >= 4:
                        cached_authenticated = authenticated
                        cached_auth_time = time.time()
                        # Full 4/4 login: the backoff streak resets.
                        auth_backoff_rounds = 0
                else:
                    # Instant zero-delay session reuse
                    authenticated = cached_authenticated

                if len(authenticated) >= 4:
                    had_full_team = True

                if len(authenticated) < 4:
                    cached_authenticated = None
                    # Which bots failed this round? auth_results lines up
                    # with `accounts` (asyncio.gather preserves order).
                    # In the cached-session path authenticated is always 4,
                    # so this branch only runs after a fresh auth attempt.
                    failed_accs = []
                    ok_uids = set()
                    try:
                        for _acc, _res in zip(accounts, auth_results):
                            if _res is None:
                                failed_accs.append(_acc)
                            else:
                                ok_uids.add(str(_res.get("uid") or _acc.get("uid") or ""))
                    except Exception:
                        failed_accs = []
                    # Step 16 Team A — MEMBER-DROP GRACE (8s). The team
                    # was full before this round and now comes back
                    # short: wait out the grace, re-checking the
                    # missing bots, BEFORE any streak / rebuild /
                    # relogin decision. A bot that rejoins inside the
                    # grace never gets a fail streak, never triggers a
                    # rebuild, and the round starts 4/4. The grace
                    # runs only on a drop from a full team — a round
                    # that starts short (had_full_team False) skips
                    # it and goes straight to the logic below.
                    _grace_restored = False
                    _grace_ran = False
                    if had_full_team and failed_accs:
                        _grace_ran = True
                        import squad_lifecycle as _lc_grace
                        _grace_secs = _lc_grace.member_drop_grace_seconds()
                        _grace_first = True

                        async def _grace_check():
                            nonlocal _grace_first
                            if _grace_first:
                                # t=0: the fresh-auth result just seen
                                # — no login is re-attempted yet.
                                _grace_first = False
                                return [str(a.get("uid") or "")
                                        for a in authenticated]
                            for _acc in list(failed_accs):
                                _retry = await _auth_one(_acc)
                                if _retry is not None:
                                    authenticated.append(_retry)
                                    failed_accs.remove(_acc)
                            return [str(a.get("uid") or "")
                                    for a in authenticated]

                        _grace_status = await _lc_grace.await_settled_team(
                            _grace_check,
                            [str(a.get("uid") or "") for a in accounts],
                            grace_seconds=_grace_secs)
                        if len(authenticated) >= 4:
                            _grace_restored = True
                            had_full_team = True
                            cached_authenticated = authenticated
                            cached_auth_time = time.time()
                            auth_backoff_rounds = 0
                            db.update_squad_task(
                                task_id, status="running",
                                log_message=(
                                    f"[Lobby check] Team 4/4 — missing bot "
                                    f"rejoined inside the {_grace_secs:g}s "
                                    f"drop grace, starting next match."))
                        elif _grace_secs > 0:
                            db.update_squad_task(
                                task_id, status="running",
                                log_message=_lc_grace.drop_grace_log(
                                    _grace_status, _grace_secs))
                            # Still short after the grace: this is the
                            # same ongoing shortfall, not a fresh drop —
                            # the next round must not grace again.
                            had_full_team = False
                    if _grace_restored:
                        # A bot the grace recovered is up again: it
                        # counts as OK for the streak bookkeeping
                        # below (streak reset, never incremented).
                        ok_uids = {str(a.get("uid") or "")
                                   for a in authenticated}
                    for _acc in accounts:
                        _uid = str(_acc.get("uid") or "")
                        if _uid in ok_uids:
                            auth_fail_streak[_uid] = 0
                        elif _acc in failed_accs:
                            auth_fail_streak[_uid] = auth_fail_streak.get(_uid, 0) + 1
                    dead = [_a for _a in failed_accs if auth_fail_streak.get(str(_a.get("uid") or ""), 0) >= BAN_FAIL_THRESHOLD or (auth_fail_streak.get(str(_a.get("uid") or ""), 0) >= 1 and _is_ban_error(auth_fail_reason.get(str(_a.get("uid") or ""), "")))]
                    # Squad lifecycle (Step 14): Team 3/4 — relogin
                    # the missing bot once, right now, instead of
                    # waiting for the next round's auth. _auth_one
                    # already tries a cached login, then a fresh one.
                    # If it comes back, the team is 4/4 and the match
                    # starts this round; if it stays down, the failure
                    # is recorded in safe_mode and the wait / replace
                    # logic below runs as before.
                    # Step 16 Team A: a grace-restored 4/4 team counts
                    # as restored too (the 3/4 relogin above is skipped
                    # — the grace already did its job), so the round
                    # falls through to the match start below.
                    _restored = _grace_restored
                    # The 3/4 relogin is skipped when the grace already
                    # ran: it re-tried the missing bot(s) up to four
                    # times inside the grace, so one more immediate
                    # attempt would only hammer the login endpoint.
                    if (not dead and len(authenticated) == 3
                            and failed_accs and not _grace_ran):
                        _missing_acc = failed_accs[0]
                        _missing_uid = str(_missing_acc.get("uid") or "?")
                        db.update_squad_task(
                            task_id, status="running",
                            log_message=f"[Lobby check] Team 3/4, missing UID {_missing_uid} — relogin...")
                        _retry = await _auth_one(_missing_acc)
                        if _retry is not None:
                            authenticated = authenticated + [_retry]
                            cached_authenticated = authenticated
                            cached_auth_time = time.time()
                            auth_fail_streak.pop(_missing_uid, None)
                            # Team back to 4/4: the backoff streak resets.
                            auth_backoff_rounds = 0
                            _restored = True
                            db.update_squad_task(
                                task_id, status="running",
                                log_message="[Lobby check] Team 4/4 — missing bot relogged in, starting next match.")
                        else:
                            try:
                                import safe_mode as _sm
                                _sm.record_login_failure(
                                    _missing_uid,
                                    auth_fail_reason.get(_missing_uid, ""))
                            except Exception:
                                pass
                    # Fast-queue backoff (2026-12-09): this round
                    # ended short of a 4-bot team. When the failures
                    # are login-shaped (rate-limit / MajorLogin /
                    # guest-token — ban-shaped ones go to replacement
                    # at full speed), grow the retry wait 1.2 -> 5 ->
                    # 15 -> 30 -> 60s instead of hammering the
                    # endpoint at 1.2s forever. A restored 4/4 team
                    # never waits at all (falls through below), so
                    # its streak was already reset above.
                    _fail_reasons = [
                        auth_fail_reason.get(str(_a.get("uid") or ""), "")
                        for _a in failed_accs]
                    if _restored:
                        _auth_wait = AUTH_BACKOFF_LADDER[0]
                    elif any(is_login_shaped_failure(_r)
                             for _r in _fail_reasons):
                        auth_backoff_rounds += 1
                        _auth_wait = auth_backoff_seconds(
                            auth_backoff_rounds)
                    else:
                        auth_backoff_rounds = 0
                        _auth_wait = AUTH_BACKOFF_LADDER[0]
                    if dead and replacements_made < MAX_REPLACEMENTS:
                        for dead_acc in dead:
                            dead_uid = str(dead_acc.get("uid") or "?")
                            dead_name = dead_acc.get("name") or dead_uid
                            _why = "banned (smart detection)" if _is_ban_error(auth_fail_reason.get(dead_uid, "")) else f"failed login {BAN_FAIL_THRESHOLD} rounds in a row"
                            db.update_squad_task(
                                task_id,
                                status="running",
                                log_message=f"[Ban-Replace] {dead_name} (UID {dead_uid}) {_why} - replacing only this bot, keeping the other 3."
                            )
                            try:
                                new_accs = await generate_real_squad_accounts(region, count=1, task_id=task_id)
                            except Exception as exc:
                                db.update_squad_task(task_id, log_message=f"[Ban-Replace] Replacement generation failed ({exc}) - will retry next round.")
                                new_accs = []
                            if new_accs:
                                repl = new_accs[0]
                                # generate_real_squad_accounts overwrote the
                                # task's accounts_json with just the new bot;
                                # restore the full squad list below.
                                try:
                                    ok, status, _resp = await skilluse.request_join_clan_via_danger(guild_id, repl.get("uid"), repl.get("password") or repl.get("pass"))
                                    try:
                                        await br_engine.join_clan_for_account(repl, guild_id)
                                    except Exception:
                                        pass
                                    db.update_squad_task(task_id, log_message=f"[Ban-Replace] Replacement {repl.get('name')} (UID {repl.get('uid')}) join request sent (HTTP {status}).")
                                except Exception as exc:
                                    db.update_squad_task(task_id, log_message=f"[Ban-Replace] Replacement join failed ({exc}) - continuing with it in the squad anyway.")
                                accounts = [a for a in accounts if str(a.get("uid") or "") != dead_uid]
                                accounts.append(repl)
                                for _idx, _a in enumerate(accounts, start=1):
                                    _a["slot"] = _idx
                                    _a["is_leader"] = (_idx == 1)
                                replacements_made += 1
                                auth_fail_streak.pop(dead_uid, None)
                                db.update_squad_task(
                                    task_id,
                                    accounts_json=json.dumps(accounts),
                                    log_message=f"[Ban-Replace] Squad restored to 4 bots ({replacements_made}/{MAX_REPLACEMENTS} replacements used).",
                                )
                            await asyncio.sleep(0.5)
                        await asyncio.sleep(_auth_wait)
                        continue
                    if _restored:
                        # Team restored to 4/4 by the relogin above —
                        # fall through to the match start below, no wait.
                        pass
                    else:
                        if dead:
                            # Correctness sweep 2026-12-09: the old code
                            # logged "replacement cap reached - stop the
                            # run" and then slept 1.2s and CONTINUED the
                            # loop forever — a dead squad spinning on
                            # login failures with no way out. The run
                            # really stops here: failed, so the user
                            # restarts with --fresh.
                            db.update_squad_task(
                                task_id,
                                status="failed",
                                log_message=f"[24/7 Fast-Queue] Round #{match_round}: {len(authenticated)}/4 ready, replacement cap ({MAX_REPLACEMENTS}) reached — stopping the run. Restart with --fresh if a bot is banned."
                            )
                            break
                        elif _auth_wait > AUTH_BACKOFF_LADDER[0]:
                            db.update_squad_task(
                                task_id,
                                status="running",
                                log_message=f"[24/7 Fast-Queue] Round #{match_round}: Waiting for full 4-bot team ({len(authenticated)}/4 ready). Backing off {_auth_wait:g}s — {auth_backoff_label(_fail_reasons)}, attempt {auth_backoff_rounds}."
                            )
                        else:
                            db.update_squad_task(
                                task_id,
                                status="running",
                                log_message=f"[24/7 Fast-Queue] Round #{match_round}: Waiting for full 4-bot team ({len(authenticated)}/4 ready). Fast retry in 1.2s..."
                            )
                        await asyncio.sleep(_auth_wait)
                        continue

                # Squad lifecycle (Step 14): LOBBY CHECK + GLORY
                # CHECK. The team is 4/4 authenticated, so the next
                # match starts with a full team. The glory line says
                # whether the last match credited anything (live
                # reader total now vs at the last match end) — never
                # a guessed +X.
                try:
                    import squad_lifecycle as _lc
                    _st = _lc.team_status(
                        [str(a.get("uid") or "") for a in authenticated],
                        [str(a.get("uid") or "") for a in accounts])
                    db.update_squad_task(
                        task_id, status="running",
                        log_message="[Lobby check] " + _lc.lobby_check_log(_st))
                    try:
                        import glory_live as _gl
                        _now_total = _gl.get_total()
                    except Exception:
                        _now_total = None
                    if last_glory_total is not None or _now_total is not None:
                        db.update_squad_task(
                            task_id, status="running",
                            log_message=_lc.glory_check_log(
                                last_glory_total, _now_total))
                    last_glory_total = _now_total
                except Exception:
                    pass

                db.update_squad_task(
                    task_id,
                    status="running",
                    log_message=f"[24/7 Live] Round #{match_round}: Rapid matchmaker active. Homer skill enabled. Match starting..."
                )

                payload = {
                    "accounts": authenticated[:4],
                    "match_mode": "BR",
                    "squad_no": task_id
                }

                # Step 16: capture the 'before' total for this
                # match's glory delta (last known live total at
                # match start, after the lobby glory check).
                match_before_glory = last_glory_total

                # Step 19: the br_worker subprocess gets this
                # squad's resolved ZX-pace flag via env, so the
                # engine inside the child matches the parent's
                # profile exactly (an explicit per-launch flag wins
                # over whatever GOODX_ZX_PACE says in .env). The
                # value is always set, "1" or "0", never inherited
                # blindly — an unchecked Hub box must turn the
                # child's ZX pace off even when the env says on.
                # Step 20: same rule for the ZX MAX flag
                # (GOODX_ZX_MAX) — the engine reads it when its
                # zx_max argument is None, which is how the worker
                # gets it (br_worker passes no pace flags).
                _worker_env = br_worker_env(_zx_pace, _zx_max)
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-u", str(worker_file),
                    cwd=str(ROOT),
                    env=_worker_env,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT
                )
                if task_id in TELEMETRY["running_tasks"]:
                    TELEMETRY["running_tasks"][task_id]["proc"] = proc

                proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()

                auto_stopped = False

                # Step 16 Team A — SEARCH TIMEOUT (45s). The worker is
                # stuck searching (no team formed, no match found) when
                # no team/match progress line has been seen for
                # SEARCH_TIMEOUT_SECONDS: terminate it and restart the
                # search cycle next round (same path as a rebuild),
                # instead of waiting for the 10-min stale sweep. Any
                # progress line resets the clock; once a match has
                # started the timeout no longer applies, so a running
                # match is never cut off. The worker's own 180s
                # assignment wait (br_engine MATCH_ASSIGNMENT_TIMEOUT)
                # still exists below this — the runner restarts first.
                search_started_at = time.monotonic()
                last_search_progress_at = search_started_at
                match_started = False
                search_timed_out = False

                # Read live real-time output from the match worker (capped at 8192 bytes per line)
                while True:
                    # Match ke beech mein bhi 24-hour deadline check
                    remaining = squad_deadline - time.time()
                    if remaining <= 0:
                        auto_stopped = True
                        await _terminate_running_worker(task_id)
                        break
                    try:
                        line_bytes = await asyncio.wait_for(
                            proc.stdout.readline(), timeout=min(remaining, 5.0)
                        )
                    except asyncio.TimeoutError:
                        if (not match_started
                                and time.monotonic() - last_search_progress_at
                                > SEARCH_TIMEOUT_SECONDS):
                            search_timed_out = True
                            await _terminate_running_worker(task_id)
                            break
                        continue
                    if not line_bytes:
                        break
                    line = line_bytes[:8192].decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    if is_search_progress_line(line):
                        last_search_progress_at = time.monotonic()
                    if is_match_started_line(line):
                        match_started = True
                    if (not match_started
                            and time.monotonic() - last_search_progress_at
                            > SEARCH_TIMEOUT_SECONDS):
                        search_timed_out = True
                        await _terminate_running_worker(task_id)
                        break

                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[24/7 R#{match_round}] {line}"
                    )
                    # Audit C7: worker stdout is NEVER glory evidence.
                    # The old code credited +100 here when a line contained
                    # "Match ended"/"Victory"/"glory", and +100 more on a
                    # clean exit — both removed. Glory stays unknown.

                if auto_stopped:
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5.0)
                    except Exception:
                        pass
                    db.update_squad_task(
                        task_id,
                        status="completed",
                        log_message=f"[Auto-Stop] {stop_label} complete — running match stop karke squad band kar diya. (Glory: unknown — not measured in this build.)"
                    )
                    break

                rc = await proc.wait()
                # Step 16 Team A: a search-timeout restart never ran a
                # match, so it takes the 1.2s re-queue below (not the
                # post-match lobby dwell) and records no glory entry.
                match_ran = not search_timed_out
                if search_timed_out:
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=search_timeout_log(
                            time.monotonic() - search_started_at),
                    )
                # Reliability audit 2026-12-09: a worker exit is NOT
                # a finished match by itself. Only exit 0 (confirmed
                # server end) counts in safe_mode and logs "Match
                # Done". Exit 76 (local sessions ended, server end
                # unconfirmed) and any other nonzero exit are logged
                # honestly and NOT counted — before this fix every
                # exit, including crashes and the 75 fallback, burned
                # one daily match and printed "Match Done".
                outcome = classify_worker_exit(rc)

                # Squad lifecycle (Step 14): record the live total at
                # match end (before the refresh below), so the next
                # round's glory check can say whether this match
                # credited anything.
                try:
                    import glory_live as _gl2
                    last_glory_total = _gl2.get_total()
                except Exception:
                    pass
                if outcome == "finished":
                    try:
                        import safe_mode as _sm2
                        _sm2.record_match_finished(1)
                    except Exception:
                        pass
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[24/7 Fast] Match #{match_round} Done (exit code {rc}). Live glory refresh triggered — ticker will show the fresh server total. Going back to lobby — post-match lobby hold before next round..."
                    )
                elif outcome == "unconfirmed":
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[24/7] Match #{match_round} ended WITHOUT server confirmation (exit code {rc}: local sessions ended, cmd103 not seen for every member) — NOT counted as a finished match, no glory credited from this end. Live glory refresh triggered — the ticker shows what the server says."
                    )
                else:
                    db.update_squad_task(
                        task_id,
                        status="running",
                        log_message=f"[24/7] Match #{match_round} worker failed (exit code {rc}) — NOT counted as a finished match. Going back to lobby — post-match lobby hold before next round..."
                    )
                # Glory ticker fix (2026-12-09): the ticker froze at 428
                # because no refresh was ever triggered on match end.
                # The match's own glory is still not measured from
                # worker stdout (audit C7); this refresh reads the
                # server, and the ticker shows what it returns.
                # If worker exited with unexpected error code, refresh token cache on next round
                if rc != 0:
                    cached_authenticated = None

                # Step 16: glory per match — await the fresh live
                # read and record {match_index, before, after,
                # delta}; a failed read records before + 'not
                # measured'. Only matches that actually ran are
                # recorded (finished + unconfirmed); a failed
                # worker never played a match, so it gets the plain
                # ticker refresh instead and no delta entry.
                if match_ran and outcome in ("finished", "unconfirmed"):
                    await _record_match_glory(
                        task_id, match_round, match_before_glory, guild_id)
                else:
                    _trigger_post_match_glory_refresh(guild_id)

            except Exception as e:
                cached_authenticated = None
                db.update_squad_task(
                    task_id,
                    status="running",
                    log_message=f"[24/7 Auto-Recovery] Re-queuing match in 1.2s ({str(e)})..."
                )

            # Squad lifecycle (Step 14): POST-MATCH LOBBY DWELL. The
            # match is over — hold in the lobby before the next round
            # instead of re-joining in 1.2s. (The worker subprocess is
            # gone, so this dwell is a pause between matches, not a
            # live lobby session — the next round re-opens 4 lobby
            # sessions and holds in the lobby before team create;
            # see br_engine master_loop.) Rounds that never started
            # a match keep the old 1.2s.
            # Reliability audit 2026-12-09: the dwell is
            # max(lobby dwell, safe mode's pause between matches),
            # so the 300s default pause is finally enforced in the
            # BR path. Behaviour change, declared: squads now wait
            # up to 5 minutes between matches instead of 5 seconds.
            if match_ran:
                _dwell = post_match_dwell_seconds(
                    fast_mode=_fast_mode, zx_pace=_zx_pace, zx_max=_zx_max)
                if _dwell > 0:
                    db.update_squad_task(
                        task_id, status="running",
                        log_message=f"[Lobby] Match ended — holding in lobby {_dwell}s before next round...")
                    await asyncio.sleep(_dwell)
                elif _zx_max:
                    # Step 20: ZX MAX has a true 0s pause — no
                    # 1.2s breather either; re-queue immediately.
                    pass
                else:
                    await asyncio.sleep(1.2)
            else:
                await asyncio.sleep(1.2)

    except Exception as e:
        logger.exception("Squad runner error")
        # Refund token on failure so points are never wasted!
        # Sweep 2026-12-09: refund_squad_token_once() pays at most
        # once per task (token_refunded marker, one transaction), so
        # the old one-round-trip double-refund window with
        # delete_squad()'s refund is closed. A missing row means the
        # token was already handled (or the task is gone).
        user_id = task.get("user_id")
        refunded = False
        if user_id and db.get_squad_task(task_id) is not None:
            try:
                refunded = db.refund_squad_token_once(task_id, user_id)
            except Exception:
                pass

        db.update_squad_task(
            task_id,
            status="failed",
            log_message=f"Error: {str(e)}"
                        + (" (1 Point Refunded)" if refunded else
                           " (token refund failed — ask the admin)")
        )
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        # Correctness sweep 2026-12-09: only decrement the counters
        # when THIS pipeline still owns the running_tasks entry.
        # delete_squad() pops the entry and decrements first; the old
        # unconditional decrement here then counted the same squad
        # twice, so with two squads running a delete left
        # active_squads one short (the other live squad uncounted).
        if TELEMETRY["running_tasks"].pop(task_id, None) is not None:
            TELEMETRY["active_squads"] = max(0, TELEMETRY["active_squads"] - 1)
            TELEMETRY["active_bots"] = max(0, TELEMETRY["active_bots"] - 4)


async def delete_squad(task_id: int):
    """Safely terminate squad worker if running, refund token if cancelled early, and purge squad & 4 accounts from DB."""
    CANCELLED_TASKS.add(task_id)
    task = db.get_squad_task(task_id)
    if task:
        # If task was cancelled while active and not completed, refund the token
        if task.get("status") in ("pending", "generating", "joining", "matching"):
            user_id = task.get("user_id")
            if user_id:
                try:
                    # Sweep 2026-12-09: at-most-once refund via the
                    # token_refunded marker — a concurrent pipeline
                    # failure refund can no longer double-pay.
                    db.refund_squad_token_once(task_id, user_id)
                except Exception:
                    pass

    info = TELEMETRY["running_tasks"].get(task_id)
    if info and info.get("proc"):
        proc = info["proc"]
        try:
            proc.terminate()
            await asyncio.sleep(0.3)
            if proc.returncode is None:
                proc.kill()
            # Reliability audit 2026-12-09: wait() after the kill so
            # the child is reaped, not left a zombie.
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except Exception:
                    pass
        except Exception:
            pass

    # Step 6: drop any pending command file — a dead worker never
    # reads it, and a later squad with the same id must not inherit it.
    try:
        import gojo_commands
        gojo_commands.clear_commands(task_id)
    except Exception:
        pass

    if task_id in TELEMETRY["running_tasks"]:
        TELEMETRY["active_squads"] = max(0, TELEMETRY["active_squads"] - 1)
        TELEMETRY["active_bots"] = max(0, TELEMETRY["active_bots"] - 4)
        TELEMETRY["running_tasks"].pop(task_id, None)

    deleted = db.delete_squad_task(task_id)
    # Audit B: drop the cancel flag now the row is gone. The pipeline
    # also breaks on the missing DB row, so a still-running worker
    # still stops — and the flag no longer grows without bound (one
    # entry per deleted squad, forever). Task ids are AUTOINCREMENT,
    # so a discarded flag can never cancel a future squad.
    CANCELLED_TASKS.discard(task_id)
    return deleted


_RESUME_STARTED = False


async def resume_all_active_squads():
    """Auto-resume 24/7 active squad tasks from database on server startup."""
    global _RESUME_STARTED
    if _RESUME_STARTED:
        return
    _RESUME_STARTED = True
    # Stale-squad sweep FIRST (2026-12-09): dead rows must never be
    # re-resumed. Before this, every Hub startup re-started squads
    # whose worker had died (Ctrl+C, crash, reboot) — the user's old
    # CS squad auto-resumed today and refused with "needs 4+
    # accounts". The sweep marks those rows failed (refunding only
    # early statuses, per db.sweep_stale_squads) so only live or
    # never-started squads resume below. A sweep failure must never
    # block startup, so errors are logged and resume proceeds.
    try:
        swept = db.sweep_stale_squads()
        if swept["cleared"]:
            logger.warning(
                "Startup stale-squad sweep cleared %s dead squad(s) "
                "(%s token(s) refunded); they will not resume.",
                swept["cleared"], swept["refunded"])
    except Exception:
        logger.exception("Startup stale-squad sweep failed; resuming anyway")
    active_tasks = db.get_all_active_squad_tasks()
    for task in active_tasks:
        tid = task["id"]
        if tid not in TELEMETRY["running_tasks"]:
            asyncio.create_task(execute_squad_pipeline(tid))


def get_telemetry_snapshot():
    """Returns a JSON-serializable snapshot of global telemetry.

    Correctness sweep 2026-12-09: running_tasks entries carry the
    live worker subprocess ("proc"), which is not JSON-serializable
    — the old docstring promised serializable and lied. Entries are
    copied here with "proc" dropped (and "accounts" kept: plain
    JSON data from the task row).
    """
    tasks = {}
    for tid, info in (TELEMETRY.get("running_tasks") or {}).items():
        if isinstance(info, dict):
            tasks[tid] = {k: v for k, v in info.items() if k != "proc"}
        else:
            tasks[tid] = info
    return {
        "active_bots": TELEMETRY.get("active_bots", 0),
        "active_squads": TELEMETRY.get("active_squads", 0),
        "guilds_boosted": list(TELEMETRY.get("guilds_boosted", set())),
        "total_glory_farmed": TELEMETRY.get("total_glory_farmed"),
        "running_tasks": tasks,
    }

