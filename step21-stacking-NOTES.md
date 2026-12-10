# Step 21 — Concurrent Match Stacking (GOODX_ZX_STACK)

Date: 2026-12-10. Status: built + full suite green except the manifest
hash test (MANIFEST.json is regenerated at the parent's merge step —
see "What the parent still has to do"). NOT pushed. NOT phone-tested.

## The trick

ZX runs the next match while the current one still plays. GOODx now
has the same shape, rebuilt in its own code — no ZX code copied, no
ZX engine imported, no ZX file run.

While a squad's match is live, the runner starts the next round
(team formation + match) for the same 4 accounts WITHOUT waiting
for the current match to end. Flag: `GOODX_ZX_STACK=1`, off by
default, only meaningful with ZX MAX on (`GOODX_ZX_MAX=1`). Hub
checkbox "ZX STACK — next match while one is live" (amber) sends
`zx_stack` with the launch; the badge `ZX STACK` shows on squad
cards. Termux: set both env vars before launching.

## The stacking shape (what changed)

`br_engine.py` — the one-attempt flow was split so a second attempt
can form while the first match runs:

- `_prepare_squad_attempt(...)` — the pre-match half of the old
  `_run_one_squad`, unchanged in behaviour: login → team → wait
  assignments (180s) → validate → build UDP startup packets.
  Returns a `SquadAttemptHandle` (`ok` / `failure_reason`:
  `empty`, `login`, `br_rank_loading`, `lifecycle`, `team`,
  `assignment`, `validation`, `error`). Guarantee: on EVERY exit
  (ok handle, not-ok handle, raised exception) no lobby loop is
  left live — the startup-packet loop aborts on error before
  re-raising. The old inline code's prints and refusal rules are
  identical.
- `_start_match_attempt(handle, match_id)` — spawns one attempt's
  UDP sessions (`play_game_idle` per account) as background tasks
  and wraps them in a `StackedMatch` tracker (its own squad_done,
  lifecycle, deadline, reasons). Nobody awaits them here.
- `_close_attempt_lobby(handle)` — closes one attempt's lobby TCPs
  (ZX closes the lobby writer at match start; the server closes
  them anyway). Stacked mode calls this right after the match
  starts, so the next attempt can open fresh lobby TCPs for the
  same accounts. Sequential mode never calls it — the lobby TCPs
  still close in the finally after the match, exactly as before.
  Idempotent (start + cleanup is harmless).
- `_classify_match_attempt(live_match, session_results)` — the old
  inline outcome logic, per match: exceptions in any session →
  `unconfirmed` / False; else `squad_completion_result` over the
  attempt's OWN reasons/evidence. Sets `LAST_SQUAD_OUTCOME` on the
  classified path only — the exception branch leaves it untouched,
  as the old code did — so the sequential worker's exit code is
  unchanged.
- `_cleanup_attempt(handle, live_match)` — the old finally block
  (cancel remaining live UDP sessions once, then close lobby TCPs),
  shared by both paths.
- `_run_one_squad(...)` is now a thin wrapper over those helpers:
  prepare → start → shield-gather → classify → cleanup. Behaviour
  identical for sequential runs (the existing suite covers it).
- `run_stacked_squad(...)` — the stacked loop. Per attempt: emit
  `[STACK-ATTEMPT]`, prepare, start, close the lobby, emit
  `[STACK-MATCH-START]`, then immediately (5ms breather, ZX's
  `NEW_MATCH_DELAY`) form the next attempt. `max_live` caps
  concurrent live matches (default 2; values outside 1..10 clamp
  to 2). A monitor reaps finished matches (`_reap_stacked_matches`
  → `_finish_stacked_match`: gather, classify, close the match's
  deadline, emit `[STACK-MATCH-END]`) and aborts deadline-expired
  ones (`_abort_stacked_match`, outcome `unconfirmed`, reason
  `deadline-expired`). On stop, live matches are aborted and
  reported as `unconfirmed` / `aborted` — a match cut short is
  never reported as finished.
- `on_event` (default `_emit_stack_event`, one `[STACK-...]` stdout
  line per event) and `prepare_fn` / `start_fn` are test seams;
  production callers never pass them.

`br_worker.py` — payload `"stacked": true` runs `run_stacked_squad`
instead of `run_one_squad`, so the worker stays alive across
matches and reports per-match outcomes on stdout. SIGTERM/SIGINT
(the runner's stop) sets the engine's stop event via the loop's
signal handler instead of killing the process outright, so live
matches are aborted cleanly and reported before exit. Pace flags
are NOT passed here: `play_game_idle` resolves None from the env
the runner built, exactly as the sequential path does.

`squad_runner.py` — the stacked pipeline:

- `parse_stack_line(line)` — pure parser for `[STACK-...]` lines
  → event dict (`attempt`, `attempt_failed`, `match_start`,
  `match_end`, `rejected`, `fallback`) or None. The
  `attempt_failed` check comes before `attempt` (prefix overlap).
- `_auth_one_account(...)` — module-level twin of the sequential
  loop's `_auth_one` (two-attempt login, 1s stagger, failure reason
  by UID) for the stacked pipeline.
- `_run_stacked_br_pipeline(...)` — one long-lived stacked worker
  per auth window (2400s TTL, same as the sequential cache). Auth
  windows: full 4/4 auth → spawn; short auth → backoff ladder
  (1.2 → 5 → 15 → 30 → 60s) for login-shaped failures, ban
  replacement (same 10-round threshold, same 10-replacement cap as
  the sequential loop). No member-drop grace and no 3/4 relogin:
  a stacked worker holds live matches, so re-authing mid-window
  would re-form a second team under it.
- Per `[STACK-MATCH-END]`: one `_record_match_glory` (finished +
  unconfirmed only — a failed worker exit records nothing). The
  `before` chains from the last recorded match's `after`, so the
  running total is shared and overlapping matches never
  double-count. A match whose worker is terminated mid-match gets
  no delta — its glory, if any, lands in the next recorded
  match's delta (its `before` is still the last known total).
- Daily cap: `_stacked_cap_reached(...)` (never-raising wrapper
  over `safe_mode.daily_limit_reached`) is checked at the top of
  every window AND once per finished match. On cap, live matches
  finish naturally first, then the run stops.
- Search timeout (45s): the clock runs ONLY while no match is live.
  A forming attempt that stalls while a match is live is left to
  the engine's own 180s assignment timeout — the runner NEVER
  kills a worker while a match is live. A stuck forming attempt is
  logged once (`[Stack] Attempt mN still forming ...`).
- Anti-spin: 3 worker lifetimes in a row without any match
  starting stop the run as failed (covers search timeouts, 3
  failed formations, and window expiries with nothing live).
- The command channel (Step 6, `gojo_commands` files per squad
  number) needs no change: the engine polls it from its homer
  loop, and commands fan out in-process via `_CMD_FANOUT`, so
  they reach all live matches in one worker naturally.
- `execute_squad_pipeline(..., zx_stack=None)` — resolves the
  flag once at launch via `safe_mode.zx_stack_active(zx_stack,
  _zx_max)`; when on, STEP 1/1.5/2 run as usual and then
  `_run_stacked_br_pipeline` runs INSTEAD of the sequential STEP 3
  loop. Telemetry gains `zx_stack`, `stack_fallback`,
  `live_matches`, `stacked_matches` (the Hub badge reads
  `zx_stack`; the snapshot already copies all running_tasks keys
  except `proc`).

`safe_mode.py` — `GOODX_ZX_STACK` env, `zx_stack_enabled()`,
`zx_stack_active(zx_stack, zx_max)`: True only when stacking is on
AND ZX MAX is on. Stacking without MAX is off, never half-on.

`web_flask.py` / `web_server.py` — `_validate_launch_request` is
now an 8-tuple (…, `zx_max`, `zx_stack`); the launch routes pass
`zx_stack` to the pipeline and echo the resolved value
(`zx_stack_active`, i.e. False without MAX) in the response.

`static/index.html` — ZX STACK checkbox (amber), `zx_stack` in the
launch payload, `ZX STACK` badges on both squad-card sites.

## Fallback (required behaviour)

If a second team formation fails at the team / assignment /
validation stage (or errors) WHILE a match is live, the server is
rejecting the stacked attempt (already in team/match) or deduping
the sessions:

- the engine emits `[STACK-REJECTED] <reason> — second team
  formation failed while N match(es) live`, then
  `[STACK-FALLBACK] sequential — stacking disabled for this run`;
- stacking is disabled for the rest of the run (`stack_disabled`
  latch); the worker finishes the live matches one at a time and
  only starts the next attempt after the live ones end;
- the runner logs it plainly (`[Stack] Server rejected the second
  team formation (...) while a match was live — stacking off for
  this run, finishing live matches one at a time (sequential
  fallback).`) and flips the telemetry `stack_fallback` flag.

One rejected attempt never burns tokens (no match started) and
never spins the loop: 3 consecutive failed attempts stop the
worker, and 3 worker lifetimes without a match stop the run.
A failure with NOTHING live is not a rejection (no fallback, no
`[STACK-REJECTED]`) — it is an ordinary failed formation, backed
off and retried.

## Tests

`tests/test_step21_stacking.py` — 20 tests, all passing (fake
prepare/start functions only; no live network, no real accounts):

- flag: off by default, needs ZX MAX, per-launch False wins.
- parser: every `[STACK-...]` shape, non-stack lines ignored,
  emit → parse round-trip, `ATTEMPT-FAILED` vs `ATTEMPT` prefix.
- engine: second formation starts while the first match is live
  (match_start m2 before match_end m1, both confirmed); rejection
  falls back to sequential (no start before the live match's end
  after the fallback); 3 consecutive failures stop the worker
  (prepare called exactly 3 times); stop aborts live matches as
  unconfirmed/aborted; `max_live` clamps to 2; classify outcomes
  (`confirmed_103` / `unconfirmed`) and `LAST_SQUAD_OUTCOME`.
- runner: worker env carries `GOODX_ZX_STACK`; per-match cap check
  honours the MAX cap (10000) and never raises; flag off means
  sequential (stacked branch gated on `_zx_stack`).
- web/Hub: 8-tuple validation (Flask + FastAPI), launch passes
  `zx_stack` to the pipeline and echoes the resolved value
  (False without MAX), Hub checkbox + badge present.

Older-step tests updated for the 8-tuple (their assertions named
the old positions): `test_step16_fast_cycle.py`,
`test_step19_zx_pace.py`, `test_step20_zx_max.py` — tuple indices
and fake-pipeline signatures only, no behaviour change.

Full suite: **678 passed, 1 failed** — the single failure is
`test_manifest_lists_current_tree_without_secrets`, which fails
only because MANIFEST.json is stale (10 edited files' hashes +
2 new files not listed). That file is regenerated at the parent's
merge step (`regen_manifest.py`); it was deliberately not touched
here.

## Honest limits (what this does NOT prove)

- NOT phone-tested. The stacking shape is built and unit-tested
  with fakes; whether the Garena server accepts a second team
  formation while a match is live is UNPROVEN until a phone run.
  The fallback exists precisely because the server may reject it
  — the first phone run may well land in sequential fallback, and
  that is a correct outcome, not a failure.
- The server-kick/dedupe risk from the Step 20 notes is still
  open: if the server kicks BOTH sessions (not just the second
  formation), the live match could die too. The engine reports
  whatever happens (the live match's sessions end → its outcome
  is classified from its own reasons), but nothing here can
  prevent a server-side kick.
- The worker holds ONE auth payload for its whole life. After the
  40-min token window it is restarted when no match is live; a
  stale-token formation failure after the window is a normal
  failed attempt (3 in a row stop the worker; the runner respawns
  with fresh auth). A worker that lives a long time with back-to-
  back matches may therefore hit formation failures near the
  window edge — the run recovers, but the first phone test should
  watch for it.
- No member-drop grace and no 3/4 relogin in the stacked pipeline
  (deliberate — see above). A bot that drops mid-window waits for
  the next auth window / worker respawn instead of being relogged
  immediately.
- Presence: still no presence packet. The stacking shape assumes
  the server closes lobby TCPs at match start (the Step 20 notes'
  leading hypothesis, consistent with ZX closing its lobby
  writer). If the server instead keeps the lobby TCPs and the
  second formation collides with them, the fallback will trigger
  — again, a correct outcome, not a failure.
- Glory is still the honest live server read + one delta per match
  end. Nothing here counts a match from a terminal line, and an
  aborted / unconfirmed match is never a finish. The first phone
  run must compare the in-game THIS WEEK number before/after,
  exactly as the Step 20 glory proof did.

## Phone-test steps (after push/pull)

1. On the phone, set `GOODX_ZX_STACK=1` and `GOODX_ZX_MAX=1`
   (or tick ZX MAX + ZX STACK in the Hub) and launch ONE squad.
2. Watch 10 minutes. Expect in the log:
   - `[Stack] Concurrent stacking ON — while a match is live, ...`
   - `[STACK-MATCH-START] m1 (1 live)` then `[STACK-MATCH-START]
     m2 (2 live)` BEFORE `[STACK-MATCH-END] m1` — the overlap is
     the proof stacking is live.
   - One `[Stack] ...` glory-delta line per `[STACK-MATCH-END]`.
3. Check the fallback path deliberately: if you see
   `[STACK-REJECTED] ...` + `[STACK-FALLBACK] sequential`, stacking
   is off for that run and matches continue one at a time — note
   the reason (`team` / `assignment` / `validation` / `error`) and
   report it; do NOT re-enable stacking by hand mid-run.
4. Compare the in-game THIS WEEK glory before vs after (screenshot
   both). Stacking only counts if the server number moved by
   roughly the sum of the per-match deltas.
5. Watch for the window edge (~40 min): if formations start
   failing after a long run, note whether the runner respawned
   with fresh auth and recovered.
6. Stop the squad from the Hub once and confirm the run ends
   cleanly (live matches reported `unconfirmed`/`aborted`, no
   zombie worker).

## What the parent still has to do

- Regenerate MANIFEST.json (`regen_manifest.py`) — the suite's
  single failing test until then — and merge README.md
  (Step 21 section, flag, Hub checkbox).
- Push ONLY on the user's word, then verify the GitHub head and
  update the sync record, as usual. Do NOT push from this build
  step.

## Fix — phone-found NameError (2026-12-10 23:42)

First phone run after the env fix (23:41, 4 fresh bots,
likes 4/4 OK, joins HTTP 400) died before any match:

```
File ".../squad_runner.py", line 1644, in execute_squad_pipeline
    await _run_stacked_br_pipeline(...)
File ".../squad_runner.py", line 1044, in _run_stacked_br_pipeline
    _worker_env = br_worker_env(_zx_pace, _zx_max, True)
NameError: name '_zx_pace' is not defined.
```

Cause: the spawn line used `execute_squad_pipeline`'s locals
(`_zx_pace`/`_zx_max`) instead of this function's own parameters
(`zx_pace`/`zx_max`). One-line fix: `br_worker_env(zx_pace,
zx_max, True)`. Pyflakes over the whole project confirmed these
were the ONLY undefined names anywhere (the rest is unused-import
noise). Regression test
`test_stacked_pipeline_spawns_worker_with_resolved_env` drives the
real pipeline with a fake worker that exits at once and asserts
the spawn env has `GOODX_ZX_MAX=1` / `GOODX_ZX_STACK=1` — it
FAILS with the bug put back in (revert-checked) and passes with
the fix. Full suite after fix: 680 passed. The failed run
refunded its 1 Point. The red `[Gen] MajorLogin ... could not be
decoded` lines during generation are non-fatal — all 4 accounts
were still created.
