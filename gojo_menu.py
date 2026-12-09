"""GOODx v8 menu — pick what to do, no flags to remember.

Run it:
    python3 main.py            # menu (default, no args)
    python3 main.py --menu     # menu
    python3 gojo_menu.py       # menu, standalone

Menu:
    1. Guild Glory (create bots or use existing, like profile or
       already liked, join guild, play — live log prints)
    2. Like a profile (sub menu: saved accounts / create accounts)
    3. Check my likes (read a profile's like count)
    4. Make tokens (sub menu: new tokens / refresh from saved)
    5. Advanced (sub menu: bots & pool, check setup, dashboards)
    6. Clash Squad (4 bots, mode 15 — Squad CS Bot, unproven on phone)
    7. Lone Wolf (1 bot, mode 43 — solo runner, unproven on phone)
    8. Dress Up & Social (equip workflow, bio — frozen packets,
       unproven on phone)
    9. Character & Glory (Homer only — other characters and pets
       have no code; glory history from the live reader)
    10. Scheduler, Report & Backup (daily run time, daily report,
        local backup — no upload, no secrets)
    0. Exit

Looks: uses Rich (colors, panels, lines) when installed
(`pip install rich`); falls back to plain text when it is not.

The menu loads .env itself, so the tools it starts inherit the keys —
no `set -a; . ./.env` needed before running it. It never prints
tokens or passwords; option 5 shows only uid, name and region.
"""
import asyncio
import json
import os

# Old-style _pb2 modules (MajorLogin etc.) need the pure-Python
# protobuf implementation; set it before anything imports them.
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gojo_env import load_dotenv

load_dotenv()

try:
    from rich import box
    from rich.console import Console
    from rich.panel import Panel
    from rich.prompt import Prompt
    from rich.table import Table

    _RICH = True
    console = Console()
except ImportError:
    _RICH = False
    console = None

DEFAULT_UID = "5722654114"
DEFAULT_GUILD = "3092262952"
POOL = "like_pool.json"
TOKENS = "token_bd_new.json"


def _out(text, style=None):
    if _RICH:
        console.print(text, style=style)
    else:
        print(text)


def _ask(prompt, default="", hint="", choices=None):
    """A pretty question: bold '?' + bold question + dim hint.

    Yes/no questions pass choices=["y", "n"] so Rich validates them.
    Falls back to plain input() when Rich is missing.
    """
    if _RICH:
        q = f"[bold green]?[/bold green] [bold white]{prompt}[/bold white]"
        if hint:
            q += f" [dim]({hint})[/dim]"
        try:
            if choices:
                return Prompt.ask(q, choices=choices, default=default)
            return Prompt.ask(q, default=default)
        except (EOFError, KeyboardInterrupt):
            print()
            raise SystemExit(0)
    full = prompt + (f" ({hint})" if hint else "")
    try:
        v = input(f"{full} [{default}]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)
    return v or default


def _clear():
    """Clear the terminal so each menu draws on a clean screen."""
    os.system("cls" if os.name == "nt" else "clear 2>/dev/null")


def _pause():
    """Hold the result on screen until Enter, then the menu redraws clean."""
    try:
        input("\nPress Enter to continue...")
    except (EOFError, KeyboardInterrupt):
        print()


def _rule(title, style="cyan"):
    if _RICH:
        console.rule(f"[bold]{title}[/bold]", style=style)
    else:
        print(f"\n-- {title} --")


def _show_menu(title, items):
    """items: list of (key, name, desc)."""
    if _RICH:
        table = Table(show_header=False, box=box.ROUNDED,
                      border_style="cyan", padding=(0, 1, 0, 0))
        table.add_column("key", style="bold yellow", width=3)
        table.add_column("name", style="bold cyan")
        table.add_column("desc", style="dim")
        for key, name, desc in items:
            table.add_row(key + ".", name, desc)
        console.print(table)
    else:
        for key, name, desc in items:
            print(f"{key}. {name} ({desc})" if desc else f"{key}. {name}")


def _banner():
    if _RICH:
        console.print(
            Panel("[bold cyan]GOODx v8[/bold cyan]\n"
                  "[dim]Guild Glory  •  Likes  •  Tokens[/dim]",
                  border_style="cyan", padding=(0, 2)))
    else:
        print("\n===== GOODx v8 =====")


def _run(cmd, extra_env=None):
    env = dict(os.environ)
    env.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
    if extra_env:
        env.update(extra_env)
    try:
        return subprocess.run([sys.executable] + cmd, env=env).returncode
    except KeyboardInterrupt:
        _out("\nStopped.", style="yellow")
        return 130


def _saved_bot_names():
    """Names of the saved squad bots (account_bd.json), or [].

    Same read as glory_read.bot_names: through gojo_storage so an
    encrypted account file still counts. Never raises; a missing or
    unreadable file just means the menu cannot name the bots.
    """
    try:
        import gojo_storage
        accs = gojo_storage.load_json_file("account_bd.json", default=[])
        if isinstance(accs, dict):
            accs = accs.get("accounts") or []
        names = []
        for a in accs:
            if isinstance(a, dict) and a.get("name"):
                names.append(str(a["name"]))
        return names
    except Exception:
        return []


def _run_squad():
    _rule("Guild Glory", style="green")
    fresh = _ask("Fresh bots?", default="y",
                 hint="y = create 4 new, n = use saved accounts",
                 choices=["y", "n"]).lower().startswith("y")
    if fresh:
        # Fresh bots have no names yet — they are created in this run
        # (Goodx_XXXX, shown in the live log when created). Say so
        # plainly so the like question below cannot be read as "the
        # saved bots will like again".
        _out("Likes will come from 4 brand-new bots created in this "
             "run (names appear in the live log when created) — "
             "not your saved bots.", style="cyan")
    else:
        names = _saved_bot_names()
        if names:
            shown = ", ".join(names[:4])
            extra = f" (+{len(names) - 4} more saved)" if len(names) > 4 else ""
            _out("Likes will come from your SAVED bots: "
                 + shown + extra + ".", style="cyan")
        else:
            _out("Likes will come from your saved bots (names not "
                 "readable — account_bd.json missing or locked).",
                 style="yellow")
    like = _ask("Like the profile?", default="y",
                hint="y = like, n = already liked, skip",
                choices=["y", "n"]).lower().startswith("y")
    guild = _ask("Guild ID", default=DEFAULT_GUILD)
    if not guild.strip().isdigit():
        _out("Guild ID must be digits (e.g. 3092262952). Nothing started.",
             style="red")
        return
    hours = _ask("Hours to run", default="2")
    try:
        if float(hours) <= 0:
            raise ValueError
    except ValueError:
        _out("Hours must be a number over 0 (e.g. 2). Nothing started.",
             style="red")
        return
    cmd = ["termux_runner.py", "--region", "BD", "--guild", guild,
           "--name", "ANIMEHUN", "--hours", hours]
    if fresh:
        cmd.append("--fresh")
    if not like:
        cmd.append("--no-like")
    _out(f"\nStarting (live log below): {' '.join(cmd)}\n",
         style="bold green")
    _run(cmd)


def _clash_squad():
    """Clash Squad — runs the real Squad CS Bot, nothing invented.

    Entry: homer_player/skilluse.py main() — "Squad CS Bot — FINAL v3".
    game_mode defaults to 15 (Clash Squad) in build_join_match_startup /
    run_match_once, team-code squad join, play_game over UDP.
    Checks first, in plain language, so a missing piece never looks
    like a silent failure: the CS runner reads its own account file
    (homer_player/accounts.json, not account_bd.json) and imports
    protobuf_decoder at the top, so both must be there first.
    """
    _rule("Clash Squad", style="green")
    _out("Squad CS Bot v3 — 4 bots, mode 15. Not proven on phone yet.",
         style="yellow")
    cs_accounts = ROOT / "homer_player" / "accounts.json"
    count = 0
    if cs_accounts.exists():
        try:
            # Audit A10 (2026-12-09): read through gojo_storage so an
            # encrypted account file still counts (raw json.loads
            # failed on encrypted files and reported 0 accounts).
            import gojo_storage
            data = gojo_storage.load_json_file(cs_accounts, default=[])
            count = len(data) if isinstance(data, list) else 0
        except Exception:
            count = 0
    if count < 4:
        _out("Not ready: homer_player/accounts.json needs 4+ accounts "
             f"(has {count}).", style="red")
        _out("That file is the CS runner's own account list — it is not "
             "account_bd.json. Add accounts there first, then try again.",
             style="dim")
        _pause()
        return
    import importlib.util
    if importlib.util.find_spec("protobuf_decoder") is None:
        _out("Not ready: the protobuf_decoder package is missing "
             "(skilluse.py imports it).", style="red")
        _pause()
        return
    region = _ask("Region", default="BD")
    guild = _ask("Guild ID", default=DEFAULT_GUILD)
    if not guild.strip().isdigit():
        _out("Guild ID must be digits (e.g. 3092262952). Nothing started.",
             style="red")
        _pause()
        return
    matches = _ask("Matches to play", default="1",
                   hint="1 = one test match, 0 = keep playing")
    try:
        if int(matches) < 0:
            raise ValueError
    except ValueError:
        _out("Matches must be a whole number, 0 or more. Nothing started.",
             style="red")
        _pause()
        return
    cmd = ["homer_player/skilluse.py", "--region", region,
           "--squads", "1", "--clan", guild, "--matches", matches]
    _out(f"\nStarting (live log below): {' '.join(cmd)}\n",
         style="bold green")
    _run(cmd)


def _lone_wolf():
    """Lone Wolf — runs the real solo runner, nothing invented.

    Entry (Step 6, 2026-12-09): homer_player/lone_wolf_runner.py.
    It logs in 1 account (skilluse.login_new_account), runs the solo
    TCP matchmaking loop (auth + keep-alive, then tools.lone_wolf_packet
    -> ffcore.GenSoloCS43Packet, mode 43), waits for match_info, and
    hands off to toolsudp.run_match with game_mode=43. A mode other
    than 43 is refused, never played under the LW name.
    Honest limits: account level is not verifiable locally (min 3 per
    config.LoneWolf_MinLevel) — the server decides; the UDP join is
    toolsudp's cmd 447/448, unproven live. Checks first, in plain
    language, so a missing piece never looks like a silent failure.
    """
    _rule("Lone Wolf", style="green")
    _out("Solo runner — 1 bot, mode 43. Not proven on phone yet.",
         style="yellow")
    lw_accounts = ROOT / "homer_player" / "accounts.json"
    count = 0
    if lw_accounts.exists():
        try:
            # Audit A10: see CS check above — encrypted-aware read.
            import gojo_storage
            data = gojo_storage.load_json_file(lw_accounts, default=[])
            count = len(data) if isinstance(data, list) else 0
        except Exception:
            count = 0
    if count < 1:
        _out("Not ready: homer_player/accounts.json needs 1+ account "
             f"(has {count}).", style="red")
        _out("That file is the runner's own account list — it is not "
             "account_bd.json. Add an account there first, then try again.",
             style="dim")
        _pause()
        return
    import importlib.util
    if importlib.util.find_spec("protobuf_decoder") is None:
        _out("Not ready: the protobuf_decoder package is missing "
             "(skilluse.py imports it).", style="red")
        _pause()
        return
    if not (ROOT / "homer_player" / "lone_wolf_runner.py").exists():
        _out("Not ready: homer_player/lone_wolf_runner.py is missing.",
             style="red")
        _pause()
        return
    region = _ask("Region", default="BD")
    matches = _ask("Matches to play", default="1",
                   hint="1 = one test match, 0 = keep playing")
    try:
        if int(matches) < 0:
            raise ValueError
    except ValueError:
        _out("Matches must be a whole number, 0 or more. Nothing started.",
             style="red")
        _pause()
        return
    cmd = ["homer_player/lone_wolf_runner.py", "--region", region,
           "--matches", matches]
    _out(f"\nStarting (live log below): {' '.join(cmd)}\n",
         style="bold green")
    _run(cmd)


def _dressup_submenu():
    """Dress Up & Social — wires the real equip / bio code, nothing invented.

    Honest limits, checked statically (2026-12-09, step 4):
    - equip.py has ONE workflow: run_equip_workflow() runs all 9 steps
      at once (sign-in rewards, store, newbie roles, loadout,
      avatar award, head pic, emote, activity rewards, banner).
      There is no per-step entry, so the menu offers the whole
      workflow — never a fake "Avatar only" button.
    - Bio can only be GOODxVAMPIRE: gojox_gen.upload_bio() ignores
      the text it is given and always sets _get_active_bio().
      The runner (dressup_cli.py bio) says so and uses
      upload_bio_to() with the pool account's own server URL.
    - Rename an existing account: no code. Name is set at creation
      only (gen_nickname / major_register). This option says so.
    - Create / join a team by code: the code exists
      (br_engine.py nggl_create_team / br_join_team_pkt) but it
      needs a live session's key/iv, which the menu cannot safely
      get. It is already used by option 1 (Guild Glory) and
      option 6 (Clash Squad), so there is no standalone launch
      here — this option says so.
    The JWT comes from a saved pool account (like_pool.json) —
    the runner reads it itself, the token is never printed.
    """
    while True:
        _clear()
        _rule("Dress Up & Social", style="magenta")
        _show_menu("Dress Up & Social", [
            ("1", "Dress up & equip (all 9 steps)", "loadout, avatar, banner, emote"),
            ("2", "Set bio to GOODxVAMPIRE", "custom bio not possible"),
            ("3", "Rename a bot", "creation only — no code to rename"),
            ("4", "Create / join team by code", "used by options 1 & 6"),
            ("0", "Back", ""),
        ])
        choice = _pick(["0", "1", "2", "3", "4"])
        if choice == "0":
            return
        if choice == "1":
            _out("Dress up & equip — all 9 steps at once. They cannot "
                 "be run separately (equip.py has one workflow).",
                 style="yellow")
            _out("Steps: sign-in rewards, store, newbie roles, "
                 "loadout, avatar award, head pic, emote, activity "
                 "rewards, banner. Frozen packets, never proven live.",
                 style="dim")
            index = _ask("Which pool account", default="0",
                         hint="0 = first in like_pool.json")
            _run(["dressup_cli.py", "equip", "--pool", POOL,
                  "--index", index])
            _pause()
        elif choice == "2":
            _out("Bio can only be GOODxVAMPIRE — the code ignores "
                 "custom text.", style="yellow")
            index = _ask("Which pool account", default="0",
                         hint="0 = first in like_pool.json")
            _run(["dressup_cli.py", "bio", "--pool", POOL,
                  "--index", index])
            _pause()
        elif choice == "3":
            _out("Not available: no code renames an existing account.",
                 style="red")
            _out("A bot's name is set at creation only "
                 "(gen_nickname / major_register in gojox_gen.py and "
                 "br_engine.py create_one_account). Make a new bot "
                 "with the name you want (menu option 1 or 4).",
                 style="dim")
            _pause()
        elif choice == "4":
            _out("Not available standalone: create / join by team code "
                 "needs a live session's key/iv.", style="red")
            _out("The code exists — br_engine.py nggl_create_team and "
                 "br_join_team_pkt — and it is already used by option 1 "
                 "(Guild Glory) and option 6 (Clash Squad), where the "
                 "squad's live session supplies the keys. There is no "
                 "safe way for this menu to get those keys on its own.",
                 style="dim")
            _pause()


def _character_glory_submenu():
    """Character & Glory — Step 9. Nothing invented.

    Character: only Homer works (character 102000037, skill 5506,
    capture-decoded — character_choice.py). The other candidate
    ids are not skills (706 / 1250 are message ids) or have no
    evidence (5505 / 5507), and pets have no code at all, so they
    are shown as To build, never as choices. The pick is saved to
    character_choice.json; runners already hard-code Homer, so
    nothing is rewired.
    Glory history: glory_history.py records today's live total
    (glory_live cache only — never triggers a login) into
    glory_history.json, one entry per date. glory.json is the
    ariyan counter and is never touched; no rank is tracked
    because no rank endpoint exists in the project.
    """
    while True:
        _clear()
        _rule("Character & Glory", style="cyan")
        try:
            import character_choice
            import glory_history
            choice = character_choice.get_choice()
            summary = glory_history.history_summary()
        except Exception as e:
            _out(f"Could not load: {e}", style="red")
            _pause()
            return
        _out(f"Character now: [bold]{choice['name']}[/bold] "
             f"(skill {choice['skill_id']})", style="green")
        hist = f"Glory history: [bold]{summary['days']}[/bold] day(s) recorded"
        if summary["days"]:
            hist += (f" — {summary['first']['total']} "
                     f"({summary['first']['date']}) to "
                     f"{summary['last']['total']} "
                     f"({summary['last']['date']}), "
                     f"change {summary['change']:+d}")
        else:
            hist += " — none yet."
        _out(hist, style="dim")
        _show_menu("Character & Glory", [
            ("1", "Choose Homer (only working character)", "skill 5506"),
            ("2", "Record today's glory snapshot", "live reader cache only"),
            ("3", "Show glory history", "per day, per bot"),
            ("0", "Back", ""),
        ])
        pick = _pick(["0", "1", "2", "3"])
        if pick == "0":
            return
        if pick == "1":
            _out("Homer is the only character with code behind it. "
                 "Other characters (5505/5507 unverified, 706/1250 are "
                 "message ids, not skills) and all pets are To build.",
                 style="yellow")
            saved = character_choice.save_choice("homer")
            _out(f"Saved: Homer (skill {saved['skill_id']}). "
                 "Runners already use Homer by default.",
                 style="green")
            _pause()
        elif pick == "2":
            snap = glory_history.record_snapshot()
            if snap is None:
                _out("Nothing recorded: the live reader has no glory "
                     "number yet (no read has landed). Run a squad or "
                     "open /api/client/glory first — this does not log "
                     "in by itself.", style="yellow")
            else:
                _out(f"Recorded {snap['date']}: total "
                     f"[bold]{snap['total']}[/bold] "
                     f"({len(snap['per_bot'])} bots).",
                     style="green")
            _pause()
        elif pick == "3":
            for s in summary["snapshots"]:
                bots = ", ".join(
                    f"{k}={v}" for k, v in (s.get("per_bot") or {}).items())
                _out(f"  {s.get('date')}: total {s.get('total')}"
                     + (f"  [{bots}]" if bots else ""), style="dim")
            if not summary["snapshots"]:
                _out("No history yet — record a snapshot (option 2) "
                     "after a live glory read.", style="yellow")
            _pause()


def _friends_guild_likes_submenu():
    """Friends, Guild & Likes — Step 12. Only real pieces.

    Guild members: guild_members.py reads clan_history.json, the
    cache fetch_clan_info_live() / probe_clan_glory.py fill from a
    live /GetClanMembers read. Option 2 re-runs that probe (it logs
    in with a squad bot). The member fields are UNVERIFIED
    (infoClan_pb2 numbers are guesses), so the list is shown with
    that warning until a phone test proves the parse.
    Friends list: no endpoint exists — only ConfirmFriendRequest
    (auto-accept an incoming request) — so it is shown as To
    build, never faked. Guild kick / guild invite: no endpoint
    either. Like targets / history: like_targets.py, recorded by
    like_system.py after every like run.
    """
    import guild_members
    import like_targets

    while True:
        _clear()
        _rule("Friends, Guild & Likes", style="cyan")
        try:
            gm = guild_members.members_summary()
            lh = like_targets.history_summary()
            targets = like_targets.load_targets()
        except Exception as e:
            _out(f"Could not load: {e}", style="red")
            _pause()
            return
        _out(f"Guild members read: [bold]{gm['read']}[/bold] of "
             f"{gm['member_count'] or '?'} in ANIMEHUN",
             style="green")
        _out(f"Like targets: [bold]{len(targets)}[/bold] saved — "
             f"like history: [bold]{lh['runs']}[/bold] run(s), "
             f"[bold]{lh['sent']}[/bold] sent", style="dim")
        _out("Friends list: not available — no friends-list endpoint "
             "in the project (only auto-accept of incoming requests). "
             "Guild kick / invite: not available — no endpoint.",
             style="yellow")
        _show_menu("Friends, Guild & Likes", [
            ("1", "Show guild members", "saved list, from last live read"),
            ("2", "Refresh guild members live", "probe, logs in with a bot"),
            ("3", "Manage like targets", "add / remove a profile UID"),
            ("4", "Show like history", "per run, sent + count delta"),
            ("0", "Back", ""),
        ])
        pick = _pick(["0", "1", "2", "3", "4"])
        if pick == "0":
            return
        if pick == "1":
            data = guild_members.load_members()
            if not data["members"]:
                _out("No members saved yet — run option 2 (live refresh) "
                     "first. An empty list means no read has landed, "
                     "not a 0-member guild.", style="yellow")
            else:
                for m in data["members"]:
                    _out(f"  {m['uid']}: weekly glory {m['weekly_glory']}",
                         style="dim")
                _out("Warning: member UIDs / weekly numbers come from "
                     "infoClan_pb2, whose field numbers are UNVERIFIED "
                     "guesses — a phone test must prove the parse.",
                     style="yellow")
            _pause()
        elif pick == "2":
            _out(f"\nStarting: probe_clan_glory.py --guild {DEFAULT_GUILD}\n",
                 style="bold green")
            _run(["probe_clan_glory.py", "--guild", DEFAULT_GUILD])
            _pause()
        elif pick == "3":
            for t in like_targets.load_targets():
                _out(f"  {t['uid']} ({t['region']})", style="dim")
            if not like_targets.load_targets():
                _out("No targets yet.", style="yellow")
            action = _ask("Add or remove (a/r, Enter = back)", default="")
            if action.strip().lower() == "a":
                uid = _ask("Profile UID to like", default=DEFAULT_UID)
                got = like_targets.add_target(uid)
                _out(f"Saved target {got['uid']}."
                     if got else "Not a valid UID (digits, 6-15).",
                     style="green" if got else "red")
            elif action.strip().lower() == "r":
                uid = _ask("Profile UID to remove", default="")
                _out("Removed." if like_targets.remove_target(uid)
                     else "That UID is not in the list.", style="green")
            _pause()
        elif pick == "4":
            for e in lh["entries"]:
                delta = (f"delta {e.get('delta'):+d}"
                         if e.get("delta") is not None
                         else "count read failed")
                _out(f"  {e.get('date')} {e.get('time')}: {e.get('uid')} — "
                     f"sent {e.get('sent')}/{e.get('total')} ({delta})",
                     style="dim")
            if not lh["entries"]:
                _out("No like runs recorded yet — like a profile "
                     "(menu option 2) and it is recorded here.",
                     style="yellow")
            _pause()


def _schedule_report_submenu():
    """Scheduler, Report & Backup — Step 11. Nothing invented.

    Scheduler: scheduler.py reads schedule.json. --check only
    reports; --run launches the EXISTING entry point (main.py
    --termux) only when due, one run per day max. No background
    daemon — Termux kills those — and the runner still asks its
    one 'Reuse saved bots?' question, so a scheduled launch is
    not fully unattended.
    Daily report: daily_report.py builds one Markdown file per
    day from recorded numbers only (glory_history snapshots,
    run-log match counts); likes are 'not recorded' — no
    like-count read has ever landed.
    Backup: backup.py copies the account / token / glory files
    to a timestamped local folder with a sha256 manifest. Local
    only, never uploads; .env, gojo.db and logs are never copied.
    Restore needs an explicit confirm and refuses a tampered
    backup.
    """
    while True:
        _clear()
        _rule("Scheduler, Report & Backup", style="cyan")
        try:
            import backup as backup_mod
            import daily_report
            import scheduler
            sched = scheduler.load_schedule()
            nxt = scheduler.next_run()
            summary = daily_report.report_summary()
            backups = backup_mod.list_backups()
        except Exception as e:
            _out(f"Could not load: {e}", style="red")
            _pause()
            return
        if sched.get("enabled"):
            _out(f"Schedule: [bold]{sched.get('time')}[/bold] "
                 f"{sched.get('days')} ({sched.get('hours')}h, "
                 f"{sched.get('region')} {sched.get('guild')}) — "
                 f"next run "
                 f"{nxt.strftime('%Y-%m-%d %H:%M') if nxt else 'none'}",
                 style="green")
        else:
            _out("Schedule: off — no daily run set.", style="dim")
        _out(f"Daily report {summary['date']}: {summary['glory']} — "
             f"{summary['matches']}"
             + (" (saved)" if summary["saved"] else " (not saved yet)"),
             style="dim")
        _out(f"Backups: [bold]{len(backups)}[/bold]"
             + (f" — latest {backups[0]}" if backups else " — none yet."),
             style="dim")
        _show_menu("Scheduler, Report & Backup", [
            ("1", "Set daily run time", "e.g. 08:00, daily"),
            ("2", "Turn schedule off", ""),
            ("3", "Check if a run is due now", "starts nothing"),
            ("4", "Build today's daily report", "saves a file"),
            ("5", "Show today's daily report", ""),
            ("6", "Backup now", "local only, no upload"),
            ("7", "List backups", ""),
            ("0", "Back", ""),
        ])
        pick = _pick(["0", "1", "2", "3", "4", "5", "6", "7"])
        if pick == "0":
            return
        if pick == "1":
            when = _ask("Run time (HH:MM, e.g. 08:00)", "08:00")
            days = _ask("Days (daily, or Mon,Wed,Fri)", "daily")
            hours = _ask("Run length in hours", "2")
            try:
                days_v = days if days.strip().lower() == "daily" \
                    else [d.strip() for d in days.split(",")]
                saved = scheduler.set_schedule(
                    when, days=days_v, hours=float(hours))
                _out(f"Saved: {saved['time']} {saved['days']} "
                     f"({saved['hours']}h). Run "
                     f"'python scheduler.py --check' each morning, "
                     f"or use Termux:Widget — no background daemon.",
                     style="green")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "2":
            scheduler.clear_schedule()
            _out("Schedule off.", style="green")
            _pause()
        elif pick == "3":
            due = scheduler.is_due()
            _out(f"Due now: {'yes' if due else 'no'} — "
                 f"next run "
                 f"{nxt.strftime('%Y-%m-%d %H:%M') if nxt else 'none'}. "
                 f"Nothing was started.",
                 style="green" if due else "dim")
            _pause()
        elif pick == "4":
            report, path = daily_report.save_daily_report()
            _out(f"Saved {path.name}: {summary['glory']} — "
                 f"{summary['matches']}.", style="green")
            _pause()
        elif pick == "5":
            text = daily_report.load_daily_report()
            if text is None:
                _out("No report saved for today yet — build one "
                     "(option 4) first.", style="yellow")
            else:
                for line in text.splitlines():
                    _out(line, style="dim")
            _pause()
        elif pick == "6":
            result = backup_mod.backup_now()
            _out(f"Backup {result['dir']}: copied "
                 f"{len(result['files'])} file(s)"
                 + (f", missing: {', '.join(result['missing'])}"
                    if result["missing"] else "")
                 + ". Local only — nothing was uploaded.",
                 style="green")
            _pause()
        elif pick == "7":
            if not backups:
                _out("No backups yet — run option 6 first.",
                     style="yellow")
            else:
                for name in backups[:10]:
                    _out(f"  {name}", style="dim")
            _pause()


def _like_submenu():
    while True:
        _clear()
        _rule("Like a profile", style="magenta")
        _show_menu("Like a profile", [
            ("1", "Like with saved accounts", ""),
            ("2", "Create accounts and save to pool", "how many you pick"),
            ("0", "Back", ""),
        ])
        choice = _pick(["0", "1", "2"])
        if choice == "0":
            return
        if choice == "1":
            # Say who will like BEFORE asking for the UID: the saved
            # pool accounts by name, so the run can never be mistaken
            # for fresh bots. (Pool file is encrypted; read it the
            # same way like_system does.)
            try:
                import like_system
                _pool = like_system.load_pool(POOL)
                _names = [str(a.get("nickname") or a.get("name") or "?")
                          for a in _pool if isinstance(a, dict)]
            except Exception:
                _pool, _names = [], []
            if _names:
                _shown = ", ".join(_names[:4])
                _extra = (f" (+{len(_names) - 4} more in pool)"
                          if len(_names) > 4 else "")
                _out("Likes will come from your SAVED pool accounts: "
                     + _shown + _extra + ".", style="cyan")
            else:
                _out("Like pool is empty or unreadable — no saved "
                     "accounts will like.", style="yellow")
            uid = _ask("Profile UID to like", default=DEFAULT_UID)
            count = _ask("How many accounts", default="0",
                         hint="0 = all in pool")
            pool = _ask("Pool file", default=POOL)
            cmd = ["like_system.py", "like", "--uid", uid, "--pool", pool]
            if count != "0":
                cmd += ["--count", count]
            _out(f"\nStarting: {' '.join(cmd)}\n", style="bold green")
            _run(cmd)
            _pause()
        elif choice == "2":
            count = _ask("How many accounts", default="10",
                         hint="10-9999")
            pool = _ask("Pool file", default=POOL)
            cmd = ["like_system.py", "create", "--count", count,
                   "--pool", pool]
            _out(f"\nStarting: {' '.join(cmd)}\n", style="bold green")
            _run(cmd)
            _pause()


def _check_likes():
    _rule("Check my likes", style="cyan")
    uid = _ask("Profile UID", default=DEFAULT_UID)
    import aiohttp
    import warnings

    _Orig = aiohttp.ClientSession
    # Subclassing ClientSession is discouraged by aiohttp (it works,
    # but prints a DeprecationWarning) — silence that one warning.
    warnings.filterwarnings(
        "ignore", message=".*ClientSession is discouraged.*")

    class _P(_Orig):
        def __init__(self, *a, **k):
            k.setdefault("trust_env", True)
            super().__init__(*a, **k)

    aiohttp.ClientSession = _P
    import gojo_like

    async def _get_jwt():
        # 1. A saved pool account's token, if the pool exists.
        # Sweep 2026-12-09: the pool is stored encrypted (audit A3),
        # so a raw json.loads fails on it and this check died with a
        # decoder error instead of reading the profile. Use the
        # encrypted-aware loader, like the like menu does.
        pool_path = ROOT / POOL
        if pool_path.exists():
            import like_system
            pool = like_system.load_pool(POOL)
            if pool and isinstance(pool[0], dict) and pool[0].get("token"):
                return pool[0]["token"], pool[0].get("server_url")
        # 2. Log in with a squad bot from account_bd.json.
        try:
            import gojo_storage
            accs = gojo_storage.load_json_file("account_bd.json", default=[])
            if isinstance(accs, dict):
                accs = accs.get("accounts") or []
        except Exception:
            accs = []
        if accs:
            import br_engine
            import nggl_core
            acc = accs[0]
            try:
                open_id, access_token, platform = \
                    await br_engine.GeNeRaTeAccEss(
                        acc["uid"], acc.get("password") or acc.get("pass"))
                full = await nggl_core._complete_major_and_getlogin(
                    access_token, open_id, int(platform or 4),
                    "1.132.21", "hi", "OB55",
                    "https://loginbp.ppmainecoonghj.com", "BD")
                if full and full[2]:
                    return full[2], full[3] if len(full) > 3 else None
            except Exception:
                pass
        # 3. No saved account at all: make one throwaway guest.
        import like_system
        acc = await like_system.make_one_account("BD")
        if acc:
            return acc["token"], acc.get("server_url")
        return None, None

    async def _read():
        jwt, base_url = await _get_jwt()
        if not jwt:
            return None
        return await gojo_like.get_like_count(jwt, uid, "BD",
                                              base_url=base_url)

    try:
        got = asyncio.run(_read())
    except Exception as e:
        _out("Could not read the profile — check the pool file and saved accounts, then try again.",
             style="red")
        return
    if got:
        _out(f"Profile {got[2]} ({got[0]}): [bold]{got[1]}[/bold] likes",
             style="green")
    else:
        _out("Could not read the profile (no answer from server).",
             style="red")


def _tokens_submenu():
    while True:
        _clear()
        _rule("Make tokens", style="magenta")
        _show_menu("Make tokens", [
            ("1", "Make new tokens", "create accounts"),
            ("2", "Refresh tokens from saved accounts", ""),
            ("0", "Back", ""),
        ])
        choice = _pick(["0", "1", "2"])
        if choice == "0":
            return
        if choice == "1":
            count = _ask("How many tokens", default="44")
            out = _ask("Save to", default=TOKENS)
            cmd = ["make_like_tokens.py", count, out]
            _out(f"\nStarting: {' '.join(cmd)}\n", style="bold green")
            _run(cmd)
            _pause()
        elif choice == "2":
            pool = _ask("Pool file", default=POOL)
            cmd = ["like_system.py", "refresh", "--pool", pool]
            _out(f"\nStarting: {' '.join(cmd)}\n", style="bold green")
            _run(cmd)
            _pause()


def _other_submenu():
    while True:
        _clear()
        _rule("Advanced", style="cyan")
        _show_menu("Advanced", [
            ("1", "Show my bots & pool", ""),
            ("2", "Check setup", "READY?"),
            ("3", "Web dashboard", "runs until Ctrl+C"),
            ("4", "Parallel dashboard", "runs until Ctrl+C"),
            ("0", "Back", ""),
        ])
        choice = _pick(["0", "1", "2", "3", "4"])
        if choice == "0":
            return
        if choice == "1":
            _show_pool()
            _pause()
        elif choice == "2":
            print()
            _run(["main.py", "--check"])
            _pause()
        elif choice == "3":
            _out("\nStarting web dashboard (Ctrl+C to come back)...\n",
                 style="green")
            # Sweep 2026-12-09: main.py --web picks the Flask
            # dashboard when FastAPI is missing (Termux: pydantic-core
            # cannot be built there). Running web_server.py directly
            # crashed on the phone with ModuleNotFoundError: fastapi.
            _run(["main.py", "--web"])
            _pause()
        elif choice == "4":
            _out("\nStarting parallel dashboard (Ctrl+C to come back)...\n",
                 style="green")
            _run(["ariyan_parallel_app.py"])
            _pause()


def _show_pool():
    _rule("My bots & pool", style="cyan")
    try:
        import gojo_storage
        accs = gojo_storage.load_json_file("account_bd.json", default=[])
        if isinstance(accs, dict):
            accs = accs.get("accounts") or []
    except Exception:
        accs = []
    _out(f"Squad accounts (account_bd.json): [bold]{len(accs)}[/bold]")
    for a in accs[-10:]:
        _out(f"  {a.get('name')}  uid {a.get('uid')}")
    pool_path = ROOT / POOL
    if pool_path.exists():
        # Sweep 2026-12-09: the pool is stored encrypted (audit A3),
        # so a raw json.loads fails on it and the whole "Show my
        # bots & pool" screen died with a decoder error. Read it the
        # encrypted-aware way, like the squad accounts above.
        import gojo_storage as _gs
        pool = _gs.load_json_file(pool_path, default=[])
        if not isinstance(pool, list):
            pool = []
        _out(f"Like pool ({POOL}): [bold]{len(pool)}[/bold] accounts")
        for a in pool[-10:]:
            if not isinstance(a, dict):
                continue
            _out(f"  {a.get('nickname')}  uid {a.get('uid')}  "
                 f"region {a.get('region')}")
    else:
        _out(f"Like pool ({POOL}): none yet — run option 2.",
             style="yellow")
    _out("(Tokens and passwords are never shown.)", style="dim")


def _pick(valid):
    if _RICH:
        try:
            return Prompt.ask("[bold]Pick[/bold]", choices=valid,
                              show_choices=False)
        except (EOFError, KeyboardInterrupt):
            print()
            raise SystemExit(0)
    try:
        return input("\nPick: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)



def _safe_mode_guild_submenu():
    """Safe Mode & Guild — Step 13. Nothing invented.

    Safe mode: safe_mode.py limits (max matches/day, max hours/
    run, pause between matches, max login failures) + a launch
    gate termux_runner.py checks before starting a squad. The
    guard reads recorded signals only: a MajorLogin ban_msg is
    the one real ban signal; a login failure is NOT proof of a
    ban; a bot missing from the saved member list is a warning
    (the member parse is unverified) — check in the game.
    Guild: gojo_guild.py is the one setting (env GOODX_GUILD_ID
    > guild.json > ANIMEHUN default). One guild at a time, change
    it only between runs — never mid-run.
    """
    while True:
        _clear()
        _rule("Safe Mode & Guild", style="cyan")
        try:
            import gojo_guild
            import safe_mode
            summary = safe_mode.status_summary()
            guard = safe_mode.check_guard()
            guild = gojo_guild.get_guild()
            guild_name = gojo_guild.get_guild_name()
        except Exception as e:
            _out(f"Could not load: {e}", style="red")
            _pause()
            return
        _out(f"Guild: [bold]{guild_name} ({guild})[/bold]",
             style="green")
        _out(f"Safe mode: {'ON' if summary['enabled'] else 'OFF'} — "
             f"guard: [bold]{summary['status'].upper()}[/bold] — "
             f"matches today {summary['matches_today']}/"
             f"{summary['max_matches_per_day']} — max "
             f"{summary['max_hours_per_run']}h/run — pause "
             f"{summary['pause_between_matches_sec']}s — banned: "
             f"{summary['banned']}", style="dim")
        # Squad lifecycle (Step 14): show the lobby hold / dwell.
        try:
            import squad_lifecycle as _lc_menu
            _out(f"Lobby: hold {_lc_menu.lobby_hold_seconds()}s in lobby "
                 f"before team create, {_lc_menu.post_match_lobby_seconds()}s "
                 f"dwell after a match (env GOODX_LOBBY_HOLD_SECONDS / "
                 f"GOODX_POST_MATCH_LOBBY_SECONDS)", style="dim")
        except Exception:
            pass
        for reason in guard["reasons"]:
            _out(f"  - {reason}", style="yellow")
        _show_menu("Safe Mode & Guild", [
            ("1", "Turn safe mode on / off", "gate + cap on/off"),
            ("2", "Set max matches per day", "default 8"),
            ("3", "Set max hours per run", "default 2"),
            ("4", "Set pause between matches (sec)", "setting only"),
            ("5", "Record matches finished today", "manual count"),
            ("6", "Run the guard check", "recorded signals only"),
            ("7", "Change guild", "between runs only"),
            ("8", "Clear a recorded ban", "only when checked in game"),
            ("9", "Reset today's match count", "old counting bug"),
            ("10", "Clear stale (dead) squads", "frees blocked slots"),
            ("0", "Back", ""),
        ])
        pick = _pick(["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"])
        if pick == "0":
            return
        elif pick == "1":
            on = _ask("Safe mode on? (y/n)", default="y")
            safe_mode.set_limits(enabled=on.strip().lower() != "n")
            _out("Safe mode ON." if on.strip().lower() != "n"
                 else "Safe mode OFF — the 24h auto-stop still applies.",
                 style="green")
            _pause()
        elif pick == "2":
            try:
                safe_mode.set_limits(max_matches_per_day=int(
                    _ask("Max matches per day", default="8")))
                _out("Saved.", style="green")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "3":
            try:
                safe_mode.set_limits(max_hours_per_run=float(
                    _ask("Max hours per run", default="2")))
                _out("Saved.", style="green")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "4":
            try:
                safe_mode.set_limits(pause_between_matches_sec=int(
                    _ask("Pause between matches (seconds)",
                         default="300")))
                _out("Saved. Note: this is a setting only — no hook "
                     "into the BR worker match loop enforces the "
                     "pause mid-run yet.", style="yellow")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "5":
            try:
                total = safe_mode.record_match_finished(int(
                    _ask("Matches finished to record", default="1")))
                _out(f"Recorded. Matches today: {total}.", style="green")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "6":
            for name, value in guard["checks"]:
                _out(f"  {name}: {value}", style="dim")
            _pause()
        elif pick == "7":
            new = _ask("New guild ID (digits, 6-15)", default=guild)
            try:
                got = gojo_guild.set_guild(new)
                _out(f"Guild set to {got['guild']}. Change it only "
                     f"between runs — bots already in a guild stay "
                     f"there.", style="green")
                if got.get("note"):
                    _out(got["note"], style="yellow")
            except ValueError as e:
                _out(f"Not saved: {e}", style="red")
            _pause()
        elif pick == "8":
            uid = _ask("Bot UID to clear the ban for", default="")
            _out("Cleared." if safe_mode.clear_ban(uid)
                 else "No recorded ban for that UID.", style="green")
            _pause()
        elif pick == "9":
            # 2026-12-09 counting-bug clean-up: before the deep audit
            # (finding C2) EVERY worker exit — crash, unconfirmed
            # end, fallback timer — was counted as a finished match,
            # so today's stored count is inflated and the launch gate
            # locks the user out on bad data. This clears ONLY that
            # count; bans, login failures and limits are untouched.
            today = safe_mode.matches_today()
            _out(f"Matches recorded today: {today} "
                 f"(limit {summary['max_matches_per_day']}).",
                 style="yellow")
            _out("Before the deep audit, crashes and unconfirmed "
                 "matches were wrongly counted as finished matches, "
                 "so this number is inflated. Resetting clears only "
                 "today's match count — recorded bans, login "
                 "failures and limits are NOT touched.", style="dim")
            confirm = _ask(
                f"Reset today's match count from {today} to 0? (y/n)",
                default="n")
            if confirm.strip().lower() != "y":
                _out("Cancelled — count unchanged.", style="yellow")
            else:
                result = safe_mode.reset_today_matches()
                _out(f"Cleared {result['cleared']} recorded matches "
                     f"for {result['date']}. Matches today: 0. You "
                     f"can launch again.", style="green")
            _pause()
        elif pick == "10":
            # Stale-squad cleanup (2026-12-09): squads whose worker
            # died (Ctrl+C, crash, phone reboot, Hub restart) stay
            # in an active status forever and block the 3-squad cap
            # while the monitor says "No active squads running".
            # This marks them failed (refunding only early statuses,
            # same rule as delete_squad) and frees their slots.
            # Rows are never deleted.
            import db as _db
            result = _db.sweep_stale_squads()
            if result["cleared"]:
                _out(f"Cleared {result['cleared']} stale squad(s) "
                     f"({result['refunded']} token(s) refunded). "
                     f"You can launch again.", style="green")
            else:
                _out("No stale squads — all active squads are alive.",
                     style="green")
            _pause()


MENU = [
    ("1", "Guild Glory", "bots, like, join, play", _run_squad, False),
    ("2", "Like a profile", "sub menu", _like_submenu, True),
    ("3", "Check my likes", "like count", _check_likes, False),
    ("4", "Make tokens", "sub menu", _tokens_submenu, True),
    ("5", "Advanced", "sub menu", _other_submenu, True),
    ("6", "Clash Squad", "4 bots, mode 15", _clash_squad, False),
    ("7", "Lone Wolf", "1 bot, mode 43", _lone_wolf, False),
    ("8", "Dress Up & Social", "equip, bio", _dressup_submenu, True),
    ("9", "Character & Glory", "Homer only, glory history",
     _character_glory_submenu, True),
    ("10", "Scheduler, Report & Backup", "daily run, report, backup",
     _schedule_report_submenu, True),
    ("11", "Friends, Guild & Likes", "members, targets, history",
     _friends_guild_likes_submenu, True),
    ("12", "Safe Mode & Guild", "limits, guard, guild",
     _safe_mode_guild_submenu, True),
]


def main():
    while True:
        _clear()
        _banner()
        _show_menu("GOODx v8", [(k, n, d) for k, n, d, _f, _s in MENU] +
                   [("0", "Exit", "")])
        choice = _pick(["0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                        "10", "11", "12"])
        if choice == "0":
            _out("Bye.", style="green")
            return
        for key, _name, _desc, fn, is_submenu in MENU:
            if choice == key:
                try:
                    fn()
                except SystemExit:
                    pass
                except Exception as e:
                    _out(f"Error: {e}", style="red")
                if not is_submenu:
                    # Sub-menus pause after their own actions; going Back
                    # from one needs no extra Enter.
                    _pause()
                break


if __name__ == "__main__":
    main()
