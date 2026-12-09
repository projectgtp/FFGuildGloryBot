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
        ("Token-grant ban detection", IN_CODE,
         "nggl_core.py (Step 16): a token-grant failure that is HTTP "
         "403 AND carries a ban code {1013, 1014, 1015, 10013, 10014, "
         "10015, 4026531857} or a ban word returns a BANNED sentinel "
         "instead of generic None, so the runner replaces the bot "
         "after 1 failed round instead of 10. A 403 with no ban "
         "signal stays generic; ban signals on other statuses do not "
         "map. Never proven live."),
        ("Dirty-name retry (3 candidates)", IN_CODE,
         "nggl_core.py + br_engine.py major_register (Step 16): when "
         "a name is rejected as dirty, the register retries with the "
         "next candidate — Goodx + 4 superscript digits, then "
         "Goodx_<4 random>, then Goodx<4 random> — up to 3 retries, "
         "then gives up. Non-dirty failures still return after the "
         "first attempt. Never proven live. Note: gojox_gen.py "
         "major_register (the live squad-generation path) does NOT "
         "have this retry yet — follow-up."),
        ("Rename existing account", TO_BUILD,
         "No code — name is set at creation only (gen_nickname / "
         "major_register in gojox_gen.py and br_engine.py "
         "create_one_account). Menu option 8 says so plainly."),
    ]),
    ("Guild & glory", [
        ("Guild join", DONE,
         "All 4 in ANIMEHUN (3092262952)"),
        ("Live glory read", DONE,
         "704 total read live once, ticker green on phone — but the "
         "ticker then froze at 428 across Rounds 1-3 on 2026-12-09 "
         "while the in-game weekly rose (S2QH92 413, 7A5FE5 321, "
         "J4SO5Y 291, EPMXQ7 107): refresh failures were silent and "
         "no refresh was triggered on match end. Fixed: post-match "
         "refresh (squad_runner), round-change refresh + stale "
         "marker in the ticker (termux_runner, glory_live). Fix-all "
         "2026-12-09: with no match played the ticker now says 'no "
         "match yet' instead of showing a frozen number as live "
         "(glory_live.format_total, match_played flag). Phone "
         "test pending — the ticker must move after a match."),
        ("Glory history / chart", IN_CODE,
         "glory_history.py (Step 9): per-day, per-bot snapshots from "
         "the live reader, in glory_history.json — one entry per date. "
         "Shown on /api/live. Never proven live; glory.json (the "
         "ariyan counter) is untouched."),
        ("Glory per match (real server delta)", IN_CODE,
         "glory_history.py + squad_runner.py (Step 16): after every "
         "match the live server total is read before and after and "
         "the delta is recorded in glory_history.json under "
         "'matches' and in the daily report ('Match #1: glory 704 "
         "-> 812 (+108)'). A failed read records 'not measured' "
         "(delta None), never 0. The ticker still says 'no match "
         "yet (last known N)' until a match has run. Never proven "
         "live — a phone run must show positive per-match deltas."),
        ("Rank tracking", TO_BUILD,
         "No code — and no rank endpoint in the project: no tier, "
         "level or XP data comes back from the server, so no rank "
         "can be tracked honestly. Glory history is the only "
         "progress tracking that exists."),
        ("Multi-guild support", IN_CODE,
         "gojo_guild.py (Step 13): ONE guild at a time, but the id "
         "is a single setting now — GOODX_GUILD_ID env, guild.json, "
         "or the ANIMEHUN default — read by the menu, the runner, "
         "the glory reader, the scheduler, the history and the "
         "member list. Change it in menu option 12, between runs. "
         "No live switching: bots join one guild per run. Never "
         "proven live."),
        ("Guild members list", IN_CODE,
         "guild_members.py (Step 12): reads clan_history.json, the "
         "cache fetch_clan_info_live() fills from a live "
         "/GetClanMembers read (same GuildReq payload, probe_"
         "clan_glory.py standalone). Menu option 11 shows it and "
         "can refresh it live. Honest limit: the member fields "
         "come from infoClan_pb2, whose numbers are UNVERIFIED "
         "guesses — the parse is unproven until a phone test. "
         "Never proven live."),
        ("Guild kick / invite a member", TO_BUILD,
         "No code — no kick-member or invite-to-guild endpoint or "
         "packet anywhere in the project. Only RequestJoinClan "
         "(the join the bots already use) exists, and the "
         "GROUP_CMD 'KICKOUT' label is a team/group message id, "
         "not a guild kick. Team invites are different and do "
         "exist (see below)."),
    ]),
    ("Matches", [
        ("BR match start", DONE,
         "Round 1 + Round 2 on phone"),
        ("Parallel mode, 4 bots at once", DONE,
         "Most important part, proven"),
        ("Auto-fire (parallel mode + CS solo)", IN_CODE,
         "Not a button — automatic. ariyan_br_engine.py "
         "combat_revive_worker auto-fires every 3 s (switch weapon, "
         "CMD_START_FIRE 104 / CMD_STOP_FIRE 105 via game.build_"
         "start_fire / build_stop_fire) in parallel mode; "
         "toolsudp.py ActiveSession.fire_burst fires when an enemy "
         "is in reach in the CS solo session. The BR squad worker "
         "does NOT auto-fire — since Step 10 it has a manual Fire "
         "button instead (one burst per press, weapon learned from "
         "real cmd 111 pickups)."),
        ("Clash Squad start", IN_CODE,
         "Squad CS Bot v3: homer_player/skilluse.py main() — game_mode 15 "
         "default, team-code squad join, play_game over UDP. Launch: "
         "gojo_menu.py option 6, or the Hub since Step 15 (real CS task "
         "path in squad_runner.py, no BR fallback). Never run on phone. Needs "
         "homer_player/accounts.json with 4+ accounts (file does not exist yet)."),
        ("Clash Squad launch from Hub", IN_CODE,
         "Step 15: squad_runner.py runs the real Squad CS Bot "
         "(homer_player/skilluse.py --region BD --squads 1 --clan "
         "<guild> --matches 0, game_mode 15) as a subprocess, streams "
         "its log to the task, counts finished matches and refreshes "
         "glory after each one. No BR fallback any more — a launch "
         "without 4+ accounts in homer_player/accounts.json (or "
         "without protobuf_decoder) is refused at launch with the "
         "missing prerequisite named, no token deducted. The squad "
         "card shows the real mode (Clash Squad / BR Ranked). Honest "
         "limits: the CS runner stops by itself after 8h (its own "
         "RUN_TIME_LIMIT) and moves its accounts to used; launch a "
         "fresh CS squad to play more. Never proven live."),
        ("Lone Wolf start", IN_CODE,
         "Solo runner built Step 6: homer_player/lone_wolf_runner.py — "
         "login (skilluse.login_new_account), solo TCP matchmaking "
         "(auth + keep-alive, then tools.lone_wolf_packet() -> "
         "ffcore.GenSoloCS43Packet, mode 43), match_info wait, then "
         "toolsudp.run_match with game_mode=43. A mode other than 43 "
         "is refused. Level 3+ not verifiable locally; UDP join "
         "unproven live. Never run on phone."),
        ("Lone Wolf launch from menu", IN_CODE,
         "Menu option 7 launches homer_player/lone_wolf_runner.py "
         "(--region BD --matches 1) after checking accounts.json "
         "(1+ account) and protobuf_decoder. Never run on phone."),
        ("Lone Wolf launch from Hub", TO_BUILD,
         "Runner is menu-only; the dashboard launches BR squads only, "
         "no LW task path yet."),
        ("Player-join decode with version (user code, Step 7)", IN_CODE,
         "player_join.py decode_player_join — verified on the user's "
         "supplied hex body: RedZedKing!! / 1.132.11, same UserID / "
         "PlayerID as game.parse_player_join. Decoder only, never "
         "proven live."),
        ("Create custom team", IN_CODE,
         "nggl_create_team in br_engine.py — needs a live session's "
         "key/iv, so no standalone menu launch (option 8 explains); "
         "already used by Guild Glory and Clash Squad"),
        ("Join custom team by code", IN_CODE,
         "br_join_team_pkt in br_engine.py — team-code join is how the proven 4-bot squad joins; "
         "standalone launch needs a live session's key/iv, so option 8 explains instead"),
        ("Always-online lobby hold", IN_CODE,
         "squad_lifecycle.py (Step 14): after all 4 lobby TCPs are "
         "up, master_loop holds in the lobby (GOODX_LOBBY_HOLD_"
         "SECONDS, default 5s) before the leader creates the team. "
         "The lobby presence IS the live authed TCP sessions + "
         "keepalives — no presence packet exists in this project "
         "(presence-investigation-2026-12-09.md), so nothing is "
         "invented. Never proven live."),
        ("Post-match lobby check (Team 4/3/2/1)", IN_CODE,
         "squad_lifecycle.py + squad_runner.py (Step 14): after a "
         "match ends, back to the lobby — 4/4 starts the next "
         "match, 3/4 relogins the missing bot once right now, 2/4 "
         "or 1/4 rebuilds (relogin, then the existing ban-replace "
         "path). Post-match dwell GOODX_POST_MATCH_LOBBY_SECONDS "
         "(default 5s) replaces the old 1.2s instant re-join. The "
         "glory delta vs the live reader is logged every round. "
         "Never proven live."),
        ("Lobby TCP close detection", IN_CODE,
         "br_engine.py master_loop / slave_loop (Step 14): a lobby "
         "TCP closed by the server is now logged ('Lobby TCP "
         "closed by server') instead of dying silently — this is "
         "the phone test for the presence hypothesis (the server "
         "closes the lobby at match start). Never proven live."),
        ("Fast mode (faster cycling)", IN_CODE,
         "safe_mode.py + squad_runner.py (Step 16): GOODX_FAST_MODE=1 "
         "enables faster cycling — 60s between matches (was 300s), "
         "24 matches/day (was 8). The 2h run cap and the 3-active-"
         "squad cap NEVER change. Overrides GOODX_FAST_PAUSE_S / "
         "GOODX_FAST_DAILY_CAP, validated so the profile can never "
         "be uncapped (bad values fall back to safe defaults with a "
         "log line). Off by default — safe behaviour unchanged "
         "unless enabled. Hub launch checkbox + 'Fast mode' badge on "
         "squad cards. Honest limit: fast mode raises ban risk vs "
         "safe mode, and short-match glory is UNPROVEN until a phone "
         "run shows positive per-match deltas. Never proven live."),
        ("ZX pace profile (GOODx+ZX)", IN_CODE,
         "safe_mode.py + squad_runner.py + br_engine.py (Step 19): "
         "GOODX_ZX_PACE=1 enables ZX pace — ZX's speed with GOODx's "
         "honesty. 5s between matches, 240 matches/day, matches end "
         "on death (cmd 107) and on 22s UDP silence. The 2h run cap "
         "and the 3-active-squad cap NEVER change. Overrides "
         "GOODX_ZX_PACE_PAUSE_S / GOODX_ZX_PACE_DAILY_CAP, validated "
         "(bad values fall back with a log line). Off by default; "
         "wins over fast mode when both are on. Hub launch checkbox "
         "+ 'ZX pace' badge on squad cards. A death end records its "
         "real server glory delta but never counts as finished "
         "(exit 76, unconfirmed — only exit 0 counts). Honest "
         "limit: ZX pace raises ban risk vs safe mode, short-match "
         "glory is UNPROVEN until a phone run shows positive "
         "per-match deltas, concurrent stacking and ~5ms re-search "
         "were NOT taken. Never proven live."),
        ("ZX MAX profile (glory volume)", IN_CODE,
         "safe_mode.py + squad_runner.py + br_engine.py (Step 20): "
         "GOODX_ZX_MAX=1 enables ZX MAX — 0s between matches, "
         "10000 matches/day, same death (cmd 107) and 22s-idle ends "
         "as ZX pace. Wins over ZX pace and fast mode when more "
         "than one is on. The 2h run cap and the 3-active-squad "
         "cap NEVER change. Overrides GOODX_ZX_MAX_PAUSE_S / "
         "GOODX_ZX_MAX_DAILY_CAP, validated (bad values fall back "
         "with a log line). Off by default. Hub launch checkbox + "
         "rose 'ZX MAX' badge on squad cards. Glory per match is "
         "now PROVEN (~100/bot/match, phone 2026-12-10), so volume "
         "multiplies real glory. Honest limit: concurrent stacking "
         "was investigated against the real ZX source and is NOT "
         "cleanly possible in the current one-worker-per-squad "
         "model (restructure documented in "
         "step20-zx-max-NOTES.md); clean volume today is 3 squads "
         "(12 bots). ZX MAX raises ban risk above every other "
         "profile. Never proven live."),
        ("Concurrent match stacking (ZX stack)", IN_CODE,
         "br_engine.py + br_worker.py + squad_runner.py + "
         "safe_mode.py (Step 21): GOODX_ZX_STACK=1 enables "
         "stacking — the next match forms and starts while the "
         "current one is still live (5ms breather, max 2 live "
         "matches by default), the ZX trick rebuilt in GOODx's "
         "own code. Only with ZX MAX on, never half-on. The "
         "worker stays alive across matches and reports per-match "
         "outcomes on stdout; the runner records overlapping "
         "glory deltas without double-counting and checks the "
         "daily cap per match. If the server rejects the second "
         "team formation while a match is live, stacking latches "
         "off for the run and matches finish one at a time "
         "(sequential fallback, no tokens burned). Hub launch "
         "checkbox + amber 'ZX STACK' badge on squad cards. "
         "Honest limit: NOT phone-tested — whether the server "
         "accepts a second formation while a match is live is "
         "unproven; a first run landing in fallback is a correct "
         "outcome, not a failure. No member-drop grace or 3/4 "
         "relogin in the stacked pipeline. Never proven live."),
        ("Roster-first team confirmation", IN_CODE,
         "br_engine.py (Step 16): on team invite frames the slave "
         "and master loops parse the server's team roster "
         "(_team_roster_uids_from_payload, f5->f6->f1 and f4-subcmd-12 "
         "shapes only, via this file's own parse_proto) and mark "
         "those UIDs confirmed before local accept logic — closes "
         "phantom-member bugs. The match-start gate is unchanged, "
         "so a roster shape the phone never sends degrades safely "
         "to the old inference. Never proven live."),
        ("Member-drop grace (8s)", IN_CODE,
         "squad_lifecycle.py + squad_runner.py (Step 16): when a "
         "full team drops a member, the lifecycle waits 8s "
         "(GOODX_MEMBER_DROP_GRACE_SECONDS, 0-30) re-checking "
         "before rebuilding — a bot rejoining inside the grace "
         "restores 4/4 with no fail streak and no rebuild. A round "
         "that starts short never graces. Never proven live."),
        ("Stuck-search restart (45s)", IN_CODE,
         "squad_runner.py (Step 16): a squad stuck searching with "
         "no team/match progress line for 45s restarts the search "
         "cycle instead of waiting for the 10-min stale sweep. Any "
         "progress line resets the clock; a started match disables "
         "the timeout. Never proven live."),
        ("Match-end cmds 407/3500 + 861 reply", IN_CODE,
         "br_engine.py play_game_idle (Step 16): inbound cmds 407 "
         "and 3500 are treated as match end like cmd 103 — first "
         "reply cmd 861 (body 08 01), sleep 0.8s, then mark "
         "complete. Only exit 0 counts as finished; exit 76 "
         "unconfirmed stays. If the server never sends 407/3500, "
         "behaviour is identical to today. Phone-unproven."),
        ("LOADING_END cmd 899", IN_CODE,
         "br_engine.py (Step 16): cmd 899 is sent at match startup, "
         "on inbound cmd 130, and on JOIN_MATCH, once per point. "
         "The empty body is a guess — no capture proves it. "
         "Phone-unproven."),
        ("C2S clock tick cmd 2000", IN_CODE,
         "br_engine.py (Step 16): during a UDP match a clock tick "
         "cmd 2000 is sent every ~1.85s, body = uleb tick starting "
         "at 0, += 60 per tick. The task starts with the match and "
         "is cancelled when it ends. Whether the server reads a "
         "C2S 2000 is unknown. Phone-unproven."),
        ("HTTP /Ping keepalive", IN_CODE,
         "br_engine.py (Step 16): during a match, POST /Ping every "
         "20s (uid + now_ms, Bearer login JWT, TLS-verified, "
         "reusing nggl_core.send_ping). Failures log at most once "
         "per match. Whether the server needs it is unknown — "
         "sessions survive without it today. Phone-unproven."),
        ("Custom invite to a random guild member", TO_BUILD,
         "No send path yet: inviting a UID needs the leader's live "
         "lobby TCP inside the worker (nggl_core.invite_player_"
         "in_team exists as a builder only), and the worker's match "
         "flow expects all 4 assignments to be our own bots — a "
         "random human in the team would break it (their assignment "
         "never arrives through our code). squad_lifecycle.pick_"
         "invite_uid() already picks the candidate (missing bot "
         "first, then a guild-member UID); the send is the missing "
         "piece."),
        ("Match scheduler (run at a set time)", IN_CODE,
         "scheduler.py (Step 11): set a daily time in schedule.json; "
         "--check prints due / next run, --run launches the EXISTING "
         "entry point (main.py --termux, BD, guild 3092262952) only "
         "when due, one run per day max. No background daemon — "
         "Termux kills those; the runner still asks its one "
         "'Reuse saved bots?' question. Never proven live."),
        ("Craftland / TDM / event modes", TO_BUILD,
         "No code"),
    ]),
    ("Likes", [
        ("Like a profile (bot likes UID)", IN_CODE,
         "Fix-all 2026-12-09: like_squad now measures the real count "
         "before/after via GetPlayerPersonalShow (20s settle) and "
         "logs 'count before X, after Y, delta +N'; a 200 never "
         "claims a landed like alone (phone: 4/4 OK but count moved "
         "only 8121 -> 8122). Each bot labelled fresh/saved. If the "
         "count read fails the delta is 'not measured', never 0."),
        ("Like count read", IN_CODE,
         "Fix-all 2026-12-09: get_like_count (GetPlayerPersonalShow) "
         "is now wired into every squad like run, before and after, "
         "with one fresh-login retry. Unproven live until a phone "
         "run shows a measured delta."),
        ("Like target list", IN_CODE,
         "like_targets.py (Step 12): saved UIDs in like_targets.json "
         "(digits, 6-15, same rule as the friend-confirm check). "
         "Menu option 11 manages it. No daily cap: none exists in "
         "the like code, so none is invented."),
        ("Like history", IN_CODE,
         "like_targets.py (Step 12): one entry per like run in "
         "like_history.json — date, target, sent/total, like count "
         "before/after and delta. Recorded by like_system.py after "
         "every like run; a failed count read is stored as unknown, "
         "never as 0. Menu option 11 shows it. Never proven live."),
        ("JWT token pool (own, Garena-direct)", IN_CODE,
         "token_pool.py (Step 18): `python main.py --tokens [BD]` "
         "logs the saved bots in through the proven gojo_like._login_bot "
         "path and stores each JWT encrypted (gojo_storage, "
         "AES-256-GCM, GOJO_STORAGE_KEY) in token_pool_<region>.json, "
         "TTL 4500 s from nggl_core. take_token() hands each token out "
         "once and rotates. Never a third-party token service — the "
         "friend's AYAN API sent account passwords to a Vercel "
         "service to mint tokens; this pool never does. Never proven "
         "live: the pool is empty until generated on the phone, and a "
         "token expires after 75 minutes."),
    ]),
    ("Skills & characters", [
        ("Character choice (Homer, menu option 9)", IN_CODE,
         "character_choice.py (Step 9): the only working choice is "
         "Homer — character 102000037, skill 5506, capture-decoded, "
         "Homer preset 1 everywhere. The pick is saved to "
         "character_choice.json; runners already hard-code Homer, "
         "so nothing is rewired. Never proven live as a choice."),
        ("Homer auto-cast", IN_CODE,
         "Code in homer_player, never proven live"),
        ("Homer auto-equip", IN_CODE,
         "Code there, never proven live"),
        ("Other 64 characters' skills", TO_BUILD,
         "Only Homer. The other SKILL_ID_CANDIDATES are not skills: "
         "706 and 1250 are message ids (RUDP_TELEPORTDOOR_USE, "
         "RUDP_S2C_CabinWaitingPassTime), 5505/5507 have no evidence "
         "anywhere. No character ids or equip packets for them."),
        ("Pet choice", TO_BUILD,
         "No code — no pet id, no equip packet, no select call "
         "anywhere in the project."),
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
        ("Build / decode emote (user code, Step 7)", IN_CODE,
         "emote.py build_emote / decode_emote — the user's own builder, "
         "rebuilt on game.py varint helpers, round-trip verified here "
         "(default EmotionID 909000001). Body only, no send step, "
         "never proven live. NeedCheck defaults False."),
        ("Moco mark (cmd 970, user code, Step 7)", IN_CODE,
         "mark_buff.py build_mark_info — TarPlayID / MarkerType / "
         "MarkFlag / ScannerMarkFlag. Body only, no serialize step, "
         "not wired into a match, never proven live."),
        ("Buff behavior (cmd 170, Buff 333, user code, Step 7)", IN_CODE,
         "mark_buff.py build_buffbehavior — the user's example "
         "(BuffBehaviorID 333, Life 3000.0, BuffData [988]). Body "
         "only, no serialize step, not wired into a match, never "
         "proven live."),
        ("Chat via code", PARTIAL,
         "Quick chat receive only (RUDP_QUICK_CHAT in br_engine.py) — bots follow the leader. No free-text send from Termux."),
        ("Friend request confirm", IN_CODE,
         "friend_request_api.py, never tested live"),
        ("Send a friend request", TO_BUILD,
         "No code — only ConfirmFriendRequest (accept an incoming "
         "request) exists; no send-friend-request endpoint or "
         "packet in the project."),
        ("Team invite / accept", IN_CODE,
         "nggl_core.py invite_player_in_team / accept_team_invite "
         "(and ariyan_parallel_app.py copies) — real, but needs a "
         "live session's key/iv, so no standalone launch. This is "
         "a team invite, not a guild invite."),
        ("Friends list", TO_BUILD,
         "No code — no friends-list endpoint or packet anywhere in "
         "the project. Only ConfirmFriendRequest (auto-accept an "
         "incoming request, br_engine.py / nggl_core.py) exists."),
    ]),
    ("Dashboard & control", [
        ("Web dashboard (Flask + FastAPI)", IN_CODE,
         "34 API routes, same on Flask and FastAPI, tested here"),
        ("Live glory endpoint", IN_CODE,
         "/api/client/glory on Flask and FastAPI, tested here"),
        ("Token shop (bKash packs)", PARTIAL,
         "Endpoints exist on both dashboards (/api/shop/packs, "
         "/api/shop/buy, /api/client/purchases, /api/admin/purchases, "
         "/api/admin/purchase/{id}/decide, /api/admin/packs) but NO "
         "dashboard UI calls them — a client cannot buy a pack and an "
         "admin cannot approve one from the Hub; both need a direct "
         "API call. Shop UI is To build. Audit D (2026-12-09)."),
        ("Env check (main.py --check)", IN_CODE,
         "Works here"),
        ("GOODx Hub Features page", IN_CODE,
         "This page — in code, needs a phone check"),
        ("Stop a running squad from the Hub", IN_CODE,
         "DELETE /api/client/task/{id} -> squad_runner.delete_squad() — "
         "terminates the br_worker subprocess, refunds the token if "
         "stopped early. Tested here; phone test still needed."),
        ("Stale squad cleanup", IN_CODE,
         "db.sweep_stale_squads() (2026-12-09): a squad row stays "
         "active forever when its worker dies (Ctrl+C, crash, phone "
         "reboot, Hub restart), so the 3-squad cap counted dead "
         "squads while the monitor said none were running. The "
         "pipeline now records its pid and a heartbeat every 60s "
         "(db.worker_pid / last_heartbeat); a row with no heartbeat "
         "for 10 minutes (or a dead pid) is marked failed and its "
         "slot freed. Same refund rule as delete_squad: only early "
         "statuses (pending / generating / joining / matching) get "
         "the token back, never a squad that reached running. Rows "
         "are never deleted. Runs automatically before the launch "
         "cap count and at Hub startup before resume, plus on "
         "demand: menu option 12 item 10 and the Hub admin button "
         "POST /api/admin/squads/sweep-stale (admin-only, both "
         "dashboards). Tested here; phone test still needed."),
        ("Command channel into a running match", IN_CODE,
         "Built Step 6: POST /api/client/task/{id}/command writes "
         "commands_squad_<id>.json (gojo_commands.py); the br_worker "
         "polls it once per second from its homer loop and deletes it "
         "after reading. Commands: pause, resume, cast_homer_now, "
         "follow_leader, and fire since Step 10. Tested here; phone test still needed."),
        ("Kill enemy with a gun (shoot command)", IN_CODE,
         "Step 10 wired it for real. The BR worker learns its weapon "
         "only from real cmd 111 pickup packets (br_engine._BotBrain "
         ".inventory / .weapon / .ammo, handler in play_game_idle), "
         "and a dashboard \"fire\" command sends one burst: switch "
         "weapon cmd 108, START_FIRE cmd 104, STOP_FIRE cmd 105 "
         "(br_engine._send_fire_burst, bodies byte-identical to the "
         "proven game.build_start_fire / build_stop_fire). Proof: the "
         "user's live capture (pcap-ff-2026-12-09.md) has 188 sent "
         "cmd 104/105 in 11 bursts and 29 received cmd 111 pickups. "
         "No aim, no target selection. With no weapon picked up yet "
         "nothing is sent. Honest limit: the fire body contents were "
         "NOT decrypted (TEA key not in the capture), and the tick is "
         "the worker's local elapsed-ms tick, not server-anchored — "
         "a phone test is what proves the server accepts it."),
        ("Daily report", IN_CODE,
         "daily_report.py (Step 11): one Markdown file per day in "
         "daily_reports/ — glory total + change vs the previous "
         "recorded day (glory_history.py), matches from the run log "
         "(glory_track.py). Likes are always 'not recorded': no "
         "like-count read has ever landed. Nothing is invented. "
         "Shown on /api/live. Never proven live."),
        ("Auto backup (local)", IN_CODE,
         "backup.py (Step 11): timestamped local copy of "
         "account_bd.json, like_pool.json, token_cache.json "
         "(encrypted), glory_history.json, character_choice.json, "
         "schedule.json and daily_reports/ into backups/, with a "
         "sha256 manifest. Restore needs confirm=True and refuses "
         "a tampered backup. Never uploads anywhere; .env, gojo.db "
         "and logs are never copied. Never proven live."),
        ("Backup upload to GitHub", TO_BUILD,
         "No code — backup.py is local only, it never uploads."),
        ("Safe mode / ban guard", IN_CODE,
         "safe_mode.py (Step 13): limits (max 8 matches/day, max "
         "2h/run, 300s pause, 3 login failures), a launch gate in "
         "termux_runner.py (refuses to start on a recorded ban, a "
         "bot at the failure limit, or a reached match limit), and "
         "a guard that reads only recorded signals — MajorLogin "
         "ban_msg, login failures, matches recorded, saved guild "
         "member list, run log. Menu option 12 shows it; /api/live "
         "carries it. Reset today's match count (menu option 12, "
         "item 9, and the Hub admin button, POST "
         "/api/admin/safe-mode/reset-today, admin-only): clears "
         "only today's recorded match count — the stored count was "
         "inflated before the deep audit counted every worker exit "
         "as a finished match (audit C2), so the gate locked the "
         "user out on bad data. Bans, login failures and limits "
         "are never touched. Honest limits: no ban endpoint exists, the "
         "member parse is unverified, the pause and the match "
         "limit have no mid-run hook in the BR worker yet. Step 16 "
         "fast mode: GOODX_FAST_MODE=1 raises the effective cap to "
         "24/day and the pause to 60s (env-overridable, validated, "
         "never uncapped); the 2h run cap and the 3-squad cap never "
         "change. Never proven live."),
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
    "Control channel: built Step 6 — gojo_commands.py writes one JSON "
    "command file per squad (commands_squad_<task_id>.json); the "
    "br_worker polls it once per second from its asyncio homer loop "
    "(br_engine.play_game_idle) and deletes it after reading. Pause / "
    "resume / cast_homer_now / follow_leader now reach a running "
    "match; Stop squad still terminates the process. No shoot command "
    "exists in this channel by design.",
    "User code (Step 7): the user's own snippets are saved verbatim in "
    "user_code_2026-12-09.py. Integrated: player-join decode "
    "(player_join.py), emote build/decode (emote.py), Moco mark cmd "
    "970 + buff behavior cmd 170 (mark_buff.py) — all In code, never "
    "proven live. Reference only: Gacha event 89 (Taiwan server, no "
    "spin claim built) and the MajorLogin fields dict (our login code "
    "was not replaced). The join-post body (build_join_post_body) was "
    "compared, not adopted: IsEmulator=1, CountryCode DZ and GroupMode "
    "3-for-CS do not match our BD UDP join path, and changing it "
    "without evidence would be guessing.",
]

# --- Live Bot View: take over ---
# What the user can do to a running bot from the Hub page.
# "works" = a real API endpoint + a real in-worker path exists today.
# Step 6 built the command channel: POST
# /api/client/task/{id}/command writes commands_squad_<id>.json and
# the br_worker polls it once per second from its homer loop
# (br_engine.play_game_idle). "to_build" = no code exists yet.
# Manual play (move / shoot, joystick / touch) is a later step: no
# code. Step 8 checked for a Fire button and found none could be
# wired honestly, because the BR worker had no weapon state. Step 10
# supersedes that: the worker now learns its weapon from real cmd 111
# pickup packets, so "fire" is a real command and the Hub has a Fire
# button (one burst per press, no aim).
TAKEOVER_ACTIONS = [
    ("Stop squad", "works",
     "DELETE /api/client/task/{id} -> squad_runner.delete_squad() — "
     "terminates the br_worker subprocess, refunds the token if the "
     "squad was stopped early. Needs login."),
    ("Pause run", "works",
     "POST /api/client/task/{id}/command {\"command\": \"pause\"} -> "
     "gojo_commands.write_command() -> br_worker polls the file and "
     "calls life.gate.pause() (br_lifecycle.GameplayGate, the same "
     "gate death/knock already use). Movement + skill sends stop."),
    ("Cast Homer skill now", "works",
     "POST /api/client/task/{id}/command {\"command\": "
     "\"cast_homer_now\"} -> the worker tries a cast at the next "
     "homer-loop tick under the NORMAL rules (cooldown + enemy in "
     "range). With no enemy in range nothing is sent. It never "
     "bypasses the cooldown; the engine already casts automatically."),
    ("Follow leader", "works",
     "POST /api/client/task/{id}/command {\"command\": "
     "\"follow_leader\"} -> the worker clears the forced-roam state "
     "(brain.force_roam_until = 0, roam_angle = None) so the movement "
     "planner goes back to following the nearest teammate "
     "(brain.leader_pos). If no leader position is known yet, "
     "nothing changes."),
    ("Kill enemy with a gun (shoot)", "works",
     "Step 10: POST /api/client/task/{id}/command {\"command\": "
     "\"fire\"} -> the worker fires one burst at the next homer-loop "
     "tick (switch weapon cmd 108, START_FIRE cmd 104, STOP_FIRE cmd "
     "105, br_engine._send_fire_burst). The weapon is the one the bot "
     "picked up (real cmd 111 packets); with no weapon yet nothing is "
     "sent. No aim, no target selection — it fires facing wherever "
     "the bot faces. Phone test still needed to prove the server "
     "accepts it."),
    ("Play manually (move / shoot)", "to_build",
     "Later step — joystick / touch control, no code yet."),
]

# Last-run log file in the project. Its lines are shown only after
# stripping ANSI codes and redacting long digit runs (UIDs), and only
# as "last run", never as live. It may not exist on a fresh install.
LAST_RUN_LOG = "live-run-2026-12-08.log"


# --- Log redaction for the public /api/live tail ---
# The tail is shown to anyone who opens /api/live, so a token in the
# log file must never reach it. The old redactor only stripped eyJ
# JWTs, key=value secrets and long digit runs — a BARE token with no
# key label and no eyJ shape (a 64-hex session token, a long base64
# token, any 3-segment token) passed through unredacted. Reuse the
# gojo_logging patterns (single source of truth) as well: Bearer
# values, key=value secrets, JWTs / 3-segment tokens, long base64,
# 64- and 32-hex.
try:
    from gojo_logging import _PATTERNS as _LOG_REDACT_PATTERNS
except Exception:  # gojo_logging must never break the Features page
    _LOG_REDACT_PATTERNS = ()


def _redact_log_line(line):
    """Redact one log line before it is shown on public /api/live.

    ANSI codes go, then the gojo_logging patterns (Bearer, key=value
    secrets, JWTs / any 3-segment token, long base64, 64- and 32-hex),
    then the older key=value labels gojo_logging does not list
    (token, authorization, bearer, jwt), then long digit runs (UIDs).
    Returns at most 160 chars. Never raises: on any error the line
    is replaced, not leaked.
    """
    import re
    try:
        line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line)  # ANSI
        for pat in _LOG_REDACT_PATTERNS:
            line = pat.sub(
                lambda m: (m.group(1) if m.lastindex else "") + "[redacted]",
                line)
        # Backstop for the key=value labels gojo_logging does not list.
        line = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
                      "[token]", line)
        line = re.sub(r"(?i)(token|password|passwd|secret|authorization|bearer|jwt|api[_-]?key)\s*[:=]\s*\S+",
                      r"\1=[redacted]", line)
        line = re.sub(r"\d{6,}", "…", line)  # UIDs / long numbers
        return line.strip()[:160]
    except Exception:
        return "[redacted]"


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
        "glory_history": {"days": 0, "first": None, "last": None,
                          "change": None, "snapshots": []},
        "daily_report": {"date": None, "glory": "not recorded",
                         "matches": "not recorded", "saved": False},
        "schedule": {"enabled": False, "time": None, "days": None,
                     "next_run": None},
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
                "mode": info.get("mode"),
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

    # 2b. Glory history — saved per-day snapshots, file read only.
    # Never triggers a login or a server read; empty until a
    # snapshot is ever recorded (see glory_history.py).
    try:
        import glory_history
        snapshot["glory_history"] = glory_history.history_summary()
    except Exception:
        pass

    # 2d. Guild members + like history (Step 12) — file reads only.
    # Members come from the last live GetClanMembers read (see
    # guild_members.py); like runs are recorded by like_system.py.
    try:
        import guild_members
        snapshot["guild_members"] = guild_members.members_summary()
    except Exception:
        pass
    try:
        import like_targets
        snapshot["like_history"] = like_targets.history_summary()
        snapshot["like_targets"] = like_targets.load_targets()
    except Exception:
        pass

    # 2c. Daily report + schedule (Step 11) — file reads only,
    # never triggers a login or a run. The report summary is
    # built from recorded numbers only; the schedule shows the
    # next run from schedule.json, or off when none is set.
    try:
        import daily_report
        snapshot["daily_report"] = daily_report.report_summary()
    except Exception:
        pass
    try:
        import scheduler
        sched = scheduler.load_schedule()
        nxt = scheduler.next_run()
        snapshot["schedule"] = {
            "enabled": bool(sched.get("enabled")),
            "time": sched.get("time"),
            "days": sched.get("days"),
            "next_run": nxt.isoformat() if nxt else None,
        }
    except Exception:
        pass

    # 2e. Safe mode + guild (Step 13) — file reads only, never
    # a login. The guard reads recorded signals only.
    try:
        import gojo_guild
        import safe_mode
        snapshot["guild"] = {
            "id": gojo_guild.get_guild(),
            "name": gojo_guild.get_guild_name(),
        }
        snapshot["safe_mode"] = safe_mode.status_summary()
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
                # Sweep 2026-12-09 (security merge): the old inline
                # redactor missed bare tokens with no key label and
                # no eyJ shape (64-hex session tokens, long base64,
                # 3-segment tokens). _redact_log_line applies the
                # gojo_logging patterns too.
                tail.append(_redact_log_line(ln))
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
        ":root{--bg:#0a0e16;--surface:#121826;--surface2:#162032;--border:#232e45;"
        "--text:#e8edf5;--muted:#9aa7bd;--green:#34d399;--blue:#818cf8;"
        "--amber:#fbbf24;--grey:#64748b}"
        "body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;"
        "margin:0 auto;max-width:760px;padding:20px 16px 48px;line-height:1.55;"
        "background:radial-gradient(900px 400px at 80% -10%,rgba(99,102,241,.14),"
        "transparent 60%),radial-gradient(700px 320px at 0% -10%,"
        "rgba(16,185,129,.10),transparent 55%),var(--bg);color:var(--text)}"
        "header.top{display:flex;align-items:center;gap:12px;margin:6px 0 4px}"
        ".logo{width:44px;height:44px;border-radius:12px;display:flex;"
        "align-items:center;justify-content:center;font-weight:800;font-size:20px;"
        "color:#fff;background:linear-gradient(135deg,#10b981,#6366f1);flex:none}"
        "h1{font-size:24px;margin:0;letter-spacing:-.02em}"
        ".sub{color:var(--muted);font-size:13px;margin:2px 0 0}"
        "h2{font-size:17px;margin:28px 0 10px;padding-bottom:6px;"
        "border-bottom:1px solid var(--border);letter-spacing:-.01em}"
        "p{margin:8px 0;color:var(--muted)}p strong{color:var(--text)}"
        ".stats{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}"
        ".stat{background:linear-gradient(180deg,#131a2a,#101725);"
        "border:1px solid var(--border);border-radius:14px;padding:12px 10px;"
        "text-align:center}"
        ".stat b{display:block;font-size:22px;line-height:1.1}"
        ".stat span{font-size:11px;color:var(--muted);font-weight:600;"
        "text-transform:uppercase;letter-spacing:.04em}"
        ".card{background:linear-gradient(180deg,#131a2a,#101725);"
        "border:1px solid var(--border);border-radius:14px;padding:14px;"
        "margin:10px 0;box-shadow:0 8px 24px -14px rgba(0,0,0,.7)}"
        ".card small{color:var(--muted);line-height:1.5;display:block;margin-top:4px}"
        ".badge{display:inline-block;min-width:74px;text-align:center;"
        "padding:4px 10px;border-radius:999px;font-weight:700;font-size:12px}"
        ".done{color:#052e16;background:#34d399}.incode{color:#1e1b4b;"
        "background:#a5b4fc}.partial{color:#451a03;background:#fbbf24}"
        ".tobuild{color:#e8edf5;background:#334155}"
        "a{color:#a5b4fc}ul{padding-left:20px;color:var(--muted)}"
        "code{background:#1a2334;padding:2px 6px;border-radius:6px;font-size:12px}"
        "button{padding:10px 14px;font-size:14px;font-weight:700;border:0;"
        "border-radius:10px;background:#6366f1;color:#fff;margin:4px 4px 4px 0;"
        "cursor:pointer}button:hover{filter:brightness(1.1)}"
        "button:disabled{opacity:.6;cursor:default}"
        "footer{margin-top:36px;padding-top:14px;border-top:1px solid var(--border);"
        "color:var(--muted);font-size:12px;text-align:center}"
        "@media (max-width:520px){.stats{grid-template-columns:repeat(2,1fr)}}"
    )
    parts.append("</style></head><body>")
    parts.append("<p><a href=\"/\">&larr; Back to GOODx dashboard</a></p>")
    parts.append(
        "<header class=\"top\"><div class=\"logo\">G</div><div>"
        "<h1>GOODx Hub &mdash; Features</h1>"
        "<p class=\"sub\">Automated Guild Glory Platform &middot; v2.0 OB55</p>"
        "</div></header>"
    )
    parts.append(
        "<p>Every Free Fire feature, and what GOODx can do with it. "
        "Open from Termux with <code>python main.py --web</code>, "
        "then <code>http://localhost:8000/features</code> in Chrome.</p>"
    )
    parts.append(
        "<div class=\"stats\">"
        "<div class=\"stat\"><b>{total}</b><span>Features</span></div>"
        "<div class=\"stat\"><b style=\"color:#34d399\">{done}</b><span>Done</span></div>"
        "<div class=\"stat\"><b style=\"color:#818cf8\">{incode}</b><span>In code</span></div>"
        "<div class=\"stat\"><b style=\"color:#fbbf24\">{partial}</b><span>Partial</span></div>"
        "</div>"
        "<p>{tobuild} To build &middot; Done = proven on the phone. "
        "In code = code exists, never proven live. "
        "Partial = half there. To build = no code yet.</p>".format(
            total=summary["total"],
            done=counts[DONE],
            incode=counts[IN_CODE],
            partial=counts[PARTIAL],
            tobuild=counts[TO_BUILD],
        )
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
        "<p><strong>Stop squad, Pause, Cast Homer now, Follow leader, "
        "and Fire all work</strong> — they call the real endpoints. The match "
        "runs in a separate worker process (br_worker.py), and since "
        "Step 6 the dashboard reaches it through a command file "
        "(gojo_commands.py): the worker polls it once per second and "
        "acts, then deletes it. Fire sends one burst with the weapon "
        "the bot picked up (Step 10); with no weapon yet nothing is "
        "sent, and there is no aim. The same buttons are on each "
        "running squad's card in the dashboard. Manual play "
        "(move / shoot) is a later step.</p>"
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
async function sendCommand(id,cmd,btn){
  var t=localStorage.getItem('gojo_token');
  if(!t){alert('Log in on the dashboard first, then send a command.');return;}
  btn.disabled=true;var old=btn.textContent;btn.textContent='Sending...';
  var r=await fetch('/api/client/task/'+id+'/command',{method:'POST',headers:{'Authorization':'Bearer '+t,'Content-Type':'application/json'},body:JSON.stringify({command:cmd})});
  if(!r.ok){var d={};try{d=await r.json();}catch(e){}alert('Command failed: '+(d.detail||r.status));}
  btn.disabled=false;btn.textContent=old;loadLive();
}
async function loadLive(){
  try{
    var r=await fetch('/api/live');var d=await r.json();var h='';
    h+='<strong>'+(d.running?'RUNNING':'Not running')+'</strong> - '+d.active_bots+' bots, '+d.active_squads+' squads<br>';
    var g=d.live_glory||{};
    h+='Live guild glory: '+(g.total==null?'not read yet':esc(g.total))+'<br>';
    var gh=d.glory_history||{};
    if(gh.days){h+='Glory history: '+gh.days+' day(s), '+esc(gh.first.total)+' ('+esc(gh.first.date)+') to '+esc(gh.last.total)+' ('+esc(gh.last.date)+'), change '+esc(gh.change)+'<br>';}
    else{h+='Glory history: none recorded yet.<br>';}
    var dr=d.daily_report||{};
    if(dr.date){h+='Daily report '+esc(dr.date)+': '+esc(dr.glory)+' - '+esc(dr.matches)+(dr.saved?' (saved)':' (not saved yet)')+'<br>';}
    var sc=d.schedule||{};
    if(sc.enabled){h+='Scheduled run: '+esc(sc.time)+' '+(sc.days==='daily'?'daily':(sc.days||[]).join(','))+' - next '+esc(sc.next_run||'none')+'<br>';}
    else{h+='Scheduled run: off.<br>';}
    var gm=d.guild_members||{};
    if(gm.read||gm.member_count){h+='Guild members: '+esc(gm.read)+' read of '+esc(gm.member_count)+' (guild '+esc(gm.guild_id)+')<br>';}
    else{h+='Guild members: none read yet.<br>';}
    var lh=d.like_history||{};
    if(lh.runs){h+='Like history: '+esc(lh.runs)+' run(s), '+esc(lh.sent)+' like(s) sent<br>';}
    else{h+='Like history: no like runs recorded yet.<br>';}
    var sm=d.safe_mode||{};
    if(sm.status){h+='Safe mode: '+(sm.enabled?'on':'off')+' - '+esc(sm.status)+' - '+esc(sm.matches_today)+'/'+esc(sm.max_matches_per_day)+' matches today'+(sm.reasons&&sm.reasons.length?' ('+sm.reasons.map(esc).join('; ')+')':'')+'<br>';}
    else{h+='Safe mode: no status recorded yet.<br>';}
    if(d.running_tasks&&d.running_tasks.length){
      d.running_tasks.forEach(function(t){
        h+='Task '+esc(t.task_id)+' - '+esc(t.guild_name||t.guild_id||'')+' - '+(t.mode==='CS'?'Clash Squad':'BR Ranked')+' - Round '+esc(t.round)+' - '+esc(t.last_log||'')+' ';
        h+='<button onclick="stopTask('+t.task_id+',this)" style="padding:8px 14px;font-size:15px">Stop squad</button> ';
        h+='<button onclick="sendCommand('+t.task_id+',\\\'pause\\\',this)" style="padding:8px 14px;font-size:15px">Pause</button> ';
        h+='<button onclick="sendCommand('+t.task_id+',\\\'resume\\\',this)" style="padding:8px 14px;font-size:15px">Resume</button> ';
        h+='<button onclick="sendCommand('+t.task_id+',\\\'cast_homer_now\\\',this)" style="padding:8px 14px;font-size:15px">Cast Homer now</button> ';
        h+='<button onclick="sendCommand('+t.task_id+',\\\'follow_leader\\\',this)" style="padding:8px 14px;font-size:15px">Follow leader</button> ';
        h+='<button onclick="sendCommand('+t.task_id+',\\\'fire\\\',this)" style="padding:8px 14px;font-size:15px">Fire now</button><br>';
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
    parts.append("<footer>GOODx SQUAD OS v2.0 &middot; OB55 &middot; "
        "4-bot squads &middot; Homer skill 5506 &middot; 24/7 matchmaker<br>"
        "<a href=\"/\">&larr; Back to GOODx dashboard</a></footer>")
    parts.append("</body></html>")
    return "".join(parts)
