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
4. Plaintext accounts: `account_*.json/.txt`, `token_cache.json`,
   `device_rotation.json` hold UIDs, passwords, and access tokens.
   `.gitignore` covers them — do not commit them. Not encrypted.
5. Missing modules — still missing, not invented. All are guarded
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
   - `FYTFF_pb2` — used in `ariyan_br_engine.py:2043`
     (`StartMatch()` in `start_game_battle_royale`, wrapped in
     `try/except: pass`).
   - `game` (original `game.py`) — used throughout
     `ariyan_br_engine.py` (e.g. `:2175, :2306, :2586, :2645` —
     `parse_udp_mask`, `CLIP_SIZE`, `CMD_PLAYER_JOIN`, …). Its
     `_MissingGame` stub raises at call time, so parallel BR gameplay
     is blocked without the original `game.py`.
   - `my_message_pb2` — used in `homer_player/tools.py:320, 323`
     (handshake-key offset search, wrapped in `try/except`).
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
- Encrypt `token_cache.json` / account files, or at least stop
  syncing them in plaintext.
- Restore the missing `*_pb2` modules / `game.py` from the original
  source, or remove the features that need them.
- Rotate the protocol keys now that the old values were in a shared
  file — env vars make rotation possible, but the values themselves
  were not changed here.
