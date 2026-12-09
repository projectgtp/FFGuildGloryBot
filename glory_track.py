#!/usr/bin/env python3
"""GOJO glory tracker - simple text report.

Reads a runner log and shows, per bot: matches joined, matches
finished, and the glory seen in the game.

Glory cannot be read by the bot - the server gives no glory number -
so glory comes from the in-game guild screen. Record it with:
    python3 glory_track.py --set GOJO_S2QH92=107
It is saved in glory.txt next to this script.

Usage:
    python3 glory_track.py [--log live-run-phone.log]
    python3 glory_track.py --set GOJO_S2QH92=107 GOJO_7A5FE5=0
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_LOG = ROOT / "live-run-phone.log"
GLORY_FILE = ROOT / "glory.txt"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\r")
BOT_RE = re.compile(r"GOJO_[A-Z0-9]+")
# br_engine prints "Bot In Match => <name>" (was "Bot In Match <name>").
IN_MATCH_RE = re.compile(r"Bot In Match =>?\s*(GOJO_[A-Z0-9]+)")
# Per-round bot evidence in current logs: login confirmations and the
# team-leader line, plus the guild-join lines at squad start.
OK_RE = re.compile(r"\[\+\] \[OK\] \d+ \| (GOJO_[A-Z0-9]+) \|")
LEADER_RE = re.compile(r"Team Leader => (GOJO_[A-Z0-9]+)")
JOIN_RE = re.compile(r"\[Guild Join\] \[\d+/\d+\] Sending request for UID \d+ \((GOJO_[A-Z0-9]+)\)")
# Audit B (2026-12-09): the old patterns matched NO current log line, so
# parse_log() silently reported 0 matches / 0 rounds / no bots on the real
# Dec 8 run log (27 match lines). Current runner lines:
#   "[24/7 Fast] Match #N Done (exit code 0)."            (finished)
#   "[24/7] Match #N ended WITHOUT server confirmation
#     (exit code 76 ...)"                                  (unconfirmed)
#   "[24/7] Match #N worker failed (exit code 1)"          (failed)
#   "[24/7 Fast-Queue] Round #N: ..." / "[24/7 Live] Round #N: ..."
# Legacy lines ("Match #N done, exit code C") are still parsed, but the
# exit CODE is the truth there, not the word "done": the old runner
# printed "Done" even for failed workers (exit 1).
ROUND_RE = re.compile(r"Round #(\d+)")
DONE_RE = re.compile(r"Match #(\d+) [Dd]one \(exit code (\d+)\)")
DONE_LEGACY_RE = re.compile(r"Match #(\d+) done, exit code (\d+)")
UNCONFIRMED_RE = re.compile(
    r"Match #(\d+) ended WITHOUT server confirmation \(exit code (\d+)[^)]*\)")
FAILED_RE = re.compile(r"Match #(\d+) worker failed \(exit code (\d+)\)")
GUILD_RE = re.compile(r"[Gg]uild (\d{6,})")
REUSE_RE = re.compile(r"[Rr]eusing (?:saved bots|4 saved accounts)")
# GOJO_ADMIN is the dashboard admin user, not a squad bot.
NOT_A_BOT = {"GOJO_ADMIN"}


def clean(line):
    return ANSI_RE.sub("", line).strip()


def find_log():
    for name in ("live-run-phone.log", "live-run-2026-12-08.log"):
        p = ROOT / name
        if p.exists():
            return p
    return DEFAULT_LOG


def parse_log(path):
    bots = []
    in_match = {}
    finished = {}
    failed = {}
    unconfirmed = {}
    rounds = 0
    matches = 0
    done = 0
    failed_total = 0
    unconfirmed_total = 0
    try:
        from gojo_guild import DEFAULT_GUILD as _GUILD
    except Exception:
        _GUILD = "3092262952"
    guild_id = _GUILD
    current = set()
    in_a_match = False

    def see(name):
        if not name or name in NOT_A_BOT:
            return
        if name not in bots:
            bots.append(name)
            in_match[name] = 0
            finished[name] = 0
            failed[name] = 0
            unconfirmed[name] = 0

    def attribute(names, bucket):
        # Who played the match that just ended: the bots seen since
        # the last match end (login confirmations / team leader /
        # in-match lines for this round). When the log carries no
        # per-round membership at all, the whole known squad played
        # it — squads are always 4 bots from one fixed group, so
        # attributing to every bot known so far is the documented
        # fallback, never a guess about a single bot.
        targets = set(names) or set(bots)
        for name in targets:
            bucket[name] = bucket.get(name, 0) + 1

    def seen_in_round(name):
        # A bot seen for this round (login confirmation, team
        # leader, in-match line): count one round participation,
        # once per round no matter how often the ticker redraws it.
        see(name)
        if name and name not in NOT_A_BOT and name not in current:
            current.add(name)
            in_match[name] = in_match.get(name, 0) + 1

    with open(path, errors="replace") as f:
        for raw in f:
            line = clean(raw)
            if not line:
                continue
            m = GUILD_RE.search(line)
            if m:
                guild_id = m.group(1)
            if REUSE_RE.search(line):
                for name in BOT_RE.findall(line):
                    seen_in_round(name)
            for _m in JOIN_RE.finditer(line):
                seen_in_round(_m.group(1))
            for _m in OK_RE.finditer(line):
                seen_in_round(_m.group(1))
            for _m in LEADER_RE.finditer(line):
                seen_in_round(_m.group(1))
            m = ROUND_RE.search(line)
            if m:
                rounds = max(rounds, int(m.group(1)))
            if "Starting Match" in line or "Match starting" in line:
                # Do NOT reset `current` here: the [OK] login lines
                # for this round come BEFORE "Match starting", so
                # clearing now would drop the round's membership.
                # `current` resets at the match-end line instead.
                in_a_match = True
            m = IN_MATCH_RE.search(line)
            if m:
                seen_in_round(m.group(1))
            m = UNCONFIRMED_RE.search(line)
            if m:
                matches += 1
                unconfirmed_total += 1
                attribute(current, unconfirmed)
                current = set()
                in_a_match = False
                continue
            m = FAILED_RE.search(line)
            if m:
                matches += 1
                failed_total += 1
                attribute(current, failed)
                current = set()
                in_a_match = False
                continue
            m = DONE_RE.search(line) or DONE_LEGACY_RE.search(line)
            if m:
                matches += 1
                code = int(m.group(2))
                if code == 0:
                    done += 1
                    attribute(current, finished)
                else:
                    # Legacy "Done" lines with a nonzero exit code are
                    # failed workers — the old runner printed "Done"
                    # for every exit, so the code, not the word, decides.
                    failed_total += 1
                    attribute(current, failed)
                current = set()
                in_a_match = False
    return {
        "bots": bots,
        "in_match": in_match,
        "finished": finished,
        "failed": failed,
        "unconfirmed": unconfirmed,
        "rounds": rounds,
        "matches": matches,
        "done": done,
        "failed_total": failed_total,
        "unconfirmed_total": unconfirmed_total,
        "guild_id": guild_id,
        "in_a_match": in_a_match,
    }


def load_glory():
    glory = {}
    if GLORY_FILE.exists():
        for line in GLORY_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, val = line.split("=", 1)
            try:
                glory[name.strip()] = int(val.strip())
            except ValueError:
                pass
    return glory


def save_glory(glory):
    lines = [f"{name}={glory[name]}" for name in sorted(glory)]
    GLORY_FILE.write_text("\n".join(lines) + "\n")


def report(stats, glory):
    print("GOJO - Glory Track")
    print(f"Guild: ANIMEHUN ({stats['guild_id']})")
    print("Updated: " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    print()
    print(f"{'Bot':<14}{'In Match':>9}{'Finished':>10}{'Glory':>10}")
    print("-" * 43)
    total_glory = 0
    for name in stats["bots"]:
        g = glory.get(name)
        if g is None:
            g_txt = "-"
        else:
            g_txt = str(g)
            total_glory += g
        print(f"{name:<14}{stats['in_match'][name]:>9}"
              f"{stats['finished'][name]:>10}{g_txt:>10}")
    print("-" * 43)
    print(f"Total glory: {total_glory}")
    print(f"Rounds: {stats['rounds']}  "
          f"Matches: {stats['done']} finished / "
          f"{stats['failed_total']} failed / "
          f"{stats.get('unconfirmed_total', 0)} unconfirmed")
    if stats["in_a_match"]:
        print("A match is in progress right now.")
    print()
    print("Glory is read in the game. Update it with:")
    print("  python3 glory_track.py --set GOJO_S2QH92=120")


def main(argv=None):
    ap = argparse.ArgumentParser(description="GOJO glory tracker")
    ap.add_argument("--log", default=None, help="runner log file")
    ap.add_argument("--set", nargs="+", default=[],
                    metavar="BOT=NUM",
                    help="record glory seen in the game")
    args = ap.parse_args(argv)

    glory = load_glory()
    if args.set:
        for pair in args.set:
            if "=" not in pair:
                print(f"Skip (need BOT=NUM): {pair}")
                continue
            name, val = pair.split("=", 1)
            name = name.strip().upper()
            try:
                num = int(val.strip())
            except ValueError:
                print(f"Skip (not a number): {pair}")
                continue
            old = glory.get(name)
            glory[name] = num
            if old is None:
                print(f"{name}: glory set to {num}")
            elif num != old:
                print(f"{name}: glory {old} -> {num} (+{num - old})")
            else:
                print(f"{name}: glory still {num}")
        save_glory(glory)
        print(f"Saved to {GLORY_FILE.name}")
        return 0

    log = Path(args.log) if args.log else find_log()
    if not log.exists():
        print(f"No log found: {log}")
        print("Run the squad first, or pass --log <file>.")
        return 1
    stats = parse_log(log)
    if not stats["bots"]:
        print(f"No bots found in {log.name}.")
        print("Run the squad first, or pass --log <file>.")
        return 1
    report(stats, glory)
    return 0


if __name__ == "__main__":
    sys.exit(main())
