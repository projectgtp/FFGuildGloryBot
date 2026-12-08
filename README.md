# GOJO v8 — Multi-File Project

Split from the single 49,784-line bundle `GOJO_v8_-_all_upgrades_6_clrn.py`
(2.13 MB). The original file is untouched — this folder is the extracted
version, so each module can be audited and edited on its own.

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
- Game engines: `nggl_core.py`, `br_engine.py`, `br.py`,
  `anugl_match_engine.py`, `ariyan_br_engine.py`,
  `ariyan_parallel_app.py`
- Homer: `homer_*.py`, `homor_rudp.py`, `homer_player/` (20 files)
- Accounts: `generate_accounts.py`, `gojox_gen.py`,
  `guest_generator.py`, `midx_guest.py`, `shared_accounts.py`
- Protocol: `MajorloginReqBuild_pb2.py`, `MajorloginResp_pb2.py`,
  `PorTs_pb2.py`, `reqClan_pb2.py`, `message_ids.py`,
  `MAJOR_LOGIN_RBC.json`, `collision_recovery_movement_profiles.json`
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
5. Missing modules — still missing, not invented, except the two
   reconstructed in round 3 (below). All are guarded
   (`try/except ImportError` → `None`, or a fallback), so startup
   should not crash, but the feature that needs them degrades or
   fails at call time:
   - `ARIYANFF_pb2` — used in `ariyan_parallel_app.py:1073`
     (`StartMatch()` in `start_game_battle_royale`).
   - `infoClan_pb2` — used in `ariyan_parallel_app.py:2630, 2649, 2670`
     (guild info / members). Wrapped in `try/except: pass`.
   - `thunderFF_pb2` — used in `ariyan_br_engine.py:1879, 1909, 1918`
     (`MajorLoginRes` / `GetLoginDataRes`); functions return `None`
     when it is missing.
   - `game` (original `game.py`) — used throughout
     `ariyan_br_engine.py` (e.g. `:2175, :2306, :2586, :2645` —
     `parse_udp_mask`, `CLIP_SIZE`, `CMD_PLAYER_JOIN`, …). Its
     `_MissingGame` stub raises at call time, so parallel BR gameplay
     is blocked without the original `game.py`.
   - `FYTFF_pb2` and `my_message_pb2` — RECONSTRUCTED in round 3
     (see "Proto reconstruction" below). They now ship as generated
     files; the fail-fast guards for them were removed.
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
- Restore the missing `*_pb2` modules / `game.py` from the original
  source to re-enable the disabled parallel paths (see below).
  `FYTFF_pb2` and `my_message_pb2` are done (reconstructed, round 3);
  `ARIYANFF_pb2` is a follow-up candidate — it uses the same
  `StartMatch` shape but a different, shorter captured packet in
  `ariyan_parallel_app.py` (1398 hex chars) that still needs its own
  decode.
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
- Missing `ARIYANFF_pb2` / `infoClan_pb2` / `thunderFF_pb2` /
  `game.py` (parallel BR paths fail fast until the originals are
  restored); `udp_message_ids` has a fallback. `FYTFF_pb2` and
  `my_message_pb2` were reconstructed in round 3 (below).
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
  with direct `open()`), plus `br_engine.py` / `anugl_match_engine.py`
  via `shared_accounts`.
- `accounts.json`: `ariyan_br_engine.py`, `ariyan_parallel_app.py`,
  `br.py`, `gojox_gen.py`, `homer_player/skilluse.py`,
  `squad_runner.py`, `termux_runner.py` (direct `json.load`/`dump`).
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

- Missing `ARIYANFF_pb2` / `infoClan_pb2` / `thunderFF_pb2` /
  `game.py` (parallel BR paths fail fast until the originals are
  restored); `udp_message_ids` has a fallback. `FYTFF_pb2` and
  `my_message_pb2` are reconstructed (unverified live).
- Plaintext account files (decision above); DataDome + captured
  blobs (documented above); TLS-on, env-var import, token-cache
  encryption, atomic launch, and the new proto round-trips are
  still behaviour-untested without a live run.
- Free Fire botting ban risk is unchanged.
