#!/usr/bin/env python3
"""Guild setting — Step 13 (2026-12-09).

The guild id (ANIMEHUN, 3092262952) was hard-coded in a dozen
places: gojo_menu.py, glory_history.py, glory_read.py,
probe_clan_glory.py, scheduler.py, daily_report.py,
guild_members.py, glory_track.py and termux_runner.py. Every one
of them now reads it from here, so a second guild is one change,
not twelve.

One guild at a time, configurable — this is NOT a multi-guild
switcher. There is no live switching: the bots join one guild
per run, and the glory reader, the scheduler, the history and
the member list all follow the same single setting. Switching
mid-run would strand the bots in the old guild; change the
guild only between runs.

Priority: GOODX_GUILD_ID env var wins, then guild.json next to
this module ({"guild": "3092262952"}), then the ANIMEHUN
default. A guild id is digits only, 6-15 chars — the same rule
as the UID check in like_targets.py. An invalid env value or
file entry is ignored, never crashes a run.
"""

import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GUILD_FILE = ROOT / "guild.json"
DEFAULT_GUILD = "3092262952"
DEFAULT_GUILD_NAME = "ANIMEHUN"
ENV_VAR = "GOODX_GUILD_ID"


def valid_guild_id(value):
    """Digits only, 6-15 chars. Anything else is not a guild id."""
    text = str(value or "").strip()
    return text.isdigit() and 6 <= len(text) <= 15


def get_guild():
    """The guild id in force: env > guild.json > default."""
    env = os.environ.get(ENV_VAR, "").strip()
    if valid_guild_id(env):
        return env
    try:
        data = json.loads(GUILD_FILE.read_text())
        if isinstance(data, dict) and valid_guild_id(data.get("guild")):
            return str(data["guild"]).strip()
    except Exception:
        pass
    return DEFAULT_GUILD


def get_guild_name(guild_id=None):
    """Only ANIMEHUN's name is known. Any other guild is just
    'Guild #<id>' — a name is never invented."""
    guild_id = str(guild_id or get_guild())
    if guild_id == DEFAULT_GUILD:
        return DEFAULT_GUILD_NAME
    return "Guild #" + guild_id


def load_guild_setting():
    """The saved guild.json entry, or the default when none was
    ever saved. Never raises."""
    try:
        data = json.loads(GUILD_FILE.read_text())
        if isinstance(data, dict) and valid_guild_id(data.get("guild")):
            return {"guild": str(data["guild"]).strip(),
                    "source": "guild.json"}
    except Exception:
        pass
    return {"guild": DEFAULT_GUILD, "source": "default"}


def set_guild(guild_id):
    """Save a new guild id. Raises ValueError on a bad id —
    nothing is saved then. The env var still wins over the file
    while it is set; set_guild says so in its return value."""
    if not valid_guild_id(guild_id):
        raise ValueError("guild id must be digits only, 6-15 chars")
    guild_id = str(guild_id).strip()
    # Reliability sweep 2026-12-09: unique tmp name (the old fixed
    # ".json.tmp" name let two writers clobber each other) + fsync
    # before the atomic replace, so a crash cannot half-write it.
    tmp = GUILD_FILE.with_name(
        f".guild.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"guild": guild_id}, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, GUILD_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    env_set = bool(os.environ.get(ENV_VAR, "").strip())
    return {"guild": guild_id,
            "source": "guild.json",
            "env_overrides": env_set,
            "note": ("GOODX_GUILD_ID is set in the environment and "
                     "still wins over this file; unset it to use "
                     "the saved guild.") if env_set else None}
