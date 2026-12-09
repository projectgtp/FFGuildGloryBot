# Step 19 — GOODx+ZX pace profile (2026-12-09)

GOODx + ZX: ZX's SPEED with GOODx's HONESTY. Opt-in via
`GOODX_ZX_PACE=1` (off by default; safe mode stays the default) or
the Hub "ZX pace" checkbox. Built locally, NOT pushed.

## What changed per file

- `safe_mode.py` — ZX-pace profile, mirroring Step 16's fast
  profile: `GOODX_ZX_PACE=1` sets pause 5 s
  (`GOODX_ZX_PACE_PAUSE_S`, validated 0–60, bad values fall back
  to 5 s with one log line) and daily cap 240
  (`GOODX_ZX_PACE_DAILY_CAP`, validated 24–1000, bad values fall
  back to 240 with one log line). New: `zx_pace_profile()`,
  `zx_pace_enabled()`, `_resolve_zx_pace()`. `effective_daily_cap`,
  `effective_pause_seconds`, `can_start`, `daily_limit_reached`
  all take `zx_pace=None`; ZX pace wins over fast mode when both
  are on. The 2-hour run cap and 3-active-squad cap NEVER change.
- `br_lifecycle_config.py` — `ZX_PACE_IDLE_TIMEOUT_SECONDS = 22.0`.
- `br_end_watch.py` — `ZX_PACE_IDLE_SECONDS` alias for the engine.
  The Step 17 `idle22s` diagnostic marker is unchanged (it fires
  in normal mode as before, and in ZX pace too).
- `br_engine.py` — `run_one_squad` / `_run_one_squad` /
  `play_game_idle` take `zx_pace=None` (None reads
  `GOODX_ZX_PACE` from the env via a lazy safe_mode import).
  In ZX pace: `BrEndWatch` gets `idle_seconds=22.0`, so 22 s of
  UDP silence ends the session with the same `'udp_inactive'`
  reason as today (no new reason string, no counting change);
  a self cmd 107 (death) ends THAT bot's session with the
  existing `LOCAL_SQUAD_DEATH_REASON` (`local_squad_death_107`).
  Normal mode is untouched (death still waits for revive /
  match end, idle stays 150 s). New pure helper
  `zx_pace_death_end_reason()` holds the decision.
- `squad_runner.py` — `execute_squad_pipeline` takes
  `zx_pace=None`, resolves it once at launch (explicit flag wins,
  else env), stores it on telemetry (`"zx_pace"`), and logs one
  line at squad start when ZX pace is on (pace, pause, cap).
  `post_match_dwell_seconds` and `_run_cs_pipeline` take
  `zx_pace`; the BR loop's `daily_limit_reached` and dwell calls
  pass it. The br_worker subprocess gets `GOODX_ZX_PACE="1"` /
  `"0"` in its env (always set explicitly, never inherited
  blindly), so the engine inside the child matches the squad's
  resolved profile. The glory-before/after recording already
  runs for `finished` AND `unconfirmed` outcomes, so a death
  end (exit 76, unconfirmed) records its delta — verified by
  test, no wiring change needed.
- `web_flask.py` / `web_server.py` — `_validate_launch_request`
  returns a 6-tuple (zx_pace last); both launch routes pass it
  to `can_start` and `execute_squad_pipeline`, echo the
  effective value back, and include `"zx_pace"` in task
  telemetry (both telemetry blocks in web_server.py).
  FastAPI `LaunchSquadRequest` gains `zx_pace: Optional[bool]`.
- `static/index.html` — "ZX pace" checkbox next to "Fast mode",
  `zx_pace` in the launch JSON, "ZX pace" badge (fuchsia) on
  squad cards in both places the "Fast mode" badge renders.
- `tests/test_step19_zx_pace.py` — 52 tests (see below).
- `tests/test_step16_fast_cycle.py` — updated to the new
  6-value launch tuple (fast_mode is now index -2, zx_pace -1)
  and the new pipeline/gate signatures; no behaviour change.

## The pace values

| | Safe | Fast (Step 16) | ZX pace (Step 19) |
|---|---|---|---|
| Pause between matches | 300 s | 60 s | 5 s |
| Matches / day | 8 | 24 | 240 |
| Run-length cap | 2 h | 2 h | 2 h |
| Active squads cap | 3 | 3 | 3 |
| Death ends bot session | No | No | Yes |
| UDP idle timeout | 150 s | 150 s | 22 s |

## Honest limits — read before enabling ZX pace

- Short-match glory is STILL UNPROVEN. ZX pace cycles faster,
  but whether a seconds-long or death-ended match earns real
  server glory is not proven — the per-match deltas from Step 16
  (recorded for death ends too) will prove or kill it on the
  phone. If deltas stay +0, fast cycling does not pay and ZX's
  in-game 8550 came from runtime volume, not speed.
- ZX pace raises ban risk vs safe mode (240 matches/day, 5 s
  pause, death/22 s ends). The user ordered ZX pace anyway; the
  risk is stated here and on the Hub checkbox, not hidden.
- Death-ended matches count as PLAYED for the glory delta but
  NOT as finished: only exit 0 counts toward the daily limit,
  so a squad that dies a lot can record many deltas while its
  finished-match count stays low.
- 22 s idle and death ends are taken from the real ZX engine
  (`~/workspace/zx-real/main.py`); the 5 s pause is our own
  choice (ZX re-searches in ~5 ms — we keep 5 s so the lobby
  dwell and the pause stay honest). No caps were removed: 240/day
  is a cap, not unlimited. Concurrent match stacking and
  no-pause re-search were NOT taken.
- No fake glory, no local counter, no `verify=False`, no gateway
  login, no random per-login devices, no hardcoded secrets.
  Devices stay the stable per-account HONOR defaults.

## Phone test (after push + pull)

1. Set `GOODX_ZX_PACE=1` in `.env`, or tick "ZX pace" in the
   Hub launch form.
2. Run a squad for 10 minutes.
3. Read `daily_reports/report-2026-12-09.md` ("Glory per
   match") and the in-game THIS WEEK number before/after.
   Positive per-match deltas = ZX pace pays; deltas +0 with
   matches completing = short matches don't pay, ZX pace
   disproven on the user's own scoreboard.
4. Grep the squad's `udp_logs_squad_<id>.txt` for
   `ZX pace: self cmd107 (death) ends this bot's session` and
   `ZX pace: 22s UDP silence` — those lines prove the ends
   fired. The squad task log must show the `[Pace] ZX pace ON`
   line at start with pause 5 s and cap 240.
