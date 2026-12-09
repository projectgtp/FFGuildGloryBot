#!/usr/bin/env python3
"""Flask Web Server for GOJO Squad OS - same routes as web_server.py.

Used when FastAPI/pydantic are NOT installed (e.g. Termux, where
pydantic-core needs Rust and cannot be built). Same URLs, methods,
and JSON shapes as the FastAPI version; the business logic is the
same db.* / squad_runner.* calls, not a reimplementation.

Run:  python3 web_flask.py        (or: python3 main.py --web,
       which picks this file when FastAPI is missing)
"""

import asyncio
import os
import re
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

try:
    import psutil
except ImportError:
    # psutil cannot be pip-installed on Termux/Android - telemetry is optional
    psutil = None  # type: ignore

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

try:
    import crypto_compat
    crypto_compat.ensure_crypto()
except Exception:
    pass

import db
import squad_runner
import cs_launch
from gojo_logging import get_logger

# GOODx Hub Features page — one shared list (goodx_features.py),
# so Flask and FastAPI never drift apart.
import goodx_features

logger = get_logger(__name__)

# Live glory reader is optional (same as in termux_runner.py).
try:
    import glory_live
except Exception:
    glory_live = None  # type: ignore

app = Flask(__name__)

ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS", "http://localhost:8000,http://localhost:25022").split(",")

STATIC_DIR = ROOT / "static"


# --- CORS (same policy as the FastAPI version) ---
# Audit A5 (2026-12-09): the old fallback reflected ALLOWED_ORIGINS[0]
# as Access-Control-Allow-Origin for ANY origin — a cross-origin page
# got a seemingly-valid CORS response for an origin it did not come
# from. Now an unlisted origin gets no ACAO header at all (browser
# blocks the read), and preflight answers carry the same headers.
@app.after_request
def _cors(resp):
    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    resp.headers["Access-Control-Allow-Methods"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "*"
    return resp


@app.before_request
def _cors_preflight():
    if request.method == "OPTIONS":
        resp = Response(status=200)
        origin = request.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Methods"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "*"
        return resp


# --- Errors (FastAPI returns {"detail": ...}) ---
class ApiError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@app.errorhandler(ApiError)
def _api_error(err):
    return jsonify({"detail": err.detail}), err.status


@app.errorhandler(404)
def _not_found(err):
    return jsonify({"detail": "Not Found"}), 404


@app.errorhandler(405)
def _method_not_allowed(err):
    return jsonify({"detail": "Method Not Allowed"}), 405


@app.errorhandler(Exception)
def _server_error(err):
    logger.exception("Unhandled error in web_flask.py: %s", err)
    return jsonify({"detail": "Internal server error"}), 500


# --- Background asyncio loop (for squad_runner coroutines) ---
# Flask handlers are sync; squad_runner is async. One dedicated loop
# thread runs the coroutines (pipeline, delete, resume, glory refresh).
_LOOP = None
_LOOP_THREAD = None


def _ensure_loop():
    global _LOOP, _LOOP_THREAD
    if _LOOP is not None:
        return _LOOP
    _LOOP = asyncio.new_event_loop()

    def _run():
        asyncio.set_event_loop(_LOOP)
        _LOOP.run_forever()

    _LOOP_THREAD = threading.Thread(target=_run, daemon=True)
    _LOOP_THREAD.start()
    return _LOOP


def schedule(coro):
    """Run a coroutine on the background loop; returns a Future."""
    return asyncio.run_coroutine_threadsafe(coro, _ensure_loop())


# --- Rate limiting (same policy as web_server.py) ---
# Login/register: persistent 5-fails/15-min SQLite lock (db.py).
# Other actions: in-memory per-IP window limiter, process-local only.
_ACTION_RATE_LIMITS = {}  # (client_ip, action_key) -> [epoch timestamps]


def _check_action_rate_limit(client_ip, action_key, max_calls, window_seconds):
    now = time.time()
    # Sweep S7: this dict used to grow one (IP, action) entry forever
    # — entries were never evicted. Prune keys with no hit inside
    # the longest window in use (3600s) once the table gets big.
    if len(_ACTION_RATE_LIMITS) > 1000:
        _cutoff = now - 3600
        for _k in [k for k, v in _ACTION_RATE_LIMITS.items()
                   if not v or max(v) < _cutoff]:
            del _ACTION_RATE_LIMITS[_k]
    key = (str(client_ip), action_key)
    hits = [t for t in _ACTION_RATE_LIMITS.get(key, []) if now - t < window_seconds]
    if len(hits) >= max_calls:
        raise ApiError(429, f"Too many {action_key} requests - try again later.")
    hits.append(now)
    _ACTION_RATE_LIMITS[key] = hits


def _client_ip():
    # Audit A6 (2026-12-09): behind a Cloudflare tunnel every request
    # arrives from 127.0.0.1, so remote_addr alone makes the login
    # lockout (and every per-IP limiter) global — 5 failed logins by
    # anyone would lock out everyone. Honor X-Forwarded-For ONLY when
    # WEB_TRUST_PROXY=1 (the operator runs behind a trusted proxy);
    # otherwise the direct peer address is the only trustworthy one.
    # Only the first (client) entry is used, and only when it looks
    # like an IP literal.
    if os.environ.get("WEB_TRUST_PROXY", "0").strip() == "1":
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if re.match(r"^[0-9a-fA-F:.]{3,45}$", first):
                return first
    return request.remote_addr or "unknown"


def _bearer_token():
    """Parse an Authorization header: strip a single leading
    'Bearer ' prefix (case-insensitive) instead of replacing every
    occurrence of the string anywhere in the token (audit A7)."""
    authorization = request.headers.get("Authorization")
    if not authorization:
        return None
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return authorization.strip()


def check_login_rate_limit(client_ip):
    locked, remaining = db.check_login_rate_limit_db(client_ip)
    if locked:
        raise ApiError(
            429,
            f"Security Alert: Too many failed login attempts! "
            f"IP locked for {remaining} seconds.")


def record_failed_login(client_ip):
    if db.record_failed_login_db(client_ip):
        logger.warning("IP locked for 15 minutes due to 5 failed attempts")


def clear_failed_login(client_ip):
    db.clear_failed_login_db(client_ip)


# --- Input validation (same rules as web_server.py) ---
SUPPORTED_REGIONS = {"IND", "BD", "ME", "ID", "SG", "TH", "MY", "VN", "PH"}
_GUILD_NAME_RE = re.compile(r"^[\w .\-']{1,64}$")


def _validate_guild_name(guild_name):
    name = (guild_name or "").strip()
    if len(name) > 64:
        raise ApiError(400, "Guild name must be at most 64 characters")
    if name and not _GUILD_NAME_RE.match(name):
        raise ApiError(
            400, "Guild name may only contain letters, digits, spaces, and . - _ '")
    return name


def _validate_launch_request(body):
    region = (body.get("region") or "").strip().upper()
    if region not in SUPPORTED_REGIONS:
        raise ApiError(
            400,
            f"Unsupported region '{body.get('region')}' - supported regions: "
            f"{', '.join(sorted(SUPPORTED_REGIONS))}")
    guild_id = (body.get("guild_id") or "").strip()
    if not guild_id.isdigit() or len(guild_id) > 20:
        raise ApiError(400, "Guild ID must be 1-20 digits")
    guild_name = _validate_guild_name(body.get("guild_name") or "")
    mode = (body.get("mode") or "BR").strip().upper()
    if mode not in ("BR", "CS"):
        raise ApiError(400, "Mode must be BR or CS")
    # Step 16: per-launch fast-cycle flag. Absent means None and
    # the GOODX_FAST_MODE env decides; a JSON bool or a truthy
    # string ("1"/"true"/"yes"/"on") is that squad's flag.
    if "fast_mode" not in body:
        fast_mode = None
    else:
        raw_fast = body.get("fast_mode")
        if isinstance(raw_fast, bool):
            fast_mode = raw_fast
        elif isinstance(raw_fast, str):
            fast_mode = raw_fast.strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(raw_fast, (int, float)):
            fast_mode = bool(raw_fast)
        else:
            fast_mode = False
    # Step 19: per-launch ZX-pace flag. Same rule as fast_mode:
    # absent means None and the GOODX_ZX_PACE env decides.
    if "zx_pace" not in body:
        zx_pace = None
    else:
        raw_zx = body.get("zx_pace")
        if isinstance(raw_zx, bool):
            zx_pace = raw_zx
        elif isinstance(raw_zx, str):
            zx_pace = raw_zx.strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(raw_zx, (int, float)):
            zx_pace = bool(raw_zx)
        else:
            zx_pace = False
    # Step 20: per-launch ZX MAX flag. Same rule as fast_mode:
    # absent means None and the GOODX_ZX_MAX env decides.
    if "zx_max" not in body:
        zx_max = None
    else:
        raw_mx = body.get("zx_max")
        if isinstance(raw_mx, bool):
            zx_max = raw_mx
        elif isinstance(raw_mx, str):
            zx_max = raw_mx.strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(raw_mx, (int, float)):
            zx_max = bool(raw_mx)
        else:
            zx_max = False
    # Step 21: per-launch stacking flag. Same rule as fast_mode:
    # absent means None and the GOODX_ZX_STACK env decides. Only
    # meaningful with ZX MAX on (safe_mode.zx_stack_active
    # enforces it in the runner).
    if "zx_stack" not in body:
        zx_stack = None
    else:
        raw_st = body.get("zx_stack")
        if isinstance(raw_st, bool):
            zx_stack = raw_st
        elif isinstance(raw_st, str):
            zx_stack = raw_st.strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(raw_st, (int, float)):
            zx_stack = bool(raw_st)
        else:
            zx_stack = False
    return region, guild_id, guild_name, mode, fast_mode, zx_pace, zx_max, zx_stack


# --- Auth (same as web_server.py get_current_user / require_admin) ---
def get_current_user():
    token = _bearer_token()
    if not token:
        raise ApiError(401, "Missing Authorization Header")
    if len(token) < 16:
        raise ApiError(401, "Invalid session token")
    user = db.get_user_by_session_token(token)
    if user:
        return user
    raise ApiError(401, "Invalid or expired session token. Please re-authenticate.")


def require_admin():
    user = get_current_user()
    if user.get("role") != "admin":
        logger.warning("Unauthorized Admin attempt blocked for a user from an IP")
        raise ApiError(403, "Forbidden: Master Admin privileges required")
    _check_action_rate_limit(_client_ip(), "admin", 120, 60)
    return user


def _body():
    return request.get_json(silent=True) or {}


def _as_int(body, key, default=None, minimum=None, maximum=None):
    """Strict int from a JSON body (audit A8): the old code passed raw
    JSON values into db.* (delta/tokens/count), so a missing, string,
    or huge value 500'd the route or, for bulk coupons, let one admin
    call mint an unbounded number of coupons. Returns the int, or
    raises ApiError(400) for a missing / non-int / out-of-range value
    (or the default when one is given and the key is absent)."""
    value = body.get(key, default)
    if value is None:
        raise ApiError(400, f"{key} is required and must be an integer")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(400, f"{key} must be an integer")
    if minimum is not None and value < minimum:
        raise ApiError(400, f"{key} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ApiError(400, f"{key} must be at most {maximum}")
    return value


def _task_telemetry(tid):
    live_info = squad_runner.TELEMETRY["running_tasks"].get(tid, {})
    return {
        "round": live_info.get("round", 1),
        # Audit M8: ping/packets/homer-skill/movement are NOT measured
        # anywhere in the code. Report them as unknown, not constants.
        "ping_ms": live_info.get("ping_ms"),
        "packets": live_info.get("packets"),
        "homer_skill": live_info.get("homer_skill") or "unknown",
        "movement": live_info.get("movement") or "unknown",
        # Step 16: the squad card's "Fast mode" badge reads this.
        "fast_mode": bool(live_info.get("fast_mode")),
        # Step 19: the squad card's "ZX pace" badge reads this.
        "zx_pace": bool(live_info.get("zx_pace")),
        # Step 20: the squad card's "ZX MAX" badge reads this.
        "zx_max": bool(live_info.get("zx_max")),
        "uptime_seconds": int(time.time() - live_info.get("started_at", time.time())) if live_info else 0,
        "auto_stop_at": live_info.get("deadline_at"),
        "remaining_seconds": max(0, int(live_info.get("deadline_at", time.time()) - time.time())) if live_info else 0,
    }


# --- Static / frontend ---
@app.get("/sw.js")
def service_worker():
    return Response("", mimetype="application/javascript")


@app.get("/favicon.ico")
def favicon():
    return Response(status=204)


@app.get("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(str(STATIC_DIR), filename)


@app.get("/")
def index_page():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return send_from_directory(str(STATIC_DIR), "index.html")
    return "<h1>GOJO SQUAD OS - Static index.html not found</h1>", 200, \
        {"Content-Type": "text/html"}


# --- GOODx Hub Features page ---
# Public page (no login): it only lists what GOODx can do, no accounts,
# no tokens, no secrets. Same data as the FastAPI version.
@app.get("/features")
def features_page():
    return Response(goodx_features.render_features_html(), mimetype="text/html")


@app.get("/api/features")
def features_api():
    return jsonify(goodx_features.features_as_dict())


# --- Live Bot View: what the bot is doing right now ---
# Public aggregate only: telemetry counts, last glory read, redacted
# last-run log tail. No accounts, no tokens, no UIDs. No video feed
# exists, so none is claimed. Glory is read-only here (no refresh:
# a refresh logs in with a bot account, that stays behind login).
@app.get("/api/live")
def live_api():
    return jsonify(goodx_features.live_snapshot_as_dict())


# --- 1. AUTH ROUTES ---
@app.post("/api/auth/register")
def register():
    # Default is CLOSED (audit H6). Set ALLOW_PUBLIC_REGISTER=true to re-open.
    # Sweep S8: fail CLOSED on any value that is not an explicit yes —
    # the old denylist ("false"/"0"/"no") opened registration on a
    # typo such as "flase" or "off".
    if os.environ.get("ALLOW_PUBLIC_REGISTER", "false").strip().lower() not in ("true", "1", "yes", "on"):
        raise ApiError(403, "Registration is closed - ask the admin to create your account")
    client_ip = _client_ip()
    check_login_rate_limit(client_ip)
    body = _body()
    # Sweep S5: raw JSON values can be non-strings (list/dict/int) —
    # the old `.strip()` on them raised AttributeError (500). Reject
    # with 400, and bound lengths (username 3-64, password 8-256;
    # the 256 cap matches db.hash_password's PBKDF2 DoS bound).
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "Username and password are required")
    username = username.strip()
    password = password.strip()
    if len(username) < 3 or len(username) > 64 or len(password) < 8 or len(password) > 256:
        raise ApiError(400, "Username 3-64 chars, password 8-256 chars")
    user = db.create_user(username, password, role="client", initial_tokens=1)
    if not user:
        raise ApiError(400, "Username already exists")
    token = user.get("session_token")
    if not token:
        raise ApiError(500, "Session token was not created")
    return jsonify({"status": "ok", "user": user, "token": token})


@app.post("/api/auth/login")
def login():
    client_ip = _client_ip()
    check_login_rate_limit(client_ip)
    body = _body()
    # Sweep S5: same non-string guard as register (a JSON list
    # username used to 500 inside db.authenticate_user).
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "Username and password are required")
    if len(username) > 64 or len(password) > 256:
        raise ApiError(400, "Username and password are required")
    user = db.authenticate_user(username, password)
    if not user:
        record_failed_login(client_ip)
        raise ApiError(401, "Invalid username or password")
    clear_failed_login(client_ip)
    token = user.get("session_token")
    if not token:
        raise ApiError(500, "Session token was not created")
    return jsonify({"status": "ok", "user": user, "token": token})


@app.get("/api/auth/me")
def get_me():
    user = get_current_user()
    return jsonify({"status": "ok", "user": user})


@app.post("/api/auth/logout")
def logout():
    user = get_current_user()
    db.invalidate_user_session(user["id"])
    return jsonify({"status": "ok", "message": "Logged out - session token revoked."})


# --- 2. CLIENT PANEL ROUTES ---
@app.get("/api/client/status")
def client_status():
    user = get_current_user()
    tasks = db.get_user_squad_tasks(user["id"])
    fresh_user = db.get_user_by_id(user["id"])
    enriched_tasks = []
    for t in tasks:
        td = dict(t)
        td["telemetry"] = _task_telemetry(td["id"])
        enriched_tasks.append(td)
    return jsonify({"status": "ok", "tokens": fresh_user["tokens"], "tasks": enriched_tasks})


@app.post("/api/client/launch-squad")
def launch_squad():
    user = get_current_user()
    region, guild_id, guild_name, mode, fast_mode, zx_pace, zx_max, zx_stack = _validate_launch_request(_body())
    # Step 15: a CS launch is refused HERE, before any task is created
    # or token deducted, when the real CS runner cannot run (fewer
    # than 4 accounts in homer_player/accounts.json, or no
    # protobuf_decoder). It must never silently become a BR squad.
    if mode == "CS":
        _ok, _msg, _n = cs_launch.check_cs_prerequisites()
        if not _ok:
            raise ApiError(400, _msg)
    # Reliability audit 2026-12-09: safe-mode launch gate (recorded
    # ban, login-failure stop, daily match limit). Termux already
    # had it; the web launches never checked it. A safe_mode failure
    # must never break a launch by itself, so errors fall through.
    try:
        import safe_mode
        _gate_ok, _gate_why = safe_mode.can_start(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max)
        if not _gate_ok:
            raise ApiError(400, _gate_why)
    except ApiError:
        raise
    except Exception:
        pass
    _check_action_rate_limit(_client_ip(), "launch-squad", 10, 3600)
    fresh_user = db.get_user_by_id(user["id"])
    if fresh_user["tokens"] < 1:
        raise ApiError(400, "Insufficient points! You need at least 1 token per squad.")
    # Stale-squad sweep (2026-12-09) before the fast-path cap count:
    # without it this pre-check refused launches on dead rows while
    # the monitor said "No active squads running". The DB function
    # sweeps again inside its transaction; this is only the fast path.
    try:
        db.sweep_stale_squads()
    except Exception:
        pass
    _active_statuses = {"pending", "matching", "generating", "joining", "running"}
    _my_tasks = db.get_user_squad_tasks(user["id"]) or []
    _active = [t for t in _my_tasks if str(t.get("status") or "").lower() in _active_statuses]
    if len(_active) >= 3:
        raise ApiError(400, db.format_squad_cap_message(
            user.get("username"), _active))
    try:
        task = db.create_squad_task_and_deduct(
            user["id"], region, guild_id, guild_name, mode=mode)
    except ValueError as e:
        raise ApiError(400, str(e))
    except Exception as e:
        raise ApiError(500, f"Failed to create squad task: {str(e)}")
    schedule(squad_runner.execute_squad_pipeline(task["id"],
                                                 fast_mode=fast_mode,
                                                 zx_pace=zx_pace,
                                                 zx_max=zx_max,
                                                 zx_stack=zx_stack))
    try:
        import safe_mode as _sm_resp
        _effective_fast = bool(fast_mode) if fast_mode is not None \
            else _sm_resp.fast_mode_enabled()
        _effective_zx = bool(zx_pace) if zx_pace is not None \
            else _sm_resp.zx_pace_enabled()
        _effective_mx = bool(zx_max) if zx_max is not None \
            else _sm_resp.zx_max_enabled()
        _effective_st = _sm_resp.zx_stack_active(zx_stack, _effective_mx)
    except Exception:
        _effective_fast = bool(fast_mode)
        _effective_zx = bool(zx_pace)
        _effective_mx = bool(zx_max)
        _effective_st = bool(zx_stack) and bool(zx_max)
    return jsonify({
        "status": "ok",
        "message": "Squad verified & launched successfully! 1 token deducted.",
        "task": task,
        "fast_mode": _effective_fast,
        "zx_pace": _effective_zx,
        "zx_max": _effective_mx,
        "zx_stack": _effective_st,
    })


@app.patch("/api/client/task/<int:task_id>/guild-name")
def update_task_guild_name(task_id):
    user = get_current_user()
    guild_name = _validate_guild_name(_body().get("guild_name"))
    task = db.get_squad_task(task_id)
    if not task:
        raise ApiError(404, "Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise ApiError(403, "Unauthorized")
    updated = db.update_squad_guild_name(task_id, guild_name)
    if task_id in squad_runner.TELEMETRY["running_tasks"]:
        squad_runner.TELEMETRY["running_tasks"][task_id]["guild_name"] = guild_name
    return jsonify({"status": "ok", "task": updated})


@app.get("/api/client/task/<int:task_id>")
def get_task_details(task_id):
    user = get_current_user()
    task = db.get_squad_task(task_id)
    if not task:
        raise ApiError(404, "Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise ApiError(403, "Unauthorized")
    return jsonify({"status": "ok", "task": task})


@app.delete("/api/client/task/<int:task_id>")
def delete_task_route(task_id):
    user = get_current_user()
    task = db.get_squad_task(task_id)
    if not task:
        raise ApiError(404, "Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise ApiError(403, "Unauthorized")
    fut = schedule(squad_runner.delete_squad(task_id))
    try:
        fut.result(timeout=60)
    except Exception:
        pass  # delete continues in the background; the task is gone either way
    return jsonify({"status": "ok", "message": f"Squad #{task_id} stopped and deleted. The bot accounts stay saved."})


@app.post("/api/client/task/<int:task_id>/command")
def send_task_command(task_id):
    """Step 6 command channel: send one command into a running match.

    Body: {"command": "pause" | "resume" | "cast_homer_now" | "follow_leader" | "fire"}.
    Same auth + ownership checks as DELETE. The command is written to
    commands_squad_<task_id>.json; the br_worker polls it once per
    second from its homer loop and deletes it after reading. If the
    squad is not running, 409 — a file with no reader would sit
    unread, so it is refused instead. Step 10 added "fire" (one burst
    with the weapon the bot picked up; nothing sent with no weapon).
    "shoot" is still unknown and refused with 400.
    """
    import gojo_commands

    user = get_current_user()
    task = db.get_squad_task(task_id)
    if not task:
        raise ApiError(404, "Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise ApiError(403, "Unauthorized")
    if task_id not in squad_runner.TELEMETRY.get("running_tasks", {}):
        raise ApiError(409, "Squad is not running — no live match to command")
    command = (_body().get("command") or "").strip()
    try:
        gojo_commands.write_command(task_id, command)
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify({"status": "ok", "task_id": task_id, "command": command})


@app.post("/api/client/clear-failed")
def clear_failed_tasks():
    user = get_current_user()
    db.delete_failed_squad_tasks(user["id"])
    return jsonify({"status": "ok", "message": "Failed tasks cleared"})


@app.get("/api/client/history")
def get_task_history():
    user = get_current_user()
    return jsonify({"status": "ok", "history": db.get_user_task_history(user["id"])})


@app.post("/api/client/convert-points")
def convert_points_to_coupon():
    user = get_current_user()
    points = _body().get("points")
    if not isinstance(points, int) or points <= 0:
        raise ApiError(400, "Points must be greater than 0")
    try:
        coupon = db.convert_points_to_coupon(user["id"], points)
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify({
        "status": "ok",
        "message": f"Successfully converted {points} tokens into a coupon voucher!",
        "coupon": coupon,
    })


@app.post("/api/client/redeem-coupon")
def redeem_coupon():
    user = get_current_user()
    _check_action_rate_limit(_client_ip(), "redeem-coupon", 10, 900)
    points, message = db.redeem_coupon_code(_body().get("code"), user["id"])
    if not points:
        raise ApiError(400, message)
    fresh_user = db.get_user_by_id(user["id"])
    return jsonify({
        "status": "ok",
        "message": f"Success! {points} token points added to your wallet.",
        "points_added": points,
        "new_balance": fresh_user["tokens"],
    })


@app.get("/api/client/glory")
def client_glory():
    """Live guild glory (new in the Flask version).

    Reads the cached live value from glory_live.py (same reader the
    runner ticker uses). Triggers a background refresh; the numbers
    returned are the last ones read (null until the first read lands).
    Guild: ?guild_id=, else the user's first active squad's guild.
    """
    user = get_current_user()
    guild_id = (request.args.get("guild_id") or "").strip()
    if not guild_id:
        tasks = db.get_user_squad_tasks(user["id"]) or []
        active = [t for t in tasks
                  if str(t.get("status") or "").lower()
                  in ("pending", "matching", "generating", "joining", "running")]
        if active:
            guild_id = str(active[0].get("guild_id") or "")
    if not guild_id:
        raise ApiError(400, "No active squad - pass ?guild_id=<digits>")
    if glory_live is not None:
        schedule(glory_live.refresh(guild_id))
        total = glory_live.get_total()
        per_bot = glory_live.get_per_bot()
    else:
        total, per_bot = None, {}
    return jsonify({
        "status": "ok",
        "guild_id": guild_id,
        "total_glory": total,
        "per_bot": per_bot,
        "note": "Live glory from the server (cached, refreshes every 60s). "
                "Null until the first read lands.",
    })


# --- 3. ADMIN PANEL ROUTES ---
@app.get("/api/client/stats")
def client_stats():
    user = get_current_user()
    tasks = db.get_user_squad_tasks(user["id"]) or []
    active = [t for t in tasks if str(t.get("status") or "").lower() in ("pending", "matching", "generating", "joining", "running")]
    return jsonify({"status": "ok", "total_glory": None, "total_tasks": len(tasks),
                    "active_squads": len(active), "glory_per_hour": None,
                    "glory_note": "Glory is not measured: no server-parsed glory value exists in this build.",
                    "tokens": db.get_user_by_id(user["id"])["tokens"]})


@app.get("/api/shop/packs")
def shop_packs():
    user = get_current_user()
    return jsonify({"status": "ok", "packs": db.list_token_packs(),
                    "pay_to": os.environ.get("BKASH_NUMBER", ""),
                    "pay_note": "Pay via bKash/Nagad to the admin number, then submit your txn ID below. Admin approves and tokens are added."})


@app.post("/api/shop/buy")
def shop_buy():
    user = get_current_user()
    _check_action_rate_limit(_client_ip(), "shop-buy", 5, 900)
    body = _body()
    # Sweep S4/S5: pack_id was passed raw into db (a dict value
    # raised sqlite3.InterfaceError, 500); txn_id was passed raw
    # (a list value raised AttributeError on .strip()). Both are
    # validated here; db.create_purchase_request re-validates.
    pack_id = _as_int(body, "pack_id", minimum=1, maximum=2 ** 31 - 1)
    txn_id = body.get("txn_id")
    if not isinstance(txn_id, str) or not txn_id.strip() or len(txn_id.strip()) > 128:
        raise ApiError(400, "Transaction ID is required (max 128 characters)")
    try:
        pr = db.create_purchase_request(user["id"], pack_id,
                                        body.get("method") or "bkash",
                                        txn_id.strip())
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify({"status": "ok", "message": "Purchase request sent - admin will approve and add your tokens.", "request": pr})


@app.get("/api/client/purchases")
def my_purchases():
    user = get_current_user()
    return jsonify({"status": "ok", "purchases": db.list_purchase_requests(user["id"])})


@app.get("/api/admin/purchases")
def admin_purchases():
    admin = require_admin()
    return jsonify({"status": "ok", "purchases": db.list_purchase_requests()})


@app.post("/api/admin/purchase/<int:request_id>/decide")
def admin_decide_purchase(request_id):
    admin = require_admin()
    try:
        status = db.decide_purchase_request(request_id, bool(_body().get("approve")))
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify({"status": "ok", "decision": status})


@app.post("/api/admin/packs")
def admin_create_pack():
    admin = require_admin()
    body = _body()
    name = (body.get("name") or "").strip()
    if not name or len(name) > 64:
        raise ApiError(400, "Pack name is required (max 64 chars)")
    pid = db.create_token_pack(name,
                               _as_int(body, "tokens", minimum=1, maximum=100000),
                               _as_int(body, "price_bdt", default=0, minimum=0, maximum=1000000000))
    return jsonify({"status": "ok", "pack_id": pid})


@app.get("/api/admin/users")
def admin_get_users():
    admin = require_admin()
    return jsonify({"status": "ok", "users": db.get_all_users()})


@app.post("/api/admin/user/<int:user_id>/tokens")
def admin_adjust_tokens(user_id):
    admin = require_admin()
    target_user = db.get_user_by_id(user_id)
    if not target_user:
        raise ApiError(404, "User not found")
    updated = db.update_user_tokens(user_id, _as_int(_body(), "delta", minimum=-1000000, maximum=1000000))
    return jsonify({"status": "ok", "user": updated})


@app.post("/api/admin/user/<int:user_id>/set-tokens")
def admin_set_tokens(user_id):
    admin = require_admin()
    target_user = db.get_user_by_id(user_id)
    if not target_user:
        raise ApiError(404, "User not found")
    updated = db.set_user_tokens(user_id, _as_int(_body(), "tokens", minimum=0, maximum=1000000))
    return jsonify({"status": "ok", "user": updated})


@app.post("/api/admin/user/<int:user_id>/reset-password")
def admin_reset_password(user_id):
    admin = require_admin()
    # Sweep S5: non-string JSON value used to 500 in hash_password;
    # the 256 cap matches db.hash_password's PBKDF2 DoS bound.
    new_password = _body().get("new_password")
    if not isinstance(new_password, str) or not 8 <= len(new_password.strip()) <= 256:
        raise ApiError(400, "Password must be 8-256 chars")
    db.reset_user_password(user_id, new_password.strip())
    return jsonify({"status": "ok", "message": f"Password reset successfully for user ID {user_id}"})


@app.post("/api/admin/reset-all-tokens")
def admin_reset_all_tokens():
    admin = require_admin()
    db.reset_all_non_admin_tokens_to_zero()
    return jsonify({"status": "ok", "message": "All non-admin users reset to 0 tokens"})


@app.post("/api/admin/squads/sweep-stale")
def admin_sweep_stale_squads():
    # Stale-squad cleanup (2026-12-09), admin-only, on demand: marks
    # squads whose worker died (no heartbeat for 10 minutes, or dead
    # worker pid) as failed and frees their 3-squad-cap slots. Same
    # refund rule as delete_squad: only early statuses get their
    # token back; a squad that reached "running" does not. Rows are
    # never deleted. The same sweep also runs automatically before
    # every launch cap count and at Hub startup before resume.
    admin = require_admin()
    result = db.sweep_stale_squads()
    return jsonify({"status": "ok",
                    "cleared": result["cleared"],
                    "refunded": result["refunded"],
                    "task_ids": result["task_ids"],
                    "details": result["details"],
                    "message": (f"Cleared {result['cleared']} stale squad(s)"
                                f" ({result['refunded']} token(s) refunded)."
                                if result["cleared"] else
                                "No stale squads found - all active squads are alive.")})


@app.post("/api/admin/safe-mode/reset-today")
def admin_reset_safe_mode_today():
    # 2026-12-09 counting-bug clean-up: before the deep audit
    # (finding C2) every worker exit — crash, unconfirmed end,
    # fallback timer — was counted as a finished match, so today's
    # stored count is inflated and the launch gate locks the user
    # out on bad data. Admin-only; the Hub UI asks for confirmation
    # before calling this. Only today's match count is cleared —
    # bans, login failures and limits are untouched.
    admin = require_admin()
    import safe_mode
    result = safe_mode.reset_today_matches()
    return jsonify({"status": "ok",
                    "date": result["date"],
                    "cleared": result["cleared"],
                    "matches_today": result["matches_today"],
                    "message": (f"Cleared {result['cleared']} recorded "
                                f"matches for {result['date']}. "
                                f"Matches today: 0.")})


@app.delete("/api/admin/user/<int:user_id>")
def admin_delete_user(user_id):
    admin = require_admin()
    if user_id == admin["id"]:
        raise ApiError(400, "Cannot delete your own admin account")
    user_tasks = db.get_user_squad_tasks(user_id)
    for t in user_tasks:
        try:
            fut = schedule(squad_runner.delete_squad(t["id"]))
            fut.result(timeout=30)
        except Exception:
            pass
    db.delete_user(user_id)
    return jsonify({"status": "ok", "message": f"User ID {user_id} and associated squads deleted successfully"})


@app.get("/api/admin/coupons")
def admin_get_coupons():
    admin = require_admin()
    return jsonify({"status": "ok", "coupons": db.get_all_coupons()})


@app.post("/api/admin/coupons/bulk-generate")
def admin_bulk_coupons():
    admin = require_admin()
    body = _body()
    # Audit A8: count was unbounded — one call could mint millions of
    # coupons (DB bloat / DoS). Cap at 100 per call, 1..10000 points.
    created = db.bulk_create_coupons(_as_int(body, "count", default=10, minimum=1, maximum=100),
                                     _as_int(body, "points_each", default=5, minimum=1, maximum=10000),
                                     (body.get("prefix") or "GOJO")[:16],
                                     created_by_id=admin["id"])
    return jsonify({"status": "ok", "count": len(created), "coupons": created})


@app.get("/api/admin/telemetry")
def admin_telemetry():
    admin = require_admin()
    active_tasks = db.get_all_active_squad_tasks()
    _mem_used, _mem_total, _mem_pct, _cpu_pct, _stats_note = _system_stats()
    guild_stats = {}
    for t in active_tasks:
        gid = t["guild_id"]
        gname = t.get("guild_name") or f"Guild #{gid}"
        if gid not in guild_stats:
            guild_stats[gid] = {
                "guild_id": gid,
                "guild_name": gname,
                "region": t["region"],
                "squads_count": 0,
                # Audit C7: glory is not measured; null, not 0-as-measured.
                "glory_gained": None,
            }
        guild_stats[gid]["squads_count"] += 1

    enriched_active_tasks = []
    for t in active_tasks:
        td = dict(t)
        td["telemetry"] = _task_telemetry(td["id"])
        enriched_active_tasks.append(td)

    return jsonify({
        "status": "ok",
        "active_bots": squad_runner.TELEMETRY["active_bots"],
        "active_squads": squad_runner.TELEMETRY["active_squads"],
        "guilds_boosted": list(guild_stats.values()),
        # Audit C7: glory is not measured; null, not a fabricated total.
        "total_glory_farmed": None,
        "glory_note": "Glory is not measured: no server-parsed glory value exists in this build.",
        "system_ram_mb": {
            "used": _mem_used,
            "total": _mem_total,
            "percent": _mem_pct,
        },
        "system_cpu_percent": _cpu_pct,
        "system_stats_note": _stats_note,
        "active_tasks": enriched_active_tasks,
    })


def _system_stats():
    """CPU/RAM from psutil, or 0s + a note when the device blocks it.

    Termux on Android cannot read /proc/stat (PermissionError), so
    psutil.cpu_percent() raises even though psutil IS installed. The
    admin telemetry endpoint must never 500 over that: it returns the
    rest of the data with the system fields at 0 and a plain note.
    """
    if psutil is None:
        # psutil missing (e.g. Termux) - telemetry shows 0, everything else works
        return 0.0, 0.0, 0.0, 0.0, "System stats unavailable: psutil is not installed on this device."
    try:
        mem = psutil.virtual_memory()
        return (round(mem.used / (1024 * 1024), 1),
                round(mem.total / (1024 * 1024), 1),
                mem.percent,
                psutil.cpu_percent(interval=None),
                None)
    except Exception:
        return 0.0, 0.0, 0.0, 0.0, "System stats unavailable on this device (cannot read /proc/stat)."


# --- Startup (db init at import; resume only when actually serving) ---
db.init_db()
if psutil is not None:
    try:
        psutil.cpu_percent(interval=None)  # Seed CPU measurement
    except Exception:
        pass


def _startup():
    """Same as the FastAPI lifespan: init DB + auto-resume 24/7 squads."""
    logger.info("[STARTUP] Initializing database and auto-resuming 24/7 squads...")
    db.init_db()
    schedule(squad_runner.resume_all_active_squads())


if __name__ == "__main__":
    # Audit M6 (2026-12-08): load .env here too, not only via main.py.
    from gojo_env import load_dotenv
    load_dotenv()
    import threading

    _startup()

    def run_secondary_port(p):
        try:
            app.run(host=os.environ.get("WEB_HOST", "127.0.0.1"), port=p,
                    threaded=True, use_reloader=False)
        except Exception:
            pass

    # Dual-port support: Local browser port 8000 + Cloudflare tunnel port 25022
    sec_thread = threading.Thread(target=run_secondary_port, args=(8000,), daemon=True)
    sec_thread.start()

    PORT = int(os.environ.get("PORT", 25022))
    logger.info("GOJO SQUAD OS WEB SERVER (Flask) STARTING")
    logger.info("Access Dashboard at: http://localhost:8000 AND http://localhost:%s", PORT)
    app.run(host=os.environ.get("WEB_HOST", "127.0.0.1"), port=PORT,
            threaded=True, use_reloader=False)
