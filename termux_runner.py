"""Direct Termux / terminal runner — no web server, no browser, no webpage.

Real account generation + guild join + 4-bot BR matchmaking + Homer skill.
24-hour auto-stop built in. Run and answer 3 prompts; Ctrl+C stops the squad.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from gojo_logging import get_logger

# Live glory for the ticker (glory_live.py). Optional: if the file is
# missing on an old checkout, the runner still works and shows "--".
try:
    import glory_live
except Exception:
    glory_live = None

logger = get_logger(__name__)

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

_REQUIREMENT_MODULES = {
    "httpx": "httpx",
    "google-play-scraper": "google_play_scraper",
    "pycryptodome": "Crypto",
    "protobuf-decoder": "protobuf_decoder",
    "protobuf": "google.protobuf",
    "requests": "requests",
    "aiohttp": "aiohttp",
    "urllib3": "urllib3",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "colorama": "colorama",
    "cryptography": "cryptography",
    "pydantic": "pydantic",
    "pytest": "pytest",
}


def _requirement_name(line):
    """Bare distribution name from a requirements.txt line.

    Version specifiers, extras and environment markers are stripped, e.g.
    'httpx>=0.27,<0.29' -> 'httpx'. The old code looked the whole line up
    in _REQUIREMENT_MODULES, so .get() always returned None and the guard
    silently checked nothing (audit H15).
    """
    return re.split(r"[<>=!~,\s;\[]", line.strip(), maxsplit=1)[0].strip()


def _ensure_requirements():
    """Check required packages; never pip-install at startup.

    Missing packages are reported with the install command and the
    process exits, so a half-installed environment cannot start a squad.
    Optional packages (psutil, pydantic, cryptography) only warn.
    """
    req = ROOT / "requirements.txt"
    if not req.exists():
        return
    missing = []
    for line in req.read_text(encoding="utf-8").splitlines():
        name = _requirement_name(line)
        if not name or name.startswith("#"):
            continue
        module = _REQUIREMENT_MODULES.get(name)
        if not module:
            continue
        try:
            spec = importlib.util.find_spec(module)
        except (ImportError, ModuleNotFoundError, ValueError):
            spec = None
        if spec is None:
            missing.append(name)
    if not missing:
        return
    # fastapi + uvicorn are web-dashboard only (web_server.py, --web):
    # the Termux run never imports them, and fastapi cannot install on
    # Termux (pydantic-core has no Android wheel and will not build).
    optional = {"psutil", "pydantic", "cryptography", "pytest", "fastapi", "uvicorn"}
    required = [m for m in missing if m not in optional]
    for _pkg in missing:
        if _pkg in optional:
            print(f"Warning: optional package {_pkg} is missing (telemetry/web may be limited).", flush=True)
    if required:
        print("Missing required packages: " + ", ".join(required), file=sys.stderr, flush=True)
        print("Install them first, then re-run:", file=sys.stderr, flush=True)
        print(f"  {sys.executable} -m pip install -r requirements.txt", file=sys.stderr, flush=True)
        raise SystemExit(1)


_ensure_requirements()

try:
    import crypto_compat
    crypto_compat.ensure_crypto()
except Exception:
    pass

import db
import squad_runner


def _guild_default():
    """Step 13: the guild setting (gojo_guild.py), not a literal."""
    try:
        import gojo_guild
        return gojo_guild.get_guild()
    except Exception:
        return "3092262952"


def _fmt(seconds):
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _ask(prompt, default=""):
    try:
        value = input(prompt).strip()
    except EOFError:
        value = ""
    return value or default


def _local_user():
    """Web login ki zaroorat nahi — local TERMUX user use karo.

    The owner runs this on his own phone, so the TERMUX user never
    pays points: it is topped up to 999999 tokens on every start
    (effectively unlimited). The web panel's token economy for other
    users is untouched — this only affects the local runner's user.
    """
    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE users SET tokens = 999999 WHERE username = ?",
            ("TERMUX",))
        conn.commit()
        row = conn.execute("SELECT id FROM users WHERE username = ?", ("TERMUX",)).fetchone()
    finally:
        conn.close()
    if row:
        return db.get_user_by_id(row["id"])
    # First run: the local user starts with effectively unlimited
    # tokens (not 1 like a web signup — the owner pays no points).
    user = db.create_user("TERMUX", os.urandom(24).hex(), role="client", initial_tokens=999999)
    if not user:
        conn = db.get_db()
        try:
            row = conn.execute("SELECT id FROM users WHERE username = ?", ("TERMUX",)).fetchone()
        finally:
            conn.close()
        user = db.get_user_by_id(row["id"]) if row else None
    if not user:
        raise RuntimeError("Local TERMUX user create nahi ho paya")
    return user


def _load_saved_accounts(region, count=4):
    """Saved bots from a previous run: account_<region>.json next to the
    script (synced back there every 60s while running). Returns up to
    `count` accounts with a uid + password, same region, deduped by uid.
    These accounts already joined the guild in the previous run, so the
    pipeline resumes them straight into matchmaking (no new accounts,
    no second join request). Returns [] when there is nothing reusable.
    """
    fname = ROOT / f"account_{str(region).lower()}.json"
    if not fname.is_file():
        return []
    try:
        import gojo_storage
        # Reads both legacy plaintext and encrypted (gojo_storage) files.
        data = gojo_storage.load_json_file(fname, default=[])
    except Exception:
        return []
    if isinstance(data, dict):
        data = data.get("accounts") or []
    if not isinstance(data, list):
        return []
    seen = set()
    out = []
    for acc in data:
        if not isinstance(acc, dict):
            continue
        uid = str(acc.get("uid") or acc.get("account_id") or "").strip()
        if not uid or uid in seen:
            continue
        if not (acc.get("password") or acc.get("pass")):
            continue
        if str(acc.get("region") or region).upper() != str(region).upper():
            continue
        seen.add(uid)
        out.append(dict(acc))
        if len(out) >= count:
            break
    return out


async def _safe_glory_refresh(guild_id):
    """One background glory refresh that can never raise into the
    ticker loop. glory_live.refresh() already promises never to
    raise, but a fire-and-forget task with no error path would log
    "Task exception was never retrieved" and leak the task if that
    promise ever broke (reliability sweep 2026-12-09)."""
    try:
        await glory_live.refresh(str(guild_id))
    except Exception:
        logger.debug("background glory refresh failed", exc_info=True)


_refresh_tasks = set()


def _schedule_glory_refresh(guild_id):
    """Track the refresh task so it is reaped, not left dangling."""
    task = asyncio.create_task(_safe_glory_refresh(guild_id))
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)


async def _stop_worker(task_id):
    info = squad_runner.TELEMETRY.get("running_tasks", {}).get(task_id) or {}
    proc = info.get("proc")
    if proc is not None:
        try:
            if proc.returncode is None:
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


async def _stop_squad(task_id, runner):
    squad_runner.CANCELLED_TASKS.add(task_id)
    await _stop_worker(task_id)
    try:
        await asyncio.wait_for(asyncio.shield(runner), timeout=10.0)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        runner.cancel()
        try:
            await runner
        except Exception:
            pass
    except Exception:
        pass
    task = db.get_squad_task(task_id)
    if task and task.get("status") not in ("completed", "failed"):
        db.update_squad_task(
            task_id,
            status="completed",
            log_message="Termux runner stopped by user (Ctrl+C). Squad band kar diya."
        )


async def _monitor(task_id, runner):
    last_log = None
    last_refresh = 0.0
    last_round = 0
    while True:
        try:
            task = db.get_squad_task(task_id) or {}
        except Exception:
            # A transient DB error (locked/corrupt row) must not kill
            # the whole run: keep the last known task and keep
            # ticking; the pipeline itself still owns the real state
            # (reliability sweep 2026-12-09).
            task = {}
        info = squad_runner.TELEMETRY.get("running_tasks", {}).get(task_id) or {}
        log = task.get("log_message") or ""
        if log and log != last_log:
            print(f"\n[{time.strftime('%H:%M:%S')}] {log}")
            last_log = log

        # Live glory: refresh in the background every 60s, show the
        # cached number in green. Never blocks the ticker.
        # Glory ticker fix (2026-12-09): the ticker froze at 428
        # across Rounds 1-3. Two changes: a refresh is also
        # triggered when the round number increases (a match just
        # ended - the squad runner also triggers one on its Match
        # Done path), and a total whose last refresh failed or is
        # old is shown as stale, never as fresh.
        if glory_live is not None:
            now = time.time()
            round_no = info.get("round", 0) or 0
            if round_no != last_round:
                last_round = round_no
                if round_no:
                    last_refresh = now
                    guild_id = task.get("guild_id") or _guild_default()
                    _schedule_glory_refresh(guild_id)
            elif now - last_refresh >= 60:
                last_refresh = now
                guild_id = task.get("guild_id") or _guild_default()
                _schedule_glory_refresh(guild_id)
            try:
                fmt_total = getattr(glory_live, "format_total", None)
                glory_txt = fmt_total() if callable(fmt_total) else (
                    f"{glory_live.get_total()}"
                    if glory_live.get_total() is not None else "--")
            except Exception:
                glory_txt = "--"
        else:
            glory_txt = "--"
        glory_txt = f"\033[92m{glory_txt}\033[0m" if glory_txt != "--" else "--"

        deadline = info.get("deadline_at")
        if not deadline:
            started = squad_runner._task_started_at(task)
            deadline = started + squad_runner.SQUAD_AUTO_STOP_SECONDS
        remaining = max(0, int(deadline - time.time()))
        status = str(task.get("status") or "starting").upper()
        print(
            f"\r\033[2K[TERMUX] {status} | Round {info.get('round', 0)} | "
            f"Glory: {glory_txt} | Auto-stop {_fmt(remaining)}",
            end="",
            flush=True,
        )
        if runner.done():
            print()
            return
        await asyncio.sleep(1.0)


async def _run(task_id):
    runner = asyncio.create_task(squad_runner.execute_squad_pipeline(task_id))
    try:
        await _monitor(task_id, runner)
    finally:
        if not runner.done():
            print("\nStopping squad safely...")
            await _stop_squad(task_id, runner)
        else:
            try:
                await runner
            except Exception:
                pass

    try:
        task = db.get_squad_task(task_id) or {}
    except Exception:
        task = {}
    # Glory is now read live from the server for the ticker (glory_live).
    try:
        total = glory_live.get_total() if glory_live is not None else None
    except Exception:
        total = None
    logger.info("Final status: %s | Glory: %s | Last log: %s",
                task.get("status", "unknown"),
                total if total is not None else "unknown",
                task.get("log_message", ""))


def main():
    # Audit M6 (2026-12-08): load .env here too, not only via main.py.
    from gojo_env import load_dotenv
    load_dotenv()
    # LIVE-RUN FIX 2026-12-08: this VM's DNS returns fake 198.18.x.x IPs
    # for Garena hosts and direct :443 TLS is intercepted, so the bot must
    # reach Garena through the local egress bridge (127.0.0.1:8888, set via
    # http_proxy/https_proxy env). requests/httpx honour that env, but
    # aiohttp defaults trust_env=False, so every aiohttp MajorLogin died
    # with ClientConnectorSSLError while the requests path worked. Proven
    # by direct test on the same payload: as-is fails, trust_env=True
    # succeeds (1.2s, parsed response). Force trust_env on for every
    # aiohttp session in this runner process only.
    try:
        import aiohttp as _aiohttp
        _OrigSession = _aiohttp.ClientSession

        class _ProxiedSession(_OrigSession):
            def __init__(self, *args, **kwargs):
                kwargs.setdefault("trust_env", True)
                super().__init__(*args, **kwargs)

        _aiohttp.ClientSession = _ProxiedSession
    except Exception:
        pass
    parser = argparse.ArgumentParser(
        description="GOODx SQUAD OS — direct Termux runner (no webpage)"
    )
    parser.add_argument("--region", help="Server region, e.g. IND, BD, ID")
    parser.add_argument("--guild", "--guild-id", dest="guild_id", help="Target guild ID (numbers)")
    parser.add_argument("--name", default="", help="Guild display name (optional)")
    parser.add_argument("--hours", type=float, default=24.0, help="Auto-stop after N hours (default: 24)")
    parser.add_argument("--fresh", action="store_true", help="Ignore saved accounts and create 4 brand-new bots (default is to reuse the 4 saved bots for the same region/guild)")
    parser.add_argument("--no-like", action="store_true", help="Skip the profile-like step (bots already liked the profile)")
    args = parser.parse_args()

    if args.hours <= 0:
        parser.error("--hours must be greater than 0")

    # Step 13 safe mode: launch gate + run-length cap. The gate
    # refuses to start on a recorded ban, a bot at the login
    # failure limit, or a reached daily match limit. The cap only
    # ever shortens a run, never extends it.
    try:
        import safe_mode
        ok, why = safe_mode.can_start()
        if not ok:
            print(f"\nSafe mode stopped the launch: {why}",
                  file=sys.stderr, flush=True)
            raise SystemExit(1)
        args.hours, capped = safe_mode.capped_hours(args.hours)
        if capped:
            print(f"Safe mode: run capped to "
                  f"{args.hours}h (max hours per run).")
    except SystemExit:
        raise
    except Exception:
        pass  # safe mode must never break a launch by itself

    db.init_db()
    squad_runner.SQUAD_AUTO_STOP_SECONDS = int(args.hours * 3600)
    squad_runner.SKIP_LIKE = bool(args.no_like)

    logger.info("GOODx SQUAD OS - TERMUX DIRECT (NO WEBPAGE) | Real 4-bot squad | Homer skill | 24H auto-stop")

    region = (args.region or _ask("Region [IND]: ", "IND")).strip().upper()
    guild_id = (args.guild_id or _ask("Guild ID (numbers only): ")).strip()
    while not guild_id.isdigit():
        if not sys.stdin.isatty():
            raise SystemExit("Guild ID required. Use --guild 123456")
        guild_id = _ask("Guild ID (numbers only): ").strip()

    guild_name = args.name
    if not guild_name and sys.stdin.isatty():
        guild_name = _ask("Guild name (optional): ")

    user = _local_user()
    # Audit M7: Termux squad creation goes through the same capped,
    # atomic function as the web path (max 3 active squads, 1 token
    # deducted in the same transaction) — the old plain
    # db.create_squad_task had no cap and no cost.
    try:
        task = db.create_squad_task_and_deduct(
            user["id"], region, guild_id, guild_name or "")
    except ValueError as e:
        print(f"\nCannot launch squad: {e}", file=sys.stderr, flush=True)
        print("Termux mode uses the same token rules as the web panel: "
              "1 token per squad, max 3 active squads. Grant tokens to "
              "the TERMUX user via the web admin, or delete that user "
              "from gojo.db to re-bootstrap it with 1 free token.",
              file=sys.stderr, flush=True)
        raise SystemExit(1)
    task_id = task["id"]

    # Resume: reuse the 4 saved bots instead of creating 4 new ones.
    # The old run created a brand-new task (empty accounts_json) every time,
    # so the pipeline's own resume path never fired in Termux mode.
    saved_accounts = [] if args.fresh else _load_saved_accounts(region)
    if saved_accounts and len(saved_accounts) >= 4:
        names = ", ".join(f"{a.get('name', '?')} (UID {a.get('uid')})" for a in saved_accounts[:4])
        reuse_ok = True
        if sys.stdin.isatty():
            answer = _ask(f"Reuse saved bots for guild {guild_id}? {names} [Y/n]: ", "Y")
            reuse_ok = not answer.strip().lower().startswith("n")
        if reuse_ok:
            for idx, acc in enumerate(saved_accounts[:4], start=1):
                acc["slot"] = idx
                acc["is_leader"] = (idx == 1)
            db.update_squad_task(
                task_id,
                accounts_json=json.dumps(saved_accounts[:4]),
                status="matching",
                log_message="Reusing 4 saved accounts from account_" + region.lower() + ".json (already in guild, no new accounts created): " + names,
            )
            print(f"\n  Reusing saved bots (no new accounts): {names}")
        else:
            print("\n  Fresh run chosen - will create 4 new accounts.")
            saved_accounts = []
    elif saved_accounts:
        print(f"\n  Only {len(saved_accounts)} saved account(s) in account_{region.lower()}.json - need 4 to reuse, so this run will create 4 new ones.")

    print(f"\n  Region : {region}")
    print(f"  Guild  : {guild_name or ('Guild #' + guild_id)} ({guild_id})")
    print(f"  Limit  : {_fmt(squad_runner.SQUAD_AUTO_STOP_SECONDS)} (auto-stop)")
    print("  Stop   : Ctrl+C\n")

    try:
        asyncio.run(_run(task_id))
    except KeyboardInterrupt:
        print("\nStopped by user.")


if __name__ == "__main__":
    main()
