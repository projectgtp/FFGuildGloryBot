#!/usr/bin/env python3
"""Glory history — Step 9 (2026-12-09).

Saves per-day, per-bot glory numbers from the LIVE server reader
(glory_live.py / GetClanMainPageInfo), so the Hub can show history
instead of only today's total.

Format warning — do NOT write history into glory.json:
  glory.json is {"glory": int, "updated_at": iso} — ONE cumulative
  counter owned by the ariyan engine (ariyan_br_engine.py /
  ariyan_parallel_app.py _load_glory / _save_glory / add_glory,
  +1 per match event). Writing dated records into it would break
  int(data.get("glory", 0)). It is left untouched.
  glory.txt (glory_track.py) is a manual NAME=number file for
  numbers read off the in-game guild screen. Also left untouched.

History lives in glory_history.json, a NEW file:
  {"guild": "3092262952", "snapshots": [
      {"date": "2026-12-09", "total": 704,
       "per_bot": {"5722654114": 306, ...}, "recorded_at": iso}]}
One entry per date — recording twice on the same day updates
that day's entry (latest total wins), it never duplicates it.
Per-bot keys are account UIDs exactly as the live reader returns
them; no bot names are invented (glory_read.bot_names needs
account_bd.json and is not called here).

record_snapshot() is read-only about the server: it only reads
the glory_live cache (get_total / get_per_bot). It NEVER triggers
a login or a refresh — if nothing was ever read, it records
nothing and returns None. No rank data is saved: there is no
rank/tier/level endpoint in this project, so no rank is invented.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HISTORY_FILE = ROOT / "glory_history.json"
try:
    from gojo_guild import DEFAULT_GUILD  # Step 13: one guild setting
except Exception:
    DEFAULT_GUILD = "3092262952"


def load_history():
    """The saved history, or an empty shell. Never raises, never
    invents numbers: a missing or corrupt file is an empty history."""
    try:
        data = json.loads(HISTORY_FILE.read_text())
        if isinstance(data, dict) and isinstance(data.get("snapshots"), list):
            return {"guild": str(data.get("guild") or DEFAULT_GUILD),
                    "snapshots": data["snapshots"]}
    except Exception:
        pass
    return {"guild": DEFAULT_GUILD, "snapshots": []}


def _save_history(history):
    tmp = HISTORY_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(history, indent=2) + "\n")
    tmp.replace(HISTORY_FILE)


def record_snapshot(guild_id=DEFAULT_GUILD):
    """Save today's live glory, if any was ever read. Returns the
    snapshot dict, or None when the live reader has no number yet
    (nothing is recorded then — a null is not a 0).

    Reliability audit 2026-12-09: the snapshot now carries "stale"
    (from glory_live.get_status()) — before this fix a snapshot
    recorded after a failed refresh silently stored the last good
    total as if it were fresh. A stale snapshot is still the last
    real server number, just old, and the flag says so."""
    try:
        import glory_live
        total = glory_live.get_total()
        per_bot = glory_live.get_per_bot()
        try:
            stale = bool(glory_live.get_status().get("stale"))
        except Exception:
            stale = False
    except Exception:
        return None
    if total is None:
        return None
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history = load_history()
    history["guild"] = str(guild_id)
    snapshot = {
        "date": today,
        "total": int(total),
        "per_bot": {str(k): int(v) for k, v in (per_bot or {}).items()},
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "stale": stale,
    }
    snaps = [s for s in history["snapshots"]
             if isinstance(s, dict) and s.get("date") != today]
    snaps.append(snapshot)
    snaps.sort(key=lambda s: s.get("date", ""))
    history["snapshots"] = snaps
    _save_history(history)
    return snapshot


def history_summary():
    """First / last totals and the change between them. All None
    when fewer than one snapshot exists — no delta is invented."""
    history = load_history()
    snaps = [s for s in history["snapshots"]
             if isinstance(s, dict) and isinstance(s.get("total"), int)]
    if not snaps:
        return {"days": 0, "first": None, "last": None, "change": None,
                "snapshots": []}
    first, last = snaps[0], snaps[-1]
    return {"days": len(snaps),
            "first": {"date": first.get("date"), "total": first["total"]},
            "last": {"date": last.get("date"), "total": last["total"]},
            "change": last["total"] - first["total"],
            "snapshots": snaps}
