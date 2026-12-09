#!/usr/bin/env python3
"""Auto backup — Step 11 (2026-12-09).

A simple LOCAL backup of the account / token / glory files.
Local only: it copies files on this phone/VM, it NEVER uploads
anywhere, and it NEVER touches secrets.

Backed up (only when the file exists — a missing file is listed
as missing, not invented):
  account_bd.json      saved bot accounts
  like_pool.json       like pool accounts
  token_cache.json     token cache (AES-256-GCM encrypted,
                       gojo_storage.py — the key is in the env,
                       never in this file)
  glory_history.json   per-day glory snapshots (Step 9)
  character_choice.json  saved character pick (Step 9)
  schedule.json        scheduler settings (Step 11)
  daily_reports/       saved daily reports (Step 11)

NEVER backed up, by design:
  .env (GOJO_* secrets), gojo.db (dashboard users/tokens),
  *.log, quarantine/, .venv/, __pycache__/ — a backup is not a
  way to smuggle secrets or the whole project off the phone.

Each backup is a timestamped folder:
  backups/backup-YYYYMMDD-HHMMSS/
    <the files, same names>
    manifest.json  {"created_at", "files": {name: {"sha256", "size"}}}
restore_backup(name, confirm=False) copies the manifest-listed
files back, but ONLY with confirm=True, and ONLY when every
file's sha256 still matches its manifest entry — a tampered or
partial backup is refused, never half-restored.
"""

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKUP_ROOT = ROOT / "backups"

BACKUP_FILES = ["account_bd.json", "like_pool.json",
                "token_cache.json", "glory_history.json",
                "character_choice.json", "schedule.json",
                "safe_mode.json", "guild.json"]  # Step 13 settings
BACKUP_DIRS = ["daily_reports"]

# Refuse-list: even if a caller asks for one of these, it is
# never copied. Secrets and the dashboard database stay out.
REFUSED = {".env", "gojo.db", "gojo.db-journal"}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_now():
    """Copy the backup files into a new timestamped folder.
    Returns {"dir": name, "files": [...], "missing": [...],
    "manifest": path}."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_ROOT / f"backup-{stamp}"
    dest.mkdir(parents=True, exist_ok=False)
    manifest = {"created_at": datetime.now().isoformat(),
                "files": {}}
    copied, missing = [], []
    for name in BACKUP_FILES:
        if name in REFUSED:
            continue
        src = ROOT / name
        if not src.exists():
            missing.append(name)
            continue
        shutil.copy2(src, dest / name)
        manifest["files"][name] = {
            "sha256": _sha256(dest / name),
            "size": (dest / name).stat().st_size}
        copied.append(name)
    for dirname in BACKUP_DIRS:
        src = ROOT / dirname
        if not src.exists():
            missing.append(dirname)
            continue
        target = dest / dirname
        shutil.copytree(src, target)
        for f in sorted(target.rglob("*")):
            if f.is_file():
                rel = str(f.relative_to(dest))
                manifest["files"][rel] = {
                    "sha256": _sha256(f),
                    "size": f.stat().st_size}
        copied.append(dirname)
    (dest / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n")
    return {"dir": dest.name, "files": copied, "missing": missing,
            "manifest": str(dest / "manifest.json")}


def list_backups():
    """Backup folder names, newest first. Empty list when none
    exist. Never raises."""
    try:
        names = [p.name for p in BACKUP_ROOT.iterdir()
                 if p.is_dir() and p.name.startswith("backup-")]
    except Exception:
        return []
    return sorted(names, reverse=True)


def _load_manifest(folder):
    try:
        data = json.loads((folder / "manifest.json").read_text())
        if isinstance(data, dict) and isinstance(
                data.get("files"), dict):
            return data
    except Exception:
        pass
    return None


def restore_backup(name, confirm=False):
    """Copy a backup's files back into the project. Requires
    confirm=True, and refuses when the manifest is missing or
    any file's sha256 does not match it. Returns
    {"restored": [...]} on success, raises ValueError otherwise.
    It never restores a refused file (.env, gojo.db)."""
    if not confirm:
        raise ValueError("restore needs confirm=True — pass it "
                         "explicitly, it is never done by accident")
    folder = BACKUP_ROOT / name
    manifest = _load_manifest(folder)
    if manifest is None:
        raise ValueError(f"no valid manifest in backup {name!r} — "
                         "refusing to restore")
    for rel, info in manifest["files"].items():
        if Path(rel).name in REFUSED or rel in REFUSED:
            raise ValueError(f"backup lists a refused file {rel!r} — "
                             "refusing to restore")
        src = folder / rel
        if not src.exists() or _sha256(src) != info.get("sha256"):
            raise ValueError(f"backup file {rel!r} is missing or "
                             "changed since backup — refusing to "
                             "restore")
    restored = []
    for rel in manifest["files"]:
        src = folder / rel
        dest = ROOT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        restored.append(rel)
    return {"restored": restored}


if __name__ == "__main__":
    result = backup_now()
    print(f"Backup {result['dir']}: copied {result['files']}, "
          f"missing {result['missing']}")
