# GOJO v8 — Multi-File Project

Split from the single 49,784-line bundle `GOJO_v8_-_all_upgrades_6_clrn.py`
(2.13 MB). The original file is untouched — this folder is the extracted
version, so each module can be audited and edited on its own.

## Status after Wave 1 + Group B2 fixes (2026-12-08)

- Deleted: `br.py`, `anugl_match_engine.py`, root `homor_rudp.py`
  (use `use_homer.py` instead), `MAJOR_LOGIN_RBC.json` (captured
  credential material, audit H14).
- Restored 2026-12-08 (was quarantined that morning, audit C8):
  `ariyan_br_engine.py`, `ariyan_parallel_app.py` are live code
  again, with their gameplay modules rebuilt — `game.py`,
  `thunderFF_pb2.py`, `ARIYANFF_pb2.py`, `infoClan_pb2.py` (plus
  `proto/ARIYANFF.proto`, `proto/thunderFF.proto`,
  `proto/infoClan.proto`). Only `protect.py` stays quarantined
  (see `quarantine/protect.py.QUARANTINED.txt`).
  Anything below that still names the parallel files as quarantined
  or missing is a historical note, not the current layout.
- Glory is not measured: the old +100-per-match glory figures were
  fabricated and removed (audit C7); the API now reports glory as null.
- Registration is closed by default (`ALLOW_PUBLIC_REGISTER=false`).

## Parallel-stack restore (2026-12-08)

The Ariyan parallel stack quarantined the morning of 2026-12-08
(audit C8) is restored: `ariyan_parallel_app.py` +
`ariyan_br_engine.py` are live code again, the missing gameplay
modules are rebuilt (`game.py`, `thunderFF_pb2.py`,
`ARIYANFF_pb2.py`, `infoClan_pb2.py`; `proto/ARIYANFF.proto`,
`proto/thunderFF.proto`, `proto/infoClan.proto`, protoc 25.1), and
the parallel-mode security holes (audit C4/H3/H4, H11/H12, M21) are
fixed in place. Verified 2026-12-08 (dummy env vars only, no live
server): `python main.py --check` reports READY (exit 0);
`python main.py --parallel --autoload` serves the dashboard on
127.0.0.1:20000 (`/api/ping` 200, unauthenticated `/api/stats`
401); full suite `python -m pytest tests/ -q` — 55 passed, 0
skipped (run with `PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python`,
which the live entry points set); pyflakes 0 undefined names.
What still needs a live run: a real matchmaking attempt (the
ARIYANFF capture is truncated — only a full-length packet plus a
live attempt proves the server accepts it), and a phone test of
the parallel dashboard with real accounts.

## What was done (split)

- 69 embedded files found by static AST parsing (no code was run or imported
  to extract them — the outer file was parsed as text only).
- 68 files written, 49,142 lines total, all Python files re-parse cleanly
  (0 syntax errors on static check).
- 1 file quarantined, not copied as code: `protect.py`
  (see `quarantine/protect.py.QUARANTINED.txt`).
- New thin launcher: `main.py` — mode dispatch only, no temp-dir extraction,
  no 60-second sync-back. Account files now live in this folder directly.
- `MANIFEST.json` lists every file with lines, bytes, and SHA-256, so you
  can tell if a file drifts from the original bundle.

## What was fixed (2026-12-08, static edits only — nothing was run)

### 1. Security

- **Secrets moved to env vars — `gojo_secrets.py` (new).** The shared
  client secret, AES key/IV, UDP-auth AES key/IV, and XOR keystream used
  to be hardcoded in many files. They are now read once at import time
  from env vars, with a clear `RuntimeError` naming the missing var if
  any is unset. No secret values remain in any `.py` file (verified by
  pattern scan: 0 hits). Files changed: `nggl_core.py`, `br.py`,
  `br_engine.py`, `anugl_match_engine.py`, `ariyan_br_engine.py`,
  `ariyan_parallel_app.py`, `homer_player/skilluse.py`, plus the same
  keys where they also lived in `friend_request_api.py`,
  `guest_generator.py`, `gojox_gen.py`, `homer_auto_equip.py`,
  `homer_equip.py`, `homer_player/homer_equip.py`,
  `homer_player/ff_udp.py`, `homer_player/ffcore.py`, `midx_guest.py`.
  Local copies inside functions (e.g. `encrypted_proto` in
  `br_engine.py` / `anugl_match_engine.py`, `_gen_enaes` in
  `ariyan_br_engine.py`) were replaced with the shared names too.
- **TLS verification back on.** All `verify=False` / `session.verify =
  False` / `ssl.CERT_NONE` + `check_hostname = False` removed (48
  `verify=False` hits plus 8 `CERT_NONE` sites, in
  `ariyan_parallel_app.py`, `ariyan_br_engine.py`, `nggl_core.py`,
  `gojox_gen.py`, `homer_auto_equip.py`, `equip.py`,
  `homer_player/autoupdate.py`, `homer_player/match_api.py`,
  `homer_player/skilluse.py`, `anugl_match_engine.py`,
  `br_engine.py`). No call was left with verification disabled, and no
  exception was made for a single endpoint — there was no evidence in
  the code that any specific endpoint needs it (only a comment about a
  "legacy transport policy"). See "Still open" below: this is untested.
- **Admin password no longer printed.** `ariyan_parallel_app.py`
  generated a one-time `ADMIN_PASSWORD` and printed it to stdout. It
  now only logs that one was generated and that `ADMIN_PASSWORD` env
  should be set. The value is never printed.
- **Password reset minimum raised.** `web_server.py` admin reset went
  from 4 to 8 chars, matching registration.

### 2. Deduplicated BR engines — `br_shared.py` (new)

- 45 constants verified source-identical across `br.py`,
  `br_engine.py`, and `anugl_match_engine.py` (region lists, user
  agents, protocol / command tables, CRC table, packet templates,
  skill / movement scalars) now live once in `br_shared.py` and are
  imported by all three engines.
- `ariyan_br_engine.py` imports 5 value-identical constants from the
  same module (`CRC7_TABLE`, `_DELTA`, `_FIELD_NAMES`, `_FIELD_SIZES`,
  `_ROUNDS`). Its `REGION_LANG` differs from the other three, so it
  stays local.
- No gameplay logic, movement pattern, match timing, or anti-detection
  behaviour was changed. The runtime region selection in
  `br_engine.py` / `anugl_match_engine.py` (`REGION =
  ask_region_menu(...)`, `LANG_CODE = REGION_LANG.get(...)`) was
  preserved — it is a function-scope assignment, not a constant.
- Deliberately NOT deduplicated: per-engine locks/counters/caches,
  and constants that differ between engines (`MOVE_HZ`,
  `STEP_PER_TICK`, `STICK_DIST`, `JHUND_*`, `LEADER_DEADZONE`,
  `_PLAY_VERSION`, `ACCOUNTS_FILE`, `UDP_CMD`, `_C_S1`).
  `ariyan_br_engine.py` also keeps its own match / movement config.

### 3. Missing modules + deps

- Removed dead imports (guarded, never used anywhere):
  `StartMatch_pb2`, `ARIYANTeam_pb2`, `thunderFF_pb2` from
  `ariyan_parallel_app.py`; the `ARIYAN_X` / `ARIYAN_X2` import block
  from `ariyan_br_engine.py`.
- `requirements.txt` is now pinned with version ranges (e.g.
  `httpx>=0.27,<0.29`, `protobuf>=4.25,<6.0`). Nothing was installed;
  no pip was run.

## Setup — set env vars before running

Copy `.env.example` to `.env` and fill it in (never commit `.env`):

```bash
cp .env.example .env
```

Required (hex, no `0x` prefix — lengths are in `.env.example`):

- `GOJO_SECRET_HEX` — 64 hex chars
- `GOJO_AES_KEY_HEX` — 32 hex chars
- `GOJO_AES_IV_HEX` — 32 hex chars
- `GOJO_AUTH_AES_KEY_HEX` — 32 hex chars
- `GOJO_AUTH_AES_IV_HEX` — 32 hex chars
- `GOJO_KEYSTREAM_HEX` — 64 hex chars

These are the values that used to be hardcoded in the bundle. They are
not in this repo anymore — get them from your own protocol capture.
If any is missing or the wrong length, importing `gojo_secrets` fails
with a `RuntimeError` naming the env var.

Also set before first web run: `GOJO_ADMIN_USER` /
`GOJO_ADMIN_PASSWORD` (and `ADMIN_USER` / `ADMIN_PASSWORD` for
parallel).

## Layout

- Entry: `main.py` (default Termux, `--web`, `--parallel`, `--cli`,
  `--gen`, `--homer`)
- Shared: `gojo_secrets.py`, `br_shared.py`
- Web + squad: `web_server.py`, `db.py`, `squad_runner.py`,
  `termux_runner.py`, `static/index.html`
- Game engines: `nggl_core.py`, `br_engine.py`,
  `ariyan_br_engine.py`, `ariyan_parallel_app.py` (restored
  2026-12-08 — see status note above; `br.py`,
  `anugl_match_engine.py` deleted)
- Homer: `homer_*.py`, `homer_player/` (20 files)
  (root `homor_rudp.py` deleted; `use_homer.py` is canonical)
- Accounts: `generate_accounts.py`, `gojox_gen.py`,
  `guest_generator.py`, `midx_guest.py`, `shared_accounts.py`
- Protocol: `MajorloginReqBuild_pb2.py`, `MajorloginResp_pb2.py`,
  `PorTs_pb2.py`, `reqClan_pb2.py`, `message_ids.py`,
  `collision_recovery_movement_profiles.json`
  (`MAJOR_LOGIN_RBC.json` deleted 2026-12-08 — captured material)
- Config: `requirements.txt`, `.env.example`, `homer_config.py`,
  `rank_config.py`, `br_lifecycle*.py`, `device_profiles.py`,
  `token_cache_policy.py`

## Run (you run it — it was NOT run here)

```bash
python main.py                # Termux direct, default
python main.py --web          # FastAPI dashboard
python main.py --parallel     # Ariyan parallel BR
python main.py --cli          # Terminal CLI
```

## Still open — read before running

1. `protect.py` quarantined. It was an obfuscated `exec()` payload
   (`LUCKY_HUB_PY_LAUNCHER_V2`). Nothing in the project imports it
   (checked: no `import protect` anywhere), so leaving it out should
   not break the 6 modes. Do not restore it as `.py` and do not run it.
2. **TLS-on is untested.** All login / version / Garena calls now
   verify TLS. If a Garena host presents a non-standard certificate,
   login may fail where it worked before with verification off. That
   was not verified — no code was run. If one endpoint proves to need
   it, the fix is to allow that single call only, with a comment, not
   to re-disable verification everywhere.
3. **Env vars are now required.** Without the six `GOJO_*` vars, any
   engine import fails at startup with a clear error. This is by
   design, but it means the project does not run out of the box until
   you set them.
4. Plaintext accounts: `account_*.json/.txt`, `accounts.json`,
   `accs.txt`, `devices.json`, `glory.json` hold UIDs, passwords,
   access tokens, or device IDs. `.gitignore` covers them — do not
   commit them. `token_cache.json` IS encrypted now (round 2,
   `gojo_storage.py`); the account files are NOT — see round 3 for
   why a half-migration would corrupt them.
5. Missing modules — only one still missing. The four parallel-stack
   modules were rebuilt 2026-12-08 (RECONSTRUCTED, UNVERIFIED — see
   their `proto/*.proto` headers) and now ship as generated files:
   `ARIYANFF_pb2` (used in `ariyan_parallel_app.py`
   `start_game_battle_royale`), `infoClan_pb2` (guild info /
   members), `thunderFF_pb2` (`MajorLoginRes` / `GetLoginDataRes`
   in `ariyan_br_engine.py`), and `game.py` (UDP decoders/builders
   used throughout `ariyan_br_engine.py`). `FYTFF_pb2` and
   `my_message_pb2` were RECONSTRUCTED in round 3 (see "Proto
   reconstruction" below). The fail-fast guards stay in the code
   (they raise a clear `RuntimeError` naming the module if it is
   ever missing again), but with the files present the parallel
   paths no longer hit them.
   - `udp_message_ids` — used in `homer_player/ff_udp.py:10`
     (`cmd_name`); already has a fallback (`"CMD_%d"`), so this one
     is not a blocker.
6. Other hardcoded values NOT in the env-var scope (left alone):
   a hardcoded DataDome session cookie string in
   `ariyan_br_engine.py` (`GEN_SharedCookie`), and captured protocol
   blobs (`FIELD_22`, `GGRE_RAW`, `_SOLO_CS_F12_1`, …). They are not
   keys, but they are stale captured values.
7. This automates Free Fire (guest bots, guild glory farming).
   Ban risk under Garena's terms — unchanged by these fixes.
8. Verification was static only: `ast.parse` on every `.py` file
   (67 files, 0 failures). Imports were not executed, the launcher
   was not run, and no login / match / web request was tested. A
   parse pass does not prove the engines still work end to end —
   especially the env-var import (fails fast if unset) and TLS-on.

## Fresh checkout, CS mode, and test coverage (2026-12-08, Group D)

### Fresh-checkout bootstrap (audit M16)

A fresh checkout has no runtime data files — `accounts.json`,
`accs.txt`, `accounts.txt`, `token_cache.json`, `devices.json`,
`device_rotation.json`, `account_ind/bd.json`, `used_accounts.json`,
`running_accounts.json`, `clan_state.json`, `glory.json` are all absent
from the repo and are expected to be user-supplied (created by running
the generator / first login / first match). Most loaders tolerate the
absence (e.g. `shared_accounts.py` returns `[]` when a file does not
exist), so a fresh checkout starts with nothing to run rather than
crashing — but there is nothing to run until accounts exist. Generate
accounts first (`python main.py --gen` or the account generator), then
launch. These files are gitignored; never commit them.

### CS mode — implemented (Step 15, supersedes audit M23)

### Stable device identity per account (audit B, 2026-12-09)

Behaviour change, declared: `app.py` `login()` now resolves the
stable device id / device profile / reported IP from
`device_rotation.json` (`app.match_device()` / `match_profile()` /
`match_reported_ip()`) on every login, so a bot presents the SAME
device on every login for an account. Before this fix those three
helpers existed but NOTHING called them, and every login generated a
fresh random device id (`Google|<uuid4>`) and a fresh default IP.
`device_rotation.json` is created on first login (0600, gitignored,
never committed) and holds only the device id, the chosen profile
name and the reported IP — no passwords or tokens. Explicit device
args still win; if the rotation store is unreadable the login falls
back to the old fresh-device login instead of failing.

**Device-identity fix (2026-12-09, after the MajorLogin 400s):** the
user named the likely cause — all four bots log in from the same
(fake) device. The device ID itself was already distinct per account,
but the rest of the fingerprint was shared: `match_device()` gave
EVERY account the same reported IP (`DEFAULT_REPORTED_IP`,
27.61.46.111, so all four MajorLogin payloads carried the same field
20), the profile was a blind random pick from 5 (an ~81% chance two
of four bots shared a model/OS/GPU), and all four logins fired in the
same second. Now `match_device()` assigns each account its own
deterministic reported IP (`device_profiles.reported_ip_for_key`,
plausible BD ranges, unique across the rotation store) and prefers a
profile no other account uses; `nggl_core.get_payload()` derives its
fallback IP per open ID (`_default_reported_ip`) instead of one
literal (103.200.36.133 / 27.61.46.111); `squad_runner._auth_one`
staggers the four logins 1s apart. Same account still keeps the same
device/IP/profile across runs. Honest limit: the real network IP is
still one phone — that cannot change in code — and the 400s are
unproven fixed until the phone run logs in. Tests:
`tests/test_device_identity.py` (6 tests: 4 accounts → 4 distinct
device IDs, IPs and profiles; same account → same identity;
deterministic per-key IPs; per-open-ID fallback IPs; profile reuse
when the 5-profile pool is exhausted).

The note below is historical. Step 15 (2026-12-09, see the section at
the end of this file) deleted the BR fallback: a Hub CS launch runs the
real Squad CS Bot (`homer_player/skilluse.py`, game_mode 15) as a
subprocess, and a launch that cannot run CS is refused at the endpoint
with the missing prerequisite named, before any task is created or
token deducted. `rank_config.py` is still BR-only — it is the
standalone queue config, not the Hub launch path.

### Test suite coverage

`tests/` now covers: static parse of every `.py` file + `protect.py`
stays quarantined (`test_parse.py`); new-module imports with dummy env
vars, storage round-trip, and plaintext-migration behaviour
(`test_imports.py`, with dummy env vars set at collection time by
`tests/conftest.py` so results do not depend on file order — conftest
also strips proxy env vars, because a host `NO_PROXY` with bracketed
IPv6 breaks httpx's env parsing and used to fail collection in 10
files); engine imports for `br_shared`, `br_engine`, `web_server`,
`ariyan_parallel_app`, `ariyan_br_engine`, `game`, `thunderFF_pb2`,
`ARIYANFF_pb2`, and `infoClan_pb2` (`test_engine_imports.py` — the
Ariyan imports are asserted unconditionally since the parallel
stack was restored 2026-12-08);
DB session expiry/logout, persistent rate limiting, and the atomic
3-squad cap (`test_db.py`, including an explicit expired-session
test); and the FYTFF/`my_message` protobuf round-trips, including the
byte-identical captured-packet check against the `tests/br_hex.txt`
fixture (`test_proto.py`, which fails — never skips — if protobuf is
missing); plus the restored parallel-stack schemas
(`test_ariyanff_proto.py` — ARIYANFF truncated-packet failure,
length-repaired byte-identical round-trip, thunderFF/infoClan
round-trips) and `game.py` decoders/builders on synthetic packets
(`test_game.py`). Hub coverage: login-only auth page and closed
registration (`test_auth_page.py`, `test_hub_design.py`), the
Flask/FastAPI parity of every route including `/api/client/glory`
and the unauthenticated-command 401 (`tests/test_hub_audit_d.py`),
the CS launch refusal/accept path (`test_cs_launch.py`), the Fire
command (`test_fire.py`), the takeover command channel
(`test_takeover.py`, `test_commands.py`), scheduler / daily report /
backup (`test_step11.py`), guild members + like targets/history
(`test_step12.py`), safe mode + multi-guild (`test_step13.py`),
squad lifecycle (`test_squad_lifecycle.py`), the cache-log flood
(`test_cache_log_flood.py`), the psutil telemetry degradation
(`test_telemetry.py`), and the glory ticker refresh
(`test_glory_refresh.py`). Run with `python -m pytest tests/ -q`
(with `PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python`, as the live
entry points set — the old-style Majorlogin gencode needs it). CI runs
the same suite on ubuntu-latest only and cannot catch
Termux/Android-specific failures. Full suite, 2026-12-09: 169 passed
before this audit's additions (see Step 15).

## Next clean-up (not done)

- Merge the four BR engines into one (beyond the shared constants
  done here) — still a large, risky refactor.
- Encrypt the remaining plaintext account files (`accounts.json`,
  `accs.txt`, `account_*.json`, `devices.json`, `glory.json`) — token
  cache is done, these are not. Round 3 decided against a
  half-migration: every one of these files has 2–4 independent
  readers/writers (direct `open()` / `json.load` / byte-append), so
  encrypting through one of them would corrupt the file for the
  others. A safe migration needs a single storage abstraction used
  by ALL call sites first — that refactor is not done, and cannot be
  verified without running the code.
- ~~Restore the missing `*_pb2` modules / `game.py` from the original
  source to re-enable the disabled parallel paths~~ — DONE
  2026-12-08 (parallel-stack restore): `ARIYANFF_pb2`,
  `infoClan_pb2`, `thunderFF_pb2`, and `game.py` are rebuilt and
  ship as generated files (RECONSTRUCTED, UNVERIFIED — a live
  matchmaking attempt is still the only proof the server accepts
  them). `FYTFF_pb2` and `my_message_pb2` were done earlier
  (reconstructed, round 3).
- Rotate the protocol keys now that the old values were in a shared
  file — env vars make rotation possible, but the values themselves
  were not changed here.


## What was fixed (2026-12-08, round 2 — P0/P1/P2, static edits only)

Nothing was run except the new tests' parse/import checks (see
Verification). No push was made — these fixes are local only.

### P0 — missing modules: fail fast, nothing invented
- `ariyan_parallel_app.py`: `start_game_battle_royale` now raises a
  clear `RuntimeError` naming `ARIYANFF_pb2.py` when it is missing;
  `fetch_clan_info_live` does the same for `infoClan_pb2.py`.
- `ariyan_br_engine.py`: `start_game_battle_royale` raises naming
  `FYTFF_pb2.py` when missing; `functional_battle_royale` raises
  naming `game.py` when it is missing (the `_MissingGame` stub already
  did this on attribute access — now it fails at match start, not
  mid-match). `thunderFF_pb2` uses already returned `None` on
  missing — unchanged.
- `homer_player/tools.py` (`my_message_pb2`) and
  `homer_player/ff_udp.py` (`udp_message_ids` / `cmd_name`) already had
  working fallbacks — documented as optional, not blockers.
- To restore a disabled path, put the original file next to the code
  (e.g. `ARIYANFF_pb2.py`, `infoClan_pb2.py`, `FYTFF_pb2.py`,
  `thunderFF_pb2.py`, `game.py`). No protocol code was invented.

### P0 — env setup + preflight
- New `gojo_env.py`: loads a local `.env` (no new dependency, never
  committed — `.gitignore` covers it). Real env vars always win.
- New `gojo_check.py` + `python main.py --check`: validates all six
  `GOJO_*` vars (presence + hex length), `GOJO_STORAGE_KEY`,
  required third-party modules, project modules, and lists the
  known-missing modules. Exits 0 READY / 1 NOT READY and launches
  nothing. (Also fixed a crash: `find_spec("google.protobuf")`
  raises when the parent `google` package is absent.)

### P0 — encrypted token cache
- New `gojo_storage.py`: AES-256-GCM via pycryptodome (already a
  dependency). Key from `GOJO_STORAGE_KEY` (64 hex chars, 32 bytes);
  `require_storage_key()` fails fast when encryption is used without
  it. Format: `GOJOENC1` header + nonce + tag + ciphertext, atomic
  write, mode 0600.
- Wired into the three token-cache implementations
  (`nggl_core.py`, `ariyan_br_engine.py`, `ariyan_parallel_app.py`
  `_load_token_cache` / `_save_token_cache`): when the key is set the
  cache is written encrypted; legacy plaintext files still load and
  are re-written encrypted on the next save (one-time migration).
  When the key is unset, plaintext is kept with a warning in
  `--check`. No key, token, password, or decrypted value is logged.
- Still plaintext (listed honestly): `accounts.json`, `accs.txt`,
  `account_*.json/.txt`, `devices.json`, `glory.json` — their readers
  are scattered across the engines, so encrypting them would break
  every direct `json.load`/`open` call. That is the next migration.

### P0 — endpoints in one place
- `gojo_endpoints.py` (new): login/client/FFMConnect bases, ping
  URL + IP, login-data API URL, DataDome URL, reported client IP,
  fallback functional/informational addresses — all from env vars
  with the exact old values as defaults. Values were NOT changed.
- Moved (62 replacements in 6 files + `br_shared.py` region tables):
  `anugl_match_engine.py`, `ariyan_br_engine.py`,
  `ariyan_parallel_app.py`, `nggl_core.py`, `br_engine.py`, `br.py`,
  `br_shared.py`. Local aliases kept where the engines defined the
  constants themselves.
- Still hardcoded (different hosts per region/variant, not in scope):
  `gojox_gen.py`, `guest_generator.py`, `homer_auto_equip.py`,
  `homer_player/autoupdate.py`, `homer_player/homer_worker.py`,
  `homer_player/match_api.py`, `homer_player/skilluse.py`,
  `homer_player/tools.py`, `major_login_profile.py`, `midx_guest.py`
  (incl. `clientbp.ggpolarbear.com`, `loginbp.common.ggbluefox.com`,
  CDN hosts in `br_shared.py`).

### P1 — web session, atomic tokens, persistent rate limit
- Session expiry was already enforced in `db.py`
  (`get_user_by_session_token` checks `session_expires_at`, 7 days;
  login rotates the token). Added the missing piece:
  `POST /api/auth/logout` in `web_server.py` revokes the token via
  the existing `db.invalidate_user_session`.
- Token deduction is now atomic: new
  `db.create_squad_task_and_deduct()` creates the task and deducts
  1 token in one transaction (rollback on any failure); the
  launch-squad route uses it. The pre-check for 3 active squads is
  still a separate read, so a race there is possible — noted, not
  fixed.
- Rate limiting moved to SQLite: new `login_attempts` table in
  `db.py` (`check_login_rate_limit_db` / `record_failed_login_db` /
  `clear_failed_login_db`), same policy (5 fails = 15 min lock).
  The in-memory dict in `web_server.py` is gone.

### P1 — logging + silent failures + no more pip-install
- New `gojo_logging.py`: `get_logger()` with a redacting formatter
  (masks Bearer tokens, `password=`/`token=`/`secret=` values, and
  32/64-hex strings). Used in `web_server.py`, `db.py`,
  `squad_runner.py`, `termux_runner.py` (all `print()` removed from
  the first three; in `termux_runner.py` the banner/final-status
  prints became logs, while the live `\r` status line and prompts
  stay `print` — they are the CLI UI), and in the 5 hot files.
- Silent failures: 194 single-`pass` `except` blocks converted in
  the hot files (`ariyan_parallel_app.py` 38, `br.py` 26,
  `anugl_match_engine.py` 24, `br_engine.py` 11,
  `ariyan_br_engine.py` 17 + 78 single-line) to
  `logger.debug("Suppressed error in <file>: ...")`. Logged at debug
  level to avoid flooding hot loops. No gameplay, movement, match
  timing, or anti-detection logic changed. Two logger-ordering
  issues found by the check (logger used before definition in the
  two Ariyan files) were fixed by moving the logger import to the
  top of those files.
- Startup pip-install removed from `termux_runner.py` and `app.py`:
  missing packages now print the missing list + the install command
  and exit (1). Optional packages only warn.

### P2 — tests + CI + CORS/CSRF
- `tests/`: `test_parse.py` (every `.py` parses; `protect.py` stays
  quarantined), `test_imports.py` (new modules import with dummy
  env vars; storage round-trip + plaintext migration, in tmp dirs),
  `test_db.py` (temp-DB session expiry/logout, persistent rate
  limit, atomic deduction). No test imports `protect.py`, runs a
  match, or uses real accounts.
- `.github/workflows/ci.yml`: Python 3.11, installs requirements +
  pytest, runs `pytest tests/ -q` on push/PR to main.
- CORS/CSRF: bind stays `127.0.0.1` by default; `ALLOWED_ORIGINS`
  is the tunnel knob (set it to the tunnel origin when using one).
  Honest limitation: the API uses Bearer tokens with no cookies, so
  there is no cookie-CSRF surface — but also no CSRF token; any
  future cookie-based auth must add one. No broken CSRF fix was
  invented.

### Verification (static only, plus allowed new-test checks)
- `ast.parse` on every `.py` file: 75 files, 0 failures (after every batch).
- `verify=False`: 0. `CERT_NONE`: 0. Old secret hex: 0 hits.
- `test_parse.py` + `test_imports.py` (dummy env vars): PASS.
  `gojo_check` run with dummy env vars: works, correctly reports
  NOT READY in this VM because third-party modules are not installed
  here. `test_db.py` and the storage round-trip were NOT run here:
  pytest and pycryptodome are not installed in this VM and the task
  forbids running pip — CI will run them.
- No `.env` or `gojo.db` was created by this work. `protect.py`
  stays quarantined. No code was run, imported (beyond the two
  allowed test files), or pushed.

### Still open
- ~~Missing `ARIYANFF_pb2` / `infoClan_pb2` / `thunderFF_pb2` /
  `game.py`~~ — restored 2026-12-08 (parallel-stack restore;
  reconstructed, unverified live); `udp_message_ids` still has a
  fallback. `FYTFF_pb2` and `my_message_pb2` were reconstructed in round 3 (below).
- Plaintext account files listed above (decision in round 3: no
  half-migration); DataDome session cookie and captured protocol
  blobs left alone; TLS-on and env-var import are still
  behaviour-untested.
- Free Fire botting ban risk is unchanged.

## What was fixed (2026-12-08, round 3 — proto reconstruction + remaining audit items, static edits only)

Nothing was run except `protoc` (decode/encode checks, see below).
No pip, no `main.py`, no web server, no match/account code. No push
was made — these fixes are local only.

### Proto reconstruction — `my_message_pb2` + `FYTFF_pb2` (RECONSTRUCTED, UNVERIFIED)

New files: `proto/my_message.proto`, `proto/FYTFF.proto`,
`my_message_pb2.py`, `FYTFF_pb2.py` (generated with protoc 25.1,
`~/workspace/tools/bin/protoc --python_out=. -I proto
proto/my_message.proto proto/FYTFF.proto`), `tests/test_proto.py`.

- `my_message.proto`: `MyMessage { bytes field22 = 22; bytes
  field23 = 23; }`. Evidence: the ONLY use in the project,
  `homer_player/tools.py` `find_handshake_offset()`, reads only those
  two fields and requires both to be 16 bytes (the handshake keys).
  Field numbers are in the attribute names, so nothing is guessed.
  Other fields in a real MajorLogin response are kept as unknown
  fields on parse/serialize. The generic `ProtobufDecoder` fallback
  in the same function still works without this module.
- `FYTFF.proto`: `StartMatch { int32 field1 = 1; Main main = 2; }`,
  with `Main.region_list` (repeated `Region`, field 7),
  `Main.client_version` (field 12), `Region.region` (field 1, string),
  `ClientVersion.remote_version` (field 8, string), and all other
  fields as `fieldN` with the wire type from the decode. Evidence:
  (A) `ariyan_br_engine.py` `start_game_battle_royale()` touches
  only `proto.main.region_list[].region` and
  `proto.main.client_version.remote_version`; (B) the captured packet
  `BR_HEX` in the same file (1285 bytes, identical bytes in
  `nggl_core.py`), decoded with a generic protobuf wire decoder
  (throwaway script, not project code). Every field number and wire
  type in the `.proto` comes from that decode — see the header
  comment in `proto/FYTFF.proto` for the full evidence table,
  including the decoded values (`IDC1`/`IDC2`, `EUROPE`, `1.130.22`,
  seven `field20` entries). Only the *semantics* of the untouched
  fields are marked UNKNOWN; their numbers/types are evidenced.
- Verification (stronger than a parse check): `protoc
  --decode=StartMatch` on `BR_HEX` shows exactly the designed
  fields, and `protoc --encode=StartMatch` on the decoded text
  reproduces `BR_HEX` **byte-identical** (1285 bytes, `cmp` clean).
  `MyMessage` was verified the same way (encode 16-byte field22/23,
  decode back). `tests/test_proto.py` asserts the same round-trips
  in Python (dummy values only; needs `protobuf` installed — CI
  runs it, it was NOT run in this VM because protobuf is not
  installed here and pip was not run).
- Wired in: the fail-fast guard for `FYTFF_pb2` in
  `ariyan_br_engine.py` was removed (plain import now), the
  `my_message_pb2` note in `homer_player/tools.py` was updated, and
  `gojo_check.py` no longer lists either as known-missing.
- Deliberately NOT done: `nggl_core.py` was NOT wired to
  `FYTFF_pb2` — its `_START_MATCH_PROTO` is `None` and its path
  sends the raw `BR_HEX` packet unchanged, which currently works;
  changing it to parse+reserialise without a live test could break
  it. `ARIYANFF_pb2` was NOT reconstructed — same `StartMatch`
  shape, but a different, shorter captured packet in
  `ariyan_parallel_app.py` (1398 hex chars) that needs its own
  decode. `infoClan_pb2`, `thunderFF_pb2`, `game.py` were NOT
  reconstructed — no captured packet / usage evidence to do it
  safely.
- **Unverified warning:** byte-identical round-trip proves this
  schema reproduces the captured packet. It does NOT prove the
  server accepts a packet built with it. Only a live test with a
  dummy account can prove that. Do not treat these as original
  files. Regenerate with the protoc command above after editing
  `proto/*.proto`.

### 3-squad race — fixed

`db.create_squad_task_and_deduct()` now enforces the 3-active-squad
cap inside the same transaction (`BEGIN IMMEDIATE` takes the write
lock before the count is read, so two concurrent launches serialise
and the second is refused with "You already have 3 active squads").
`web_server.py`'s pre-check is now only a fast path. New test:
`tests/test_db.py::test_three_squad_cap_enforced_in_transaction`
(3 launches succeed, 4th fails, tokens unchanged). Not run in this
VM (pytest not installed); CI runs it.

### Plaintext account files — decision: no half-migration

Checked every reader/writer. Each account file has 2–4 independent
ones that bypass any single helper:
- `accs.txt`: `shared_accounts.py` (load/append/update),
  `midx_guest.py` (raw byte-append + `O_APPEND` preflight +
  recovery file), `homer_auto_equip.py` (its own `load_accounts()`
  with direct `open()`), plus `br_engine.py`
  via `shared_accounts`.
- `accounts.json`: `nggl_core.py` (encrypted via `gojo_storage`),
  `gojox_gen.py`, `homer_player/skilluse.py`, `app.py`,
  `homer_auto_equip.py` (raw `json.load` — follow-up: switch to
  `gojo_storage.load_json_file`, since the file is now encrypted).
  Removed readers: `ariyan_br_engine.py`, `ariyan_parallel_app.py`,
  `br.py` (deleted/quarantined 2026-12-08).
- `devices.json`: `ariyan_br_engine.py`, `ariyan_parallel_app.py`,
  `nggl_core.py`, `homer_player/skilluse.py`.
- `glory.json`: `ariyan_br_engine.py`, `ariyan_parallel_app.py`.
- `account_<region>.json/.txt`: `gojox_gen.py`, `squad_runner.py`,
  `termux_runner.py`.
Encrypting through one writer would corrupt the file for the others
(a plaintext line appended to an encrypted blob breaks decryption,
and a direct `open()` on ciphertext raises `UnicodeDecodeError`).
So nothing was migrated. The safe fix is a single storage
abstraction used by ALL call sites first — not done here, and it
cannot be verified without running the code. `token_cache.json`
stays the exception: it already goes through `gojo_storage.py`.
`token_cache_policy.py` needed no change — it does validation only,
no file I/O.

### Hosts — moved into `gojo_endpoints.py`

New constants (values unchanged, env-overridable): `GARENA_OAUTH_BASE`
/ `GARENA_OAUTH_HOST` / `GARENA_FAST_IPS`, `LOGINBP_COMMON_BASE`,
`LOGINBP_POLARBEAR_BASE`, `CLIENTBP_POLARBEAR_BASE`, `VERSION_URL`,
`ACTIVATOR_URL`, `DANGER_JOIN_URL`, `UDP_CLIENT_URLS`, plus
`loginbp_base_for_region()` (ME/TH → common host). ~70 replacements
in 15 files (`anugl_match_engine.py`, `br_engine.py`, `br.py`,
`ariyan_br_engine.py`, `ariyan_parallel_app.py`, `nggl_core.py`,
`guest_generator.py`, `gojox_gen.py`, `midx_guest.py`,
`major_login_profile.py`, `homer_auto_equip.py`,
`homer_player/skilluse.py`, `homer_player/ff_udp.py`,
`homer_player/autoupdate.py`, `homer_player/tools.py`,
`homer_player/match_api.py`, `br_shared.py`), each count-checked.
Two self-inflicted breaks were caught by the parse check and fixed:
an `ff"..."` double-prefix in `ariyan_br_engine.py`, and two
implicit string concatenations (`ariyan_parallel_app.py`,
`nggl_core.py`) that needed an explicit `+` once the first element
became a name instead of a literal.
Left in place, documented: ABHotUpdates CDN payload blobs (`P[106]`,
per-region versioned, not hosts); connectivity checks
(`google.com`, `ipify`, `ifconfig.me`); Play Store links; host
comparisons (`equip.py`, `gojox_gen.py:1144`); already-env-overridable
defaults (`FF_LOGINBP_HOST` / `FF_CLIENTBP_HOST` in
`homer_auto_equip.py`, `midx_guest.py`, `skilluse.py`); and the two
token-inspect URLs (`ariyan_br_engine.py:4620`,
`nggl_core.py:3095`), whose query part could not be verified from
the redacted view — their prefix is the Garena OAuth base.
`homer_player` modules now import `gojo_endpoints` (like
`gojo_secrets`), so that folder is no longer fully standalone —
`tools.py`'s docstring claim was corrected in a comment.

### DataDome + captured blobs — documented, not changed

- DataDome: `anugl_match_engine.py` `get_datadome()` fetches a
  session cookie from `datadome.garena.com` (URL now in
  `gojo_endpoints.py`), cached 300 s, up to 4 retries. Behaviour
  unchanged.
- Captured protocol blobs (`FIELD22_HEX`, `GGRE_RAW` in `gojox_gen.py`
  / `nggl_core.py`, `_SOLO_CS_F12_1`, `BR_HEX`, …) are frozen
  captures from OB55. They go stale on every game update and are the
  reason a version bump can break login/matchmaking without any code
  change. Left alone — replacing them needs fresh captures.

### Verification (round 3, static only)

- `ast.parse` on every `.py` file: 78 files, 0 failures, after
  every batch.
- `verify=False`: 0. `CERT_NONE`: 0. Old secret hex: 0 hits.
- `protoc --decode/--encode` round-trip on `BR_HEX`: byte-identical
  (see above). `protoc --python_out` generated both `_pb2.py` files
  cleanly (protoc 25.1, Protobuf Python 4.25.1 style).
- `pytest` / `protobuf` / `pycryptodome` are NOT installed in this
  VM and pip was not run, so `tests/test_proto.py` and
  `tests/test_db.py` were NOT executed here — CI runs them. The
  `test_db.py` 3-squad test and the `test_proto.py` round-trip test
  are written to fail loudly if the fix regresses.
- No `.env` or `gojo.db` was created. `protect.py` stays
  quarantined. Nothing was pushed.

### Still open (after round 3)

- ~~Missing `ARIYANFF_pb2` / `infoClan_pb2` / `thunderFF_pb2` /
  `game.py`~~ — restored 2026-12-08 (parallel-stack restore;
  reconstructed, unverified live); `udp_message_ids` still has a
  fallback. `FYTFF_pb2` and `my_message_pb2` are reconstructed (unverified live).
- Plaintext account files (decision above); DataDome + captured
  blobs (documented above); TLS-on, env-var import, token-cache
  encryption, atomic launch, and the new proto round-trips are
  still behaviour-untested without a live run.
- Free Fire botting ban risk is unchanged.

## Terminal Control Center (2026-12-09) — REMOVED

This section is kept only so nobody re-adds it by mistake. The
Terminal Control Center (`terminal_control.py`, `main.py --control`,
menu option 6) was built, then **deleted 2026-12-09 at the user's
request** — he does not want a terminal menu. Do not rebuild it.
The replacement is the GOODx Hub below: a page on the phone,
started from Termux.

## GOODx Hub — Features page + Live Bot View (2026-12-09, step 1)

One page on your phone that lists every Free Fire feature and what
GOODx can do with it, plus a live view of what the bot is doing.

In Termux:

    python main.py --web

Then open Chrome on the phone:

    http://localhost:8000/features

Status on the page (honest, no guessing): **Done** = proven on the
phone, **In code** = code exists, never proven live, **Partial** =
half there, **To build** = no code yet. 44 features in total:
7 Done, 20 In code, 3 Partial, 14 To build. The list lives in one
place both dashboards read — `goodx_features.py` — so Flask
(`web_flask.py`) and FastAPI (`web_server.py`) never drift apart.
`GET /api/features` returns the same list as JSON.

**Live Bot View** (top of the page, refreshes every 10 s):
- Running or not, bots / squads active, round, last status line —
  from `squad_runner` telemetry.
- Live guild glory — last server read from `glory_live` cache
  (shows "not read yet" until the first read lands; the page does
  not log in by itself).
- Last run log (`live-run-2026-12-08.log`) — file, date, and a
  redacted tail, labelled as old, never as live.
- **No live video feed and no live game screen exist in this
  project** — the page says so plainly. This is status only.

**Take over:** only **Stop squad** works now — a button per running
task that calls the real `DELETE /api/client/task/{id}` (terminates
the worker, refunds the token if stopped early; needs login, it uses
the dashboard token). Pause, cast Homer skill now, follow leader,
and manual play are shown as **To build**, never as working buttons.
Manual play (move / shoot, joystick / touch) is a later step.

Verified 2026-12-09: `ast.parse` on `goodx_features.py`,
`web_flask.py`, `web_server.py` — 0 failures. Flask test_client:
`GET /features` 200 (contains Clash Squad, Lone Wolf, GOODx, Live
Bot View, Stop squad), `GET /api/features` 200 (44 features),
`GET /api/live` 200 (running false, no squad active here, glory
not read yet, video_feed null), `GET /` 200 (links /features).
FastAPI TestClient: same three routes, all 200. No live server was
run, no match/account code was run, nothing was pushed.
Phone test still needed: open the page on the phone, check the
live view while a squad runs, and try Stop squad.

## Clash Squad (2026-12-09, step 2)

Clash Squad is now reachable from the menu — option 6. It runs the
real Squad CS Bot, nothing invented:

    python main.py            # menu, pick 6
    # or: python homer_player/skilluse.py --region BD --squads 1 \
    #        --clan 3092262952 --matches 1

What it runs, exactly: `homer_player/skilluse.py` `main()` →
`main_async()` → `run_match_once()` — "Squad CS Bot — FINAL v3".
game_mode defaults to 15 (Clash Squad) in
`build_join_match_startup` / `run_match_once` (the server's
match_info field 7, or 15 when absent), team-code squad join
(`br_start_squad_pkt` / `br_join_team_pkt`), then `play_game`
over UDP. Start packet helper: `homer_player/tools.py`
`clash_start_packet()` (`config.Clash_Mode = 15`); in-match
movement + Homer: `skilluse.py`'s own `MovementPlanner` +
`play_game` (audit B 2026-12-09: the old `homer_player/cs_gameplay.py`
`CSGameplay.tick()` driver was never instantiated anywhere — nothing
imported it — so it was deleted and this line corrected).

Before it runs, the menu checks two things and says so plainly
instead of failing silently:
- `homer_player/accounts.json` must hold 4+ accounts — that file
  is the CS runner's own list, it is **not** `account_bd.json`,
  and it does not exist yet. Add accounts there first.
- `protobuf_decoder` must be installed — `skilluse.py` imports
  it at the top. (It is in the project's `.venv` here.)

What is **not** wired, on purpose:
- **Hub CS launch is live since Step 15** (the note below is
  historical and wrong now — see "CS mode — implemented (Step 15)"
  above): a Hub CS launch runs the real Squad CS Bot, and a launch
  that cannot run CS is refused at the endpoint before any token is
  deducted. There is no BR fallback any more.
- **No `homer_worker.py` path.** `homer_player/homer_worker.py`
  `run()` raises: `anugl_match_engine.py` was deleted, so its CS
  worker transport is missing. `skilluse.py` is the only CS runner.

Status: **In code, never proven on phone.** The menu option, the
Features entry, and this section were verified statically only
(`ast.parse`, Flask test_client `GET /features` 200, menu draws
under a pty and stops at the missing accounts file). No live server
was run, no match/account code was run, nothing was pushed.
Phone test still needed: put 4 accounts in
`homer_player/accounts.json`, pick menu option 6 with 1 match,
and check a real Clash Squad match starts.

## Lone Wolf (2026-12-09, step 3)

Lone Wolf is reachable from the menu — option 7 — but it does
**not** launch a match yet, on purpose. The check found no
Lone Wolf runner in the project:

    python main.py            # menu, pick 7

What exists, exactly: the solo start packet
`homer_player/tools.py` `lone_wolf_packet()` →
`ffcore.GenSoloCS43Packet`, mode 43 from `config.LoneWolf_Mode`
(1v1 / 2v2, `LoneWolf_MinLevel = 3`). It is defined but called
nowhere — no script, no runner, and `bot.py` (the mode-select
launcher `config.py` mentions) does not exist. The solo session
machinery could take it — `homer_player/toolsudp.py`
`run_match(..., game_mode=43)` — but nothing logs in a solo
account, sends the packet, and hands off to it.

Why the Squad CS Bot is **not** reused: `homer_player/skilluse.py`
is a 4-bot squad runner (`br_start_squad_pkt` + team code, and
the server picks the mode — match_info field 7, default 15 =
Clash Squad). It has no `--mode` flag. Running it as "Lone Wolf"
would queue Clash Squad while saying Lone Wolf, so option 7
does not launch it. Lone Wolf also needs 1 solo bot, not a
4-bot squad.

What option 7 does: it checks `homer_player/tools.py` still
has `lone_wolf_packet`, checks `homer_player/accounts.json`
has 1+ account (same file as CS, still does not exist yet —
it is not `account_bd.json`), then says plainly that no
runner exists and what is still to build: a solo runner
(login + `lone_wolf_packet` + `toolsudp.run_match` with
`game_mode=43`).

Status: **To build.** The Features page lists "Lone Wolf start"
as **In code** (the packet), and both "Lone Wolf launch from
menu" and "Lone Wolf launch from Hub" as **To build** — the Hub
cannot launch what does not exist. Verified statically only
(`ast.parse`, Flask test_client `GET /features` 200, menu
draws under piped input). No live server was run, no
match/account code was run, nothing was pushed.

## Dress Up & Social (2026-12-09, step 4)

Dress up, emote, bio, rename, and team code are now reachable from
the menu — option 8. What is wired, and what is honestly not.
The Features page now lists 49 features: 7 Done, 22 In code,
2 Partial, 18 To build.

    python main.py            # menu, pick 8

**Wired for real:**
- **Dress up & equip (all 9 steps)** — `dressup_cli.py equip` →
  `equip.run_equip_workflow()`: ClaimFreshSigninRewards, GetStore,
  GiveAccountNewbieRoles, SelectPresetLoadout (dress up),
  ClaimAvatarProficiencyAward, ChooseHeadPic (avatar), ChooseEmote,
  ClaimFreshActivityRewards, ChooseBanner. The JWT comes from a
  saved pool account (`like_pool.json`); the token is never printed.
- **Set bio to GOODxVAMPIRE** — `dressup_cli.py bio` →
  `gojox_gen.upload_bio_to()` with the pool account's own server
  URL (`/UpdateSocialBasicInfo`).

**Honest limits, on purpose:**
- The 9 equip steps **cannot be run separately** — `equip.py`
  has one workflow function and no per-step entry. So the menu
  offers the whole workflow, never a fake "Avatar only" button.
- **Custom bio text is not possible** — `upload_bio()` ignores
  the text it is given and always sets `_get_active_bio()`
  (GOODxVAMPIRE). The menu says so.
- **Rename an existing account: no code.** A bot's name is set
  at creation only (`gen_nickname` / `major_register` in
  `gojox_gen.py` and `br_engine.py create_one_account`). Option 8
  says so instead of launching anything. The Features page now
  lists "Rename existing account" as **To build**.
- **Create / join a team by code: no standalone launch.** The
  code exists (`br_engine.py nggl_create_team` /
  `br_join_team_pkt`) but needs a live session's key/iv, which
  the menu cannot safely get. It is already used by option 1
  (Guild Glory) and option 6 (Clash Squad), where the squad's
  live session supplies the keys. Option 8 says so.

Status: **In code, never proven on phone.** The equip packets
are frozen from 2026-12-08. Verified statically only
(`ast.parse`, Flask test_client `GET /features` 200, menu draws
under piped input and stops at the missing pool file). No live
server was run, no match/account code was run, nothing was
pushed. Phone test still needed: put a pool account in
`like_pool.json`, pick menu option 8, run the equip workflow,
and check the account in game to see if anything changed.

## Live Takeover Controls (2026-12-09, step 5)

The user asked: can we control the bot and kill an enemy, like a
command? The honest answer, checked against the code: control yes,
kill with a gun no.

**What works now — one button:**
- **Stop squad** — the Hub's Live Bot View has a Stop button per
  running task. It calls the real `DELETE /api/client/task/{id}`
  (Flask and FastAPI, login required) →
  `squad_runner.delete_squad()` → terminates the `br_worker`
  subprocess, refunds the token if the squad was stopped early.
  That is the only control the dashboard can reach.

**Why only Stop works — the control channel does not exist:**
The match runs in a separate `br_worker.py` subprocess. Its stdin
pipe is closed after the one payload line is sent, and
`squad_runner.TELEMETRY` stores only the process handle — no skill,
pause, or follow handle exists. So the dashboard has no way to
send a command into a running match. It can only kill the process.

**To build, never as working buttons:**
- **Pause run** — `GameplayGate.pause()` in `br_lifecycle.py`
  pauses only inside the worker subprocess; the dashboard has no
  handle to it. Freezing the process (SIGSTOP) would drop the bots
  from the match, so it is not used.
- **Cast Homer skill now** — `br_engine._send_active_skill()`
  cmd 248 and `_send_homer_skill_packets()` need the live UDP
  socket, session key and enemy position, all inside the worker
  subprocess. The engine already casts Homer automatically when
  an enemy is in range (`[HOMER] ATTACK` in the worker log).
- **Follow leader** — quick-chat follow is receive-only
  (`br_engine._decode_quick_chat`, `CHAT_FOLLOW_TRIGGERS` 1,2 in
  `br_shared.py`): the bot follows when the leader sends quick
  chat. No dashboard send path exists.
- **Kill enemy with a gun (shoot)** — **no code at all in the BR
  worker path.** (Correction, Step 6: a fire packet *does* exist in
  the CS solo session — `homer_player/toolsudp.py`
  `ActiveSession.fire_burst`, cmd 104/105 — but it is not connected
  to the BR worker, and no shoot command is wired anywhere. The
  bot's only attack in the BR worker is the Homer skill.)
  The bot cannot be told to shoot a gun. This is listed on the
  Features page as To build, with the reason.
- **Play manually (move / shoot)** — later step, joystick /
  touch control, no code yet.

**What a real control channel would need (future step, not built
here):** the worker would have to poll a command file or socket
for orders (pause / skill / follow) and the dashboard would have
to write to it, with the worker's loop checking it between
packets. That touches the proven BR loop, so it is not done in
this step — it needs its own build and phone test.

Status: **In code, never proven on phone.** The Features page
now lists 51 features: 7 Done, 23 In code, 2 Partial, 19 To
build. Verified: `ast.parse` on `goodx_features.py`,
`web_flask.py`, `web_server.py`, `tests/test_takeover.py` — 0
failures; Flask test_client `GET /features` 200 (Take over
section, Stop squad, "no shoot/fire-weapon", "no command
channel"); unauthenticated `DELETE /api/client/task/1` and
`GET /api/client/status` both 401; `pytest
tests/test_takeover.py` — 5 passed. No new endpoint was added
in this step, so no new auth surface exists. No live server was
run, no match/account code was run, nothing was pushed. Phone
test still needed: open the Features page while a squad runs
and try Stop squad.

## Step 6 — Rebuild what was missing (2026-12-09)

User order: "If nothing have found out, rebuilt/make." Two things
that were only marked To build are now built from the pieces that
already existed. Nothing was pushed yet.

### 1. Lone Wolf solo runner — built

New file: `homer_player/lone_wolf_runner.py` (1 bot, mode 43).
Run it from the menu (option 7) or directly:
`python3 homer_player/lone_wolf_runner.py --region BD --matches 1`

How it works, all reused code:
- Login: `skilluse.login_new_account()` — the same MajorLogin +
  GetLoginData login the Squad CS Bot uses.
- Solo TCP matchmaking: auth packet + keep-alive (same as
  `skilluse.master_loop`), then `tools.lone_wolf_packet()` ->
  `ffcore.GenSoloCS43Packet`, mode 43, instead of the squad
  create/start packets. Then the same 5-byte-frame read loop with
  `t_decode_packet()` and `_match_info_from_frame()`, 180 s
  deadline. A mode other than 43 is refused, never played under
  the LW name.
- UDP match: `toolsudp.run_match(..., game_mode=43)` — the
  match_info fields feed it directly ("2" = server, "3" = UDP key,
  "4" = JWT, "42" = mask, "1" = match id, "6" = map, "8" = match
  mode, "5" = sleep). Accounts come from
  `homer_player/accounts.json` (1 account, moved to running/used
  by skilluse's account store, same as the CS Bot).

Honest gaps: account level is not verifiable locally (min 3 per
`config.LoneWolf_MinLevel`) — the server decides; if it refuses,
no match_info arrives and the runner reports that and stops.
The UDP join is toolsudp's cmd 447/448, **unproven live** — a
phone test is the only proof. No silent retries after a failed
matchmaking wait.

### 2. Command channel into a running match — built

New file: `gojo_commands.py`. One JSON file per squad,
`commands_squad_<task_id>.json` (atomic write, mode 0600),
written by the dashboard, polled by the worker once per second
from its asyncio homer loop (`br_engine.play_game_idle`), read
and deleted after reading — each command delivered at most once.
`br_worker.py` sets `br.COMMAND_SQUAD_NO` from the squad payload
(task id); without a squad number there is no channel. The poll
sits at the top of the homer loop, *before* the gate check, so a
paused bot still reads its resume command. A missing file costs
one stat() call; no BR timing changes.

Commands (the only four):
- `pause` — `life.gate.pause()` (the same gate death/knock use).
  Movement + skill sends stop. No SIGSTOP — freezing the process
  would drop the bots.
- `resume` — `life.gate.resume()`. Death/knock checks in the
  loops still apply, so resuming a dead bot does not move it.
- `cast_homer_now` — tries a cast at the next homer-loop tick
  under the NORMAL rules (cooldown + enemy in range). With no
  enemy in range nothing is sent and the worker logs that. It
  never bypasses the cooldown; the engine already casts
  automatically when an enemy is in range.
- `follow_leader` — clears the forced-roam state
  (`brain.force_roam_until = 0`, `roam_angle = None`) so the
  movement planner goes back to following the nearest teammate
  (`brain.leader_pos`, already tracked). If no leader position is
  known yet, nothing changes and the worker logs that.

Dashboard: `POST /api/client/task/{id}/command` (Flask +
FastAPI, same auth + ownership checks as DELETE, 409 when the
squad is not running, 400 for an unknown command). The Hub Live
Bot View now shows Pause / Resume / Cast Homer now / Follow
leader buttons per running task. `squad_runner.delete_squad()`
drops any pending command file, so a later squad with the same
id never inherits a stale command.

**No shoot command, by design.** No fire-weapon command is
wired to this channel. (A fire packet exists in the CS solo
session, `toolsudp.py` `fire_burst` cmd 104/105, but it is a
different session and is not connected here.)

Status: **In code, never proven on phone.** Phone test still
needed: run a squad, open `/features`, send Pause / Resume /
Cast Homer now / Follow leader, and check the worker log; and
run menu option 7 with 1 account for a real Lone Wolf match.

## Step 7 — The user's own code (2026-12-09)

The user sent his own code in chat (2026-12-09 13:53 Dhaka): "I'm
poor, but I can give you Some existing code — If something useful
maybe". It is saved verbatim in `user_code_2026-12-09.py` — do NOT
run that file as-is (it references `udptool` / `serialize_packet` /
`struct` that are not imported in the snippet, redefines `var` /
`zz` twice, and the MajorLogin dict at the end is cut off mid-dict).

### Integrated (all In code, never proven live)

- **Player-join decode** — `player_join.py` `decode_player_join()`
  (dict) + `Reader`. The user's decoder reads the same three
  fields as `game.parse_player_join` — verified on his supplied
  hex body, both return UserID 12947882969, PlayerID 67108868,
  NickName "RedZedKing!!" — and adds a `Version` heuristic (last
  printable run in the body): "1.132.11". Decoder only.
- **Emote build / decode** — `emote.py` `build_emote()` /
  `decode_emote()`, rebuilt on `game.py` varint helpers (same wire
  bytes; round-trip verified). Default EmotionID 909000001.
  `NeedCheck` defaults False. Body only, no send step.
- **Moco mark (cmd 970)** — `mark_buff.py` `build_mark_info()`
  (TarPlayID / MarkerType / MarkFlag / ScannerMarkFlag). Body only.
- **Buff behavior (cmd 170)** — `mark_buff.py`
  `build_buffbehavior()`, user's example BuffBehaviorID 333,
  Life 3000.0, BuffData [988]. Body only.

The mark/buff builders return bodies only: the user's snippets
wrap them with `serialize_packet(cmd, ..., tea_key, udp_mask)` from
a session object this project does not have here (equivalents are
`skilluse.build_packet` / `br_engine.build_packet`, async, needing
a live key + layout). Nothing is wired into a live match loop.

### Compared, not adopted — reference only

- **Join-post body** (`build_join_post_body`): an HTTP ReqInfo join
  body, a different join path from our UDP packet join. Differences
  noted, not adopted: `IsEmulator: 1`, `CountryCode: "DZ"`,
  `GroupMode: 3` for CS, `MatchMode: 1`. Our join path is BD /
  UDP-based; changing it to match a DZ emulator body without
  evidence would be guessing.
- **Gacha event 89** (Taiwan server): FREE SPIN, Field3 5510,
  bundles 710055024 Infernosaur / 710055025 Firesaur, token
  801047536. Reference only — no spin claim was built, there is no
  proven spin endpoint in the project.
- **MajorLogin fields dict** (OPPO PHM110, Android 9, etc.):
  reference only — our login code was not replaced with it.

Features total is now 56 (7 Done, 29 In code, 2 Partial, 18 To
build). The verbatim save `user_code_2026-12-09.py` does NOT parse
(py_compile fails, IndentationError at the stray indented
`url = f'{server_url}MajorLogin'` line) — that is expected: it is a
verbatim fragment save, reference only, never imported. All
integrated modules parse clean. Phone test still needed for every
new piece: emote, mark,
and buff bodies need a live match to prove the server accepts
them; the player-join decoder only needs a real join packet, which
a live run produces.

## Step 8 — Fire packet: checked, NOT wired (2026-12-09)

Task: wire the fire packet into the command channel. Result: no
Fire button was added, because no honest wiring exists. Nothing
was pushed yet.

### What was checked

- **Live BR squad worker — no fire path at all.**
  `br_engine.play_game_idle` (run by `br_worker.py` /
  `squad_runner.py`, the proven squad path) contains no
  `CMD_START_FIRE`, no `build_start_fire`, no `fire_burst`, no
  weapon / inventory / ammo state. A "fire" command there would
  have to invent a weapon, a tick and a send — guessing.
- **Fire DOES exist, twice, but neither is command-driven:**
  - `homer_player/toolsudp.py` `ActiveSession.fire_burst`, cmd
    104/105 — fires automatically from `act()` when the CS solo
    session is in PHASE_FIGHT and an enemy is in reach
    (`enemy_in_reach`, `Fire_Reach_Distance`).
  - `ariyan_br_engine.py` `combat_revive_worker` — auto-fires
    every 3 s in parallel mode: switch weapon from
    `state.inventory`, then `game.build_start_fire` /
    `build_stop_fire`, cmd 104/105. Both fire on their own
    timers; neither has a command entry point, and neither
    session is the BR squad worker.
  - Builders `game.build_start_fire` / `build_stop_fire` are
    proven by the ariyan call site (same as
    `tools.build_start_fire` / `build_stop_fire`).

### What changed

- `gojo_commands.py` — "fire" / "shoot" stay OUT of `COMMANDS`;
  the docstring now records the Step 8 check and the exact
  reason. The dashboard endpoint already refuses them with 400
  (unknown command); no endpoint was changed, no Fire button
  was added to the Hub.
- `goodx_features.py` — "Kill enemy with a gun (shoot command)"
  stays To build with the full Step 8 proof; new entry
  "Auto-fire (parallel mode + CS solo)" is In code (automatic,
  not a button). The Take over section now says there is no
  Fire button and why. Features total is now 57 (7 Done, 30 In
  code, 2 Partial, 18 To build).
- `tests/test_fire.py` (new) — "fire"/"shoot" rejected by the
  channel and dropped by the drain; BR worker has no fire path;
  the two real auto-fire paths exist where claimed; the
  Features page has no Fire button.

### What would be needed for a real Fire button

A fire-capable BR worker session — weapon state plus a fire
send inside `play_game_idle`, built on the proven
`game.build_start_fire` / `build_stop_fire` builders — or a
command trigger into `toolsudp.ActiveSession` / the ariyan
combat loop. That is To build, not built here, and it needs a
phone test before it can be called Done. No aim / target
selection was added: `fire_burst` already picks its target
from the latched enemy, and nothing here changes that.

Status: **In code, never proven on phone.** Verified:
`ast.parse` on `gojo_commands.py`, `goodx_features.py`,
`tests/test_fire.py` — 0 failures; `pytest
tests/test_fire.py tests/test_commands.py tests/test_takeover.py
tests/test_parse.py tests/test_proto.py` — **25 passed**; Flask
test_client `GET /features` 200 with no Fire button;
unauthenticated `POST /api/client/task/1/command` 401.
No live server was run, no match/account code was run, nothing
was pushed.

## Step 9 — Character / pet choice + rank tracking + glory history (2026-12-09)

### Character / pet choice — Homer only
FF has 67 characters (65 with a skill) and 27 pets. This project
plays one: Homer (character 102000037, skill 5506). Menu option 9
"Character & Glory" lets the user pick — and the only working pick
is Homer. `character_choice.py` saves it to `character_choice.json`;
runners already hard-code Homer (preset 1, `KNOWN_ACTIVE_SKILLS`),
so nothing is rewired.

Why the others are not choices (checked statically, not guessed):
- 706 = `RUDP_TELEPORTDOOR_USE`, 1250 = `RUDP_S2C_CabinWaitingPassTime`
  in `message_ids.py` — message ids, not skills. 706 was the old wrong
  skill value, fixed to 5506 from a capture decode.
- 5505 / 5507 — no evidence anywhere: no character id, no equip
  packet, no capture. Unverified, never offered.
- Pets — no pet code anywhere in the project (no pet id, no equip
  packet, no select call). Other 64 characters — no ids or packets.
  All To build.

### Rank tracking — no rank endpoint, so none is invented
There is no rank/tier/level/XP endpoint in the project, so no rank
can be tracked honestly. "Rank tracking" stays To build. Glory
history is the only progress tracking that exists.

### Glory history — per day, per bot
`glory_history.py` records today's live total from the
`glory_live` cache into `glory_history.json` — one entry per date
(same day re-records, never duplicates). Per-bot keys are account
UIDs exactly as the reader returns them; no names are invented.
`record_snapshot()` never triggers a login or a server read: if
nothing was ever read, it records nothing (a null is not a 0).
The Hub shows the history on `/api/live` (days, first → last,
change) and the Live Bot View line.

Do NOT write history into `glory.json`: it is
`{"glory": int, "updated_at": iso}` — one cumulative counter owned
by the ariyan engine (`_load_glory` / `_save_glory` / `add_glory`,
+1 per match event). Dated records there would break
`int(data.get("glory", 0))`. `glory.txt` (manual, from the in-game
screen) is also untouched.

Status: **In code, never proven on phone.** Verified: `ast.parse`
on the touched files — 0 failures; `pytest tests/test_step9.py`
— **8 passed** (33 passed with the takeover / commands / fire /
parse / proto suites); Flask test_client `GET /features` 200 and
`GET /api/live` 200 with a `glory_history` key. Menu option 9
draws under piped input (Homer shown, Back + Exit clean). One
duplicate found and fixed: "Rank tracking" was listed twice
(Guild & glory and Matches) — the Matches copy is removed, so
the total is now 58. No live server was run, no match/account
code was run, nothing was pushed.

## Step 10 — REAL Fire command for the BR squad worker (2026-12-09)

### The proof: the user's own live capture
The user captured Free Fire on his phone with
`su -c tcpdump -i any -w /sdcard/ff.pcap udp port 10017` while
shooting in Training Ground, and sent `ff_7_183e.pcap` (765 KB).
Decoded in `pcap-ff-2026-12-09.md`: 6,046 UDP packets, game server
`199.182.238.122:10017`, framing matching the project's own
`homer_player/ff_udp.py` exactly (msg_key 90–110, CRC7, mask
`0xAC` / order SENDOPTION, CMD, ORDERID, LENGTH, FLAGS).
**188 sent packets are cmd 104 START_FIRE / cmd 105 STOP_FIRE in
11 bursts**, and 186 of 188 have TEA bodies of 24 B or 32 B —
exactly the size the project's `build_start_fire` /
`build_stop_fire` bodies pad to. The capture also received
**29 cmd 111 pickup packets**, 107 cmd 170 buff packets and
8 cmd 970 Moco mark packets — the user's Step 7 code exists on
the wire too.

### What was missing, and what is real now
Step 8 found the BR worker (`br_engine.play_game_idle`) had no
weapon, inventory, ammo or fire send — a Fire button would have
had to invent a weapon id. Step 10 fills exactly that gap, and
nothing else:
- **Weapon learning (real):** `_BotBrain` now has `inventory`,
  `weapon`, `ammo` (full clip 30, the toolsudp model), and the
  network loop handles **cmd 111** — 3 varints
  (player_id, unique_id, item_id), the `game.parse_pickup` /
  `tools.parse_pickup` layout. Only the bot's own pickups are
  recorded, exactly like `toolsudp.on_pickup`; a weapon item
  (`item_id <= 200`) becomes the held weapon. This is the ONLY
  way the worker ever learns a weapon id.
- **Fire send (real):** `_send_fire_burst` sends the proven
  ariyan sequence — switch weapon cmd 108, START_FIRE cmd 104,
  STOP_FIRE cmd 105 with tick + 6 — through the same
  `build_packet` path the Homer skill send already uses.
  `_build_start_fire_body` / `_build_stop_fire_body` are
  **byte-identical** to the proven `game.build_start_fire` /
  `build_stop_fire` (checked by test).
- **Command + button (real):** `"fire"` is a `gojo_commands`
  command; the homer loop polls it once per second and fires one
  burst at the next tick. The Hub Live Bot View has a **Fire now**
  button (same endpoint/auth as Pause/Resume/Cast/Follow).
  `"shoot"` is still unknown and refused with 400.

### What is NOT built, and the honest limits
- **No aim, no target selection.** The burst fires with the held
  weapon, facing wherever the bot faces. It does not pick an enemy.
- **No auto-fire in the BR worker.** Fire happens only when the
  dashboard sends it. (Parallel mode and CS solo still auto-fire
  on their own.)
- **No weapon yet = no shot.** Until a cmd 111 weapon pickup is
  seen, a fire command logs "no weapon yet" and sends nothing.
  A paused / dead / knocked bot holds the command until it resumes,
  like cast_homer_now.
- **The fire body contents were NOT decrypted.** The TEA session
  key is not in the capture, so no fire body was decrypted and
  none is claimed — only cmd numbers, counts and body sizes are
  proven. The tick is the worker's local elapsed-ms tick
  (`brain.server_time_now`, the same source the movement bodies
  already send), NOT a server-anchored tick — `server_time_ms`
  is never set from a server packet in this worker.

Status: **In code, never proven on phone.** Verified: `ast.parse`
on the touched files — 0 failures; `pytest tests/test_fire.py`
tests/test_takeover.py tests/test_commands.py tests/test_parse.py
tests/test_proto.py tests/test_step9.py tests/test_user_code.py —
**41 passed**; Flask test_client `GET /features` 200 (Fire now
button present) and unauthenticated
`POST /api/client/task/1/command` 401 on both dashboards (Flask
and FastAPI, checked for `fire` and `pause`). Features total is now
**58 — 7 Done, 33 In code, 2 Partial, 16 To build**. Phone test
still needed: run a squad, pick up a weapon, press Fire now on
the Hub, and check the worker log for the `[CMD] fire` line —
then check in game whether a shot actually happened. No live
server was run, no match/account code was run, nothing was pushed.

## Step 11 — Scheduler + daily report + auto backup (2026-12-09)

### Scheduler — scheduler.py, menu option 10
A run-at-a-set-time scheduler, built for Termux. There was no
scheduler code before — only the 24h auto-stop inside a run
(`squad_runner.SQUAD_AUTO_STOP_SECONDS`, overridable with
`--hours`). This module is a CHECKER + LAUNCHER, not a daemon:
Termux kills background daemons, so a daemon would launch runs
nobody is watching. `python scheduler.py --check` prints due /
next run and starts nothing (run it each morning, or from
Termux:Widget / Termux:Boot). `python scheduler.py --run`
launches ONLY when due, in the foreground, through the EXISTING
entry point (`python main.py --termux --region BD --guild
3092262952 --hours <n>`) — no new match path. One run per day
max (`last_run` in schedule.json). The runner still asks its
one "Reuse saved bots?" question, so a scheduled launch is not
fully unattended — this does not pretend otherwise. Times are
the phone's local time. Menu option 10 sets / clears / checks
the schedule.

### Daily report — daily_report.py, menu option 10, /api/live
One Markdown file per day in `daily_reports/report-YYYY-MM-DD.md`,
built ONLY from numbers already recorded — nothing invented:
glory total + change vs the previous recorded day
(glory_history.py snapshots; no snapshot yet = "not recorded",
never 0), matches played / finished / failed + rounds from the
run log (glory_track.py parse_log). Likes are always "not
recorded": no like-count read has ever landed in this project
(like count read is PARTIAL), so no like number is guessed.
The Hub Live Bot View shows the report line, and /api/live
carries a `daily_report` key.

### Auto backup — backup.py, menu option 10
A timestamped LOCAL backup into `backups/backup-YYYYMMDD-HHMMSS/`
of account_bd.json, like_pool.json, token_cache.json (AES-256-GCM
encrypted — the key is in the env, never in the file),
glory_history.json, character_choice.json, schedule.json and
daily_reports/, with a sha256 manifest per file. Local only: it
NEVER uploads anywhere (backup upload to GitHub stays To build).
`.env`, gojo.db and logs are NEVER copied. Restore needs an
explicit confirm=True and refuses a backup whose manifest is
missing or whose files no longer match their sha256.

### What is NOT built
- No background daemon / no Termux cron — Termux does not run
  one reliably, so the scheduler is a checker the user runs.
- No fully unattended launch — the runner's reuse question is
  still asked.
- No GitHub backup upload — backup.py is local only.
- No like numbers in the report — none have ever been recorded.

Status: **In code, never proven on phone.** Verified: `ast.parse`
on the touched files — 0 failures; `pytest` — **51 passed**
(Step 11 + Step 9 + fire + takeover + commands + parse + proto
+ user-code suites); Flask test_client `GET /features` 200
(mentions Scheduler, Daily report, Auto backup) and
`GET /api/live` 200 (carries `daily_report` and `schedule`
keys); menu option 10 under piped input draws and exits cleanly;
`scheduler.py --check` prints "Due: False, next run: None" with
no schedule set. No live server was run, no match/account code
was run, nothing was pushed. Phone test still needed: set a
time in menu option 10, build a daily report after a live glory
read, run a backup, and check the Hub shows the report and
schedule lines.

## Step 12 — Friends list + guild members / kicks / invites + like targets / history (2026-12-09)

Audit first: guild members ARE fetched in code already — `fetch_clan_info_live()` in ariyan_parallel_app.py POSTs the same GuildReq payload to `/GetClanMembers` (probe_clan_glory.py does the same standalone) and saves `member_glory` {uid: weekly} into clan_history.json. Friend-confirm is real (friend_request_api.py, `/ConfirmFriendRequest`, auto-accept in br_engine.py / nggl_core.py) and team invite/accept is real (nggl_core.invite_player_in_team / accept_team_invite, needs a live session's key/iv). What does NOT exist anywhere: a friends-list endpoint, a send-friend-request endpoint, a guild-kick endpoint, or a guild-invite endpoint (only RequestJoinClan, and the GROUP_CMD "KICKOUT" label is a team/group message id, not a guild kick).

### What was built
- **Guild members list — guild_members.py (new).** Read-only reader over clan_history.json: returns the saved members (uid + weekly glory, best first), the guild's member count and captain UID. Never logs in, never calls the server, never invents a member — empty until a live GetClanMembers read lands. Honest limit: the member fields come from infoClan_pb2, whose field numbers are UNVERIFIED guesses (and the glory wire dump proved the old GuildInfo numbers wrong), so the parse is unproven until a phone test.
- **Like target list + like history — like_targets.py (new).** Targets in like_targets.json (UID validated digits 6-15, same rule as the friend-confirm check; adding twice updates, never duplicates). History in like_history.json: one entry per like run (date, target, sent/total, like count before/after, delta). like_system.py cmd_like records every run, wrapped so a history failure never breaks a like run; a failed count read is stored as unknown, never as 0. No daily like cap: none exists in the like code, so none is invented.
- **Menu option 11 "Friends, Guild & Likes" (new submenu).** Shows saved guild members, refreshes them live (runs probe_clan_glory.py, which logs in with a squad bot), manages like targets (add/remove), shows like history. It says plainly that friends list and guild kick/invite are not available and why.
- **Hub:** goodx_features.py — "Guild members list" is now In code, "Guild kick / invite a member" stays To build, "Like target list" and "Like history" are now In code, "Send a friend request" and "Friends list" stay To build, "Team invite / accept" added as In code (live session needed). /api/live now carries `guild_members`, `like_history` and `like_targets` keys (file reads only, never a login).

### What is NOT built
- Friends list, send friend request, guild kick, guild invite — no endpoint or packet for any of them exists in the project.
- No member names — only UIDs and weekly glory are ever returned; no name is invented.

Status: **In code, never proven on phone.** Verified: `ast.parse` on the touched files — 0 failures; `pytest` — **5 new tests passed** (test_step12.py) plus the full suite; Flask test_client `GET /features` 200 and `GET /api/live` 200 (carries `guild_members`, `like_history`, `like_targets` keys); menu option 11 under piped input draws and exits cleanly. No live server was run, no match/account code was run, nothing was pushed. Phone test still needed: run option 11 → refresh guild members live and check the UIDs/weekly numbers match the in-game guild screen; like a profile (option 2) and check the run appears in like history.

## Step 13 — Safe mode / ban guard + multi-guild support (2026-12-09)

Audit first: the project already had a 24-hour auto-stop (squad_runner.SQUAD_AUTO_STOP_SECONDS, termux_runner.py --hours default 24), a once-per-day scheduler (scheduler.py), staggered guest registration ("to reduce rate limits", br_engine.py — no numbers enforced), and ONE real ban signal: MajorLogin returns a blacklist with a ban_msg, and br_engine.py raises RuntimeError("MajorLogin rejected: <ban_msg>"). app.py already says it, and it still holds: "A login error does not by itself prove a ban." There was no safe mode, no match/hour limit, and no guard. The guild id 3092262952 was hard-coded in 10 places.

### What was built
- **Safe mode — safe_mode.py (new).** Limits in safe_mode.json (ON by default): max 8 matches/day, max 2h/run, 300s pause between matches, max 3 login failures per bot per day. A launch gate: termux_runner.py checks safe_mode.can_start() before starting a squad and refuses with the exact reason on a recorded ban, a bot at the login-failure limit, or a reached match limit. The run length is capped to max_hours_per_run (only ever shortens a run). record_login_failure() recognises ONLY the exact "MajorLogin rejected: <ban_msg>" string as a ban; any other login error just counts as a failure. A good login clears failures; a recorded ban is cleared only manually (clear_ban), when the user checked in the game.
- **Ban guard — safe_mode.check_guard().** Reads recorded signals only, never logs in, never calls the server: recorded bans, login failures, matches recorded today, the saved guild member list (guild_members.py), and the run log's finished-match count (informational — the log is cumulative, not per-day). A bot missing from the member list is a warning, never proof of a kick — the member parse uses infoClan_pb2, whose numbers are UNVERIFIED guesses.
- **Multi-guild — gojo_guild.py (new, one setting).** GOODX_GUILD_ID env > guild.json > ANIMEHUN default (3092262952). All 10 hard-coded sites now read it: gojo_menu.py, glory_history.py, glory_read.py, probe_clan_glory.py, scheduler.py, daily_report.py, guild_members.py, glory_track.py, termux_runner.py (ticker fallback). One guild at a time, configurable — NOT a live switcher: bots join one guild per run, change the guild only between runs (menu option 12).
- **Menu option 12 "Safe Mode & Guild" (new submenu).** Shows guild + guard status, turns safe mode on/off, sets each limit, records matches finished (manual), runs the guard check, changes the guild, clears a recorded ban.
- **Hub:** goodx_features.py — "Safe mode / ban guard" and "Multi-guild support" are now In code; /api/live carries `safe_mode` and `guild` keys (file reads only). backup.py now also backs up safe_mode.json and guild.json.

### What is NOT built
- No ban-detection endpoint exists — the MajorLogin ban_msg (only on login) is the only ban signal; a bot banned mid-run is caught only at the next login or when it disappears from the member list.
- pause_between_matches_sec is a setting only: matches run inside the br_worker subprocess and no hook into its match loop exists, so nothing enforces the pause mid-run. Same for the daily match limit mid-run: it is enforced at launch from recorded counts, because the BR squad path prints no "Match done" line (only the parallel engine does), so no in-process hook counts squad matches automatically yet.
- No live multi-guild switching; no automatic restart after a guard stop.

Status: **In code, never proven on phone.** Verified: `ast.parse` on the touched files — 0 failures; `pytest` — **123 passed** (full suite, incl. 9 new Step 13 tests; two older count assertions updated for the two entries that moved To build → In code); Flask test_client `GET /features` 200 (contains "Safe mode / ban guard", "Multi-guild support") and `GET /api/live` 200 (carries `safe_mode` ok + `guild` ANIMEHUN 3092262952); menu option 12 under piped input draws (guard OK, 0/8 matches, 2.0h/run) and exits cleanly. No live server was run, no match/account code was run, nothing was pushed. Phone test still needed: open option 12, change a limit and check it sticks, run the guard check after a live member refresh, and start a run with --hours 24 to see it capped to 2h.

## Cache log flood fix — same 4 bots, not many accounts (2026-12-09)

User report from the phone: the Termux log was flooded with the same 4 lines repeating forever, interleaved with `GET /api/client/status` 200 every few seconds — `[CACHE] 19372611869 loaded`, `...12077...`, `...12280...`, `...12471...`. It is NOT many accounts — it is the same 4 saved bots (GOJO_S2QH92, 7A5FE5, J4SO5Y, EPMXQ7). `nggl_core.process_account_uid_pass` printed `"[CACHE] <id> loaded"` on EVERY cache hit, and the Hub re-auths those 4 bots every squad round (plus a force-fresh retry when a cached attempt raises). Fixed in `nggl_core.py`: a new `_log_cache_hit_once()` helper logs a cache hit only once per account per process, and again only if the cached session actually changed (new JWT — the fingerprint is a memory-only hash, never printed). Both cache-hit paths use it (`process_account_uid_pass` and `process_account_token`). The status endpoint itself never loads the cache (it only reads the DB + telemetry); the flood came from the squad pipeline's per-round re-auth in the same server process. Fresh `[LOGIN]` / `[OK]` lines are untouched — a real network login is still visible. Verified: new `tests/test_cache_log_flood.py`, 4 passed (3 cache-hit logins print once, changed token re-logs, token path once, repeated status polls emit no `[CACHE]` lines).

## Admin telemetry crash fix — psutil blocked on Termux (2026-12-09)

User report from the phone: `GET /api/admin/telemetry` returned 500. Traceback: `web_flask.py` `admin_telemetry` -> `psutil.cpu_percent()` -> `cpu_times()` -> `open("/proc/stat")` -> `PermissionError: [Errno 13] Permission denied: "/proc/stat"`. Termux on Android cannot read `/proc/stat`, even though psutil IS installed there — so the old code (which only handled psutil being *missing*) crashed anyway. Fixed in both dashboards (`web_flask.py`, `web_server.py`): a shared `_system_stats()` helper wraps every psutil read in try/except; on failure the endpoint returns 200 with the CPU/RAM fields at 0 and a plain `system_stats_note` ("System stats unavailable on this device (cannot read /proc/stat)."), and the rest of the telemetry (active squads, guilds, tasks) still comes through. No root required; when psutil works, the numbers shown are unchanged. The FastAPI startup CPU seed had the same unguarded call and is now guarded too. Verified: new `tests/test_telemetry.py`, 5 passed (psutil raising on both reads, psutil raising on CPU only, endpoint 200 with 0s + note, endpoint still 401 without admin, FastAPI helper degrades the same way).

## Auth page fix — Login only (2026-12-09)

User report from the phone: "Create new account not available, Only admin". He was right — `POST /api/auth/register` returns 403 "Registration is closed" by design (audit H6), but `static/index.html` still showed a "Create Account" tab and a "Create New Account" title, so the page promised what the server refuses. Fixed in `static/index.html` only: the Create Account tab is gone, the page shows Sign In only with the plain note "Registration is closed — only the admin account can sign in", and the JS no longer has a register mode or a register fetch (the failed-login prompt offering to create an account is gone too). Registration stays closed; the server 403 and the `ALLOW_PUBLIC_REGISTER` default are unchanged. Both dashboards serve the same `static/index.html`, so the fix covers Flask and FastAPI. Verified: Flask test_client `GET /` 200 with no Create Account tab/title and no register fetch, `POST /api/auth/register` still 403; new `tests/test_auth_page.py`, 2 passed.

## Glory ticker fix — post-match refresh + stale marker (2026-12-09)

User report from the phone, live screenshots 16:41–16:49: the Termux
ticker showed "Glory: 428" unchanged across Rounds 1, 2 and 3, while
the in-game guild screen showed the bots' weekly glory much higher
(S2QH92 413, 7A5FE5 321, J4SO5Y 291, EPMXQ7 107). The server HAS the
glory; the runner never re-read it after a match.

Three causes, all in the reader/ticker, none in gameplay:
1. **Silent failure.** `glory_live.refresh()` swallowed every failure
   and the ticker kept showing the last good total with no hint it
   was stale. Now every attempt is recorded (`last_error`,
   `last_attempt_ts`) and `get_status()` / `format_total()` mark a
   stale total as "428 (stale)".
2. **A hung refresh jammed the lock.** `refresh()` held `_LOCK`
   while awaiting `_fetch`, and the login inside `_fetch` has no
   timeout, so one hung login froze every later refresh forever.
   Now the fetch runs under `asyncio.wait_for` (45s), so the lock
   is always released.
3. **No refresh on match end.** The only trigger was the monitor's
   60s cadence, and the "Match Done" path just logged "Glory not
   measured — no server-parsed value exists" and re-joined in 1.2s.
   Now `squad_runner` schedules `glory_live.refresh_and_snapshot()`
   on the Match Done path (fire-and-forget, never blocks the re-join)
   and the monitor also refreshes when the round number increases.
   The log line now says the live refresh was triggered.

Honest limit (unchanged): the total is the sum of type-1 events in
the GetClanMainPageInfo response, which carries a bounded
recent-events list — so the sum can plateau while the in-game weekly
total keeps growing. The GuildInfo totalActivity / weeklyActivity
field numbers in infoClan_pb2 are UNVERIFIED guesses (the wire dump
proved the old GuildInfo numbers wrong), so the total was NOT
switched to them. If the ticker still plateaus after a match while
the in-game weekly rises, the event window is the cause, and the
next step is a members-based total from /GetClanMembers. No glory
number is ever invented: a failed read keeps the old total and
marks it stale; a match's own glory is still never measured from
worker stdout (audit C7).

Status: **In code, never proven on phone.** Verified: `ast.parse`
on the touched files — 0 failures; new `tests/test_glory_refresh.py`
(passed). No live server was run, no match/account code was run,
nothing was pushed. Phone test still needed: run a squad, finish a
match, and watch the ticker — it must show a fresh total (or
"428 (stale)" if the read failed), not the same number across
rounds.

## Step 14 — Squad lifecycle rebuild: always online, lobby hold, Team 4/3/2/1 (2026-12-09)

User's words (2026-12-09 17:01): "Need fix. Man. Because when I run
first time only first time I get Glory. Like a always online. Hold
for a second in lobby. New match team leader create group invite
others. 1+3=4. If one player missing. Add custom inviting on guild
members/uid to random player. Play, match end go to lobby check
team player. If 4 start. If 3 invite one / create one or missing
account relogin. If 2/1 you know.. I need really good thing not
something"

The lifecycle, in order (new `squad_lifecycle.py`, pure logic):
1. **Always online / lobby hold.** After all 4 lobby TCPs are up,
   `br_engine.master_loop` holds in the lobby
   (`GOODX_LOBBY_HOLD_SECONDS`, default 5s, 0–30) BEFORE the leader
   creates the team. The lobby presence IS the live, authed TCP
   sessions + keepalives — no presence packet exists in this
   project (presence-investigation-2026-12-09.md), so nothing is
   invented.
2. **Team formation 1+3=4.** Leader creates the group
   (`nggl_create_team`, field 1: 1), 3 slaves join by team code
   (`br_join_team_pkt`, field 1: 4). The match only starts when
   the team is 4/4 — `start_watcher` already refused to start
   until every slave's team response was seen, and now logs
   "Team 4/4 — all slaves joined".
3. **Post-match lobby check.** After a match ends, back to the
   lobby: a dwell (`GOODX_POST_MATCH_LOBBY_SECONDS`, default 5s)
   replaces the old 1.2s instant re-join, then the team is
   counted — 4/4 starts the next match; 3/4 relogins the missing
   bot once, right now (`squad_runner`, `_auth_one`); 2/4 or 1/4
   rebuilds (relogin, then the existing ban-replace path). Every
   step is logged plainly: "Lobby hold", "Lobby check — Team
   4/4", "Team 3/4, missing UID … — relogin", "rebuilding team".
4. **Glory after every match.** The live total is read at match
   end and again at the next round start; `glory_delta()` logs
   whether it moved ("+704 after last match" or "still 428: last
   match credited no new glory yet"). No number is ever invented.
   Finished matches are now also counted in safe_mode
   (`record_match_finished`) — the BR squad path finally has a
   real in-process hook for its daily counter.
5. **Lobby TCP close detection.** `master_loop` / `slave_loop`
   used to drop a server-closed lobby TCP silently (no log line),
   so the presence hypothesis could never be checked. A closed
   lobby TCP is now logged ("Lobby TCP closed by server").

Honest limits: **custom invite to a random guild member UID is
To build.** `squad_lifecycle.pick_invite_uid()` already picks the
candidate (missing bot first, then a guild-member UID from the
saved member list), but sending it needs the leader's live lobby
TCP inside the worker (`nggl_core.invite_player_in_team` exists
as a builder only), and the worker's match flow expects all 4
assignments to be our own bots — a random human in the team would
break it. The runner therefore only ever invites / relogins our
own bots. The post-match dwell is a pause between matches, NOT a
live lobby session (the worker subprocess is gone when a match
ends); the next round re-opens 4 lobby sessions and holds in the
lobby before team create, and the log says which is which. Menu
option 12 now shows the hold/dwell seconds.

Status: **In code, never proven on phone.** Phone test still
needed: run a squad and watch the log — "Lobby hold — all 4 in
lobby, holding 5s", "Team 4/4", after a match "Lobby check — Team
4/4" + "Glory check — …", and whether any "Lobby TCP closed by
server" line appears (that proves or kills the presence
hypothesis).

## Hub professional redesign (2026-12-09)

The user said the web UI was "normal" and wanted it professional. The Hub
(`static/index.html`, served by both dashboards) and the Features page
(`goodx_features.py`) were redesigned — CSS/theme only, no logic changed:

- Dark professional theme: deep navy background with subtle emerald/indigo
  glow, dark surfaces, consistent borders, and a gradient GOODx logo.
- Header: GOODx SQUAD OS branding with the "Automated Guild Glory Platform"
  subtitle, version badge, and a product footer (v2.0 OB55, 4-bot squads,
  Homer skill 5506, 24/7 matchmaker).
- Cards, tables, inputs, buttons, and modals all restyled to match;
  mobile-first (phone screen first, then desktop) — the header wraps and
  the nav tabs scroll on a small screen.
- Features page: brand header, four stat cards (Features / Done / In code /
  Partial), filled status badges, styled takeover buttons, footer.
- Nothing was removed or faked: every button keeps its exact endpoint call
  (launch, takeover Stop/Pause/Cast Homer/Follow leader/Fire now, coupons,
  admin, telemetry). Auth is still Login only — registration stays closed,
  no Create Account tab. No API route, auth rule, or token rule changed.

Verified: Flask test_client GET / 200, GET /features 200, POST register
still 403, unauthenticated POST /command still 401; full suite 152 passed.
Phone check still needed: open the Hub on the phone and confirm the dark
theme, header, and footer look right in Chrome.

## Step 15 — Clash Squad Hub launch: real CS path, no BR fallback (2026-12-09)

The user proved it on his phone: he created 2 squads — 1 CS, 1 BR —
but ALL were BR. Both showed "BR Ranked - Bermuda" in the Hub. Cause:
`squad_runner.py` accepted mode CS and silently rewrote it to BR
("CS matchmaking not verified yet, running BR Ranked fallback").
That fallback is deleted. There is no CS fallback any more.

What a Hub CS launch does now (`cs_launch.py` + `squad_runner.py`):

- Runs the real Squad CS Bot — `homer_player/skilluse.py` main()
  ("Squad CS Bot — FINAL v3"), game_mode 15 (proven in
  `homer_player/tools.py` `clash_start_packet()`), as a subprocess:
  `--region BD --squads 1 --clan <guild> --matches 0`. It reads its
  OWN account file (`homer_player/accounts.json`, NOT
  `account_bd.json`), pops 4 accounts, joins them to the clan itself,
  logs in, and plays Clash Squad over UDP. No CS packet or mode
  number was invented.
- The pipeline streams the runner's stdout into the task log (ANSI
  colours stripped), counts finished matches from the runner's own
  "MATCH #N finished" lines, records each one in safe_mode, and
  triggers a live glory refresh after each one — exactly like a
  finished BR match. It monitors the process until the 24h squad
  deadline, a delete, or the runner exiting on its own.
- If CS cannot run, the launch is REFUSED with the missing
  prerequisite named in plain language — at the endpoint, before any
  task is created or token deducted (both dashboards), and in the
  pipeline as defence in depth (task failed + token refunded):
  fewer than 4 accounts in `homer_player/accounts.json` (the count
  is named), or `protobuf_decoder` not installed. It never silently
  runs BR instead.
- The squad card shows the real mode: a "Clash Squad" / "BR Ranked"
  badge next to the region. The launch form now says "Clash Squad
  (mode 15)". The Features page Live Bot View line and `/api/live`
  running tasks also carry the mode. BR launches are exactly as before.
  (Audit D removed the card's old "CS replay delay 10-20s" / "1.2s
  Fast Auto-Queue" labels — neither was measured anywhere.)

Honest limits: the CS runner stops by itself after 8h (its own
`RUN_TIME_LIMIT` in `skilluse.py`) and moves its accounts to
`used_accounts.json`, so one CS launch plays at most ~8h — launch a
fresh CS squad to play more. This fix does NOT relaunch it or move
accounts back, because "used" is the runner's own lifecycle and
reusing those accounts immediately would be guessing. The CS runner
also does its own login and clan join, so the BR steps (account
generation, like, guild join, br_worker) do not run for a CS squad —
a CS squad's roster comes from `homer_player/accounts.json`
(uid + name only, never passwords).

Status: **In code, never proven on phone.** Verified: `ast.parse` on
the touched files — 0 failures; `pytest tests/test_cs_launch.py` —
13 passed (prerequisites, roster order, command shape, no-fallback
source check, endpoint refusal without accounts with no task and no
token deducted, endpoint accept with accounts, BR launch still
works, card/form mode text, live-snapshot mode, pipeline refusal
with token refund); full suite — 169 passed, 0 failed. No live server
was run, no match/account code was run, nothing was pushed. Phone
test still needed: add 4+ accounts to `homer_player/accounts.json`,
launch a CS squad from the Hub, confirm the card says "Clash Squad"
(and the BR squad still says "BR Ranked"), and watch a match play
in the task log.

## Security audit — Team A (2026-12-09)

Local-only audit, no push. Fixed: backup restore path traversal
(backup.py), like-pool + like-token files now encrypted at rest
(like_system.py, make_like_tokens.py), /api/live log tail now redacts
JWTs and key=value secrets (goodx_features.py), Flask CORS no longer
reflects an origin for unlisted origins (web_flask.py), client IP
honours X-Forwarded-For only with WEB_TRUST_PROXY=1 (web_server.py,
web_flask.py), Bearer parsing strips one leading prefix only,
admin int validation + bulk-coupon cap 100/call (both servers),
db.update_squad_task column allowlist, daily_report date validation,
encrypted-aware account reads (safe_mode.py, gojo_menu.py,
ariyan_parallel_app.py, ariyan_br_engine.py), 0600 on the parallel
app's users/coupons/notices stores, .env.example corrected
(registration is CLOSED by default). Tests:
tests/test_security_audit_a.py — 17 passed; full suite — 186 passed.

To build (not fixed, reason):
- accs.txt full encryption — BLOCKED: midx_guest.py appends raw
  pipe-delimited lines and homer_auto_equip.py parses with a direct
  open(); an encrypted whole file would be corrupted/unreadable.
  Route both through shared_accounts.py first, then switch to
  gojo_storage.write_text_file. File stays 0600 in the meantime.
- Hardcoded protocol hex constants (FIELD22 payloads, P[57] session
  hash, equip command hashes) — NOT moved to env: they are fixed
  protocol constants, not credentials, and changing them risks
  breaking the protocol; only the six GOJO_*_HEX secrets are env-only
  (gojo_secrets.py, verified: no hardcoded copies remain).
- Session tokens: 7-day expiry, rotated on login, revoked on logout.
  No rotation-on-use and no device binding — would need a session
  table + client fingerprint; not guessed.
- urllib3 InsecureRequestWarning is suppressed in 7 files, but no
  request uses verify=False / CERT_NONE — verification stays on;
  suppression only hides warnings. Removing the suppression is safe
  but noisy; left as is.
- JWT signatures in the local token cache are never verified
  (token_cache_policy.py M1): the server's signing key is not
  available to this project, so only the game server can prove a
  cached token genuine. Do not claim otherwise.

## Reliability audit — Team C (2026-12-09)

Local-only audit, no push. Squad lifecycle, 24/7 runner, safe
mode, token accounting, glory reading, CS/BR pipelines, command
channel. Tests: tests/test_reliability_audit.py — 20 passed;
full suite — 206 passed (169 before + 20 here + 17 Team A);
py_compile 0 failures on all touched files; Flask + FastAPI
test_client checks (unauthenticated launch/command 401, /features
200) and a piped-input menu run (`0` → "Bye.", exit 0).

### Behaviour changes — read this before running
1. **A squad now waits up to 5 minutes between matches** (was 5s).
   The post-match dwell is max(lobby dwell, safe mode's
   pause_between_matches_sec, default 300). Same for CS: the runner
   takes --pause-between-matches 300 instead of its own 10–20s.
   Change it in menu option 12 (Safe Mode) if you want faster
   re-queues; safe mode off restores the old 5s / 10–20s.
2. **A run now stops when the daily match limit is reached**
   (default 8/day), mid-run — BR at the top of the next round, CS
   after the next counted match. Before, only the launch gate
   checked the limit, so a running squad played past it until the
   deadline.
3. **A run now lasts at most safe mode's max hours (default 2h)**,
   on web launches too. Before, only Termux capped the run; the
   web path always ran the full 24h. Auto-stop messages now print
   the real length instead of a hardcoded "24 hours".
4. **Pause / resume / cast / fire / follow now reach all 4 bots.**
   Before, only the first bot loop to poll the command file saw a
   squad command — "pause" paused one random bot.
5. **A match only counts when the server confirmed its end.**
   Worker exit 0 = finished. Exit 76 = local sessions ended but
   the server end is unconfirmed — logged as unconfirmed, NOT
   counted, no glory credited from it. Any other nonzero exit
   (including the old 75 fallback) = failed, not counted. Before,
   every worker exit counted as a finished match and printed
   "Match Done", so crashes and unconfirmed ends burned the daily
   limit and looked like played rounds.

### Fixed
- **Command channel drain race** (gojo_commands.py): drain read the
  file then unlinked it — a command written in between was deleted
  unread. Drain now claims the file with an atomic os.replace()
  first. Writes use a unique tmp name (the old fixed .json.tmp let
  two writers clobber each other). Records carry a unique id and
  are dropped when older than 300s, so a crashed worker's command
  can no longer be picked up by the next round's worker.
- **Safe-mode launch gate on web** (web_server.py, web_flask.py):
  only Termux checked can_start(). Both web launch routes now
  refuse on a recorded ban, a login-failure stop, or a reached
  daily limit, before any task is created or token deducted.
- **CS "finished" line** (homer_player/skilluse.py): "MATCH #N
  finished" printed even after a crash and after run_match_once
  returned False (no match started) — and the pipeline counted
  both. It now prints only on a real finish ("failed" otherwise),
  and the pipeline matcher requires the exact success line.
- **CS nonzero exit** (squad_runner.py): a crashed CS runner was
  marked "completed". Nonzero exit is now "failed".
- **Zombie processes** (squad_runner.py, termux_runner.py):
  terminate/kill paths never waited, leaving zombies. Every
  kill path now awaits wait() (5s cap).
- **Double token refund** (squad_runner.py): delete_squad() refunds
  early-status tasks then deletes the row; if the pipeline then
  raised, the old unconditional refund paid the token a second
  time. The failure handler now refunds only when the task row
  still exists.
- **Re-entry guard** (squad_runner.py): a second concurrent start
  for the same task id used to run two pipelines (two workers,
  one squad number/command file/UDP log). Refused at the entry
  point now.
- **Stale glory snapshots** (glory_history.py): a snapshot recorded
  after a failed refresh stored the last good total as if fresh.
  Snapshots now carry "stale": true/false from the live reader.
- **Misleading engine logs** (br_engine.py): start_watcher said
  "retrying team creation in 5 seconds" — no in-process retry
  exists; the attempt ends and the runner re-queues. Wording fixed
  (3 lines). Team formation itself verified sound: lobby hold
  before create (field 1: 1), slaves join by team code (field 1:
  4), start_watcher refuses until every slave's team response is
  seen ("Team 4/4").

### To build (not fixed, reason)
- **Custom invite to a random guild member UID** — still To build
  (squad_lifecycle.py already documents it): sending the invite
  needs the leader's live lobby TCP inside the worker, and the
  worker expects all 4 match assignments to be our own bots.
- **Bounded event-window glory plateau** — documented, not fixed:
  the live total sums type-1 events from a bounded recent-events
  list, so it can plateau while the in-game weekly total grows.
  Next step is a members-based total from /GetClanMembers.
- **Refund micro-race** — the failure-handler existence check
  closes the common double-refund path, but a delete_squad refund
  landing in the one-DB-round-trip window between the check and
  its row delete can still double-pay. Closing it needs a refund
  marker column on squad_tasks.
- **Multi-process pipeline start** — the re-entry guard is
  per-process (one event loop); two separate processes (web +
  Termux) starting the same task id are still unguarded. Needs a
  cross-process lock or a DB running flag.
- **Presence hypothesis** — whether the server closes the lobby
  TCP at match start is still unproven; the engine now logs a
  server-closed lobby TCP instead of dropping it silently, so a
  phone run proves or kills it.
- **Safe-mode member-list check** — still only as good as its
  parse: infoClan_pb2 field numbers are unverified guesses, so a
  bot "missing" from the list is a warning, never proof of a kick.
- **glory_live.refresh() lock skip** — when a refresh is already
  running, a second call returns silently (ticker cadence is 60s,
  so the next tick retries). Left as is.
- **TERMUX local user** — termux_runner tops the TERMUX user to
  999999 tokens on every start (owner pays no points locally).
  By design, not a leak; the web token economy is untouched.

## Safe-mode daily-count reset — counting-bug clean-up (2026-12-09)

The user was locked out on his phone: menu option 1 refused the launch
with "STOP: 45 matches already recorded today (limit 8)". 45 was wrong.
Before the deep audit (finding C2), EVERY worker exit — crash,
unconfirmed end, fallback timer — was counted as a finished match, so
the stored count in `safe_mode_usage.json` was inflated with matches
that never earned glory. The audit fixed counting going forward (only
exit code 0 counts as finished), but it could not repair the count
already stored — so the user stayed locked out today by bad data.

Fix: `safe_mode.reset_today_matches()` clears ONLY today's recorded
match count and returns how many it cleared. It never touches recorded
bans, login failures, limits, or any other day.

- Menu: option 12 (Safe Mode & Guild), item 9 — "Reset today's match
  count". It shows the current count, explains the old counting bug,
  and asks y/n first; anything but "y" cancels and the count is
  unchanged.
- Hub: admin-only endpoint `POST /api/admin/safe-mode/reset-today`
  on both dashboards (Flask `web_flask.py`, FastAPI `web_server.py`),
  with a "Reset Today's Matches" button in the Admin panel that asks
  for confirmation before calling it. Non-admin calls get 401.

Status: **In code, never proven on phone.** Phone test: menu option 12
item 9 (or the Hub button), confirm, then launch option 1 — the gate
must let the run start, and bans/limits must be exactly as before.

## Stale squad cleanup (2026-12-09)

User report from the phone, 2026-12-09: the Hub monitor said "No
active squads running" but the menu launch gate refused with "You
already have 3 active squads - stop/delete one first to launch
another." Both were telling the truth about different things: the
monitor reads in-memory TELEMETRY, which is empty in a fresh
process, while the cap counts `squad_tasks` rows in an active
status — and NOTHING ever flipped a row to completed/failed when
its worker process died (Ctrl+C, crash, phone reboot, Hub
restart). Dead squads blocked the cap forever. Worse, Hub startup
re-resumed those dead rows (`resume_all_active_squads()`), which
is why the user's old CS squad auto-resumed today and refused
with "needs 4+ accounts".

Fix, DB/lifecycle only — no gameplay, match flow, safe-mode
limits, token costs, or the 3-squad cap for LIVE squads changed:

- **Liveness tracking.** `squad_tasks` gains two columns
  (`worker_pid`, `last_heartbeat`), added by a safe migration in
  `db.init_db()` — ADD COLUMN only, so existing DBs (including
  the phone's `gojo.db`) keep working with no data touched. The
  pipeline records its own pid at start
  (`db.touch_squad_heartbeat(task_id, pid=os.getpid())`) and a
  background loop refreshes the heartbeat every 60s while it is
  genuinely alive (`squad_runner._heartbeat_loop`, cancelled in
  the pipeline's `finally`).
- **Stale sweep.** `db.sweep_stale_squads()` (threshold 10
  minutes, `STALE_SQUAD_HEARTBEAT_SECONDS = 600`): a row in an
  active status is stale when its last heartbeat — or, for a row
  that never heartbeated, its `updated_at` — is older than 10
  minutes, or its recorded worker pid is dead and its heartbeat
  is also older than 60s (the 60s guard is pid-reuse protection:
  a fresh heartbeat always wins over a pid check). Each stale
  row is marked `failed` with a plain log message naming the
  cause. **Refund rule, same as `delete_squad()`:** a token is
  refunded only for early statuses (pending / generating /
  joining / matching); a squad that reached "running" already
  played, so its token is spent and is NOT refunded. The sweep
  marks rows failed — it NEVER deletes squad rows, accounts, or
  any other data.
- **Wiring.** The sweep runs (a) inside
  `db.create_squad_task_and_deduct()` before the cap count, and
  in both Hub launch routes before their fast-path count, so a
  launch is never refused on dead rows — if the cap is genuinely
  full of LIVE squads the existing refusal message is unchanged;
  (b) at Hub startup in `squad_runner.resume_all_active_squads()`
  BEFORE the resume loop, so dead rows are never re-resumed;
  (c) on demand — menu option 12 (Safe Mode & Guild), item 10
  "Clear stale (dead) squads", and the Hub Admin button "Clear
  Stale Squads" calling admin-only
  `POST /api/admin/squads/sweep-stale` on both dashboards (Flask
  `web_flask.py`, FastAPI `web_server.py`), which reports how
  many stale squads were cleared and how many tokens refunded.

Status: **In code, never proven on phone.** Feature list:
"Stale squad cleanup", In code (total 67, In code 46). Phone
test: pull, then launch option 1 with 3 dead squads present —
the launch must go through instead of refusing, and the dead
rows must show as failed.

## MajorLogin HTTP 400 investigation — every bot login blocked (2026-12-09)

**Symptom (phone, two runs back to back, 2026-12-09 18:47 and 18:56):**
`[LOGIN] UID ... Majorlogin response: type=text/plain, bytes=29,
format=non-json, no safe numeric code; Majorlogin: HTTP 400; Stopped
at Majorlogin` — for all 4 saved GOJO bots AND all 4 brand-new Goodx
bots. Account generation works, likes work (4/4), guild join dispatch
works — only MajorLogin is rejected. The retry loop then hammers the
guest token grant and hits HTTP 429; the 429 is a consequence, not the
cause. Glory ticker stays 535 (no team ever forms).

**What MajorLogin sends (BD, `nggl_core.major_login`, the failing path):**
- URL: `<server_url from live version_config>/MajorLogin`, falling back
  to `https://loginbp.ppmainecoonghj.com/MajorLogin`; header
  `ReleaseVersion: <live latest_release_version or OB55>`.
- Payload: hand-built protobuf fields (`create_proto`), AES-CBC
  encrypted with the env `GOJO_AES_KEY_HEX`/`GOJO_AES_IV_HEX`
  (`encrypt_aes`); field 7 = client version `2.133.21` — pinned by
  `FORCED_CLIENT_VERSION`, which overrides the live `remote_version`
  from the version config. Field 26 = region (`BD`).
- The IND reference profile (`major_login_profile`, same version
  strings) is NOT used for BD; BD uses the legacy non-IND field set.
- A second implementation exists (`br_engine.major_login`, sync
  `requests`, `build_major_login_pb2`, `HARDCODED_CONFIG` remote
  version `1.132.13`); the squad path uses the `nggl_core` one.

**What works, and why it does not prove MajorLogin is right:**
- Likes use cached JWTs from earlier successful logins
  (`like_system.cmd_like` → `gojo_like.send_like`); guild join and
  LikeProfile hit the game server (`clientbp...`) with a Bearer JWT.
  MajorLogin is the only call that goes to the login host with a
  guest access token and a fresh encrypted payload — so its failure
  says nothing about the other calls, and their success says nothing
  about it.

**Fix in this change (no guessed cause):** the 29-byte body was never
printed — only its metadata. `nggl_core.major_login_error_body_preview()`
now prints it on a 400 (`[LOGIN] MajorLogin server says: ...`) when it
is provably safe: ≤200 bytes, printable ASCII, no JWT marker, no
credential keyword; anything else stays hidden. The failure line now
also logs the request host, release version, and profile
(`legacy-non-IND` vs `reference-IND`). Same preview rule added to
`br_engine.major_login`'s error. Tests: `tests/test_majorlogin_body.py`
(6 tests).

**Hypotheses, ranked — none proven until the body is read:**
1. **Client version rejected (most likely).** Field 7 is pinned to
   `2.133.21` / OB55 and never follows the live version config; the
   Play Store fallback in code is already `1.134.14`. If the game
   moved to a newer client, the server rejects the old payload with
   a short plain-text error. The body will say so (e.g. a version /
   update message) — or kill this theory outright.
2. **IP/device throttling.** Guest token grants hit HTTP 429 in the
   same runs, so the phone's IP is being throttled; a 400 is not the
   usual throttle response, but the two together point at the same
   IP being flagged. If the body names abuse/rate-limiting, wait it
   out instead of changing code.
3. **Login host / payload drift.** The login host comes from the live
   version config with a hardcoded fallback; if either moved, the
   request lands on a host that rejects it. The new host log line
   distinguishes this from (1).
4. **DataDome / bot challenge — unlikely.** Those return large HTML
   challenge pages, not a 29-byte plain-text body.

**Phone test:** pull, run option 1 once (saved bots), and read the
new `[LOGIN] MajorLogin server says: ...` line plus the `host=...
release=... profile=...` line. That one line decides between the
hypotheses above: a version message → unpin/follow the live version;
a throttle message → stop hammering and wait; anything else → report
the exact text back.

## BR_AUTH_ABNORMAL_GAME_CLIENT — MajorLogin 400 cause found (2026-12-09)

**The server named it (phone run 2026-12-09 20:39–20:41, after pulling
head `7f471192`):** every bot login failed with `MajorLogin server
says: BR_AUTH_ABNORMAL_GAME_CLIENT` (29 bytes), HTTP 400,
`host=loginbp.ppmainecoonghj.com release=OB55 profile=legacy-non-IND
region=BD`, `Stopped at MajorLogin (client_version=1.132.21 ...)` —
the live version follow works, so the version is EXONERATED. New
bots generated fine, guild join dispatched, stale sweep + backoff
ladder + "no match yet" ticker all worked as designed in the same
run. Correction to the section above: likes do NOT use cached JWTs —
the like path logs each bot in fresh via
`nggl_core._complete_major_and_getlogin` and it SUCCEEDS (4/4 OK in
the 18:55 run, same accounts, same minute, same host, same version).

**Field-by-field diff — squad login vs like login (BD, both
`get_payload` → `major_login`, same host, same release, same client
version 1.132.21, same AES encryption, same headers).** Built both
payloads with the real code and decrypted them: 49 fields identical,
11 differ. Of the 11, only 8 are real differences — device_id value
(same `Google|<uuid>` format, stable vs fresh) and reported IP value
(both plausible BD-family IPs) differ in value only, and field 21
is the documented region language (`bn` for BD in the squad path vs
`hi` hardcoded in the like path — `bn` is correct for BD, not a
suspect).

| Field | Squad (fails) | Like (works) |
|---|---|---|
| 8 OS | pool profile, e.g. `Android OS 16 / API-36 ...` | `Android OS 15 / API-35 (HONORLGN-L42/...)` |
| 12 / 13 resolution | pool, e.g. 1280 / 2400 | 1610 / 720 |
| 14 dpi | pool, e.g. `420` | `272` |
| 15 CPU | pool, e.g. `ARM64 FP ASIMD AES VMH | 2177 | 11` | `ARM64 FP ASIMD AES | 5606 | 8` |
| 17 GPU | pool, e.g. `Mali-G710` | `Adreno (TM) 610` |
| 18 renderer | pool, e.g. `OpenGL ES 3.2 v1.r38p1-01eac0` | `OpenGL ES 3.2 V@0615.98 (GIT@0c393b63cf, ...) (Date:05/02/25)` |
| 25 model | pool, e.g. `Xiaomi 2201122G` | `HONOR LGN-LX2` |

**The cause — a fingerprint no real phone has.** The squad path
overrode fields 8/12/13/14/15/17/18/25 with one of 5 pool profiles
(`device_profiles.PROFILES`, "lobe's declared profiles"), while the
rest of the payload stayed the HONOR capture's values (TH app paths
field 74/77, field 94, field 16). And 3 of the 5 profiles pair a
model with a GPU that phone never had:

| Profile | Pool claimed | Real phone |
|---|---|---|
| Xiaomi 2201122G (Xiaomi 12 Pro) | Mali-G710, 1280x2400, `2177 | 11` cores | Adreno 730, Snapdragon 8 Gen 1, 8 cores @ 3000 MHz (in-code tables `ariyan_br_engine` / `nggl_core` + public specs) |
| Samsung SM-A525F (Galaxy A52) | Adreno 642L | Adreno 618, Snapdragon 720G (`guest_generator.py` + public specs) |
| vivo V2312 (vivo V29 5G) | Mali-G57, 2400x1080 | Adreno 642L, Snapdragon 778G, 1260x2800 (public specs) |

(The other two check out: realme RMX2189 = Helio G35 / PowerVR
GE8320 / 1600x720, Redmi Note 10 = Snapdragon 678 / Adreno 612.)
A Xiaomi 12 Pro reporting a Mali GPU — with a Mali-style renderer
string and an 11-core CPU on an 8-core SoC — is exactly what an
"abnormal game client" check is built to catch.

**Fix in this change:** `app.login()` no longer passes a pool
profile into the login (`device_profile` stays `None`), so
`get_payload` uses the proven captured HONOR defaults — the squad
payload is now the like payload's shape, field-for-field, except
device_id, reported IP, and language. Per-account distinctness
still comes from the stable `Google|<uuid>` device_id + the
per-account reported IP. The pool table in `device_profiles.py`
was corrected to the evidence (GPUs above, Xiaomi CPU/resolution,
V2312 resolution) and is retained only as rotation-store schema —
it must be self-consistent before any future use in a payload.
Tests: `tests/test_majorlogin_abnormal.py` (payload equivalence,
no-profile login, corrected GPU values, like-error migration
pointer); `tests/test_device_identity.py` updated to the new
contract (profiles no longer sent).

**Correction (user, 2026-12-09, after the phone proof): one
account, ONE device, permanent.** The fix above unblocked logins,
but all four bots then sent the same HONOR model/GPU — four
logins looking like one phone. The user named that as the problem,
and the stored profile was sent again (pool GPUs corrected).
**Reverted 2026-12-10 — the phone proved it wrong:** on the
2026-12-10 00:17 run, all 4 fresh bots 400d again with the same
`BR_AUTH_ABNORMAL_GAME_CLIENT`, squad path and like path alike
(likes 0/4), while the same code with HONOR defaults had logged
all 4 in at 20:57. The GPU fix was not enough — the pool's OS /
renderer strings are still unverified, and only 8 fields are
overridden while the rest of the payload stays HONOR. So the
profile is assigned and stored per account (the rule is kept in
`device_rotation.json`) but NEVER sent; the payload keeps the
proven HONOR defaults. Sending a stored profile again needs a
pool verified field by field against real captures — never a
guess. See `device_profiles.py`.

**Honest limits — still unproven until a phone run logs in.** The
payload is now provably the same shape Garena already accepts from
the like path, but only a live login proves the flag is gone. If
it still 400s with the same message, the next suspects are (a) the
real source IP — four bots on one phone share one network IP, which
no code can change — and (b) the language field (`bn` vs `hi`).
The evidence that would decide it then is a MajorLogin request
captured from the real Free Fire client on the phone, field by
field against this payload. The double login per bot per round
(`_auth_one` tries cached then fresh, but with device args passed
the cache is bypassed so both attempts are identical fresh logins)
is noted, not changed — it cannot cause the FIRST 400.

## Like AES key migration (one-paste fix)

The full-project sweep moved the like AES key/IV out of code into
`.env` (`GOJO_LIKE_AES_KEY_HEX` / `GOJO_LIKE_AES_IV_HEX`). Until
those two lines are in `.env`, the like step fails fast with
`gojo_like: required env var ... is not set` and the run continues
without likes (non-fatal). After `git pull`, paste this once in
Termux (it finds the old values in git history, writes the two
`.env` lines, never prints the values, skips lines already present):

```
cd ~/goodx-v8
python3 - <<'PY'
import os, re, subprocess

def show(rev):
    r = subprocess.run(["git", "show", rev + ":gojo_like.py"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""

vals = {}
for n in range(0, 11):
    txt = show("HEAD~%d" % n)
    if not txt:
        break
    km = re.search(r"_?LIKE_AES_KEY\s*=\s*b?[\"']([^\"']+)[\"']", txt)
    im = re.search(r"_?LIKE_AES_IV\s*=\s*b?[\"']([^\"']+)[\"']", txt)
    if km and im and len(km.group(1)) == 16 and len(im.group(1)) == 16:
        vals = {"GOJO_LIKE_AES_KEY_HEX": km.group(1).encode().hex(),
                "GOJO_LIKE_AES_IV_HEX": im.group(1).encode().hex()}
        break

if not vals:
    print("Could not find the old key/IV in git history. Tell Muse.")
else:
    have = set()
    if os.path.exists(".env"):
        have = {l.split("=", 1)[0] for l in open(".env").read().splitlines() if "=" in l}
    added = []
    with open(".env", "a") as f:
        for k, v in vals.items():
            if k not in have:
                f.write("\n%s=%s" % (k, v))
                added.append(k)
    print("Added to .env: " + ", ".join(added) if added else "Both lines already in .env - nothing to do.")
PY
```

## Fix-all round — launch-flow little things (2026-12-09)

User order, 2026-12-09 19:01 Dhaka: "found out and fix all" — one
small bug at a time was costing hours. Seven items, all local, all
verified (full suite below). Nothing from this round is pushed until
he says so.

**1. Fast-queue retry hammering.** After MajorLogin 400 / guest-token
429 the 24/7 loop retried every 1.2s forever, hammering a
rate-limited endpoint. `squad_runner.auth_backoff_seconds(n)`:
ladder (1.2, 5, 15, 30, 60s cap) per consecutive failed auth round,
reset on a full 4/4 login or a 3/4 relogin restore; from the 2nd
consecutive failure the log says e.g. `Backing off 30s — guest token
grant rate-limited (429), attempt 4`. First failed round still waits
1.2s. Note: the 400/429 signal never reaches the runner as text
(`nggl_core` prints the status but returns `None`; `app.login`
raises only a generic `LoginFailure`), so the generic NGGL failure
is treated as login-shaped; ban-shaped reasons are excluded so
replacement still runs at full speed. Carrying the real HTTP status
into the exception needs an `nggl_core.py` change — not done here.
Tests: `tests/test_launch_flow_fixes.py` (13 tests).

**2. MajorLogin version pin — now follows live.** `nggl_core.version_config()`
fetched the live `remote_version` and threw it away
(`remote = FORCED_CLIENT_VERSION or j.get("remote_version")`), so
the `2.133.21` pin always won; `homer_player/autoupdate.py` already
documents the failure mode ("the login packet then sent a version
the server had already moved past"), and both sibling engines do
live-first. Now: live `remote_version` first, validated (exactly 3
numeric parts; rejects a live value echoing the Play Store app
version `1.134.14`, the wrong scheme). Fallback is the unchanged pin.
Live reads memoised 10 min per region; a fallback is never memoised.
`major_login_profile.build_fields(..., client_version=None)` now
takes an override for field 7 (IND hardcoded it before, so the
version never reached the packet); `nggl_core.get_payload()` passes
it on the IND branch. `process_account_uid_pass` /
`process_account_token` fetch the version config BEFORE the cache
check and pass the live version to `_cached_login_compatible()`, so
sessions minted under a newer live version are not rejected against
the pin next run. The failure line prints the sent
client_version/release/region next to `[LOGIN] MajorLogin server
says: ...`. The pin stays as fallback; no version invented. Root
cause still unproven until the phone body line is read. Tests:
`tests/test_version_live_follow.py`.

**3. Like log clarity + honest before/after count.** The fresh-run
`[Like]` line used the new Goodx_ bots, but the user read it as old
accounts. Now: every bot is labelled `Name (fresh)` / `Name
(saved)` / `Name (fresh/saved not recorded)` — the caller passes
`account_source` (`squad_runner` sets it on the generate/resume
branches) and the squad DB line quotes `gojo_like.format_like_summary`.
`like_squad` measures the count with the existing real
`get_like_count` (GetPlayerPersonalShow, same as the LIKEapi zip):
before-read on the first bot's login (session reused for its like),
20s settle (the count updates slowly), after-read with one
fresh-login retry, then `[Like] 2/2 likes sent ... — count before
8121, after 8122, delta +1`. A measured `+0` is printed as `+0`;
a failed count read prints `count NOT measured ... a 200 does not
prove a like landed` and delta stays `None`, never 0. Stored in
`LAST_LIKE_SUMMARY` (no JWT). The menu's like prompt now says who
will like before asking (fresh: "4 brand-new bots created in this
run ... not your saved bots"; saved: the names from
`account_bd.json`). Like behaviour itself unchanged. Tests:
`tests/test_like_measurement.py`.

**4. Launch-gate clarity.** `db.format_squad_cap_message(username,
active_tasks)` is the single source of truth; `db.create_squad_task_and_deduct`
fetches the owner username and stuck `id + status` rows inside the
same `BEGIN IMMEDIATE` transaction and now raises e.g. `You already
have 3 active squads (user TERMUX) — #12 running, #15 pending, #18
joining. Stop/delete one first to launch another, or clear dead
squads via menu option 12 → item 10, or Hub Admin → Clear Stale
Squads.` Both web launch pre-checks use the same helper. Cap (3)
and atomicity unchanged. This is the admin-vs-TERMUX confusion that
cost an hour on 2026-12-09 (admin's deletes did not clear TERMUX's
rows; the cap is per user).

**5. Hub startup sweep first.** Already present — `squad_runner.resume_all_active_squads()`
sweeps stale squads before reading the active list, and both Hub
startups call it — now pinned by order tests (sweep recorded before
the active-list read; Flask `_startup` and FastAPI `lifespan` both
schedule the resume). Dead squads never attempt to run on startup.

**6. Glory ticker honesty.** `glory_live.format_total()` now returns
`"no match yet"` (nothing ever read) or `"no match yet (last known
535)"` (leftover total, no match this run) until a match has run
(`match_played` flag, set by the post-match hook); after a match it
returns the plain number or `"N (stale)"` as before. `glory_read.main()`
says an empty recent-events list means "no events seen, not
necessarily no glory" instead of presenting 0 as measured. Tests:
`tests/test_glory_no_match.py`.

**7. Other little things.** Deleted the duplicated account-generation
log in `squad_runner` STEP 1 (two back-to-back "Successfully
generated ..." lines + two 1.0s sleeps; kept one line + one sleep).
`tests/test_glory_refresh.py` expectations updated to the new ticker
wording; `tests/test_cache_log_flood.py` stubs `version_config` (the
login path now fetches it before the cache check; tests never touch
the network).

**Verification:** full suite (see merge report); `MANIFEST.json`
regenerated.

## Full-project sweep — security, correctness, reliability, UI/UX (2026-12-09)

Four teams swept the whole tree in parallel (coordinator merge;
device identity was already fixed separately and left alone).
Local only, nothing pushed. Feature totals unchanged:
**66 — 7 Done, 47 In code, 2 Partial, 11 To build**
(Done = phone-proven only).

**Security (S1–S13, `tests/test_sweep_security.py`, 17 tests).**
Password resets and admin-password changes now revoke sessions
(`db.py`); an unchanged admin password keeps its hash and session
instead of re-hashing on every boot. Passwords bounded to 8–256
chars at hashing/verification (PBKDF2 CPU cap). `create_user`
rejects unknown roles and >64-char usernames. `create_purchase_request`
validates pack/method/txn; `redeem_coupon_code` rejects non-string
codes. Registration gate fails CLOSED on any value that is not an
explicit yes (`"off"`/`"flase"` used to OPEN it). Per-IP action
rate-limit tables prune stale entries. `.env` group-readable warning.
FastAPI `/docs`/`/redoc`/`/openapi.json` disabled. Backup dirs are
owner-only 0700; malformed manifests refused with `ValueError`.
Flask auth/shop routes reject non-string JSON with 400.
Verified still holding: env-only secrets, encrypted token cache
(`GOJOENC1` magic on disk), PBKDF2 200k, column allowlist, 7-day
sessions, closed registration on both dashboards, zero
`verify=False`/`CERT_NONE` repo-wide.

**Correctness (`tests/test_sweep_correctness.py`, 34 tests).**
Biggest finding: `proto/infoClan.proto` + `infoClan_pb2.py` had
PROVEN-WRONG wire numbers — a hand-built-wire experiment showed
captainUid=0, clanLevel=1427686818 (captain UID truncated to 32
bits), capacity=2 (real level), memberNum=35 (real capacity),
glory 0, and an activity event mis-parsed as a "member"
(weekly=107 = event amount). Rewrote with wire-proven numbers
(GuildInfo clanId=1, clanName=2, captainUid=4, clanLevel=5,
capacity=6, memberNum=7, slogan=12, region=13; response field 3 =
activity events, field 4 = nextRewardAt); unproven fields are
placeholders 100–104, never live-populated. Glory now read from
wire-direct type-1 event sums only; group glory is `None` when
never read (the `matches_played * 40` formula deleted); member
list from GetClanMembers stays To build (field 3 is events, not
members). `_mini_join_async` now POSTs uid/password as a form body
over verified TLS (was GET with `ssl=False` + credentials in the
URL — POST support on the Vercel join service is UNPROVEN until a
phone test confirms a join still lands). Squad runner: replacement
cap really stops the run (was an infinite loop); telemetry no
longer double-decrements; refunds only claimed on success;
telemetry snapshot is really JSON-serializable. Region fallback
is loud and records the actual region. Equip steps: non-200 is a
failure (was reported as success); `Host` follows the URL.
`dressup_cli` reads the encrypted pool; like-count reads try every
pool token. Scheduler: weekday string accepted; a day is marked
only after the runner actually started. Daily-report glory
matches snapshots on their UTC date. CS mode 15 comes from
`br_create_squad_pkt` field 3 = 15 (dead `clash_start_packet`
deleted). Emote negative-length decode returns `{}`.

**Reliability (`tests/test_sweep_reliability.py`, 21 tests).**
Bounded all unbounded retry loops: `generate_squad` raises after
10 failed slot rounds, parallel-squad attempts capped at 10/round,
CLI generator stops after 50 consecutive failures, wedged BR
workers killed after 3600s. Cross-process file locks for device
rotation, safe-mode usage/limits, and account saves (Hub + Termux
can no longer lose updates or hand two accounts the same identity);
all JSON writes are unique-tmp + fsync + atomic replace, mode 0600.
Hardened crash paths: unknown squad member ids, malformed CS phase
frames, torn sessions, corrupt safe-mode counters, truncated server
varints, closed-stdin prompts, empty device pool, pooled-session
close — all degrade cleanly instead of killing the run.

**UI/UX (`tests/test_sweep_ui.py`, 27 tests).**
Hub squad cards show the real status (no more "24H RUNNING" /
"24 hours" — safe mode caps runs at 2h by default, CS at 8h).
Takeover buttons (Pause/Resume/Cast Homer/Follow leader/Fire) now
on Hub squad cards, calling the real command endpoint. Delete no
longer claims the 4 bot accounts are deleted (they stay saved);
delete-route messages fixed on both dashboards. Admin RAM/CPU
shows the "unavailable" note instead of 0 MB. Auth-page wording
corrected (any admin-made account can sign in; only registration
is closed). Bulk coupon max now 10000. Expired token stops polling
and returns to sign-in. Menu: option 12 has a Back row; pool reads
are encrypted-aware; Web dashboard runs via `main.py --web`
(Termux Flask fallback); bad numbers refused plainly; no exception
class names in user-facing errors. `/api/live` log tail now
redacts bare tokens via the `gojo_logging` patterns. Route count
corrected: 34 API routes, same on Flask and FastAPI.

**Coordinator merge fixes (`tests/test_sweep_merge.py`).**
- Like AES key/IV moved from hardcoded constants in `gojo_like.py`
  to env vars `GOJO_LIKE_AES_KEY_HEX` / `GOJO_LIKE_AES_IV_HEX`
  (lazy load, fail fast naming the var; see `.env.example`).
  Migration: `git show HEAD~1:gojo_like.py | grep _LIKE_AES`,
  then hex-encode each ASCII value into `.env`. Never paste the
  values in chat.
- Refund micro-race CLOSED: `db.refund_squad_token_once()` pays at
  most once per task (`token_refunded` marker column, one BEGIN
  IMMEDIATE transaction); both refund sites in `squad_runner.py`
  use it. Multi-process pipeline start guarded: `db.claim_squad_task()`
  claims the row atomically (fresh-heartbeat + live-pid ownership,
  stale claims can be taken over); `execute_squad_pipeline` refuses
  a second claim.
- `probe_clan_glory.py` reads glory from type-1 activity events
  only; the GetClanMembers section is skipped (layout unproven).
- `ariyan_parallel_app.py` stats: the finished-matches counter is
  now `total_matches_finished`; `total_glory` is `None`
  (not measured). `ariyan_br_engine.add_glory` log line renamed
  honestly ("MATCH FINISHED").
- `.gitignore`: added `*.pem`, `*.key`, `*.p12`, `.accs-*`,
  `*.lock`, `.commands_squad_*.tmp`, `.token_cache.json.tmp`.

**Still open after the sweep (needs phone proof / user decision).**
- MajorLogin HTTP 400 root cause still unproven (phone body line
  pending); `_mini_join_async` POST support unproven until a phone
  join lands; CS path lacks the Step 14 lobby hold (1.5s settle vs
  5s) — reported, not changed without phone evidence.
- `accs.txt` encryption still blocked (`midx_guest.py` appends raw,
  `homer_auto_equip.py` parses raw) — needs the user's decision to
  route both through `shared_accounts.py`.
- Token shop UI, coupons list UI, Hub Lone Wolf launch, custom
  guild-member invite, members-based glory total — still To build.
- `br_engine.py` generation path pins login `client_version` to
  `1.132.13` (not the squad login path) — no evidence it is wrong;
  needs phone proof before changing.

## Step 16 — Fast mode: faster than ZX, measured by real server glory (2026-12-09)

Ordered 22:19 ("Yes fastest, faster — Beyond ZX"): the user's
ZX bots sit at ~8550 weekly glory each in-game while ours are in
the hundreds, and ZX cycles matches in seconds with no caps at all.
Step 16 makes our squad cycle faster — but measured by REAL server
glory, never a local counter. (ZX's own "glory" number is fake: its
`add_glory` just +1s a local file per finished match, +1 even when
a match merely goes quiet for 2 minutes, and it never reads the
server. Ours stays the honest live read: type-1 event sums, "no
match yet (last known N)", stale marking, never invented.)

Three teams built it in parallel (coordinator merge). Local only,
nothing pushed. Feature totals now:
**78 — 7 Done, 58 In code, 2 Partial, 11 To build**
(Done = phone-proven only). **565 tests passed, 0 failed.**

**Fast-cycle profile (`safe_mode.py`, `squad_runner.py`,
`web_flask.py`, `web_server.py`, `static/index.html`,
`tests/test_step16_fast_cycle.py`, 52 tests).**
`GOODX_FAST_MODE=1` enables it; default OFF (safe behaviour
unchanged unless enabled). Fast defaults: 60s between matches
(was 300s), 24 matches/day (was 8). The 2h run-length cap and the
3-active-squad cap NEVER change. Overrides
`GOODX_FAST_PAUSE_S` / `GOODX_FAST_DAILY_CAP`, read through
`gojo_env.load_dotenv()` so `.env` works. Validation, never
uncapped: daily cap must be a finite positive int 1–100 (bad value
→ safe cap 8, one log line); pause must be a positive number (bad
value → 60s fast / 300s safe, one log line). Per-squad flag beats
env; both web launch routes accept a per-launch `fast_mode` flag
(absent flag = env decides, never forced off); the Hub launch form
has a "Fast mode" checkbox and squad cards show a "Fast mode"
badge. Honest limits: fast mode raises ban risk vs safe mode —
said plainly, not softened. BR post-match glory recording awaits
the live refresh (up to the 45s refresh timeout) before the lobby
dwell, so it adds latency after each match; CS recording is
fire-and-forget instead.

**Glory per match, real server delta (`glory_history.py`,
`squad_runner.py`, `daily_report.py`).** After every match the
live server total is read before and after and the delta is
recorded in `glory_history.json` under `"matches"` and in the
daily report (`Match #1: glory 704 -> 812 (+108).`). A failed read
records "not measured" (delta `None`), never 0. A match ending
without a post-match read still records `before` + `None`. BR
`before` is exact (captured pre-spawn); CS `before` is approximate
(last known total at the finished line, no per-match start hook).
The ticker still says "no match yet (last known N)" until a match
has run. Read per-match deltas in
`daily_reports/report-YYYY-MM-DD.md` ("Glory per match") or in
`glory_history.json` under `"matches"`; the Hub does not yet show
them as a panel (follow-up).

**Faster team formation (`br_engine.py`, `squad_lifecycle.py`,
`squad_runner.py`, `tests/test_step16_team_a.py`, 54 tests).**
- Roster-first membership: on team invite frames the slave and
  master loops parse the server's team roster
  (`_team_roster_uids_from_payload`, f5→f6→f1 and f4-subcmd-12
  shapes only, via this file's own `parse_proto`) and mark those
  UIDs confirmed before local accept logic. The match-start gate
  is unchanged, so a roster shape the phone never sends degrades
  safely to the old inference. (The ariyan path already did
  roster-first via `_parse_team_roster`; the squad path did not.)
- Member-drop grace: when a full team drops a member, the
  lifecycle waits 8s (`GOODX_MEMBER_DROP_GRACE_SECONDS`, 0–30)
  re-checking before rebuilding; a bot rejoining inside the grace
  restores 4/4 with no fail streak and no rebuild. A round that
  starts short never graces.
- Stuck-search restart: a squad stuck searching with no
  team/match progress line for 45s restarts the search cycle
  instead of waiting for the 10-min stale sweep. Any progress line
  resets the clock; a started match disables the timeout. Note:
  this dominates the worker's own 180s `MATCH_ASSIGNMENT_TIMEOUT`
  — a silent assignment wait now restarts at 45s.

**Login takes (`nggl_core.py`, `br_engine.py`,
`tests/test_step16_team_a.py`).**
- Token-grant ban detection: a token-grant failure that is HTTP
  403 AND carries a ban code {1013, 1014, 1015, 10013, 10014,
  10015, 4026531857} or a ban word returns a `BANNED` sentinel
  instead of generic None, so the runner replaces the bot after 1
  failed round instead of 10. A 403 with no ban signal stays
  generic.
- Dirty-name retry: on a dirty-name rejection, `major_register`
  (nggl_core + br_engine) retries with the next candidate —
  Goodx + 4 superscript digits, then `Goodx_<4 random>`, then
  `Goodx<4 random>` — 3 retries, then gives up. Non-dirty
  failures still return after the first attempt. Both return the
  name actually registered. Note: `gojox_gen.py:major_register`
  (the live squad-generation path) does NOT have this retry yet —
  follow-up.
- Per-region Play Store lookup for the version-query parameter
  ONLY: IND → `com.garena.game.ffi`, everything else →
  `com.dts.freefireth`. The Play Store version is still only the
  `version=` query parameter — live `remote_version` still wins
  with the existing validation. Never use the Play version as the
  client version.
- Cleanup: deleted dead `nggl_core.py:get_device_for_account`
  (wrong RMX3700/Mali-G710 pairing, zero callers verified by
  grep). The separate copies in `ariyan_br_engine.py` and
  `homer_player/skilluse.py` are untouched.

**Protocol items — implemented, phone-UNPROVEN
(`br_engine.py`, `br_end_watch.py`, `tests/test_step16_team_b.py`,
19 tests).** Each logs one line so the phone log proves whether
the server uses it; if the server never sends the signal, behaviour
is identical to today.
- Match-end 407/3500: inbound 407/3500 treated as match end like
  cmd 103 — first reply cmd 861 (body `08 01`), sleep 0.8s, then
  mark complete. Only exit 0 counts as finished; exit 76
  unconfirmed stays. Log: `[UDP [M]] match-end cmd407 seen;
  replying cmd861`. Source: GitHub ZX_GLORY_FILE ONLY — the real
  APK engine (pulled from the phone 2026-12-09) never uses 407/3500
  as match end; it ends only on cmd 103/107 or 22 s idle. Keep the
  code, but do not claim the real ZX engine does this.
- Cmd 899 (LOADING_END): sent at match startup, on inbound cmd
  130, and on JOIN_MATCH, once per point. The empty body is a
  guess — no capture proves it. Source: GitHub ZX_GLORY_FILE ONLY
  — absent from the real APK engine.
- C2S clock tick cmd 2000: every ~1.85s during a UDP match, body
  = uleb tick starting at 0, += 60 per tick. Task starts with the
  match, cancelled when it ends. Whether the server reads a C2S
  2000 is unknown.
- HTTP /Ping keepalive: POST /Ping every 20s during a match (uid
  + now_ms, Bearer login JWT, TLS-verified via
  `nggl_core.send_ping`). Failures log at most once per match.
  Whether the server needs it is unknown — sessions survive
  without it today.
- Not covered: the CS/homer path has its own separate match loop
  with no 103 handling — left alone.

**What was NOT taken from ZX (deliberate).** Aim / target fire
(`fire_at_best_target`, fabricated enemies, self-reported cmd-106
damage) — forbidden by the project rule, fire stays unaimed,
weapon-from-pickup-only, facing as-is. Synthetic movement
(invented circle/zone centre). `verify=False` / gateway-first
login (credentials to a third party). Random per-login devices
(the exact bug class behind our 400). Hardcoded secrets. Idle-
timeout glory credit. No caps / unlimited matches. ZX's cmd 101
"fire" label is WRONG (101 = player join; 104/105 is fire, proven
by our own capture) — not taken. ZX's message-ids table is
byte-identical to ours; its ZXFF/ZXTeam protos add nothing.

**Honest limits — read before enabling fast mode.**
- Short-match glory is UNPROVEN. ZX cycles in seconds, but whether
  a seconds-long match earns real server glory is not proven —
  the 8500s on ZX bots are weekly totals, not proven 5-minute
  earnings (screenshots likely showed different rows / Guild Wars
  in progress). Fast mode is a bet that more completions = more
  glory; the per-match deltas will prove or kill it on the phone.
- Fast mode raises ban risk vs safe mode (24 matches/day, 60s
  pause). The user ordered speed anyway; the risk is stated here
  and on the feature list, not hidden.
- The 407/3500, 899 items are guesses from GitHub ZX code only —
  the real APK engine (pulled from the phone 2026-12-09) does not
  use them; its match ends only on cmd 103/107 or 22 s idle. The
  2000 tick and /Ping items ARE corroborated by the real engine.
  The phone log decides each one.
- `MajorloginReqBuild_pb2.py` still defines two fields numbered
  25 (`memory_available` msg + `device_model` str) — pre-existing
  quirk, noted here, resolve on any future regeneration (do NOT
  regenerate now).
- Follow-ups not built: dirty-name retry in `gojox_gen.py`
  major_register; Hub per-match-deltas panel; CS/homer-path
  protocol items.

## Step 17 — takes from the REAL ZX engine (2026-12-09)

The user pulled the unlocked ZX engine out of the APK with root
(`~/workspace/zx-real/`, single `main.py`, 5819 lines, strings
XOR-83 obfuscated) and ordered the upgrade. The deep read found
the real engine is a DIFFERENT, simpler build from the public
GitHub copy: no GIN 1079 anywhere, no target fire anywhere, match
ends only on cmd 103/107 or 22 s idle, 5 ms re-search, no caps, no
pauses, concurrent match stacking, random per-login devices,
`verify=False` everywhere, fake local glory counter (`add_glory`
+1 per bot per finish/death/22 s silence, never reads the server).
Its app number "240" = 60 squad-matches x 4 bots, not guild glory.
The code does NOT explain the ~8550 weekly glory on ZX bots; only
a 10-minute in-game watch of one ZX bot's THIS WEEK number can
prove whether short matches pay server glory.

**Taken (`br_end_watch.py`, `tests/test_step17_real_engine.py`, 4 tests).**
One diagnostic only: `BrEndWatch` records `idle22s=1` in its
summary when a session ever went quiet for 22.0 s. Our idle
timeout stays 150 s — the flag never changes any timeout or end
decision. It exists so the phone log proves how often a 22 s
cutoff would have fired in real matches.

**Corroborated, already in Step 16 (no new code).** C2S 2000
ticks, HTTP /Ping keepalive, roster-first team formation, 45 s
search timeout, 0.8 s `team_fresh` heartbeat during invites — all
present in the real engine. Step 16's 407/3500 + 861 reply and
cmd 899 came from the GitHub copy only and are labelled
GitHub-only above.

**Deliberately NOT taken.**
- No caps / no pauses / concurrent stacking / 5 ms re-search:
  ban risk, and our squad is one unit — a bot cannot re-search
  alone. Safe mode stays the default; fast mode stays capped.
- Fake glory counter: glory stays server-read-only, never local.
- Random per-login devices: the exact bug class behind our 400.
- `verify=False`, gateway login, hardcoded secrets: forbidden.
- MajorLogin ban-status set {2,3,8,9,10,14,15}: code-asserted
  only, zero capture evidence; our text-based ban check
  (`ban_msg`/`ban_reason`) is proven. INVESTIGATE only.
- Login fields 90/91/103, StartMatch region field 3: logins and
  matchmaking already succeed without them.
- Drop grace 8 s -> 2 s: 2 s is the real ZX value but more
  aggressive; keep 8 s until phone-proven.
- Idle timeout 150 s -> 22 s: phone proof needed first; the
  `idle22s` marker collects that proof.
- GIN 1079: absent from the real engine — nothing to take.
- Leader failover (lowest UID): our leader is already
  effectively lowest-UID in practice (generation assigns UIDs in
  increasing order, first generated leads); failover on leader
  drop stays INVESTIGATE.

**Proto notes from the real engine.** `infoClan_pb2.py` is the
only new schema: agrees with our wire-proven fields, but its
36/37/39 labels (total/weekly/honor) CONFLICT with our own
guesses in `glory_read.py` (36=weekly, 39=total) — needs a live
`GetClanMainPageInfo` + `GetClanMembers` decode against the
in-game screen, do not swap guesses. Field 25 is
self-contradictory in BOTH trees (descriptor says message,
builders send a string device model) — note for the next
regeneration, do not "fix" by trusting the descriptor.
`message_ids.py` is byte-identical to ours. All other ZX `_pb2`
files add nothing.

## JWT token pool (Step 18) — our OWN tokens for likes (2026-12-09)

The user's friend shared an AYAN like API. Its like-sending design
is real (LikeProfile + before/after count measurement, batch send,
stop at a target), but it cannot run as-shipped — no accounts, no
token file, missing `schedule` dependency — and its token source is
a third-party Vercel service that receives every account's UID +
password in a URL. GOODx does not use it. What was built instead
is our own pool, Garena-direct:

- `token_pool.py`: `python main.py --tokens [BD]` logs the saved
  bots from `account_bd.json` in through the ONE proven login path
  (`gojo_like._login_bot`: `br_engine.GeNeRaTeAccEss`, then
  `nggl_core._complete_major_and_getlogin` with a `major_login`
  fallback) and stores each JWT encrypted in
  `token_pool_<region>.json` (gojo_storage, AES-256-GCM,
  GOJO_STORAGE_KEY, mode 0600). A missing storage key fails fast —
  no plaintext file is ever written.
- TTL is `nggl_core.TOKEN_CACHE_TTL` (4500 s = 75 minutes). Expired
  entries are dropped on read and the file is rewritten without
  them. `refresh_pool()` re-logs only expired/missing accounts.
- `take_token(region)` hands out one valid, unused JWT for the
  like step and marks it used — a token likes one target per day,
  so the pool rotates. When none is valid it returns None; the
  caller must regenerate, never a fabricated token.
- A JWT is never printed or logged anywhere in the module. Counts
  and UIDs only.
- The like step is NOT rewired to the pool in this step:
  `gojo_like` still logs each bot in per like run. `take_token()`
  is the helper the like step will use next.

Honest limits — read before relying on the pool.
- The pool is EMPTY until generated on the phone: run
  `python main.py --tokens` after `git pull`, with saved bots in
  `account_bd.json` and GOJO_STORAGE_KEY set. Generation is a live
  login per bot — it cannot be proven in the VM.
- Tokens expire after 75 minutes, so the pool is a short-lived
  cache, not a permanent stockpile. With 4 bot accounts it holds
  at most 4 tokens per window; a bigger pool needs more accounts.
- Likes are still limited by one-like-per-token-per-day. The pool
  does not make likes land — only the before/after count read
  proves a like moved the count (see Likes section).
- The login inside `_login_bot` uses the proven BD path; `--tokens
  IND` (or another region) selects the pool file only.

## Step 19 — GOODx+ZX pace: ZX's speed, GOODx's honesty (2026-12-09)

User order: "GOODx+ZX". ZX's speed, our honesty — the in-game
number is the scoreboard, the terminal log tells the truth about
every match. Opt-in via `GOODX_ZX_PACE=1` (off by default; safe
mode stays the default) or the Hub "ZX pace" checkbox. Built
locally, NOT pushed. Full notes: `step19-zx-pace-NOTES.md`.

- Pace profile (`safe_mode.py`): 5s between matches
  (`GOODX_ZX_PACE_PAUSE_S`, validated 0–60) and 240 matches/day
  (`GOODX_ZX_PACE_DAILY_CAP`, validated 24–1000); bad values fall
  back to 5s / 240 with one log line. ZX pace wins over fast mode
  when both are on. The 2h run cap and the 3-active-squad cap NEVER
  change.
- 22s idle is a REAL match end in ZX pace only
  (`ZX_PACE_IDLE_TIMEOUT_SECONDS = 22.0`): 22s of UDP silence ends
  the session with the same `udp_inactive` reason as today — no new
  reason string, no counting change. Normal mode keeps 150s.
- Death ends that bot's session in ZX pace only: a self cmd 107
  sets the existing `LOCAL_SQUAD_DEATH_REASON` and breaks the
  receiver loop. Normal mode is untouched (still waits for revive
  / match end).
- Glory honesty: a death end flows to exit 76 → `unconfirmed` →
  the runner records its REAL server delta (failed read = "not
  measured", delta `None`). Only exit 0 counts as finished, so
  death ends never burn the daily limit.
- Plumbing: `zx_pace` is resolved once at launch, stored on
  telemetry, logged once at squad start, and passed to the
  br_worker subprocess as an explicit `GOODX_ZX_PACE="1"/"0"` env.
  Hub: "ZX pace" checkbox, `zx_pace` in the launch JSON, fuchsia
  "ZX pace" badge on squad cards. `_validate_launch_request` now
  returns a 6-tuple (zx_pace last); Step 16 tests updated to the
  new shape, no behaviour change to fast mode.
- Tests: `tests/test_step19_zx_pace.py` (52 new). Full suite:
  **633 passed, 0 failed**. Features: **80 total — 7 Done, 60 In
  code, 2 Partial, 11 To build** (+1 In code: ZX pace profile).

Honest limits — read before running it.
- Short-match glory is still UNPROVEN. ZX pace raises ban risk vs
  safe mode. Death-ended matches count as played for the glory
  delta but not as finished.
- NOT taken: concurrent stacking, ~5ms re-search, no caps (240/day
  is a cap, not unlimited), fake glory, `verify=False`, gateway
  login, random per-login devices.
- Phone test (after push + pull): set `GOODX_ZX_PACE=1` or tick
  the Hub checkbox, run 10 minutes, read the daily report "Glory
  per match" and the in-game THIS WEEK before/after. Positive
  per-match deltas = speed pays; +0 with completions = short
  matches don't pay.

## Step 20 — ZX MAX: glory volume (2026-12-10)

Why: glory per match is now PROVEN. The 01:02 squad's bots showed
92–123 THIS WEEK in-game on 2026-12-10 01:16 (~100 real server
glory per bot per match), so volume is THE multiplier: every extra
match is extra real glory. The user ordered glory above all else.

What was built (`safe_mode.py`, `squad_runner.py`, `br_engine.py`,
`web_flask.py`, `web_server.py`, `static/index.html`,
`tests/test_step20_zx_max.py`, `step20-zx-max-NOTES.md`):
- ZX MAX profile, opt-in via `GOODX_ZX_MAX=1` or the Hub "ZX MAX"
  checkbox (rose badge): **0s pause** between matches
  (`GOODX_ZX_MAX_PAUSE_S`, 0–60, bad values fall back to 0 with
  one log line) and **10000 matches/day**
  (`GOODX_ZX_MAX_DAILY_CAP`, 1000–100000, bad values fall back
  to 10000 with one log line). True 0s re-queue: no lobby dwell,
  no 1.2s breather.
- Precedence: ZX MAX wins over ZX pace wins over fast mode.
  Squad-start log line: `[Pace] ZX MAX ON — 0s, 10000/day...`.
  Same fast ends as ZX pace: death (self cmd 107) ends that bot's
  session, 22s UDP silence ends it — both exit 76 unconfirmed,
  never counted as finished. Glory stays the honest live server
  read + Step 16 per-match delta.
- The 2h run cap and the 3-active-squad cap NEVER change.
  `zx_max` is threaded through `execute_squad_pipeline`,
  post-match dwell, BR-loop checks, the CS pipeline, and into
  the br_worker via explicitly set `GOODX_ZX_MAX="1"/"0"` env
  (new `br_worker_env()` helper, never inherited blindly).
  `_validate_launch_request` now returns a 7-tuple (zx_max last);
  Step 16/19 tests updated to the new shape.
- Tests: `tests/test_step20_zx_max.py` (25 new). Full suite:
  **659 passed, 0 failed**. Features: **81 total — 7 Done, 61 In
  code, 2 Partial, 11 To build** (+1 In code: ZX MAX profile).

Early re-queue / concurrent stacking — NOT shipped. Studied the
real ZX engine (read-only, never copied/run): on match found it
spawns `play_game` as a background task with its own UDP
transport, leaves the team, sleeps 5ms, and re-forms immediately
while the match runs. GOODx cannot do that shape cleanly: the
runner is a sequential round loop (one br_worker subprocess, one
exit code, one glory delta per round) and the worker awaits all
match tasks in one gather with lobby TCPs held open by design.
The exact restructure (detach UDP sets per match, close lobby
TCPs at match start, worker stays alive reporting per-match
outcomes, runner parses mid-run completion lines) plus the
server kick/dedupe risk is written in full in
`step20-zx-max-NOTES.md`. Clean volume today without
restructure: 3 squads (12 bots) ≈ 1200 glory per match-round
at ~100/bot/match.

Honest limits — read before running it.
- What is NOT proven is whether a death-ended or 22s-idle-ended
  match pays the same ~100 — the per-match deltas will prove or
  kill it on the phone. If death-ended matches pay +0, the fast
  ends cost glory.
- ZX MAX raises ban risk above every other profile (10000/day,
  0s pause, death/22s ends). The 2h run cap and 3-squad cap are
  the only brakes left.
- NOT taken: concurrent stacking, fake glory, `verify=False`,
  gateway login, random per-login devices.
- Phone test (after push + pull): set `GOODX_ZX_MAX=1` or tick
  the Hub checkbox, run 10 minutes, read the daily report
  "Glory per match" and the in-game THIS WEEK before/after.
  Compare matches/hour against a ZX-pace run — ZX MAX should
  cycle visibly faster. Grep the squad log for
  `ZX MAX: self cmd107 (death) ends this bot's session` and
  `ZX MAX: 22s UDP silence`, and check whether death-ended
  matches still show a positive delta.

## Step 21 — Concurrent match stacking: the trick (2026-12-10)

Why: the user said it — stacking IS the trick to unlock more
glory. ZX runs the next match while the current one still plays;
GOODx now has the same shape, rebuilt in its own code (no ZX code
copied, no ZX engine imported or run).

What was built (`br_engine.py`, `br_worker.py`, `squad_runner.py`,
`safe_mode.py`, `web_flask.py`, `web_server.py`, `static/index.html`,
`tests/test_step21_stacking.py`, `step21-stacking-NOTES.md`):
- Stacking, opt-in via `GOODX_ZX_STACK=1` or the Hub "ZX STACK"
  checkbox (amber badge). Only with ZX MAX on, never half-on.
  While a match is live, the next attempt forms and starts (5ms
  breather, max 2 live matches by default, clamped 1–10).
- `br_engine.py`: the one-attempt flow split into
  `_prepare_squad_attempt` (login → team → assignments →
  startup packets), `_start_match_attempt` (per-match UDP tasks
  as a `StackedMatch` tracker), `_close_attempt_lobby` (closes
  lobby TCPs at match start so the next attempt can open fresh
  ones), `_classify_match_attempt` (per-match outcome), and
  `run_stacked_squad` (the stacked loop, per-match outcomes via
  `[STACK-...]` stdout lines). `_run_one_squad` is now a thin
  wrapper over the same helpers — sequential behaviour identical.
- `br_worker.py`: payload `"stacked": true` runs
  `run_stacked_squad`, so the worker stays alive across matches.
  SIGTERM/SIGINT aborts live matches cleanly (`unconfirmed` /
  `aborted`, never finished) before exit.
- `squad_runner.py`: `parse_stack_line` (pure parser),
  `_run_stacked_br_pipeline` (one long-lived worker per 2400s
  auth window; per-match glory delta via `_record_match_glory`
  with chained before/after so overlapping matches never
  double-count; daily cap checked per match; 45s search timeout
  only while nothing is live; ban replacement mirrored from the
  sequential loop; 3 worker lifetimes without a match stop the
  run). Telemetry gains `zx_stack` / `stack_fallback` /
  `live_matches` / `stacked_matches`. `br_worker_env` sets
  `GOODX_ZX_STACK` explicitly.
- `_validate_launch_request` now returns an 8-tuple (zx_stack
  last); Step 16/19/20 tests updated to the new shape.
- Fallback (required): a second formation failing at team /
  assignment / validation / error while a match is live emits
  `[STACK-REJECTED]` + `[STACK-FALLBACK]`, latches stacking off
  for the run, and finishes live matches one at a time. One
  rejection burns no tokens and never spins the loop. A failure
  with nothing live is an ordinary failed formation, not a
  rejection.
- Tests: `tests/test_step21_stacking.py` (20 new). Full suite:
  **679 passed, 0 failed**. Features: **82 total — 7 Done, 62 In
  code, 2 Partial, 11 To build** (+1 In code: concurrent match
  stacking).

**Step 21 fix — phone-found NameError (2026-12-10 23:42).** The
first phone run after the env fix died before any match:
`NameError: name '_zx_pace' is not defined` at
`squad_runner.py:1044`, inside `_run_stacked_br_pipeline` — the
worker-spawn line used `execute_squad_pipeline`'s locals
(`_zx_pace`/`_zx_max`) instead of this function's own parameters
(`zx_pace`/`zx_max`). One line fixed:
`br_worker_env(_zx_pace, _zx_max, True)` →
`br_worker_env(zx_pace, zx_max, True)`. Pyflakes over the whole
project confirmed these were the ONLY undefined names anywhere.
Regression test added (`test_stacked_pipeline_spawns_worker_with
_resolved_env`): drives the real pipeline with a fake worker that
exits at once, asserts the worker spawns with `GOODX_ZX_MAX=1` /
`GOODX_ZX_STACK=1` and the run stops after 3 worker lifetimes
without a match. The test FAILS with the bug put back in (proved
by revert-check) and passes with the fix. Full suite after the
fix: **680 passed, 0 failed** (21 Step 21 tests). The failed run
refunded its 1 Point. The red `[Gen] MajorLogin response could
not be decoded` / `Stopped at MajorLogin` lines during bot
generation are non-fatal noise — all 4 accounts were still
created. Note: this run's 4 guild joins returned HTTP 400 (the
23:23 run's were 200 OK) — likely the guild is full at 35/35;
check the member count in-game if joins 400 again.

Honest limits — read before running it.
- NOT phone-tested. Whether the server accepts a second team
  formation while a match is live is UNPROVEN until a phone run.
  Landing in sequential fallback on the first run is a correct
  outcome, not a failure. The server-kick/dedupe risk is still
  open: if the server kicks BOTH sessions, the live match could
  die too — the engine reports whatever happens, but nothing
  here can prevent a server-side kick.
- No member-drop grace and no 3/4 relogin in the stacked
  pipeline (deliberate — re-authing mid-window would re-form a
  second team under live matches). A dropped bot waits for the
  next auth window / worker respawn.
- The worker holds one auth payload for its whole life (40-min
  window); near the window edge, formation failures are normal
  failed attempts and the runner respawns with fresh auth.
- Phone test (after push + pull): set `GOODX_ZX_STACK=1` and
  `GOODX_ZX_MAX=1` (or tick ZX MAX + ZX STACK in the Hub),
  launch ONE squad, watch 10 minutes. The proof is in the log:
  `[STACK-MATCH-START] m2 (2 live)` BEFORE `[STACK-MATCH-END]
  m1` — the overlap. Compare the in-game THIS WEEK before/after
  against the sum of the per-match deltas. If you see
  `[STACK-REJECTED]` + `[STACK-FALLBACK]`, note the reason and
  report it; do not re-enable stacking by hand mid-run.
