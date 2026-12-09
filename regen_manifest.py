#!/usr/bin/env python3
"""Regenerate MANIFEST.json — the file list with lines, bytes, SHA-256.

Run:  python3 regen_manifest.py

What it lists: every file in this folder EXCEPT the runtime/secret
material .gitignore excludes (.env, account/token/DB/log files,
.venv, caches, quarantine/, and the Step 11-13 runtime state files).
That is the point of the manifest: a drift check over what should
actually be pushed, so a secret can never hide in it.

Self-entry: MANIFEST.json lists itself last, like the original. A
hash of a file that contains its own hash can never verify, so the
self-entry records the hash/lines/bytes of the manifest content
WITHOUT the self-entry (i.e. the file with its last entry removed).
A verifier reproduces it by stripping the last entry and hashing.
"""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Mirrors .gitignore (plus the manifest itself). Patterns without a
# slash match a basename at any depth, same as gitignore.
EXCLUDE_NAMES = {
    ".env", "acc.txt", "accs.txt", "accounts.json", "accounts.txt",
    "token_cache.json", "device_rotation.json", "gojo.db",
    "MAJOR_LOGIN_RBC.json", "accs_recovery.txt",
    "users.json", "coupons.json", "token_bd_new.json", "devices.json",
    "glory.json", "glory_history.json", "schedule.json", "guild.json",
    "character_choice.json", "clan_history.json", "clan_state.json",
    "clan_tracker.json", "like_history.json", "like_pool.json",
    "like_targets.json", "safe_mode.json", "safe_mode_usage.json",
    "running_accounts.json", "used_accounts.json", "cache.json",
    # Runtime BR diagnostics log (br_engine.py / homer_player/skilluse.py
    # append to it on every run, so a hash entry can never stay true).
    "udp_logs.txt",
}
EXCLUDE_PREFIXES = ("account_", "accs_recovery", "udp_logs_")
EXCLUDE_SUFFIXES = (".pyc", ".db", ".db-journal", ".log", ".lock",
                    "_RBC.json")
EXCLUDE_GLOBS = ("commands_squad_*.json",)
EXCLUDE_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache",
                "quarantine", "daily_reports", "backups"}


def _excluded(rel: Path) -> bool:
    if rel.name == "MANIFEST.json":
        return True  # handled as the self-entry, see below
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return True
    name = rel.name
    if name in EXCLUDE_NAMES:
        return True
    if name.startswith(EXCLUDE_PREFIXES):
        return True
    if name.endswith(EXCLUDE_SUFFIXES):
        return True
    if name.startswith("commands_squad_") and name.endswith(".json"):
        return True
    return False


def _entry(rel: Path) -> dict:
    data = (ROOT / rel).read_bytes()
    return {
        "file": rel.as_posix(),
        "lines": data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def main() -> None:
    files = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for fn in sorted(filenames):
            rel = Path(dirpath, fn).relative_to(ROOT)
            if not _excluded(rel):
                files.append(rel)
    files.sort(key=lambda p: p.as_posix())
    entries = [_entry(rel) for rel in files]
    # Self-entry last, over the manifest without itself (see docstring).
    body = json.dumps(entries, indent=2).encode() + b"\n"
    entries.append({
        "file": "MANIFEST.json",
        "lines": body.count(b"\n"),
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    })
    (ROOT / "MANIFEST.json").write_text(
        json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    print(f"MANIFEST.json: {len(entries)} entries "
          f"({len(entries) - 1} files + self-entry)")


if __name__ == "__main__":
    main()
