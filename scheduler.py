#!/usr/bin/env python3
"""Scheduler — Step 11 (2026-12-09).

A run-at-a-set-time scheduler for the GOODx squad, built for Termux.

Honest design, not a daemon:
  * Termux has no reliable background cron — a background daemon
    would fight Termux's process killing and would launch a run
    nobody is watching. So this module is a CHECKER + LAUNCHER:
    - `python scheduler.py --check` prints due / not due + next run.
      Run it each morning, or from Termux:Widget / Termux:Boot.
    - `python scheduler.py --run` launches the run ONLY when due,
      in the foreground, through the EXISTING entry point
      (`python main.py --termux --region BD --guild 3092262952
      --hours <n>`). No new match path is invented. The runner
      still asks its one "Reuse saved bots?" question — a scheduled
      launch is not fully unattended, and this does not pretend
      otherwise.
  * One run per day, max: once a day's run is marked, is_due()
    stays False until the next scheduled day. The 24h auto-stop
    (squad_runner.SQUAD_AUTO_STOP_SECONDS) still applies inside
    the run; the scheduler only decides WHEN it starts.

Schedule file: schedule.json next to this module:
  {"enabled": true, "time": "08:00", "days": ["Mon",...] or
   "daily", "guild": "3092262952", "region": "BD", "hours": 2,
   "last_run": "2026-12-09" or null}
Times are the phone's local time (what the user sees on the
clock). No timezone conversion is done — the file is read on
the phone where the run happens.
"""

import json
import subprocess
import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCHEDULE_FILE = ROOT / "schedule.json"
try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"
DEFAULT_REGION = "BD"
DEFAULT_HOURS = 2
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def load_schedule():
    """The saved schedule, or the off default. Never raises:
    a missing or corrupt file is 'no schedule set'."""
    default = {"enabled": False, "time": "08:00", "days": "daily",
               "guild": DEFAULT_GUILD, "region": DEFAULT_REGION,
               "hours": DEFAULT_HOURS, "last_run": None}
    try:
        data = json.loads(SCHEDULE_FILE.read_text())
        if isinstance(data, dict):
            default.update({k: v for k, v in data.items()
                            if k in default})
    except Exception:
        pass
    return default


def _save_schedule(schedule):
    tmp = SCHEDULE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(schedule, indent=2) + "\n")
    tmp.replace(SCHEDULE_FILE)
    return schedule


def parse_time(text):
    """'08:00' -> datetime.time. Raises ValueError on bad input."""
    parts = str(text).strip().split(":")
    if len(parts) != 2:
        raise ValueError("time must be HH:MM, e.g. 08:00")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("time must be HH:MM, e.g. 08:00")
    return dtime(hour, minute)


def set_schedule(time_str, days="daily", hours=DEFAULT_HOURS,
                 guild=DEFAULT_GUILD, region=DEFAULT_REGION):
    """Save a schedule. days is 'daily' or a list of weekday
    codes like ['Mon', 'Wed', 'Fri']. Raises ValueError on bad
    input — nothing is saved then."""
    when = parse_time(time_str)
    if days != "daily":
        # Correctness sweep 2026-12-09: a single weekday string
        # ("Mon") used to be iterated character by character
        # (['M', 'o', 'n']) and rejected with a confusing error.
        # One string is one day.
        if isinstance(days, str):
            days = [days]
        days = [str(d).strip().title()[:3] for d in days]
        bad = [d for d in days if d not in WEEKDAYS]
        if not days or bad:
            raise ValueError("days must be 'daily' or weekday "
                             "codes like Mon, Wed, Fri")
    hours = float(hours)
    if hours <= 0 or hours > 24:
        raise ValueError("hours must be between 0 and 24")
    schedule = load_schedule()
    schedule.update({"enabled": True,
                     "time": when.strftime("%H:%M"),
                     "days": days, "guild": str(guild),
                     "region": str(region).upper(),
                     "hours": hours})
    return _save_schedule(schedule)


def clear_schedule():
    """Turn the schedule off. The file keeps the last settings
    (time / days) so it can be re-enabled by setting it again."""
    schedule = load_schedule()
    schedule["enabled"] = False
    return _save_schedule(schedule)


def _days_match(schedule, date):
    days = schedule.get("days", "daily")
    if days == "daily":
        return True
    return WEEKDAYS[date.weekday()] in (days or [])


def next_run(now=None):
    """Next scheduled start, or None when disabled / no days.
    Never raises."""
    schedule = load_schedule()
    if not schedule.get("enabled"):
        return None
    try:
        when = parse_time(schedule.get("time", "08:00"))
    except ValueError:
        return None
    now = now or datetime.now()
    for offset in range(0, 8):
        day = (now + timedelta(days=offset)).date()
        if not _days_match(schedule, day):
            continue
        candidate = datetime.combine(day, when)
        if candidate < now:
            continue
        if offset == 0 and schedule.get("last_run") == day.isoformat():
            continue  # today's run already happened
        return candidate
    return None


def is_due(now=None):
    """True only when: enabled, today is a scheduled day, the
    time has passed, and today's run has not been marked yet."""
    schedule = load_schedule()
    if not schedule.get("enabled"):
        return False
    now = now or datetime.now()
    if not _days_match(schedule, now.date()):
        return False
    try:
        when = parse_time(schedule.get("time", "08:00"))
    except ValueError:
        return False
    if datetime.combine(now.date(), when) > now:
        return False
    return schedule.get("last_run") != now.date().isoformat()


def mark_run(date=None):
    """Record that a run started today, so is_due() goes False
    until the next scheduled day. Returns the schedule."""
    schedule = load_schedule()
    schedule["last_run"] = (date or datetime.now().date()).isoformat()
    return _save_schedule(schedule)


def launch_command(schedule=None):
    """The exact command a due run launches — the existing
    Termux entry point, nothing new."""
    schedule = schedule or load_schedule()
    return [sys.executable, str(ROOT / "main.py"), "--termux",
            "--region", str(schedule.get("region", DEFAULT_REGION)),
            "--guild", str(schedule.get("guild", DEFAULT_GUILD)),
            "--hours", str(schedule.get("hours", DEFAULT_HOURS))]


def check_and_launch(launch=False):
    """Check the schedule. With launch=False (default) nothing
    is started — it only reports. With launch=True and due, it
    starts the runner in the foreground (the runner still asks its
    'Reuse saved bots?' question) and marks today as run once the
    runner process actually started; a launch that fails to start
    leaves the day due and reports the error.
    Returns {"due": bool, "next_run": iso|None,
             "launched": bool, "command": [...],
             "error": str (only when the launch failed to start)}."""
    schedule = load_schedule()
    due = is_due()
    nxt = next_run()
    result = {"due": due,
              "next_run": nxt.isoformat() if nxt else None,
              "launched": False, "command": launch_command(schedule)}
    if not (launch and due):
        return result
    # Correctness sweep 2026-12-09: the day used to be marked as run
    # BEFORE the runner started, so a launch that failed to start at
    # all (missing main.py, bad interpreter) still consumed the day
    # and is_due() stayed False until tomorrow. Mark the day only
    # once the runner process actually started (subprocess.run
    # returned without raising); a start failure leaves the day due
    # and says so instead of silently eating it.
    try:
        subprocess.run(result["command"])
    except Exception as exc:
        result["launched"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    mark_run()
    result["launched"] = True
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="GOODx scheduler")
    parser.add_argument("--check", action="store_true",
                        help="Print due / next run, start nothing")
    parser.add_argument("--run", action="store_true",
                        help="Launch the run now, but only if due")
    parser.add_argument("--set", metavar="HH:MM",
                        help="Set the daily time, e.g. --set 08:00")
    parser.add_argument("--days", default="daily",
                        help="'daily' or comma list like Mon,Wed,Fri")
    parser.add_argument("--hours", type=float, default=DEFAULT_HOURS,
                        help="Run length in hours (default 2)")
    parser.add_argument("--clear", action="store_true",
                        help="Turn the schedule off")
    args = parser.parse_args()
    if args.set:
        days = args.days if args.days == "daily" else \
            [d.strip() for d in args.days.split(",")]
        saved = set_schedule(args.set, days=days, hours=args.hours)
        print(f"Schedule set: {saved['time']} {saved['days']} "
              f"({saved['hours']}h, {saved['region']} "
              f"{saved['guild']})")
    elif args.clear:
        clear_schedule()
        print("Schedule off.")
    elif args.run:
        res = check_and_launch(launch=True)
        print(f"Due: {res['due']}, launched: {res['launched']}, "
              f"next run: {res['next_run']}")
    else:
        res = check_and_launch(launch=False)
        print(f"Due: {res['due']}, next run: {res['next_run']}")
