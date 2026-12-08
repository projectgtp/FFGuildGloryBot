"""Direct Termux / terminal runner — no web server, no browser, no webpage.

Real account generation + guild join + 4-bot BR matchmaking + Homer skill.
24-hour auto-stop built in. Run and answer 3 prompts; Ctrl+C stops the squad.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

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
}


def _ensure_requirements():
    """Pehli baar Termux mein zaroori Python packages install kar do."""
    req = ROOT / "requirements.txt"
    if not req.exists():
        return
    missing = []
    for line in req.read_text(encoding="utf-8").splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        module = _REQUIREMENT_MODULES.get(name)
        if not module:
            continue
        try:
            spec = importlib.util.find_spec(module)
        except (ImportError, ModuleNotFoundError, ValueError):
            # find_spec raises (instead of returning None) when a parent
            # package such as `google` is not installed at all.
            spec = None
        if spec is None:
            missing.append(name)
    if not missing:
        return
    print("Installing required packages: " + ", ".join(missing), flush=True)
    # Install one by one: a single failing package (e.g. psutil on Android)
    # must not block the other 13.
    for _pkg in missing:
        if _pkg == "psutil" and sys.platform == "android":
            print("Skipping psutil on Android (pip cannot build it; web telemetry will show 0). For telemetry: pkg install python-psutil", flush=True)
            continue
        if _pkg in ("pydantic", "cryptography") and sys.platform == "android":
            print(f"Skipping {_pkg} on Android (needs Rust/maturin, no Android wheel; not needed for Termux direct mode). For --web: pkg install python-cryptography", flush=True)
            continue
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", _pkg],
                cwd=str(ROOT),
                check=False,
            )
        except Exception as exc:
            print(f"Auto-install note for {_pkg}: {exc}", flush=True)


_ensure_requirements()

try:
    import crypto_compat
    crypto_compat.ensure_crypto()
except Exception:
    pass

import db
import squad_runner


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
    """Web login ki zaroorat nahi — local TERMUX user use karo."""
    conn = db.get_db()
    try:
        row = conn.execute("SELECT id FROM users WHERE username = ?", ("TERMUX",)).fetchone()
    finally:
        conn.close()
    if row:
        return db.get_user_by_id(row["id"])
    user = db.create_user("TERMUX", os.urandom(24).hex(), role="client", initial_tokens=0)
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
        data = json.loads(fname.read_text(encoding="utf-8"))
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


def _stop_worker(task_id):
    info = squad_runner.TELEMETRY.get("running_tasks", {}).get(task_id) or {}
    proc = info.get("proc")
    if proc is not None:
        try:
            if proc.returncode is None:
                proc.terminate()
                time.sleep(0.3)
                if proc.returncode is None:
                    proc.kill()
        except Exception:
            pass


async def _stop_squad(task_id, runner):
    squad_runner.CANCELLED_TASKS.add(task_id)
    _stop_worker(task_id)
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
    while True:
        task = db.get_squad_task(task_id) or {}
        info = squad_runner.TELEMETRY.get("running_tasks", {}).get(task_id) or {}
        log = task.get("log_message") or ""
        if log and log != last_log:
            print(f"\n[{time.strftime('%H:%M:%S')}] {log}")
            last_log = log

        deadline = info.get("deadline_at")
        if not deadline:
            started = squad_runner._task_started_at(task)
            deadline = started + squad_runner.SQUAD_AUTO_STOP_SECONDS
        remaining = max(0, int(deadline - time.time()))
        status = str(task.get("status") or "starting").upper()
        print(
            f"\r\033[2K[TERMUX] {status} | Round {info.get('round', 0)} | "
            f"Glory +{task.get('glory_gained', 0) or 0} | Auto-stop {_fmt(remaining)}",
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

    task = db.get_squad_task(task_id) or {}
    print("\n" + "=" * 62)
    print(f"  Final status : {task.get('status', 'unknown')}")
    print(f"  Total glory  : +{task.get('glory_gained', 0) or 0}")
    print(f"  Last log     : {task.get('log_message', '')}")
    print("=" * 62)


def main():
    parser = argparse.ArgumentParser(
        description="GOJO SQUAD OS — direct Termux runner (no webpage)"
    )
    parser.add_argument("--region", help="Server region, e.g. IND, BD, ID")
    parser.add_argument("--guild", "--guild-id", dest="guild_id", help="Target guild ID (numbers)")
    parser.add_argument("--name", default="", help="Guild display name (optional)")
    parser.add_argument("--hours", type=float, default=24.0, help="Auto-stop after N hours (default: 24)")
    parser.add_argument("--fresh", action="store_true", help="Ignore saved accounts and create 4 brand-new bots (default is to reuse the 4 saved bots for the same region/guild)")
    args = parser.parse_args()

    if args.hours <= 0:
        parser.error("--hours must be greater than 0")

    db.init_db()
    squad_runner.SQUAD_AUTO_STOP_SECONDS = int(args.hours * 3600)

    print("\n" + "=" * 62)
    print("  GOJO SQUAD OS — TERMUX DIRECT (NO WEBPAGE)")
    print("  Real 4-bot squad | Homer skill | 24H auto-stop")
    print("=" * 62)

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
    task = db.create_squad_task(user["id"], region, guild_id, guild_name or "")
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
