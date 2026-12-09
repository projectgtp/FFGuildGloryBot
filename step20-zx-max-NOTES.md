# Step 20 — ZX MAX pace profile (2026-12-10)

ZX MAX: ZX's SPEED pushed to the limit, with GOODx's HONESTY.
Opt-in via `GOODX_ZX_MAX=1` (off by default; safe mode stays
the default) or the Hub "ZX MAX" checkbox. Built locally, NOT
pushed.

Why this step exists: glory per match is now PROVEN. The 01:02
squad's bots showed 92–123 THIS WEEK in-game on 2026-12-10
01:16 (Goodx_4C2X4E 123, Goodx_R01M9P 92, Goodx_UM6INH 107,
Goodx_EXW65P 92) — roughly ~100 real server glory per bot per
match. Volume is now THE multiplier: every extra match is extra
real glory. ZX MAX is the sequential volume profile (0s pause,
10000/day). Concurrent stacking was investigated first (see
"Early re-queue verdict" below) and is NOT in this build.

## What changed per file

- `safe_mode.py` — ZX MAX profile, mirroring Steps 16/19:
  `GOODX_ZX_MAX=1` sets pause 0 s
  (`GOODX_ZX_MAX_PAUSE_S`, validated 0–60, bad values fall back
  to 0 s with one log line) and daily cap 10000
  (`GOODX_ZX_MAX_DAILY_CAP`, validated 1000–100000, bad values
  fall back to 10000 with one log line). New:
  `zx_max_profile()`, `zx_max_enabled()`, `_resolve_zx_max()`.
  `effective_daily_cap`, `effective_pause_seconds`, `can_start`,
  `daily_limit_reached` all take `zx_max=None`; ZX MAX wins over
  ZX pace wins over fast mode when more than one is on. The
  2-hour run cap and 3-active-squad cap NEVER change.
  Note: `zx_max_profile()` when ZX MAX is OFF reports the safe
  limits (300 s pause, 8/day cap), so callers can use the one
  dict either way; the MAX defaults (0 s, 10000) apply when it
  is ON, and `effective_*` always reads the MAX values when MAX
  is resolved on.
- `br_lifecycle_config.py` / `br_end_watch.py` — no change.
  ZX MAX reuses the Step 19 22 s idle constant
  (`ZX_PACE_IDLE_TIMEOUT_SECONDS = 22.0`, `ZX_PACE_IDLE_SECONDS`
  alias).
- `br_engine.py` — `run_one_squad` / `_run_one_squad` /
  `play_game_idle` take `zx_max=None` (None reads
  `GOODX_ZX_MAX` from the env via a lazy safe_mode import).
  In ZX MAX: `BrEndWatch` gets `idle_seconds=22.0`, so 22 s of
  UDP silence ends the session with the same `'udp_inactive'`
  reason as ZX pace (no new reason string, no counting change);
  a self cmd 107 (death) ends THAT bot's session with the
  existing `LOCAL_SQUAD_DEATH_REASON`. Normal mode is untouched
  (death still waits for revive / match end, idle stays 150 s).
  New pure helper `zx_max_death_end_reason()` holds the
  decision, mirroring the ZX-pace one. The engine log label is
  "ZX MAX" when MAX is on, "ZX pace" otherwise.
- `squad_runner.py` — `execute_squad_pipeline` takes
  `zx_max=None`, resolves it once at launch (explicit flag wins,
  else env), stores it on telemetry (`"zx_max"`), and logs one
  line at squad start when ZX MAX is on
  (`[Pace] ZX MAX ON — 0s, 10000/day...`); when MAX is off the
  ZX-pace line is logged instead, never two pace lines at once.
  `post_match_dwell_seconds` and `_run_cs_pipeline` take
  `zx_max`; the BR loop's `daily_limit_reached` and dwell calls
  pass it, and the 1.2 s breather sleep after a match is skipped
  when ZX MAX is on and the dwell is 0 (true 0 s re-queue).
  New helper `br_worker_env(zx_pace, zx_max)` builds the worker
  env: the br_worker subprocess gets `GOODX_ZX_MAX="1"` / `"0"`
  (and `GOODX_ZX_PACE="1"` / `"0"`) in its env — always set
  explicitly, never inherited blindly, so the engine inside the
  child matches the squad's resolved profile. The glory
  before/after recording already runs for `finished` AND
  `unconfirmed` outcomes, so a death end (exit 76,
  unconfirmed) records its delta — no wiring change needed.
- `web_flask.py` / `web_server.py` — `_validate_launch_request`
  returns a 7-tuple (zx_max last); both launch routes pass it
  to `can_start` and `execute_squad_pipeline`, echo the
  effective value back, and include `"zx_max"` in task
  telemetry (both telemetry blocks in web_server.py).
  FastAPI `LaunchSquadRequest` gains `zx_max: Optional[bool]`.
- `static/index.html` — "ZX MAX" checkbox next to "ZX pace"
  (rose styling, distinct from the fuchsia ZX-pace checkbox),
  `zx_max` in the launch JSON, "ZX MAX" badge (rose) on squad
  cards in both places the "Fast mode" / "ZX pace" badges render.
- `tests/test_step20_zx_max.py` — 25 tests (see below).
- `tests/test_step16_fast_cycle.py` — updated to the new
  7-value launch tuple (fast_mode is now index -3, zx_pace -2,
  zx_max -1) and the new pipeline/gate signatures; no behaviour
  change.
- `tests/test_step19_zx_pace.py` — same 7-tuple update
  (zx_pace is now index -2) and the new pipeline/gate
  signatures; no behaviour change.

## The pace values

| | Safe | Fast (Step 16) | ZX pace (Step 19) | ZX MAX (Step 20) |
|---|---|---|---|---|
| Pause between matches | 300 s | 60 s | 5 s | 0 s |
| Matches / day | 8 | 24 | 240 | 10000 |
| Run-length cap | 2 h | 2 h | 2 h | 2 h |
| Active squads cap | 3 | 3 | 3 | 3 |
| Death ends bot session | No | No | Yes | Yes |
| UDP idle timeout | 150 s | 150 s | 22 s | 22 s |

## Early re-queue verdict — NOT shipped (sequential MAX only)

Reprioritised to the top of this step after the 01:16 glory
proof: study how the real ZX engine stacks matches, and
rebuild that shape in GOODx's own code if cleanly possible.

What ZX does (read-only reference `~/workspace/zx-real/main.py`,
never copied, never run or imported): on match found
(`main.py:4924-4945`) the bot claims the match slot (deduped by
match_key `{group}_s{search_id}`), spawns `play_game` as a
background `asyncio.create_task` with its own UDP transport and
its own move/tick/ping tasks, appends it to `play_matches`,
removes itself from the team peers, leaves the team, closes the
lobby writer fast, sleeps 5 ms (`NEW_MATCH_DELAY = 0.005`),
breaks the wait loop and re-forms a new team immediately while
the match runs. The outer function gathers all `play_matches`
at the end. One process per bot/account; login once, auth
reused across matches. `MAX_CONCURRENT_MATCHES = 0` and
`MAX_TOTAL_MATCHES = 0` mean no gating, no caps, no pause.

What GOODx does: `squad_runner` (Hub/Termux process) runs a
sequential round loop — auth 4 accounts → spawn ONE `br_worker`
subprocess → read stdout until exit → classify exit → record
ONE glory delta → dwell → next round. Inside the worker,
`br_engine._run_one_squad` runs lobby TCP team formation
(`master_loop`/`slave_loop`), and on match assignment spawns
`play_game_idle` per account then **awaits all of them**
(`await asyncio.shield(asyncio.gather(*udp_tasks))`); only in
the `finally` block are the lobby `tcp_tasks` cancelled — lobby
TCPs stay open for the whole match by design. The worker's exit
code reports exactly ONE match outcome (0 finished / 76
unconfirmed); `squad_completion_result` + `LAST_SQUAD_OUTCOME`
are per-attempt.

Verdict: **concurrent stacking is NOT cleanly possible in the
current model.** No fake version was shipped. The exact
restructure GOODx would need:

- `br_engine.py` — detach the UDP task set per match (stop
  awaiting all of them in one gather), close the lobby TCPs at
  match start instead of in the `finally`, and loop match
  attempts concurrently with a per-match lifecycle tracker and
  per-match completion reporting (today completion is
  per-attempt, one outcome per worker run).
- `br_worker.py` — stay alive across multiple matches and
  report per-match outcomes on stdout as lines (today it exits
  with one code for one match), so the runner can learn a match
  ended without the worker dying.
- `squad_runner.py` — parse per-match completion lines
  mid-run, record overlapping glory deltas (today one delta per
  round, read before/after one match), and check the daily cap
  per match; the command channel and the 45 s search timeout
  both assume one live match and would need the same treatment.
- Server risk (UNPROVEN, only a phone test of restructured
  code can prove it): a second lobby TCP set / team formation
  for the same 4 UIDs while the first match is live — the
  server may reject the second formation (already in
  team/match) or dedupe/kick the sessions. ZX proves
  single-account stacking in its own engine, but GOODx's
  4-account coordinated team formation (team code,
  roster-first, leader/slave) while the same UIDs are already
  in a live match is unproven.
- Runner-level alternative also not clean: two concurrent
  `br_worker` subprocesses for one squad would both
  truncate-share `udp_logs_squad_<id>.txt` (opened with `'w'`),
  share one command file and one telemetry entry, need stdout
  multiplexing, and carry the same server risk.

Clean volume available TODAY without restructure: launch up to
3 squads (the 3-squad cap, 12 bots) — ~1200 glory per
match-round across squads at ~100/bot/match if all complete.
That is the volume lever until the restructure above is built
and phone-proven.

## Honest limits — read before enabling ZX MAX

- Glory per match IS now proven (~100/bot/match, phone
  2026-12-10 01:16), so volume multiplies real glory. What is
  NOT proven is whether a death-ended or 22 s-idle-ended match
  pays the same ~100 — the per-match deltas from Step 16
  (recorded for death ends too) will prove or kill it on the
  phone. If death-ended matches pay +0, the fast ends cost
  glory and ZX MAX should be run with death ends in mind.
- ZX MAX raises ban risk vs every other profile (10000
  matches/day, 0 s pause, death/22 s ends). The user ordered
  glory above all else; the risk is stated here and on the Hub
  checkbox, not hidden. The 2 h run cap and 3-squad cap are
  unchanged — they are the only brakes left.
- Death-ended matches count as PLAYED for the glory delta but
  NOT as finished: only exit 0 counts toward the daily limit,
  so a squad that dies a lot can record many deltas while its
  finished-match count stays low.
- 0 s pause is a true 0 s: no lobby dwell, no 1.2 s breather.
  The next round still re-opens lobby sessions and holds
  before team create inside the worker — the pause is gone,
  the login/team formation is not skipped.
- No fake glory, no local counter, no `verify=False`, no gateway
  login, no random per-login devices, no hardcoded secrets.
  Devices stay the stable per-account HONOR defaults.
  Concurrent stacking was NOT shipped (see verdict above).

## Tests

`tests/test_step20_zx_max.py` — 25 tests, all passing:

- Profile defaults/validation: disabled profile reports safe
  limits (300 s / 8), enabled reports 0 s / 10000; pause
  0–60 and cap 1000–100000 accepted, bad values fall back to
  0 / 10000.
- Precedence: MAX over ZX pace over fast mode (env and
  per-launch flag); the gate names the 10000 limit.
- Caps that never change: 2 h run cap, 3-squad cap,
  `daily_limit_reached` honours 10000.
- Dwell: 0 s under ZX MAX; 5 s / 60 s unchanged otherwise.
- Engine: ZX MAX death end (self cmd 107), 22 s idle timeout
  via `ZX_PACE_IDLE_SECONDS` / `fast_end_on`.
- Hub: 7-tuple validation (fast -3, pace -2, MAX -1),
  FastAPI request field, telemetry carries `zx_max`, both
  launch routes forward the flag and echo it, Hub HTML has
  the checkbox, launch JSON field, and rose badges (both
  render sites).
- Plumbing: `br_worker_env` sets `GOODX_ZX_MAX` / `GOODX_ZX_PACE`
  explicitly ("1"/"0"), never inherited blindly; the BR loop
  uses the helper.
- Death / idle ends classify as unconfirmed (or
  local-sessions-ended-unconfirmed with full evidence), never
  as a confirmed finish (exit 76, never counted as finished).

Full suite: run `.venv/bin/python -m pytest tests/ -q` from
the project dir (see parent report for the final count).

## Phone test (after push + pull)

1. Set `GOODX_ZX_MAX=1` in `.env`, or tick "ZX MAX" in the
   Hub launch form.
2. Run a squad for 10 minutes. The squad task log must show
   the `[Pace] ZX MAX ON — 0s, 10000/day...` line at start,
   and the squad card must show the rose "ZX MAX" badge.
3. Read `daily_reports/report-<today>.md` ("Glory per match")
   and the in-game THIS WEEK number before/after. Positive
   per-match deltas = ZX MAX pays; compare the matches/hour
   against a ZX-pace run — ZX MAX should cycle visibly faster
   (no dwell between rounds).
4. Grep the squad's `udp_logs_squad_<id>.txt` for
   `ZX MAX: self cmd107 (death) ends this bot's session` and
   `ZX MAX: 22s UDP silence` — those lines prove the ends
   fired. Check whether death-ended matches still show a
   positive delta in the daily report.
5. Optional volume check: launch 3 ZX MAX squads at once
   (12 bots) and watch the guild THIS WEEK total climb — the
   clean volume lever until concurrent stacking is restructured.
