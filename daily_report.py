#!/usr/bin/env python3
"""Daily report — Step 11 (2026-12-09).

A simple daily summary, built ONLY from numbers the project
already recorded — nothing is invented:
  * Glory: glory_history.py snapshots (live reader only). Today's
    total and the change vs the previous recorded day. No snapshot
    yet -> "not recorded", never 0.
  * Matches: glory_track.py parse_log() over the run log
    (live-run-phone.log, or live-run-2026-12-08.log). Matches
    joined / finished / failed, rounds, per-bot counts. No log
    file -> "not recorded".
  * Likes: there is NO recorded like count anywhere in the
    project (like count read is PARTIAL — token expired), so the
    report always says "not recorded" for likes until a real
    like-count read lands. It never guesses a number.

Report files: daily_reports/report-YYYY-MM-DD.md (Markdown text
for the phone) next to this module. build_daily_report() returns
the dict; save_daily_report() also writes the file and returns
its path. load_daily_report(date) reads a saved report back
(the Markdown text), or None when none was saved.
"""

import json
import re
from datetime import date as _date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / "daily_reports"
try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"


def _glory_part(history):
    """Today's snapshot vs the previous recorded day."""
    snaps = [s for s in (history or {}).get("snapshots", [])
             if isinstance(s, dict) and isinstance(s.get("total"), int)]
    if not snaps:
        return {"total": None, "change": None, "previous": None,
                "previous_date": None, "days": 0}
    # Correctness sweep 2026-12-09: snapshots are dated in UTC
    # (glory_history.record_snapshot uses datetime.now(timezone.utc)),
    # but this used the phone's LOCAL date to find "today's" snapshot
    # — near midnight (Dhaka is UTC+6) it missed today's snapshot and
    # reported the previous day as if it were today. Match on the UTC
    # date, the same basis the snapshot was written on.
    today = datetime.now(timezone.utc).date().isoformat()
    today_snap = next((s for s in snaps if s.get("date") == today),
                      None)
    if today_snap is None:
        # No snapshot today: report the latest recorded day, and
        # say plainly it is not today's number.
        last = snaps[-1]
        prev = snaps[-2] if len(snaps) > 1 else None
        return {"total": last["total"],
                "change": (last["total"] - prev["total"])
                          if prev else None,
                "previous": prev["total"] if prev else None,
                "previous_date": prev["date"] if prev else None,
                "days": len(snaps),
                "date": last.get("date"),
                "is_today": False}
    idx = snaps.index(today_snap)
    prev = snaps[idx - 1] if idx > 0 else None
    return {"total": today_snap["total"],
            "change": (today_snap["total"] - prev["total"])
                      if prev else None,
            "previous": prev["total"] if prev else None,
            "previous_date": prev["date"] if prev else None,
            "days": len(snaps),
            "date": today,
            "is_today": True,
            "per_bot": today_snap.get("per_bot") or {}}


def _matches_part():
    """Match counts from the run log, or None when no log exists."""
    try:
        import glory_track
        log = glory_track.find_log()
        if not Path(log).exists():
            return None
        stats = glory_track.parse_log(log)
    except Exception:
        return None
    return {"log": Path(log).name,
            "matches": stats.get("matches", 0),
            "finished": stats.get("done", 0),
            "failed": stats.get("failed_total", 0),
            # Audit B: exit 76 means the match ended WITHOUT server
            # confirmation — neither finished nor failed. Surface it,
            # or played != finished + failed and the unconfirmed
            # matches silently vanish from the report.
            "unconfirmed": stats.get("unconfirmed_total", 0),
            "rounds": stats.get("rounds", 0),
            "bots": stats.get("bots", []),
            "in_match": stats.get("in_match", {}),
            "finished_per_bot": stats.get("finished", {}),
            "failed_per_bot": stats.get("failed", {})}


def build_daily_report(day=None):
    """The report dict for a date (default today). Only recorded
    numbers; anything missing is None and rendered as
    'not recorded'."""
    day = day or _date.today().isoformat()
    try:
        import glory_history
        history = glory_history.load_history()
    except Exception:
        history = {"guild": DEFAULT_GUILD, "snapshots": []}
    report = {"date": day,
              "guild": history.get("guild", DEFAULT_GUILD),
              "glory": _glory_part(history),
              "matches": _matches_part(),
              "likes": None,  # no recorded like count exists
              "generated_at": datetime.now(timezone.utc).isoformat()}
    return report


def render_markdown(report):
    """The phone-readable text of a report dict."""
    lines = [f"# GOODx daily report — {report['date']}",
             "",
             f"Guild: {report['guild']}",
             ""]
    g = report["glory"]
    if g["total"] is None:
        lines.append("Glory: not recorded yet (no snapshot).")
    else:
        when = "today" if g.get("is_today") else f"on {g.get('date')}"
        lines.append(f"Glory total: {g['total']} ({when})")
        if g["change"] is None:
            lines.append("Glory change: not recorded "
                         "(no previous day to compare).")
        else:
            lines.append(f"Glory change: {g['change']:+d} "
                         f"vs {g['previous']} on "
                         f"{g['previous_date']}")
        if g.get("per_bot"):
            bots = ", ".join(f"{k}={v}"
                             for k, v in g["per_bot"].items())
            lines.append(f"Per bot: {bots}")
    lines.append("")
    m = report["matches"]
    if m is None:
        lines.append("Matches: not recorded (no run log found).")
    else:
        lines.append(f"Matches (from {m['log']}): {m['matches']} "
                     f"played, {m['finished']} finished, "
                     f"{m['failed']} failed, "
                     f"{m['rounds']} round(s) started.")
        if m.get("unconfirmed"):
            lines.append(f"{m['unconfirmed']} match(es) ended without "
                         f"server confirmation (exit 76) — glory "
                         f"for these is unconfirmed, not counted "
                         f"as finished or failed.")
        if m["bots"]:
            lines.append("Bots: " + ", ".join(m["bots"]))
    lines.append("")
    lines.append("Likes: not recorded "
                 "(no like-count read has landed yet).")
    lines.append("")
    lines.append(f"Generated: {report['generated_at']}")
    return "\n".join(lines) + "\n"


def save_daily_report(day=None):
    """Build today's report and save it to
    daily_reports/report-YYYY-MM-DD.md. Returns (report, path)."""
    report = build_daily_report(day)
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / f"report-{report['date']}.md"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(render_markdown(report))
    tmp.replace(path)
    return report, path


def load_daily_report(day=None):
    """The saved report text for a date, or None when none was
    saved. Never raises."""
    day = day or _date.today().isoformat()
    # Audit A9 (2026-12-09): `day` is interpolated into the filename,
    # so a value like "../../x" used to escape REPORT_DIR. Only an
    # ISO date is accepted; anything else reads nothing.
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return None
    try:
        return (REPORT_DIR / f"report-{day}.md").read_text()
    except Exception:
        return None


def report_summary():
    """One-line summary for the Hub / menu: only recorded
    numbers, 'not recorded' when there is nothing yet."""
    report = build_daily_report()
    g = report["glory"]
    m = report["matches"]
    glory = (f"glory {g['total']}"
             + (f" ({g['change']:+d})" if g["change"] is not None
                else "")) if g["total"] is not None \
        else "glory not recorded"
    matches = (f"{m['matches']} matches" if m else
               "matches not recorded")
    return {"date": report["date"], "glory": glory,
            "matches": matches,
            "saved": (REPORT_DIR /
                      f"report-{report['date']}.md").exists()}


if __name__ == "__main__":
    report, path = save_daily_report()
    print(f"Saved {path}")
    print(render_markdown(report))
