# Why the GOODx bots never show ONLINE — investigation (2026-12-09)

User report (2026-12-09 16:42–16:49 Dhaka): in-game guild ANIMEHUN list shows
real players "ONLINE" (Only Goku!!, his account) and "IN TEAM" (u_(2)1(2)(6)3),
while the 4 GOJO bots show "12 MINUTES AGO" even while the Termux runner says
Round 2 "Match Started" 16:41:08 and "Bot In Match => GOJO_EPMXQ7 / GOJO_J4SO5Y"
16:41:18–19. The bots DO earn glory (weekly S2QH92 413, 7A5FE5 321, J4SO5Y 291,
EPMXQ7 107 — up from 306/214/184/0 that morning), so they play matches and earn
glory, but never appear ONLINE. The user is right: something is different.

## What the bots actually send (code evidence)

The 24/7 path is: termux_runner → squad_runner.execute_squad_pipeline →
br_worker.py subprocess → br_engine.run_one_squad → master_loop (leader) +
slave_loop (3 slaves) on a lobby TCP connection, plus play_game_idle on UDP
once the match is assigned.

1. **Lobby TCP auth, type "OnLine"** — `br_engine.py:2206 build_auth_packet(..., typ="OnLine")`
   sends `7219` + uid + timestamp + encrypted JWT (BD). Same in
   `homer_player/skilluse.py:1489` and `nggl_core.py:1489`. So the bots DO
   authenticate as online on the lobby TCP at login.
2. **Lobby keepalive, 2 bare bytes** — `br_engine.py:2222 send_keep_alive()` returns
   `0219` (BD). `_account_tcp_keepalive` (`br_engine.py:3880`) writes it every
   ~3–6 s (`bypass_ka_jitter`, `br_engine.py:3809`) for as long as the TCP task
   lives. That is the ONLY thing the bot sends on the lobby TCP during a match.
3. **TCP tasks are NOT cancelled at match start** — `run_one_squad`
   (`br_engine.py:5424-5545`) starts the UDP `play_game_idle` tasks while the
   TCP tasks keep running; `tcp_tasks` are only cancelled in the `finally`
   after the UDP sessions end. In code, the lobby TCP is meant to stay open
   through the whole match.
4. **No GROUP refresh during a match in the BR worker** — `grep team_fresh
   br_engine.py` returns nothing. `team_fresh` (GROUP proto `{1: 72, 2: {1:
   account_id}}`, prefix `0515`) exists only in `nggl_core.py:997` and
   `ariyan_parallel_app.py:1174`, where the heartbeat loop sends it every 3 s
   ONLY while forming the team, then stops. During a match the BR worker sends
   no group/presence refresh at all — just the 2-byte keepalive.
5. **"PRESENCE" is a label only** — `br_shared.py:143 PROTOCOL = {..., 15:
   "PRESENCE", ...}`. There is NO `PRESENCE_CMD` table: `CMD_TABLES`
   (`br_shared.py:176`) only covers protocols 3 (MATCHMAKING), 4 (STATS),
   5 (GROUP), 17 (RECONNECTION). No presence command number exists anywhere
   in the project, and `message_ids.py` has no presence/online UDP command.
6. **A bare open TCP socket DOES show ONLINE — in the lobby, for 5 minutes.**
   `gojox_gen.py:337 keep_socket_online` holds the auth'd TCP socket open for
   300 s and prints "ONLINE (TCP Bot Active - 5m)". That is account-creation
   time, lobby only, no match. It proves presence ≈ an open, authed lobby TCP
   session — not any special packet.

## What the live captures can and cannot say

Both captures (`pcap-ff-2026-12-09.md`, `pcap-ff-8-2026-12-09.md`) were taken
with `tcpdump ... udp port 10017` — **UDP only**. The lobby TCP traffic (auth,
keepalive, any presence/group packet) is not in either capture, so neither
capture can show what the real client sends on the lobby connection during a
match. No presence-like command appears in either capture's command list
(only UDP game commands: movement 2001, fire 104/105, buff 170, mark 970, etc.).

## Timing clue

First guild screenshot ~16:42 shows "12 MINUTES AGO" — last seen ~16:30.
Round 1 was already running at 16:32 (SPAWN #11–14 in the log), so ~16:30 is
around login / team-join time, NOT during a match. The server's member
last-active timestamp froze at login/team-join and never moved while the bots
were in matches.

## Verdict: (b) — no presence packet exists, and the likely cause is the lobby TCP going away at match start

- There is **no presence packet in the project to wire in**. The only
  presence-ish mechanisms are the TCP "OnLine" auth + 2-byte keepalive, and
  the code already sends both and intends the TCP to stay open.
- **Leading hypothesis (unproven): the server closes the lobby TCP when the
  match starts.** In `master_loop` / `slave_loop`, a clean server-side close
  (`chunk == b''`) just breaks the read loop and closes resources in the
  `finally` — with NO log line. The user's log shows no "TCP reconnect" lines
  during the match, which is exactly what a silent clean close looks like
  (slave_loop only logs on exception, not on clean close). If the lobby TCP
  is gone, the server has no live session to mark ONLINE, and the member list
  falls back to the last-seen timestamp from login. Meanwhile the bots keep
  playing over UDP and earning glory — which matches everything observed.
- **Alternative hypothesis (also unproven): the bare 0x0219 keepalive is not
  counted as lobby activity.** The server may need a real GROUP/presence
  refresh (like `team_fresh`, or something else entirely) to keep the
  last-active timestamp moving, and the bot sends none during a match.
- Either way, the fix is NOT in the project today. It needs evidence first:
  a TCP capture of a real client during a match (see below), or proof from
  the phone that the bot's lobby TCP is still ESTABLISHED mid-match.

## What would be needed to fix it

1. **TCP capture, one match, real client** (user's phone, same tcpdump setup
   but WITHOUT the `udp port 10017` filter, or with a TCP filter): does the
   real client's lobby TCP stay open during the match? What does it send on
   it — keepalives only, or a periodic group/presence packet? Does the
   server send a FIN at match start?
2. **Same check for the bot**: during a bot match, is the lobby TCP still
   ESTABLISHED (`su -c ss -tnp` in Termux, or a TCP capture)? If it is gone,
   hypothesis 1 is proven, and the fix is to re-open / re-auth the lobby TCP
   after the match ends (or hold a second lobby session) — NOT to invent a
   presence packet.
3. If the TCP is still open mid-match and the bot still shows offline, the
   fix would be whatever periodic packet the real client's TCP capture shows
   — decoded from that capture, never guessed.

## What was searched

- `presence|online|heartbeat|IN TEAM|status sync` across `*.py` (excluding
  `.venv`): only the hits listed above.
- `br_shared.py` PROTOCOL / CMD_TABLES / GROUP_CMD; `message_ids.py`
  (no presence/online cmd).
- `br_engine.py` build_auth_packet, send_keep_alive, _open_account_tcp,
  _account_tcp_keepalive, _close_tcp_resources, master_loop, slave_loop,
  run_one_squad (lines 3853–4040, 5400–5545), play_game_idle entry.
- `gojox_gen.py` keep_socket_online / TCP bot system.
- `nggl_core.py` / `ariyan_parallel_app.py` team_fresh heartbeat_loop.
- `guild_members.py`, `probe_clan_glory.py` (GetClanMembers parse — status /
  last-seen fields are NOT parsed; only uid + weekly glory are kept, and the
  member field numbers are unverified guesses).
- Both pcap decode reports (UDP-only captures).

## Bottom line for the user

Your bots are really playing and earning glory — the in-game numbers prove
it. What they are NOT doing is staying visible in the guild list, because
nothing in the bot keeps a live lobby presence during a match: it sends only
a 2-byte keepalive, no group/presence refresh, and most likely the server
closes the lobby connection when the match starts (silently — no error in
the log). There is no presence packet in the project to switch on. The next
step is a TCP capture of a real match to see what a real client does on its
lobby connection — then we build exactly that.
