#!/usr/bin/env python3
"""Clash Squad Hub launch — prerequisites + command for the real CS runner.

Step 15 (2026-12-09): the Hub accepted mode CS but squad_runner.py
silently fell back to BR Ranked, so a CS launch lied — the user proved
it on his phone (2 squads created, 1 CS + 1 BR, both showed BR Ranked).
There is no CS fallback any more: a CS launch either runs the real
Squad CS Bot (homer_player/skilluse.py, game_mode 15) or is refused
with a plain message naming the missing prerequisite.

The runner is skilluse.py main() — "Squad CS Bot — FINAL v3". It reads
its OWN account file (homer_player/accounts.json, NOT account_bd.json),
pops 4 accounts, joins them to the clan itself, logs in, and plays
Clash Squad: the master creates the squad with
skilluse.br_create_squad_pkt (field 3 = 15, the CS game mode) and the
slaves join by team code. No CS packet or mode number is invented here
— mode 15 is already proven in skilluse.py. (Correctness sweep
2026-12-09: this docstring used to credit tools.clash_start_packet
for the mode-15 start — that builder has no callers anywhere; the
real mechanism is br_create_squad_pkt. The dead builder was removed.)

Honest limits, carried from the menu launcher (gojo_menu.py option 6):
- The CS runner stops by itself after 8h (its RUN_TIME_LIMIT in
  skilluse.py) and moves its accounts to used_accounts.json, so one
  CS launch plays at most ~8h; launch a fresh CS squad to play more.
- It needs protobuf_decoder importable (skilluse.py imports it at the
  top) and 4+ accounts in homer_player/accounts.json.
"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# The CS runner's own account file — NOT account_bd.json.
CS_ACCOUNTS_PATH = ROOT / "homer_player" / "accounts.json"

CS_MIN_ACCOUNTS = 4
CS_GAME_MODE = 15


def load_cs_accounts(path=None):
    """The CS runner's account list, as a list of dicts.

    Same read path skilluse.py uses: gojo_storage (encrypted at rest,
    legacy plaintext still reads), plain-JSON fallback. Anything
    unreadable or not a list comes back as [] — never raises, so a
    missing file is a refusal reason, not a crash.
    """
    path = Path(path) if path is not None else CS_ACCOUNTS_PATH
    try:
        import gojo_storage
        data = gojo_storage.load_json_file(str(path), default=None)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, list) else []
    except Exception:
        return []


def check_cs_prerequisites(path=None):
    """Can a Hub CS launch run right now?

    Returns (ok, message, count). When not ok, the message names the
    missing prerequisite in plain language and says no match was
    started and no token was used — the caller refuses the launch
    (endpoint: before any task is created; pipeline: before any
    match, task failed + token refunded). Never silently runs BR.
    """
    accounts = load_cs_accounts(path)
    count = len(accounts)
    if count < CS_MIN_ACCOUNTS:
        return (False,
                "Clash Squad needs 4+ accounts in "
                "homer_player/accounts.json "
                f"(has {count}). Add accounts there first — that file "
                "is the CS runner's own account list, not "
                "account_bd.json. No match was started and no token "
                "was used.",
                count)
    if importlib.util.find_spec("protobuf_decoder") is None:
        return (False,
                "Clash Squad needs the protobuf_decoder package "
                "(skilluse.py imports it at the top) and it is not "
                "installed. No match was started and no token was "
                "used.",
                count)
    return (True, "", count)


def cs_roster_accounts(region, limit=4, path=None):
    """The accounts the CS runner will take, in the order it takes them.

    Same priority rule as skilluse.pop_accounts_from_available: accounts
    whose region matches (or which carry no region) come first, in file
    order, then the rest. Only uid + name are returned — never passwords
    or tokens — so the squad card can show the roster honestly.
    """
    accounts = load_cs_accounts(path)
    region = str(region or "").strip().upper()

    def _matches(rec):
        if not isinstance(rec, dict):
            return False
        rr = str(rec.get("region", "") or "").strip().upper()
        return (not rr) or rr == region

    ordered = [r for r in accounts if _matches(r)]
    ordered += [r for r in accounts if not _matches(r)]
    roster = []
    for rec in ordered[:limit]:
        if not isinstance(rec, dict):
            continue
        uid = str(rec.get("uid") or rec.get("user_id") or rec.get("id") or "")
        roster.append({
            "uid": uid,
            "name": rec.get("name") or rec.get("ign") or uid,
        })
    return roster


def cs_command(region, guild_id, pause_seconds=0):
    """argv (after sys.executable) that runs the real Squad CS Bot.

    --matches 0 = keep playing matches until the runner's own 8h limit
    (skilluse.RUN_TIME_LIMIT); the pipeline monitors the process and
    stops it at the 24h squad deadline or on delete. --clan is always
    passed, so the runner never prompts for a guild id on stdin.
    --pause-between-matches carries safe mode's pause between matches
    (reliability audit 2026-12-09); 0 keeps the runner's own 10-20s
    re-queue delay.
    """
    cmd = [
        "homer_player/skilluse.py",
        "--region", str(region),
        "--squads", "1",
        "--clan", str(guild_id),
        "--matches", "0",
    ]
    try:
        pause = int(pause_seconds or 0)
    except (TypeError, ValueError):
        pause = 0
    if pause > 0:
        cmd += ["--pause-between-matches", str(pause)]
    return cmd
