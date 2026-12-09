#!/usr/bin/env python3
"""GOODx Hub — the single source of truth for the FF feature list.

One list, read by both dashboards (web_flask.py and web_server.py),
so the Features page never drifts between Flask and FastAPI.

Status rules (honest, no guessing):
- "Done"      — proven on the user's phone, Dec 9 run or the
                GOODx rebrand push. Only the inventory says so.
- "In code"   — code exists in this project, never proven live.
- "Partial"   — partly works, or only half the feature exists.
- "To build"  — no code for it yet.

Source: ~/workspace/proactivity/goodx-ff-feature-inventory.md
(38 features) plus the user's later additions — rename, dress up,
emote, banner, avatar, bio, create/join custom team by code, chat —
checked against the real code (equip.py, br_engine.py, gojox_gen.py).

Correction to the inventory: it said "Auto bio / banner / avatar:
no code". That was wrong. gojox_gen.py upload_bio() sets the bio
when a bot is made, and equip.py has ChooseBanner / ChooseHeadPic
/ ChooseEmote / SelectPresetLoadout as frozen packets. They are
"In code" here, never proven live.
"""

# Status labels — keep the exact words, the page and tests use them.
DONE = "Done"
IN_CODE = "In code"
PARTIAL = "Partial"
TO_BUILD = "To build"

# Each section: (title, [(name, status, proof), ...])
SECTIONS = [
    ("Accounts & login", [
        ("Guest account creation", DONE,
         "4 bots made, Dec 9 phone run"),
        ("Login", DONE,
         "4/4 logged in, Dec 9"),
        ("Reuse saved accounts", DONE,
         "4 saved BD accounts, no new ones needed"),
        ("Account health check", IN_CODE,
         "Login check in code, never run as a check"),
        ("Make fresh tokens (44)", IN_CODE,
         "18 made, rest stopped by the user"),
        ("Rename existing account", TO_BUILD,
         "No code — name is set at creation only (gen_nickname / "
         "major_register in gojox_gen.py and br_engine.py "
         "create_one_account). Menu option 8 says so plainly."),
    ]),
    ("Guild & glory", [
        ("Guild join", DONE,
         "All 4 in ANIMEHUN (3092262952)"),
        ("Live glory read", DONE,
         "704 total, ticker green on phone"),
        ("Glory history / chart", TO_BUILD,
         "Only live total, no history saved"),
        ("Multi-guild support", TO_BUILD,
         "One guild per run"),
        ("Guild members / kicks / invites", TO_BUILD,
         "No code"),
    ]),
    ("Matches", [
        ("BR match start", DONE,
         "Round 1 + Round 2 on phone"),
        ("Parallel mode, 4 bots at once", DONE,
         "Most important part, proven"),
        ("Clash Squad start", IN_CODE,
         "Squad CS Bot v3: homer_player/skilluse.py main() — game_mode 15 "
         "default, team-code squad join, play_game over UDP. Launch: "
         "gojo_menu.py option 6. Never run on phone. Needs "
         "homer_player/accounts.json with 4+ accounts (file does not exist yet)."),
        ("Clash Squad launch from Hub", TO_BUILD,
         "Dashboard launch-squad accepts mode CS, but squad_runner.py "
         "falls back to BR Ranked — no CS task path yet. Use the menu."),
        ("Lone Wolf start", IN_CODE,
         "Solo start packet: homer_player/tools.py lone_wolf_packet() -> "
         "ffcore.GenSoloCS43Packet, mode 43 from config.LoneWolf_Mode. "
         "Defined but called nowhere — no runner uses it. Never run on phone."),
        ("Lone Wolf launch from menu", TO_BUILD,
         "Menu option 7 checks prerequisites and explains: no solo LW "
         "runner exists. Squad CS Bot (skilluse.py) is 4-bot CS only — "
         "running it would queue Clash Squad, not Lone Wolf, so it is "
         "not launched. Needs a solo runner (login + lone_wolf_packet + "
         "toolsudp.run_match with game_mode=43)."),
        ("Lone Wolf launch from Hub", TO_BUILD,
         "No LW runner to launch; the Hub cannot launch what does not exist."),
        ("Create custom team", IN_CODE,
         "nggl_create_team in br_engine.py — needs a live session's "
         "key/iv, so no standalone menu launch (option 8 explains); "
         "already used by Guild Glory and Clash Squad"),
        ("Join custom team by code", IN_CODE,
         "br_join_team_pkt in br_engine.py — team-code join is how the proven 4-bot squad joins; "
         "standalone launch needs a live session's key/iv, so option 8 explains instead"),
        ("Match scheduler (run at a set time)", TO_BUILD,
         "No code"),
        ("Rank tracking", TO_BUILD,
         "No code"),
        ("Craftland / TDM / event modes", TO_BUILD,
         "No code"),
    ]),
    ("Likes", [
        ("Like a profile (bot likes UID)", IN_CODE,
         "4/4 sent, HTTP 200 — but count stayed 8121"),
        ("Like count read", PARTIAL,
         "Token expired, could not read it"),
        ("Like target list / daily likes", TO_BUILD,
         "No code"),
        ("Like history", TO_BUILD,
         "No code"),
    ]),
    ("Skills & characters", [
        ("Homer auto-cast", IN_CODE,
         "Code in homer_player, never proven live"),
        ("Homer auto-equip", IN_CODE,
         "Code there, never proven live"),
        ("Other 64 characters' skills", TO_BUILD,
         "Only Homer"),
        ("Pet choice", TO_BUILD,
         "No code"),
    ]),
    ("Dress up & social", [
        ("Dress up / loadout", IN_CODE,
         "SelectPresetLoadout in equip.py — frozen packet, never proven live. "
         "Runs only as part of the whole 9-step equip workflow, never alone."),
        ("Dress-up & equip workflow (menu option 8)", IN_CODE,
         "dressup_cli.py equip -> equip.run_equip_workflow() — all 9 steps at "
         "once (sign-in rewards, store, newbie roles, loadout, avatar award, "
         "head pic, emote, activity rewards, banner). JWT from a saved pool "
         "account, never printed. Never proven live."),
        ("Choose avatar / head pic", IN_CODE,
         "ChooseHeadPic in equip.py — frozen packet, never proven live. "
         "Part of the equip workflow only, no separate call."),
        ("Choose banner", IN_CODE,
         "ChooseBanner in equip.py — frozen packet, never proven live. "
         "Part of the equip workflow only, no separate call."),
        ("Bio set at creation", IN_CODE,
         "upload_bio in gojox_gen.py sets GOODxVAMPIRE when a bot is made"),
        ("Set bio (GOODxVAMPIRE, menu option 8)", IN_CODE,
         "dressup_cli.py bio -> gojox_gen.upload_bio_to() with the pool "
         "account's own server URL. Custom bio text is NOT possible: "
         "upload_bio() ignores the text and always sets GOODxVAMPIRE. "
         "Never proven live."),
        ("Emote via code", IN_CODE,
         "ChooseEmote in equip.py — frozen packet, never proven live. "
         "Part of the equip workflow only, no separate call."),
        ("Chat via code", PARTIAL,
         "Quick chat receive only (RUDP_QUICK_CHAT in br_engine.py) — bots follow the leader. No free-text send from Termux."),
        ("Friend request confirm", IN_CODE,
         "friend_request_api.py, never tested live"),
        ("Friends list", TO_BUILD,
         "No code"),
    ]),
    ("Dashboard & control", [
        ("Web dashboard (Flask + FastAPI)", IN_CODE,
         "32 routes, tested here, not on phone"),
        ("Live glory endpoint", IN_CODE,
         "/api/client/glory, tested here"),
        ("Token shop (bKash packs)", IN_CODE,
         "Buy + admin approve in dashboard"),
        ("Env check (main.py --check)", IN_CODE,
         "Works here"),
        ("GOODx Hub Features page", IN_CODE,
         "This page — in code, needs a phone check"),
        ("Stop a running squad from the Hub", IN_CODE,
         "DELETE /api/client/task/{id} -> squad_runner.delete_squad() — "
         "terminates the br_worker subprocess, refunds the token if "
         "stopped early. Tested here; phone test still needed."),
        ("Kill enemy with a gun (shoot command)", TO_BUILD,
         "No shoot/fire-weapon packet exists in the project — grep finds "
         "only the Homer skill attack (cmd 248, br_engine.py) and "
         "message-id names. The bot cannot be told to shoot a gun. "
         "Homer skill is cast automatically by the engine when an enemy "
         "is in range; there is no dashboard button for it yet either."),
        ("Daily report", TO_BUILD,
         "No code"),
        ("Auto backup to GitHub", TO_BUILD,
         "No code"),
        ("Safe mode / ban guard", TO_BUILD,
         "No code"),
    ]),
]

# Partial items that are not features, kept visible so nothing is hidden.
NOTES = [
    "ARIYANFF proto — packet 59% missing, cannot finish safely.",
    "infoClan proto — field numbers guessed, not proven from a packet.",
    "New-account creation on phone — last run reused saved accounts.",
    "homer_player/homer_worker.py run() cannot run: anugl_match_engine.py "
    "was deleted, so the CS worker transport is missing — the Squad CS Bot "
    "(skilluse.py) is the only CS runner.",
    "Control channel: the dashboard cannot send commands into a running "
    "match. The match runs in a separate br_worker.py subprocess; its "
    "stdin pipe is closed after the payload is sent, and "
    "squad_runner.TELEMETRY stores only the process handle — no skill, "
    "pause, or follow handle exists. Only terminating the process "
    "(Stop squad) is reachable from the Hub.",
]

# --- Live Bot View: take over ---
# What the user can do to a running bot from the Hub page.
# "works" = a real API endpoint exists today (DELETE /api/client/task/{id}).
# "to_build" = the in-engine code exists, but the dashboard cannot reach
# it — the match runs in a separate br_worker.py subprocess, its stdin
# pipe is closed after the payload is sent, and squad_runner.TELEMETRY
# stores only the process handle. So each is shown as a plain label —
# never as a working button. Manual play (move / shoot, joystick /
# touch) is a later step: no code. And there is NO shoot/fire-weapon
# packet anywhere in the project, so no "kill enemy with a gun" button
# can be built from existing code at all.
TAKEOVER_ACTIONS = [
    ("Stop squad", "works",
     "DELETE /api/client/task/{id} -> squad_runner.delete_squad() — "
     "terminates the br_worker subprocess, refunds the token if the "
     "squad was stopped early. Needs login."),
    ("Pause run", "to_build",
     "GameplayGate.pause() in br_lifecycle.py pauses only inside the "
     "br_worker subprocess — the dashboard has no handle to it and no "
     "command channel to the worker. Freezing the process (SIGSTOP) "
     "would drop the bots from the match, so it is not used."),
    ("Cast Homer skill now", "to_build",
     "br_engine._send_active_skill() cmd 248 and "
     "_send_homer_skill_packets() need the live UDP socket, session "
     "key and enemy position — all inside the br_worker subprocess. "
     "The dashboard cannot reach them; there is no command channel. "
     "The engine already casts Homer automatically when an enemy is "
     "in range."),
    ("Follow leader", "to_build",
     "Quick-chat follow is receive-only (br_engine._decode_quick_chat, "
     "CHAT_FOLLOW_TRIGGERS 1,2 in br_shared.py) — the bot follows when "
     "the leader sends quick chat. No dashboard send path exists."),
    ("Kill enemy with a gun (shoot)", "to_build",
     "No shoot/fire-weapon packet exists in the project. The only "
     "attack is the Homer skill, cast automatically by the engine."),
    ("Play manually (move / shoot)", "to_build",
     "Later step — joystick / touch control, no code yet."),
]

# Last-run log file in the project. Its lines are shown only after
# stripping ANSI codes and redacting long digit runs (UIDs), and only
# as "last run", never as live. It may not exist on a fresh install.
LAST_RUN_LOG = "live-run-2026-12-08.log"


def build_live_snapshot():
    """What the bot is doing right now — only real sources, no faking.

    Sources: squad_runner telemetry (running tasks, bots, squads),
    glory_live cache (last server read, None until read), and the
    last-run log file (metadata + redacted tail, clearly not live).
    There is NO live video feed and NO live game screen in this
    project — "video_feed" is null on purpose, so the page says so.
    """
    import datetime
    import os
    import re

    snapshot = {
        "running": False,
        "active_bots": 0,
        "active_squads": 0,
        "guilds_boosted": [],
        "total_glory_farmed": None,
        "live_glory": {"total": None, "per_bot": {}, "guild": None},
        "running_tasks": [],
        "last_run_log": None,
        "video_feed": None,
        "note": "No live video feed or live game screen exists in this project. "
                "This is the bot's own status: telemetry, last glory read, and the last run log.",
    }

    # 1. Telemetry — what squad_runner is doing in this process.
    try:
        import squad_runner
        snap = squad_runner.get_telemetry_snapshot()
        snapshot["active_bots"] = int(snap.get("active_bots") or 0)
        snapshot["active_squads"] = int(snap.get("active_squads") or 0)
        snapshot["guilds_boosted"] = list(snap.get("guilds_boosted") or [])
        # total_glory_farmed stays None: audit C7, glory is not measured
        # from match output, only from the server glory reader below.
        tasks = []
        for tid, info in (snap.get("running_tasks") or {}).items():
            if not isinstance(info, dict):
                continue
            tasks.append({
                "task_id": info.get("task_id", tid),
                "region": info.get("region"),
                "guild_id": info.get("guild_id"),
                "guild_name": info.get("guild_name"),
                "round": info.get("round"),
                "started_at": info.get("started_at"),
                "deadline_at": info.get("deadline_at"),
                # last_log is a plain status string; proc/accounts (UIDs) are dropped.
                "last_log": info.get("last_log"),
            })
        snapshot["running_tasks"] = tasks
        snapshot["running"] = bool(tasks)
    except Exception:
        pass

    # 2. Live glory — last server read, cached. None until ever read.
    # Read-only here: no refresh is triggered from this public endpoint
    # (a refresh logs in with a bot account; that stays behind login).
    try:
        import glory_live
        snapshot["live_glory"] = {
            "total": glory_live.get_total(),
            "per_bot": glory_live.get_per_bot(),
            "guild": None,
        }
    except Exception:
        pass

    # 3. Last-run log — metadata + redacted tail, labelled as old.
    try:
        root = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(root, LAST_RUN_LOG)
        if os.path.exists(path):
            st = os.stat(path)
            with open(path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 8192), os.SEEK_SET)
                chunk = fh.read().decode(errors="ignore")
            lines = [ln for ln in chunk.splitlines() if ln.strip()]
            with open(path, "rb") as fh2:
                total_lines = sum(1 for _ in fh2)
            tail = []
            for ln in lines[-3:]:
                ln = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", ln)  # ANSI
                ln = re.sub(r"\d{6,}", "…", ln)  # UIDs / long numbers
                tail.append(ln.strip()[:160])
            snapshot["last_run_log"] = {
                "file": LAST_RUN_LOG,
                "modified": datetime.datetime.fromtimestamp(
                    st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "lines": total_lines,
                "tail": tail,
            }
    except Exception:
        pass

    return snapshot


def live_snapshot_as_dict():
    """JSON shape for /api/live."""
    return dict(build_live_snapshot(), status="ok")


def features_summary():
    """Counts per status, for the page header."""
    counts = {DONE: 0, IN_CODE: 0, PARTIAL: 0, TO_BUILD: 0}
    total = 0
    for _title, items in SECTIONS:
        for _name, status, _proof in items:
            counts[status] += 1
            total += 1
    return {"total": total, "counts": counts}


def features_as_dict():
    """JSON shape for /api/features."""
    summary = features_summary()
    return {
        "total": summary["total"],
        "counts": summary["counts"],
        "sections": [
            {
                "title": title,
                "features": [
                    {"name": name, "status": status, "proof": proof}
                    for name, status, proof in items
                ],
            }
            for title, items in SECTIONS
        ],
        "notes": NOTES,
    }


def _esc(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render_features_html():
    """Full Features page. Simple HTML, no JS, no new deps.

    Phone-friendly: big tap targets, readable on a small screen,
    dark-friendly via prefers-color-scheme.
    """
    summary = features_summary()
    counts = summary["counts"]
    parts = []
    parts.append("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">")
    parts.append("<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">")
    parts.append("<title>GOODx Hub — Features</title>")
    parts.append("<style>")
    parts.append(
        "body{font-family:system-ui,-apple-system,sans-serif;margin:0 auto;"
        "max-width:720px;padding:16px;line-height:1.5}"
        "h1{font-size:22px;margin:8px 0}h2{font-size:18px;margin:24px 0 8px}"
        "p{margin:6px 0}.card{border:1px solid #8883;border-radius:12px;"
        "padding:12px;margin:10px 0}"
        ".badge{display:inline-block;min-width:74px;text-align:center;"
        "padding:4px 10px;border-radius:999px;font-weight:700;font-size:13px;"
        "border:1px solid currentColor}"
        ".done{color:#15803d}.incode{color:#1d4ed8}.partial{color:#b45309}"
        ".tobuild{color:#6b7280}"
        "a{color:#1d4ed8}ul{padding-left:20px}"
        "@media (prefers-color-scheme: dark){"
        "body{background:#111827;color:#f9fafb}a{color:#93c5fd}}"
    )
    parts.append("</style></head><body>")
    parts.append("<p><a href=\"/\">&larr; Back to GOODx dashboard</a></p>")
    parts.append("<h1>GOODx Hub &mdash; Features</h1>")
    parts.append(
        "<p>Every Free Fire feature, and what GOODx can do with it. "
        "Open from Termux with <code>python main.py --web</code>, "
        "then <code>http://localhost:8000/features</code> in Chrome.</p>"
    )
    parts.append(
        "<p><strong>{total} features:</strong> "
        "{done} Done &middot; {incode} In code &middot; "
        "{partial} Partial &middot; {tobuild} To build</p>".format(
            total=summary["total"],
            done=counts[DONE],
            incode=counts[IN_CODE],
            partial=counts[PARTIAL],
            tobuild=counts[TO_BUILD],
        )
    )
    parts.append(
        "<p>Done = proven on the phone. In code = code exists, never proven live. "
        "Partial = half there. To build = no code yet.</p>"
    )
    # --- Live Bot View (top of the page) ---
    parts.append("<h2>Live Bot View</h2>")
    parts.append(
        "<p>See what the bot is doing right now, and take over. "
        "There is <strong>no live video feed and no live game screen</strong> "
        "in this project — this is the bot's own status: telemetry, "
        "last glory read, and the last run log.</p>"
    )
    parts.append(
        "<div class=\"card\" id=\"live-box\">"
        "Loading live status&hellip; If nothing loads, the dashboard "
        "is not running or no squad is active.</div>"
    )
    parts.append("<h2>Take over</h2>")
    parts.append(
        "<p>Only <strong>Stop squad</strong> works now — it calls the real "
        "stop endpoint. Everything else is labelled To build, never a "
        "working button. Why only Stop: the match runs in a separate "
        "worker process (br_worker.py) and the dashboard has no command "
        "channel into it — it can only kill that process. Manual play "
        "(move / shoot) is a later step, and there is no shoot/fire-weapon "
        "packet in the project, so no gun-kill button can be built.</p>"
    )
    for name, state, proof in TAKEOVER_ACTIONS:
        if state == "works":
            badge = "<span class=\"badge done\">Works now</span>"
        else:
            badge = "<span class=\"badge tobuild\">To build</span>"
        parts.append(
            "<div class=\"card\">{} <strong>{}</strong><br><small>{}</small></div>".format(
                badge, _esc(name), _esc(proof)
            )
        )
    # Small JS: refresh live status every 10 s, Stop buttons per task.
    parts.append("""<script>
function liveBox(){return document.getElementById('live-box');}
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
async function stopTask(id,btn){
  var t=localStorage.getItem('gojo_token');
  if(!t){alert('Log in on the dashboard first, then stop.');return;}
  btn.disabled=true;btn.textContent='Stopping...';
  await fetch('/api/client/task/'+id,{method:'DELETE',headers:{'Authorization':'Bearer '+t}});
  loadLive();
}
async function loadLive(){
  try{
    var r=await fetch('/api/live');var d=await r.json();var h='';
    h+='<strong>'+(d.running?'RUNNING':'Not running')+'</strong> - '+d.active_bots+' bots, '+d.active_squads+' squads<br>';
    var g=d.live_glory||{};
    h+='Live guild glory: '+(g.total==null?'not read yet':esc(g.total))+'<br>';
    if(d.running_tasks&&d.running_tasks.length){
      d.running_tasks.forEach(function(t){
        h+='Task '+esc(t.task_id)+' - '+esc(t.guild_name||t.guild_id||'')+' - Round '+esc(t.round)+' - '+esc(t.last_log||'')+' ';
        h+='<button onclick="stopTask('+t.task_id+',this)" style="padding:8px 14px;font-size:15px">Stop squad</button><br>';
      });
    } else { h+='No squad is running right now.<br>'; }
    if(d.last_run_log){
      h+='Last run log: '+esc(d.last_run_log.file)+' ('+esc(d.last_run_log.modified)+', not live)<br>';
      d.last_run_log.tail.forEach(function(l){h+='<small>'+esc(l)+'</small><br>';});
    }
    h+='<small>No live video feed exists - status only.</small>';
    liveBox().innerHTML=h;
  }catch(e){liveBox().innerHTML='Live status unavailable - is the dashboard running?';}
}
loadLive();setInterval(loadLive,10000);
</script>""")
    badge_class = {
        DONE: "done",
        IN_CODE: "incode",
        PARTIAL: "partial",
        TO_BUILD: "tobuild",
    }
    for title, items in SECTIONS:
        parts.append("<h2>{}</h2>".format(_esc(title)))
        for name, status, proof in items:
            parts.append(
                "<div class=\"card\"><span class=\"badge {cls}\">{status}</span> "
                "<strong>{name}</strong><br><small>{proof}</small></div>".format(
                    cls=badge_class[status],
                    status=_esc(status),
                    name=_esc(name),
                    proof=_esc(proof),
                )
            )
    if NOTES:
        parts.append("<h2>Still partial</h2><ul>")
        for note in NOTES:
            parts.append("<li>{}</li>".format(_esc(note)))
        parts.append("</ul>")
    parts.append("<p><a href=\"/\">&larr; Back to GOODx dashboard</a></p>")
    parts.append("</body></html>")
    return "".join(parts)
