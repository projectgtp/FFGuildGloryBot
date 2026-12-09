#!/usr/bin/env python3
"""Like target list + like history — Step 12 (2026-12-09).

Built on the existing like system only: gojo_like.send_like /
get_like_count (LikeProfile / GetPlayerPersonalShow) and
like_system.py cmd_like, which already returns, per run, how many
likes were sent (ok / total) and the profile's like count before
and after. Nothing new is sent to the server from here.

Two NEW local files (same pattern as glory_history.py):
  like_targets.json — {"targets": [{"uid", "region", "added_at"}]}
    A saved list of profile UIDs to like. UIDs are validated the
    same way friend_request_api.py validates them: digits only,
    6-15 characters. No nickname is stored — get_like_count
    returns one, but inventing/storing a name from a failed read
    would be guessing.
  like_history.json — {"entries": [{"date", "time", "uid", "region",
    "sent", "total", "before_likes", "after_likes", "delta"}]}
    One entry per like run, appended by like_system.py cmd_like
    (wrapped so a history failure never breaks a like run).
    before_likes / after_likes are None when the count read
    failed — a failed read is recorded as unknown, never as 0,
    and delta is None then (the count stayed 8121 on the phone
    despite 10+ likes, so a 0 delta would be a lie).

No daily like cap is built: there is no daily-limit rule in the
like code, so none is invented here.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TARGETS_FILE = ROOT / "like_targets.json"
HISTORY_FILE = ROOT / "like_history.json"
DEFAULT_REGION = "BD"


def _valid_uid(uid):
    uid = str(uid or "").strip()
    return uid if (uid.isdigit() and 6 <= len(uid) <= 15) else None


def _load_json(path, shell):
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return shell


def _save_json(path, data):
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def load_targets():
    """Saved like targets, or an empty list. Never raises."""
    data = _load_json(TARGETS_FILE, {"targets": []})
    targets = data.get("targets")
    if not isinstance(targets, list):
        return []
    out = []
    for t in targets:
        if not isinstance(t, dict):
            continue
        uid = _valid_uid(t.get("uid"))
        if uid is None:
            continue
        out.append({"uid": uid,
                    "region": str(t.get("region") or DEFAULT_REGION).upper(),
                    "added_at": str(t.get("added_at") or "")})
    return out


def add_target(uid, region=DEFAULT_REGION):
    """Add a target UID. Returns the saved entry, or None when the
    UID is not a valid profile UID (digits, 6-15). Adding the same
    UID twice updates its region, it never duplicates it."""
    uid = _valid_uid(uid)
    if uid is None:
        return None
    targets = load_targets()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for t in targets:
        if t["uid"] == uid:
            t["region"] = str(region or DEFAULT_REGION).upper()
            _save_json(TARGETS_FILE, {"targets": targets})
            return t
    entry = {"uid": uid, "region": str(region or DEFAULT_REGION).upper(),
             "added_at": now}
    targets.append(entry)
    _save_json(TARGETS_FILE, {"targets": targets})
    return entry


def remove_target(uid):
    """Remove a target UID. Returns True when one was removed."""
    uid = _valid_uid(uid)
    if uid is None:
        return False
    targets = load_targets()
    kept = [t for t in targets if t["uid"] != uid]
    if len(kept) == len(targets):
        return False
    _save_json(TARGETS_FILE, {"targets": kept})
    return True


def load_history():
    """Saved like runs, oldest first. Never raises."""
    data = _load_json(HISTORY_FILE, {"entries": []})
    entries = data.get("entries")
    return entries if isinstance(entries, list) else []


def record_like(uid, sent, total, before=None, after=None,
                region=DEFAULT_REGION):
    """Append one like run. before / after are the (nickname, likes,
    uid) tuples gojo_like.get_like_count returns, or None when the
    read failed. Returns the saved entry. Never raises."""
    try:
        uid = _valid_uid(uid) or str(uid or "")
        before_likes = int(before[1]) if before else None
        after_likes = int(after[1]) if after else None
        delta = (after_likes - before_likes
                 if before_likes is not None and after_likes is not None
                 else None)
        now = datetime.now(timezone.utc)
        entry = {
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "uid": uid,
            "region": str(region or DEFAULT_REGION).upper(),
            "sent": int(sent),
            "total": int(total),
            "before_likes": before_likes,
            "after_likes": after_likes,
            "delta": delta,
        }
        entries = load_history()
        entries.append(entry)
        _save_json(HISTORY_FILE, {"entries": entries})
        return entry
    except Exception:
        return None


def history_summary():
    """Totals for the menu / Hub, from recorded runs only."""
    entries = load_history()
    sent = sum(int(e.get("sent") or 0) for e in entries if isinstance(e, dict))
    per_uid = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        uid = str(e.get("uid") or "")
        if uid:
            per_uid[uid] = per_uid.get(uid, 0) + int(e.get("sent") or 0)
    return {"runs": len(entries), "sent": sent, "per_uid": per_uid,
            "entries": entries}
