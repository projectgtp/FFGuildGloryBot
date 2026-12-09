"""SQLite Database Layer for GOJO Squad Web Platform."""

import os
import sqlite3
from gojo_logging import get_logger

logger = get_logger(__name__)

import hashlib
import hmac
import secrets
import json
import time
from datetime import datetime, timedelta, timezone

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gojo.db")


# --- At-rest encryption for squad_tasks.accounts_json (audit C10) ---
# That column holds generated Garena uid+password records. It is stored
# encrypted (AES-256-GCM via gojo_storage, base64-wrapped with a
# "GOJOENC-DB1:" prefix) and decrypted transparently by the getters
# below, so squad_runner / termux_runner / web_server keep working
# unchanged and the dashboard can still parse the accounts it owns.
# Empty values ('[]' / '' / None) are stored as-is: there is nothing
# secret in them, and this keeps fresh tasks usable with no key set.
# FAIL CLOSED: encrypting a non-empty value without GOJO_STORAGE_KEY
# raises RuntimeError (from gojo_storage.require_storage_key) instead
# of silently storing plaintext; reading an encrypted value without
# the key raises the same way. Legacy plaintext rows (written before
# this change) are returned as-is. The storage key must therefore stay
# stable for the life of a database; rotating it orphans old rows.
_ACCOUNTS_JSON_PREFIX = "GOJOENC-DB1:"


def _encrypt_accounts_json(value):
    if value is None:
        return value
    text = value if isinstance(value, str) else json.dumps(value)
    if not text.strip() or text.strip() in ("[]", "{}"):
        return text
    import base64
    import gojo_storage
    blob = gojo_storage.encrypt_bytes(text.encode("utf-8"))
    return _ACCOUNTS_JSON_PREFIX + base64.b64encode(blob).decode("ascii")


def _decrypt_accounts_json(value):
    if not isinstance(value, str) or not value.startswith(_ACCOUNTS_JSON_PREFIX):
        return value
    import base64
    import gojo_storage
    blob = base64.b64decode(value[len(_ACCOUNTS_JSON_PREFIX):])
    return gojo_storage.decrypt_bytes(blob).decode("utf-8")


def _decrypt_task_row(row):
    """Decrypt accounts_json in a task dict returned from the DB (no-op
    for legacy plaintext / empty values)."""
    if row is None:
        return None
    d = dict(row)
    if d.get("accounts_json") is not None:
        d["accounts_json"] = _decrypt_accounts_json(d["accounts_json"])
    return d


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password: str, salt: str = None) -> str:
    # PBKDF2-HMAC-SHA256, 200k iterations. Format: pbkdf2$200000$salt$hex
    # Sweep S5 (2026-12-09): bound the password length. PBKDF2 runs
    # 200k HMACs and HMAC re-hashes an over-long key on every call, so
    # a megabyte password at login is a CPU DoS (hashing ~400 GB).
    # 256 chars is far above any real password; longer input is
    # refused here instead of hashed.
    if not isinstance(password, str) or not 8 <= len(password) <= 256:
        raise ValueError("hash_password: password must be a string of 8-256 characters")
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000)
    return f"pbkdf2$200000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash:
        return False
    # Sweep S5: never hash a giant candidate password (see
    # hash_password) — a login attempt with a megabyte password
    # must fail fast instead of burning CPU in PBKDF2.
    if not isinstance(password, str) or len(password) > 256:
        return False
    if stored_hash.startswith("pbkdf2$"):
        try:
            _, iters_s, salt, expected = stored_hash.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s))
            return hmac.compare_digest(dk.hex(), expected)
        except Exception:
            return False
    if "$" in stored_hash:
        # Legacy salted-SHA-256 form ("salt$hex"). Still accepted, and
        # upgraded to PBKDF2 on successful login (see authenticate_user).
        salt, expected_hash = stored_hash.split("$", 1)
        actual_hash = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
        return hmac.compare_digest(actual_hash, expected_hash)
    # FAIL CLOSED (audit M2): the old plain unsalted-SHA-256 fallback was
    # removed. A legacy unsalted row no longer logs in; its owner must
    # reset the password (admin reset-password route). Never accept a
    # bare hex digest as a password hash again.
    return False


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # 1. Users Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'client',
        tokens INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 2. Coupons Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS coupons (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        points INTEGER NOT NULL,
        is_redeemed INTEGER NOT NULL DEFAULT 0,
        created_by_id INTEGER,
        redeemed_by_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        redeemed_at TIMESTAMP
    )
    """)

    # 3. Squad Tasks Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS squad_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        region TEXT NOT NULL,
        guild_id TEXT NOT NULL,
        guild_name TEXT DEFAULT '',
        mode TEXT NOT NULL DEFAULT 'BR',
        status TEXT NOT NULL DEFAULT 'pending',
        log_message TEXT DEFAULT '',
        accounts_json TEXT DEFAULT '[]',
        glory_start INTEGER DEFAULT 0,
        glory_current INTEGER DEFAULT 0,
        glory_gained INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    )
    """)

    # v8 shop tables
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS token_packs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        tokens INTEGER NOT NULL,
        price_bdt INTEGER NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS purchase_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        pack_id INTEGER NOT NULL,
        method TEXT NOT NULL DEFAULT 'bkash',
        txn_id TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        decided_at TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(pack_id) REFERENCES token_packs(id)
    )
    """)
    # Migration for DBs created before v8: add mode column if missing.
    try:
        cursor.execute("SELECT mode FROM squad_tasks LIMIT 1")
    except Exception:
        cursor.execute("ALTER TABLE squad_tasks ADD COLUMN mode TEXT NOT NULL DEFAULT 'BR'")
    # Stale-squad liveness columns (2026-12-09): worker_pid is the
    # OS pid of the process running the squad pipeline, last_heartbeat
    # is a unix timestamp the pipeline refreshes while it is alive.
    # Safe migration for existing DBs (incl. the phone's gojo.db):
    # ADD COLUMN only, no data touched, no rows deleted.
    for _col, _ddl in (
        ("worker_pid", "ALTER TABLE squad_tasks ADD COLUMN worker_pid INTEGER"),
        ("last_heartbeat", "ALTER TABLE squad_tasks ADD COLUMN last_heartbeat REAL"),
        # Refund marker (sweep 2026-12-09): 1 once the task's token has
        # been refunded, so two refund paths can never pay twice.
        ("token_refunded", "ALTER TABLE squad_tasks ADD COLUMN token_refunded INTEGER NOT NULL DEFAULT 0"),
    ):
        try:
            cursor.execute(f"SELECT {_col} FROM squad_tasks LIMIT 1")
        except Exception:
            cursor.execute(_ddl)
    # Seed default packs once.
    cursor.execute("SELECT COUNT(*) FROM token_packs")
    if cursor.fetchone()[0] == 0:
        cursor.executemany(
            "INSERT INTO token_packs (name, tokens, price_bdt) VALUES (?, ?, ?)",
            [("Starter", 5, 100), ("Pro", 10, 180), ("Squad Master", 30, 500)],
        )

    # Ensure session columns exist BEFORE the admin block below:
    # the admin seeding revokes the admin's session when its password
    # actually changes (sweep S1), and that UPDATE touches these
    # columns — on a fresh DB they would not exist yet.
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN session_token TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN session_expires_at TIMESTAMP")
    except Exception:
        pass

    # Admin account: NO hardcoded default.
    # Set GOJO_ADMIN_USER / GOJO_ADMIN_PASSWORD in the environment before
    # first run. If they are not set, no admin is created.
    admin_user = os.environ.get("GOJO_ADMIN_USER", "").strip()
    admin_pass_plain = os.environ.get("GOJO_ADMIN_PASSWORD", "")
    if not admin_user or not admin_pass_plain:
        logger.warning("GOJO_ADMIN_USER / GOJO_ADMIN_PASSWORD not set - no default admin created.")
    else:
        if len(admin_pass_plain) < 8:
            raise ValueError("GOJO_ADMIN_PASSWORD must be at least 8 characters - set a longer one, e.g. export GOJO_ADMIN_PASSWORD='mysecret123' (8+ chars), then run again. Your current password was shorter than 8 characters.")
        admin_pass = hash_password(admin_pass_plain)
        cursor.execute("SELECT * FROM users WHERE username = ?", (admin_user,))
        admin_row = cursor.fetchone()
        if admin_row:
            # Sweep S1: init_db() used to rewrite the admin hash (and
            # leave the session token untouched) on EVERY boot, so a
            # changed admin password never logged out an existing
            # session. Now the hash is only rewritten when the new
            # password does NOT verify against the stored one, and
            # then the admin's session is revoked with it. An
            # unchanged password keeps both hash and session.
            if verify_password(admin_pass_plain, admin_row["password_hash"]):
                cursor.execute(
                    "UPDATE users SET role = 'admin' WHERE id = ?",
                    (admin_row["id"],)
                )
            else:
                cursor.execute(
                    "UPDATE users SET password_hash = ?, role = 'admin', "
                    "session_token = NULL, session_expires_at = NULL WHERE id = ?",
                    (admin_pass, admin_row["id"])
                )
        else:
            cursor.execute("SELECT * FROM users WHERE username = 'CODEXBHAI'")
            legacy_admin = cursor.fetchone()
            if legacy_admin:
                if verify_password(admin_pass_plain, legacy_admin["password_hash"]):
                    cursor.execute(
                        "UPDATE users SET username = ?, role = 'admin' WHERE id = ?",
                        (admin_user, legacy_admin["id"])
                    )
                else:
                    cursor.execute(
                        "UPDATE users SET username = ?, password_hash = ?, role = 'admin', "
                        "session_token = NULL, session_expires_at = NULL WHERE id = ?",
                        (admin_user, admin_pass, legacy_admin["id"])
                    )
            else:
                cursor.execute(
                    "INSERT INTO users (username, password_hash, role, tokens) VALUES (?, ?, 'admin', 0)",
                    (admin_user, admin_pass)
                )

    # Persistent brute-force rate limiting (survives restarts).
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS login_attempts (
        ip TEXT PRIMARY KEY,
        fail_count INTEGER NOT NULL DEFAULT 0,
        locked_until REAL NOT NULL DEFAULT 0,
        last_attempt REAL NOT NULL DEFAULT 0
    )
    """)

    conn.commit()
    conn.close()
    # The DB holds session tokens and (encrypted) squad credentials:
    # keep it owner-only on POSIX. Best-effort; a missing/chmod-less
    # platform must not break startup.
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass
def create_user_session(user_id, days=7):
    conn = get_db()
    cursor = conn.cursor()
    token = secrets.token_hex(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE users SET session_token = ?, session_expires_at = ? WHERE id = ?", (token, expires_at, user_id))
    conn.commit()
    conn.close()
    return token


def get_user_by_session_token(token):
    if not token or len(token) < 16:
        return None
    conn = get_db()
    cursor = conn.cursor()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        SELECT id, username, role, tokens, created_at, session_expires_at 
        FROM users 
        WHERE session_token = ? AND (session_expires_at IS NULL OR session_expires_at > ?)
    """, (token.strip(), now))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def invalidate_user_session(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET session_token = NULL, session_expires_at = NULL WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    return True


def check_login_rate_limit_db(client_ip, max_fails=5, lock_seconds=900):
    """Return (locked, remaining_seconds) from the persistent table."""
    conn = get_db()
    cursor = conn.cursor()
    now = time.time()
    cursor.execute(
        "DELETE FROM login_attempts WHERE locked_until < ? AND ? - last_attempt > 1800",
        (now, now))
    cursor.execute("SELECT fail_count, locked_until FROM login_attempts WHERE ip = ?",
                   (str(client_ip),))
    row = cursor.fetchone()
    conn.commit()
    conn.close()
    if row and row["locked_until"] > now:
        return True, int(row["locked_until"] - now)
    return False, 0


def record_failed_login_db(client_ip, max_fails=5, lock_seconds=900):
    """Record a failed login; lock the IP after max_fails. Returns locked bool."""
    conn = get_db()
    cursor = conn.cursor()
    now = time.time()
    cursor.execute(
        "INSERT INTO login_attempts (ip, fail_count, locked_until, last_attempt) "
        "VALUES (?, 1, 0, ?) ON CONFLICT(ip) DO UPDATE SET "
        "fail_count = fail_count + 1, last_attempt = excluded.last_attempt",
        (str(client_ip), now))
    cursor.execute("SELECT fail_count FROM login_attempts WHERE ip = ?", (str(client_ip),))
    count = cursor.fetchone()["fail_count"]
    locked = False
    if count >= max_fails:
        cursor.execute("UPDATE login_attempts SET locked_until = ? WHERE ip = ?",
                       (now + lock_seconds, str(client_ip)))
        locked = True
    conn.commit()
    conn.close()
    return locked


def clear_failed_login_db(client_ip):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM login_attempts WHERE ip = ?", (str(client_ip),))
    conn.commit()
    conn.close()


MAX_ACTIVE_SQUADS_PER_USER = 3
_ACTIVE_SQUAD_STATUSES = ("pending", "matching", "generating", "joining", "running")

# Stale-squad cleanup (2026-12-09). The bug it fixes: a squad row
# stays in an active status forever when its worker process dies
# (Ctrl+C, crash, phone reboot, Hub restart) — nothing ever flipped
# it to completed/failed — so the 3-squad cap counted dead squads
# while the Hub monitor (in-memory TELEMETRY, empty in a fresh
# process) said "No active squads running".
#
# STALE_SQUAD_HEARTBEAT_SECONDS (10 minutes): a squad is stale when
# its last heartbeat (or, for a row that never heartbeated, its
# updated_at) is older than this. The pipeline heartbeats every 60s
# while alive, so 10 minutes is 10 missed beats — far past any
# scheduling hiccup, far short of blocking a launch for hours.
# A dead worker_pid is a second stale signal, but only when the
# heartbeat is also older than 60s: pids get reused by the OS, so a
# fresh heartbeat must always win over a pid check.
STALE_SQUAD_HEARTBEAT_SECONDS = 600
_STALE_SQUAD_PID_GRACE_SECONDS = 60
# Refund rule — SAME as squad_runner.delete_squad(): a token is
# refunded only for a squad stopped in an early status (pending /
# generating / joining / matching). A squad that reached "running"
# already played, so its token is spent and is NOT refunded.
# The sweep marks rows failed; it NEVER deletes squad rows,
# accounts, or any other data.
STALE_SQUAD_REFUND_STATUSES = ("pending", "generating", "joining", "matching")


def _ensure_squad_liveness_columns(cursor):
    """Add worker_pid / last_heartbeat / token_refunded if a pre-fix DB lacks them.

    init_db() runs the same migration; this is the defensive path
    for callers (sweep / heartbeat) hitting a DB that was created
    before the fix and never went through init_db(). ADD COLUMN
    only — existing rows and data are untouched.
    """
    for _col, _ddl in (
        ("worker_pid", "ALTER TABLE squad_tasks ADD COLUMN worker_pid INTEGER"),
        ("last_heartbeat", "ALTER TABLE squad_tasks ADD COLUMN last_heartbeat REAL"),
        ("token_refunded", "ALTER TABLE squad_tasks ADD COLUMN token_refunded INTEGER NOT NULL DEFAULT 0"),
    ):
        try:
            cursor.execute(f"SELECT {_col} FROM squad_tasks LIMIT 1")
        except Exception:
            cursor.execute(_ddl)


def _pid_alive(pid):
    """True if pid names a live process. A pid we may not signal
    (PermissionError) is alive — only a missing pid is dead."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (ValueError, OverflowError, OSError):
        return False
    return True


def _row_last_seen(row, now):
    """Last sign of life for a squad row, as a unix timestamp.

    Prefers last_heartbeat; a row that never heartbeated (created
    before the fix, or just launched and not yet picked up by a
    pipeline) falls back to updated_at, then created_at. A row with
    no usable timestamp at all returns 0 (treated as stale).
    """
    hb = row["last_heartbeat"] if "last_heartbeat" in row.keys() else None
    if hb:
        try:
            return float(hb)
        except (TypeError, ValueError):
            pass
    for _col in ("updated_at", "created_at"):
        raw = row[_col] if _col in row.keys() else None
        if raw:
            try:
                return datetime.strptime(
                    str(raw), "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=timezone.utc).timestamp()
            except (ValueError, TypeError):
                continue
    return 0.0


def touch_squad_heartbeat(task_id, pid=None):
    """Record that the pipeline for task_id is alive right now.

    Sets last_heartbeat to now (and worker_pid when given) and
    bumps updated_at. Called once at pipeline start and every 60s
    while the pipeline runs. Returns True when a row was updated.
    """
    conn = get_db()
    cursor = conn.cursor()
    try:
        _ensure_squad_liveness_columns(cursor)
        now = time.time()
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if pid is not None:
            cursor.execute(
                "UPDATE squad_tasks SET last_heartbeat = ?, worker_pid = ?, "
                "updated_at = ? WHERE id = ?",
                (now, int(pid), now_str, task_id))
        else:
            cursor.execute(
                "UPDATE squad_tasks SET last_heartbeat = ?, updated_at = ? "
                "WHERE id = ?",
                (now, now_str, task_id))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def sweep_stale_squads(stale_seconds=STALE_SQUAD_HEARTBEAT_SECONDS, now=None):
    """Mark dead squads failed and free their 3-squad-cap slots.

    A row in an active status is stale when its last sign of life
    is older than stale_seconds (default 10 minutes), or its
    recorded worker_pid is dead and its heartbeat is also older
    than 60s. Each stale row is marked status='failed' with a plain
    log message naming the cause; a token is refunded ONLY for the
    early statuses (see STALE_SQUAD_REFUND_STATUSES) — a squad that
    reached "running" gets no refund. Rows are never deleted.
    The whole sweep runs in one BEGIN IMMEDIATE transaction, so a
    concurrent launch cannot slip between the check and the mark.
    Returns {"cleared", "refunded", "task_ids", "details"} where
    details is [{task_id, status, refunded}] per cleared squad.
    """
    if now is None:
        now = time.time()
    conn = get_db()
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        _ensure_squad_liveness_columns(cursor)
        placeholders = ",".join("?" * len(_ACTIVE_SQUAD_STATUSES))
        cursor.execute(
            f"SELECT * FROM squad_tasks WHERE status IN ({placeholders})",
            _ACTIVE_SQUAD_STATUSES)
        rows = cursor.fetchall()
        cleared = []
        refunded = 0
        for row in rows:
            d = dict(row)
            last_seen = _row_last_seen(row, now)
            age = now - last_seen
            pid = d.get("worker_pid")
            pid_dead = bool(pid) and not _pid_alive(pid)
            stale = age > stale_seconds or (
                pid_dead and age > _STALE_SQUAD_PID_GRACE_SECONDS)
            if not stale:
                continue
            status = d["status"]
            do_refund = status in STALE_SQUAD_REFUND_STATUSES
            if pid_dead:
                cause = (f"worker process {pid} is gone and no "
                         f"heartbeat for {int(age // 60)} min")
            else:
                cause = f"no heartbeat for {int(age // 60)} min"
            if do_refund:
                cursor.execute(
                    "UPDATE users SET tokens = tokens + 1 WHERE id = ?",
                    (d["user_id"],))
                # Sweep 2026-12-09: set the refund marker too, so a
                # later refund attempt for this task (pipeline failure
                # path, delete) correctly refuses to pay a second time.
                cursor.execute(
                    "UPDATE squad_tasks SET token_refunded = 1 WHERE id = ?",
                    (d["id"],))
                refunded += 1
                note = " (1 Point Refunded)"
            else:
                note = (" (no refund - squad had reached running, "
                        "its token was spent)")
            cursor.execute(
                "UPDATE squad_tasks SET status = 'failed', "
                "log_message = ?, updated_at = ? WHERE id = ?",
                (f"Stopped: {cause}.{note}",
                 datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                 d["id"]))
            cleared.append({"task_id": d["id"], "status": status,
                            "refunded": do_refund})
            logger.warning(
                "Stale squad %s (status %s) marked failed: %s%s",
                d["id"], status, cause, note)
        cursor.execute("COMMIT")
        return {"cleared": len(cleared), "refunded": refunded,
                "task_ids": [c["task_id"] for c in cleared],
                "details": cleared}
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def format_squad_cap_message(username, active_tasks):
    """Plain launch-gate message for the 3-active-squad cap.

    Names the owner, the stuck task ids + statuses, and where to
    clear them — the old message said only "3 active squads" and
    never said whose squads were stuck or how to free a slot.
    `active_tasks` are squad-task rows (dicts with id/status).
    Keeps the "3 active squads" wording so the old refusal is
    still recognisable (and existing tests still match)."""
    who = (username or "").strip() or "?"
    stuck = ", ".join(
        f"#{t['id']} {t.get('status')}" for t in (active_tasks or []))
    if not stuck:
        stuck = "unknown tasks"
    return (
        f"You already have 3 active squads (user {who}) — {stuck}. "
        "Stop/delete one first to launch another, or clear dead "
        "squads via menu option 12 → item 10, or Hub Admin → "
        "Clear Stale Squads.")


def create_squad_task_and_deduct(user_id, region, guild_id, guild_name="", mode="BR"):
    """Create a squad task AND deduct 1 token in a single DB transaction.

    Either both land or neither does. Raises ValueError for a bad guild
    ID, insufficient tokens, or the 3-active-squad cap; any other error
    rolls the transaction back.

    Before the cap is counted, sweep_stale_squads() clears squads
    whose worker died without flipping their row to failed — a launch
    is never refused on dead rows (2026-12-09 phone bug: Hub said
    "No active squads running" while the launch gate refused on 3
    dead rows). Live squads still count toward the cap, unchanged.

    The 3-squad cap is enforced HERE, inside the transaction, not just
    by the web route's pre-check (which two concurrent launches could
    both pass). BEGIN IMMEDIATE takes the write lock before the count
    is read, so two simultaneous launches serialise: the second one
    sees the first one's task and is refused. The route's pre-check in
    web_server.py is now only a fast path for a clear error message.
    """
    clean_gid = "".join(filter(str.isdigit, str(guild_id)))
    if not clean_gid:
        raise ValueError("Target Guild ID must contain numeric digits")
    # Stale-squad sweep (2026-12-09): clear dead rows BEFORE the cap
    # count, so a launch is never refused on squads whose worker
    # died (Ctrl+C, crash, reboot, Hub restart). A sweep failure
    # must never break a launch by itself, so errors are logged and
    # the launch proceeds to the count below.
    try:
        sweep_stale_squads()
    except Exception:
        logger.exception("Stale-squad sweep failed before launch; continuing")
    conn = get_db()
    # Autocommit + explicit BEGIN IMMEDIATE: the write lock is held
    # from the cap/token checks through the commit.
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT tokens FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or (row["tokens"] or 0) < 1:
            raise ValueError("Insufficient points! You need at least 1 token per squad.")
        placeholders = ",".join("?" * len(_ACTIVE_SQUAD_STATUSES))
        cursor.execute(
            f"SELECT COUNT(*) FROM squad_tasks WHERE user_id = ? "
            f"AND status IN ({placeholders})",
            (user_id, *_ACTIVE_SQUAD_STATUSES))
        active = cursor.fetchone()[0]
        if active >= MAX_ACTIVE_SQUADS_PER_USER:
            cursor.execute(
                "SELECT username FROM users WHERE id = ?", (user_id,))
            _urow = cursor.fetchone()
            _who = _urow["username"] if _urow else None
            cursor.execute(
                f"SELECT id, status FROM squad_tasks WHERE user_id = ? "
                f"AND status IN ({placeholders}) ORDER BY id",
                (user_id, *_ACTIVE_SQUAD_STATUSES))
            _stuck = [dict(r) for r in cursor.fetchall()]
            raise ValueError(format_squad_cap_message(_who, _stuck))
        clean_name = guild_name.strip() if guild_name and guild_name.strip() else f"Guild #{clean_gid}"
        _mode = str(mode or "BR").strip().upper()
        if _mode not in ("BR", "CS"):
            # Audit B: never silently turn an unknown mode into BR —
            # the Step 15 CS→BR fallback was exactly this lie. Both web
            # launch routes already reject other modes with 400, so a
            # bad mode reaching here is a caller bug: fail loudly.
            raise ValueError(f"Unknown squad mode {mode!r} - mode must be BR or CS")
        cursor.execute(
            "INSERT INTO squad_tasks (user_id, region, guild_id, guild_name, mode, status, log_message) "
            "VALUES (?, ?, ?, ?, ?, 'pending', 'Task created in queue')",
            (user_id, region.upper(), clean_gid, clean_name, _mode))
        task_id = cursor.lastrowid
        cursor.execute("UPDATE users SET tokens = MAX(0, tokens - 1) WHERE id = ?", (user_id,))
        cursor.execute("COMMIT")
        cursor.execute("SELECT * FROM squad_tasks WHERE id = ?", (task_id,))
        return dict(cursor.fetchone())
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def create_user(username, password, role="client", initial_tokens=0):
    # Sweep S5/S6: usernames are TEXT with no DB cap (a megabyte
    # username is storable), and `role` was trusted from the caller —
    # any future caller passing a user-supplied role could mint an
    # admin. Only the two real roles exist; anything else is a bug.
    if not isinstance(username, str) or not 1 <= len(username.strip()) <= 64:
        raise ValueError("create_user: username must be a string of 1-64 characters")
    if role not in ("client", "admin"):
        raise ValueError(f"create_user: unknown role {role!r}")
    conn = get_db()
    cursor = conn.cursor()
    pwd_hash = hash_password(password)
    try:
        cursor.execute(
            "INSERT INTO users (username, password_hash, role, tokens) VALUES (?, ?, ?, ?)",
            (username.strip(), pwd_hash, role, initial_tokens)
        )
        conn.commit()
        user_id = cursor.lastrowid
        conn.close()
        user = get_user_by_id(user_id)
        if user:
            user["session_token"] = create_user_session(user_id)
        return user
    except sqlite3.IntegrityError:
        conn.close()
        return None


def authenticate_user(username, password):
    # Sweep S5: non-string credentials (e.g. a JSON list from the
    # Flask login route) must fail closed as "no such user", not
    # raise AttributeError inside .strip() / .encode().
    if not isinstance(username, str) or not isinstance(password, str):
        return None
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, role, tokens, password_hash, created_at FROM users WHERE username = ?",
        (username.strip(),)
    )
    user = cursor.fetchone()
    if not user:
        conn.close()
        return None
    if not verify_password(password, user["password_hash"]):
        conn.close()
        return None

    user_dict = dict(user)
    # Upgrade any legacy hash to PBKDF2 transparently on successful login
    if not user_dict["password_hash"].startswith("pbkdf2$"):
        upgraded = hash_password(password)
        cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (upgraded, user_dict["id"]))
        conn.commit()

    conn.close()
    user_dict.pop("password_hash", None)
    session_token = create_user_session(user_dict["id"])
    user_dict["session_token"] = session_token
    return user_dict


def get_user_by_id(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, role, tokens, created_at FROM users WHERE id = ?", (user_id,))
    user = cursor.fetchone()
    conn.close()
    return dict(user) if user else None


def get_all_users():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, role, tokens, created_at FROM users ORDER BY id DESC")
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def update_user_tokens(user_id, delta):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET tokens = MAX(0, tokens + ?) WHERE id = ?", (delta, user_id))
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


def delete_user(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    cursor.execute("DELETE FROM squad_tasks WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return True


def set_user_tokens(user_id, exact_tokens):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET tokens = MAX(0, ?) WHERE id = ?", (int(exact_tokens), user_id))
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


def reset_user_password(user_id, new_password):
    conn = get_db()
    cursor = conn.cursor()
    pwd_hash = hash_password(new_password)
    # Sweep S1: a password reset used to leave the user's existing
    # session token valid for up to 7 days — the old session survived
    # the reset. Revoke it here, so the reset actually locks the old
    # session out; the user logs in again with the new password.
    cursor.execute(
        "UPDATE users SET password_hash = ?, session_token = NULL, "
        "session_expires_at = NULL WHERE id = ?",
        (pwd_hash, user_id))
    conn.commit()
    conn.close()
    return True


def reset_all_non_admin_tokens_to_zero():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET tokens = 0 WHERE role != 'admin'")
    conn.commit()
    conn.close()



# Coupon CRUD
def generate_coupon_code(prefix="GOJO"):
    rand_hex = secrets.token_hex(4).upper()
    return f"{prefix}-{rand_hex[:4]}-{rand_hex[4:]}"


def create_coupon(points, created_by_id=None, prefix="GOJO"):
    conn = get_db()
    cursor = conn.cursor()
    code = generate_coupon_code(prefix)
    cursor.execute(
        "INSERT INTO coupons (code, points, created_by_id) VALUES (?, ?, ?)",
        (code, points, created_by_id)
    )
    conn.commit()
    coupon_id = cursor.lastrowid
    cursor.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,))
    c = cursor.fetchone()
    conn.close()
    return dict(c)


def bulk_create_coupons(count, points_each, prefix="GOJO", created_by_id=None):
    created = []
    for _ in range(count):
        created.append(create_coupon(points_each, created_by_id, prefix))
    return created


def get_all_coupons():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT c.*, u.username as redeemed_by_username 
        FROM coupons c 
        LEFT JOIN users u ON c.redeemed_by_id = u.id 
        ORDER BY c.id DESC
    """)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def redeem_coupon_code(code, user_id):
    # Sweep S3: the Flask route passes raw JSON here, so `code` can
    # be None / a list / a number — the old `code.strip()` raised
    # AttributeError (500). A non-string code is simply not a coupon.
    if not isinstance(code, str) or not code.strip():
        return None, "Coupon code is required"
    conn = get_db()
    cursor = conn.cursor()
    clean_code = code.strip().upper()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    # Atomic conditional update prevents race conditions (Issue #24)
    cursor.execute(
        "UPDATE coupons SET is_redeemed = 1, redeemed_by_id = ?, redeemed_at = ? WHERE code = ? AND is_redeemed = 0",
        (user_id, now, clean_code)
    )
    if cursor.rowcount == 0:
        conn.close()
        return None, "Invalid or already redeemed coupon"

    cursor.execute("SELECT points FROM coupons WHERE code = ?", (clean_code,))
    row = cursor.fetchone()
    points = row["points"] if row else 0

    cursor.execute("UPDATE users SET tokens = tokens + ? WHERE id = ?", (points, user_id))
    conn.commit()
    conn.close()
    return points, "Successfully redeemed"


# Squad Tasks CRUD
def create_squad_task(user_id, region, guild_id, guild_name="", mode="BR"):
    clean_gid = "".join(filter(str.isdigit, str(guild_id)))
    if not clean_gid:
        raise ValueError("Target Guild ID must contain numeric digits")

    conn = get_db()
    cursor = conn.cursor()
    clean_name = guild_name.strip() if guild_name and guild_name.strip() else f"Guild #{clean_gid}"
    _mode = str(mode or "BR").strip().upper()
    if _mode not in ("BR", "CS"):
        # Audit B: never silently turn an unknown mode into BR (see above).
        raise ValueError(f"Unknown squad mode {mode!r} - mode must be BR or CS")
    cursor.execute(
        "INSERT INTO squad_tasks (user_id, region, guild_id, guild_name, mode, status, log_message) VALUES (?, ?, ?, ?, ?, 'pending', 'Task created in queue')",
        (user_id, region.upper(), clean_gid, clean_name, _mode)
    )
    conn.commit()
    task_id = cursor.lastrowid
    cursor.execute("SELECT * FROM squad_tasks WHERE id = ?", (task_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row)


def update_squad_guild_name(task_id, guild_name):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE squad_tasks SET guild_name = ? WHERE id = ?", (guild_name.strip(), task_id))
    conn.commit()
    cursor.execute("SELECT * FROM squad_tasks WHERE id = ?", (task_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def update_squad_task(task_id, **kwargs):
    # Audit A1 (2026-12-09): column names are interpolated into the
    # UPDATE statement, so only a fixed allowlist may be used — a
    # caller passing an arbitrary kwarg name could otherwise inject
    # SQL. All current callers use status / log_message /
    # accounts_json only; glory_* and guild_name are allowed because
    # they are real columns a caller may legitimately update.
    _ALLOWED_COLUMNS = {
        "status", "log_message", "accounts_json",
        "glory_start", "glory_current", "glory_gained", "guild_name",
        "worker_pid", "last_heartbeat",
    }
    conn = get_db()
    cursor = conn.cursor()
    fields = []
    values = []
    for k, v in kwargs.items():
        if k not in _ALLOWED_COLUMNS:
            conn.close()
            raise ValueError(f"update_squad_task: unknown column {k!r}")
        if k == "accounts_json":
            # Audit C10: credentials at rest are encrypted (see helpers
            # above); fails closed without GOJO_STORAGE_KEY.
            v = _encrypt_accounts_json(v)
        fields.append(f"{k} = ?")
        values.append(v)
    values.append(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    values.append(task_id)
    query = f"UPDATE squad_tasks SET {', '.join(fields)}, updated_at = ? WHERE id = ?"
    cursor.execute(query, tuple(values))
    conn.commit()
    cursor.execute("SELECT * FROM squad_tasks WHERE id = ?", (task_id,))
    row = cursor.fetchone()
    conn.close()
    return _decrypt_task_row(dict(row)) if row else None


def get_user_squad_tasks(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM squad_tasks WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,))
    rows = [_decrypt_task_row(dict(r)) for r in cursor.fetchall()]
    conn.close()
    return rows


def get_all_active_squad_tasks():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT st.*, u.username FROM squad_tasks st JOIN users u ON st.user_id = u.id WHERE st.status NOT IN ('completed', 'failed') ORDER BY st.id DESC")
    rows = [_decrypt_task_row(dict(r)) for r in cursor.fetchall()]
    conn.close()
    return rows


def get_squad_task(task_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM squad_tasks WHERE id = ?", (task_id,))
    row = cursor.fetchone()
    conn.close()
    return _decrypt_task_row(dict(row)) if row else None


def delete_squad_task(task_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM squad_tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()
    return True


def refund_squad_token_once(task_id, user_id):
    """Refund one token for a squad, at most once — ever.

    Sweep 2026-12-09: closes the one-round-trip double-refund window
    between the pipeline failure-path refund and delete_squad()'s
    refund. The claim (token_refunded 0 -> 1) and the token credit
    happen in one BEGIN IMMEDIATE transaction, so two concurrent
    refund paths serialise: the first claims the marker and pays,
    the second sees token_refunded = 1 and pays nothing. Returns
    True only when this call paid the token.
    """
    conn = get_db()
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE squad_tasks SET token_refunded = 1 "
            "WHERE id = ? AND token_refunded = 0",
            (task_id,))
        claimed = cursor.rowcount == 1
        if claimed:
            cursor.execute(
                "UPDATE users SET tokens = tokens + 1 WHERE id = ?",
                (user_id,))
        cursor.execute("COMMIT")
        return claimed
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def claim_squad_task(task_id, pid=None):
    """Claim a squad task for this process's pipeline, at most once.

    Sweep 2026-12-09: guards multi-process pipeline starts (web Hub
    + Termux starting the same task). Claims by writing this
    process's pid + a fresh heartbeat, but only for a row that is
    not already owned: a row is owned when another process claimed
    it within the last 10 minutes (the stale-sweep window) and its
    worker pid is still alive. A stale claim (old heartbeat, or a
    dead pid) can be taken over. Does NOT change the task status —
    the pipeline still walks pending -> generating -> ... itself.
    Returns True only when this call claimed the task.
    """
    import time as _time
    now = _time.time()
    conn = get_db()
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT worker_pid, last_heartbeat FROM squad_tasks "
            "WHERE id = ? AND status NOT IN ('running', 'completed', 'failed')",
            (task_id,))
        row = cursor.fetchone()
        if row is None:
            cursor.execute("COMMIT")
            return False
        owner_pid = row["worker_pid"]
        hb = row["last_heartbeat"]
        owned = False
        if owner_pid:
            fresh = hb is not None and (now - float(hb)) < 600
            owned = fresh or _pid_alive(owner_pid)
        if owned:
            cursor.execute("COMMIT")
            return False
        cursor.execute(
            "UPDATE squad_tasks SET worker_pid = ?, last_heartbeat = ? "
            "WHERE id = ?",
            (pid, now, task_id))
        cursor.execute("COMMIT")
        return True
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def delete_failed_squad_tasks(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM squad_tasks WHERE user_id = ? AND status = 'failed'", (user_id,))
    conn.commit()
    conn.close()
    return True


def get_user_task_history(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM squad_tasks WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [_decrypt_task_row(dict(r)) for r in rows]


# NOTE (audit M24): init_db() used to run at import time, which created
# gojo.db on any `import db` and raised ValueError at import when
# GOJO_ADMIN_PASSWORD was set but < 8 chars. It no longer does: callers
# must init explicitly — web_server.py lifespan and termux_runner.py
# main() both call db.init_db(). The <8-char check still lives inside
# init_db() itself, so it now fails at startup, not at import.


# --- v8 token shop ---
def list_token_packs(active_only=True):
    conn = get_db(); cursor = conn.cursor()
    if active_only:
        cursor.execute("SELECT * FROM token_packs WHERE is_active = 1 ORDER BY tokens ASC")
    else:
        cursor.execute("SELECT * FROM token_packs ORDER BY tokens ASC")
    rows = [dict(r) for r in cursor.fetchall()]; conn.close(); return rows

def create_token_pack(name, tokens, price_bdt):
    conn = get_db(); cursor = conn.cursor()
    cursor.execute("INSERT INTO token_packs (name, tokens, price_bdt) VALUES (?, ?, ?)", (name, int(tokens), int(price_bdt)))
    conn.commit(); pid = cursor.lastrowid; conn.close(); return pid

def create_purchase_request(user_id, pack_id, method, txn_id):
    # Sweep S4: the Flask route passes raw JSON here, so pack_id /
    # method / txn_id were unvalidated — a dict pack_id raised
    # sqlite3.InterfaceError (500), an arbitrary method string was
    # stored, and txn_id was unbounded. Validate here (both web
    # servers share this function): pack_id must be an int (or a
    # digit string), method must be a real payment method, txn_id a
    # short string.
    if isinstance(pack_id, bool):
        raise ValueError("Token pack not found")
    if isinstance(pack_id, str):
        pack_id = pack_id.strip()
        if not pack_id.isdigit():
            raise ValueError("Token pack not found")
        pack_id = int(pack_id)
    elif not isinstance(pack_id, int):
        raise ValueError("Token pack not found")
    if not isinstance(method, str):
        raise ValueError("Payment method must be bkash or nagad")
    method = method.strip().lower()
    if method not in ("bkash", "nagad"):
        raise ValueError("Payment method must be bkash or nagad")
    if not isinstance(txn_id, str) or not txn_id.strip() or len(txn_id.strip()) > 128:
        raise ValueError("Transaction ID is required (max 128 characters)")
    txn_id = txn_id.strip()
    conn = get_db(); cursor = conn.cursor()
    cursor.execute("SELECT * FROM token_packs WHERE id = ? AND is_active = 1", (pack_id,))
    pack = cursor.fetchone()
    if not pack:
        conn.close(); raise ValueError("Token pack not found")
    cursor.execute("INSERT INTO purchase_requests (user_id, pack_id, method, txn_id) VALUES (?, ?, ?, ?)",
                   (user_id, pack_id, method, txn_id))
    conn.commit(); rid = cursor.lastrowid
    cursor.execute("SELECT * FROM purchase_requests WHERE id = ?", (rid,))
    row = dict(cursor.fetchone()); conn.close(); return row

def list_purchase_requests(user_id=None):
    conn = get_db(); cursor = conn.cursor()
    if user_id is None:
        cursor.execute("SELECT pr.*, u.username, tp.name AS pack_name, tp.tokens FROM purchase_requests pr JOIN users u ON pr.user_id = u.id JOIN token_packs tp ON pr.pack_id = tp.id ORDER BY pr.id DESC LIMIT 100")
    else:
        cursor.execute("SELECT pr.*, tp.name AS pack_name, tp.tokens FROM purchase_requests pr JOIN token_packs tp ON pr.pack_id = tp.id WHERE pr.user_id = ? ORDER BY pr.id DESC LIMIT 50", (user_id,))
    rows = [dict(r) for r in cursor.fetchall()]; conn.close(); return rows

def convert_points_to_coupon(user_id, points):
    """Atomically convert `points` tokens into a coupon (audit H10).

    Balance check + deduct + coupon create happen inside one
    BEGIN IMMEDIATE transaction, so two concurrent converts cannot
    both pass the balance check and overdraw the user. Raises
    ValueError for a bad amount or insufficient balance.
    """
    points = int(points)
    if points <= 0:
        raise ValueError("Points must be greater than 0")
    conn = get_db()
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT tokens FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or (row["tokens"] or 0) < points:
            raise ValueError("Insufficient token balance")
        cursor.execute(
            "UPDATE users SET tokens = MAX(0, tokens - ?) WHERE id = ?",
            (points, user_id))
        code = generate_coupon_code("GOJO")
        cursor.execute(
            "INSERT INTO coupons (code, points, created_by_id) VALUES (?, ?, ?)",
            (code, points, user_id))
        coupon_id = cursor.lastrowid
        cursor.execute("COMMIT")
        cursor.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,))
        return dict(cursor.fetchone())
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def decide_purchase_request(request_id, approve):
    """Decide a purchase request atomically (audit H10).

    The pending check is a conditional UPDATE ... WHERE status =
    'pending' inside one BEGIN IMMEDIATE transaction, and the token
    credit happens in the same transaction — two concurrent admin
    approvals cannot both pass, so the buyer can never be credited
    twice for one request. Raises ValueError when the request does
    not exist or was already decided.
    """
    conn = get_db()
    conn.isolation_level = None
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        status = "approved" if approve else "rejected"
        cursor.execute(
            "UPDATE purchase_requests SET status = ?, decided_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND status = 'pending'",
            (status, request_id))
        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT status FROM purchase_requests WHERE id = ?", (request_id,))
            row = cursor.fetchone()
            if row is None:
                raise ValueError("Purchase request not found")
            raise ValueError("Purchase request already decided")
        if approve:
            cursor.execute(
                "SELECT pr.user_id AS user_id, tp.tokens AS tokens "
                "FROM purchase_requests pr JOIN token_packs tp ON pr.pack_id = tp.id "
                "WHERE pr.id = ?", (request_id,))
            row = cursor.fetchone()
            if row is None:
                raise ValueError("Purchase request not found")
            cursor.execute(
                "UPDATE users SET tokens = tokens + ? WHERE id = ?",
                (row["tokens"], row["user_id"]))
        cursor.execute("COMMIT")
        return status
    except Exception:
        try:
            cursor.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()
