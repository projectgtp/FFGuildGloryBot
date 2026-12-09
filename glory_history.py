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

Step 16 (2026-12-09) — glory per match: the same file also keeps
a "matches" list, one entry per finished/unconfirmed match:
  {"date": "2026-12-09", "match_index": 1, "before": 704,
   "after": 812, "delta": 108, "recorded_at": iso}
"before" is the last known live total at match start, "after" the
live total from the post-match refresh. A failed read records
"not measured": before and/or after stay None and delta is None —
NEVER 0. A match that ends without a post-match read still records
its before value with after None / delta None. Entries are
append-only (a re-record of the same match_index on the same day
replaces that entry, it never duplicates it).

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
            history = {"guild": str(data.get("guild") or DEFAULT_GUILD),
                       "snapshots": data["snapshots"]}
            matches = data.get("matches")
            history["matches"] = [m for m in matches
                                  if isinstance(m, dict)] \
                if isinstance(matches, list) else []
            return history
    except Exception:
        pass
    return {"guild": DEFAULT_GUILD, "snapshots": [], "matches": []}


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


def _coerce_total(value):
    """A live total as an int, or None when there is no read yet.
    A failed read is None ('not measured'), never 0."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def record_match_glory(match_index, before, after, guild_id=DEFAULT_GUILD):
    """Record one match's live glory delta (Step 16).

    before = last known live total at match start, after = live
    total from the post-match refresh. delta is after - before
    only when BOTH were read; otherwise delta is None ('not
    measured') — a failed read is never recorded as 0, and a
    match that ends without a post-match read still records its
    before value with after None. Returns the entry dict, or None
    when nothing could be recorded (both reads missing). Never
    raises. Same-day re-records of the same match_index replace
    the old entry instead of duplicating it."""
    before = _coerce_total(before)
    after = _coerce_total(after)
    if before is None and after is None:
        return None
    delta = (after - before) if (before is not None
                                 and after is not None) else None
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history = load_history()
    history["guild"] = str(guild_id)
    entry = {"date": today,
             "match_index": int(match_index),
             "before": before, "after": after, "delta": delta,
             "recorded_at": datetime.now(timezone.utc).isoformat()}
    kept = [m for m in history.get("matches", [])
            if not (isinstance(m, dict)
                    and m.get("date") == today
                    and m.get("match_index") == entry["match_index"])]
    kept.append(entry)
    kept.sort(key=lambda m: (m.get("date", ""),
                             m.get("match_index", 0)))
    history["matches"] = kept
    try:
        _save_history(history)
    except Exception:
        return None
    return entry


def matches_for_date(day):
    """Per-match glory entries recorded on *day* (UTC date),
    in match order. Empty list when none were recorded — never
    invented entries."""
    history = load_history()
    return [m for m in history.get("matches", [])
            if isinstance(m, dict) and m.get("date") == day]


def match_deltas_summary(day=None):
    """Per-match deltas for a day (default today, UTC): the
    entries plus the summed delta over matches that were actually
    measured. total_delta is None when no match that day was
    measured — never 0 from unmeasured matches."""
    day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entries = matches_for_date(day)
    measured = [m["delta"] for m in entries
                if isinstance(m.get("delta"), int)]
    return {"date": day, "matches": entries,
            "measured": len(measured),
            "unmeasured": len(entries) - len(measured),
            "total_delta": sum(measured) if measured else None}
