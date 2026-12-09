#!/usr/bin/env python3
"""Command channel into a running BR match worker (Step 6, 2026-12-09).

The problem (Step 5): a BR match runs in a separate br_worker.py
subprocess. Its stdin pipe is closed after the one payload line is
sent, and squad_runner.TELEMETRY stores only the process handle — so
the dashboard could only terminate the process (Stop squad). There was
no way to send pause / skill / follow into a live match.

The channel: one small JSON file per squad, written by the dashboard
(POST /api/client/task/<id>/command), polled by the worker once per
second from its asyncio homer loop (br_engine.play_game_idle). The
file is read and deleted by the worker, so each command is delivered
at most once. Only the latest command is kept — writing a new one
replaces a pending one.

Commands (the five the worker understands):
  pause          — life.gate.pause(): movement + skill sends stop.
                   The gate is the same one death/knock already use.
  resume         — life.gate.resume(): movement + skill sends resume.
                   Death/knock checks in the loops still apply, so
                   resuming a dead bot does not move it.
  cast_homer_now — try a Homer cast at the next loop tick, under the
                   NORMAL cast rules (cooldown + enemy in range). The
                   engine already casts automatically when an enemy is
                   in range, so this only forces an immediate attempt;
                   with no enemy in range nothing is sent and the
                   worker logs that. It never bypasses the cooldown.
  follow_leader  — clear the forced-roam state so the movement planner
                   goes back to following the nearest teammate
                   (brain.leader_pos, already tracked). If no leader
                   position is known yet, nothing changes and the
                   worker logs that.
  fire           — one fire burst at the next loop tick: switch weapon
                   (cmd 108), START_FIRE (cmd 104), STOP_FIRE (cmd 105)
                   — see br_engine._send_fire_burst. The weapon is the
                   one the worker learned from real cmd 111 pickup
                   packets; with no weapon picked up yet, nothing is
                   sent and the worker logs that. No aim, no target
                   selection: it fires facing wherever the bot faces.
                   Step 10 (2026-12-09).

Step 8 (2026-12-09) checked for a Fire button and found none could
be wired honestly — the BR worker then had no weapon, inventory,
ammo or fire send — so "fire" stayed out of COMMANDS and the Hub
had no Fire button. Step 10 supersedes that: the worker now learns
its weapon from real cmd 111 pickup packets (the user's live
capture received 29 of them, and 188 sent cmd 104/105 in 11 bursts
proved the fire packet shape), so a "fire" command is real. What
is still NOT built: auto-fire in the BR worker (fire only happens
when the dashboard sends it), and any aim/target selection.

Safety: squad numbers are validated (int, 1..1_000_000, same bounds
as br_worker.py). Writes are atomic (tmp file + os.replace, mode
0600). Reads never raise — a missing, corrupt, or unknown-command
file is dropped silently. No game imports here, so the dashboard and
the worker can both import this module safely.
"""

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

COMMANDS = ("pause", "resume", "cast_homer_now", "follow_leader", "fire")

_MIN_SQUAD = 1
_MAX_SQUAD = 1_000_000


def _validate_squad_no(squad_no):
    """Return the squad number as an int, or raise ValueError."""
    if type(squad_no) is bool or not isinstance(squad_no, int):
        try:
            squad_no = int(squad_no)
        except (TypeError, ValueError):
            raise ValueError("squad number must be an integer")
    if not _MIN_SQUAD <= squad_no <= _MAX_SQUAD:
        raise ValueError("squad number out of range (1..1000000)")
    return squad_no


def command_path(squad_no, root=None):
    """Path of the command file for one squad. Validates the number."""
    squad_no = _validate_squad_no(squad_no)
    base = Path(root) if root is not None else ROOT
    return base / f"commands_squad_{squad_no}.json"


def write_command(squad_no, command, root=None):
    """Atomically write one command for a squad. Latest wins.

    Returns the command. Raises ValueError for an unknown command or
    an invalid squad number.
    """
    if command not in COMMANDS:
        raise ValueError(f"unknown command: {command!r} (want one of {COMMANDS})")
    path = command_path(squad_no, root=root)
    payload = {"command": command, "at": int(time.time())}
    tmp = path.with_suffix(".json.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(payload))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return command


def drain_commands(squad_no, root=None):
    """Read and delete the pending command file. Never raises.

    Returns a list with 0 or 1 valid commands. A missing file means
    no command. A corrupt file or an unknown command is dropped.
    """
    try:
        path = command_path(squad_no, root=root)
    except ValueError:
        return []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    try:
        os.unlink(path)
    except OSError:
        pass
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, dict):
        return []
    command = data.get("command")
    return [command] if command in COMMANDS else []


def clear_commands(squad_no, root=None):
    """Delete any pending command file. Never raises. Returns True if one existed."""
    try:
        path = command_path(squad_no, root=root)
    except ValueError:
        return False
    try:
        os.unlink(path)
        return True
    except OSError:
        return False
