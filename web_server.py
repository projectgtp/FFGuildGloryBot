"""FastAPI Web Server for GOJO Squad OS.
Provides REST APIs for Auth, Client Panel, Coupon Engine, and Admin Command Center.
"""

import os
import re
import sys
try:
    import psutil
except ImportError:
    # psutil cannot be pip-installed on Termux/Android - telemetry is optional
    psutil = None  # type: ignore
import json
import time
import asyncio
from pathlib import Path
from typing import Optional, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Header, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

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

# Live glory reader is optional (same as in web_flask.py).
try:
    import glory_live
except Exception:
    glory_live = None  # type: ignore

logger = get_logger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[STARTUP] Initializing database and auto-resuming 24/7 squads...")
    db.init_db()
    if psutil is not None:
        try:
            psutil.cpu_percent(interval=None)  # Seed CPU measurement
        except Exception:
            pass  # Termux cannot read /proc/stat - telemetry degrades, server still starts
    asyncio.create_task(squad_runner.resume_all_active_squads())
    yield
    logger.info("[SHUTDOWN] Web server shutting down gracefully...")

app = FastAPI(title="GOJO SQUAD OS", version="1.0.0", lifespan=lifespan,
              # Sweep S10: the auto-generated /docs, /redoc and
              # /openapi.json used to publish the full API schema
              # (every route + model) to anyone who could reach the
              # Hub. Disabled — this is a single-operator panel, not
              # a public API.
              docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGINS", "http://localhost:8000,http://localhost:25022").split(","),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files
STATIC_DIR = ROOT / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/sw.js")
def service_worker():
    return HTMLResponse("", media_type="application/javascript")


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


# Pydantic Request Models
# Sweep S5: length bounds on auth/shop inputs. Usernames are capped
# at 64 chars (db.create_user enforces the same); passwords at 256
# (db.hash_password's PBKDF2 DoS bound — a megabyte password at
# login would burn CPU in 200k HMACs). txn_id at 128 (db also
# enforces it). Without these, pydantic accepted unbounded strings.
class RegisterRequest(BaseModel):
    # Minima (username 3+, password 8+) are enforced in the route,
    # AFTER the registration gate — pydantic runs before the route,
    # so a min_length here would turn a closed-registration probe
    # with a short username into 422 instead of the 403 the gate
    # owes (test_hub_audit_d.test_register_still_closed posts "x").
    # Maxima stay here: they bound input size before any handling.
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)

class LoginRequest(BaseModel):
    username: str = Field(..., max_length=64)
    password: str = Field(..., max_length=256)

class LaunchSquadRequest(BaseModel):
    region: str
    guild_id: str
    guild_name: Optional[str] = ""
    mode: Optional[str] = "BR"
    # Step 16: per-launch fast-cycle flag. True runs this squad
    # under the fast profile (60s between matches, 24/day);
    # False forces the safe profile; None (omitted) lets the
    # GOODX_FAST_MODE env decide — a launch must never force a
    # squad off fast mode just because the box was unticked.
    fast_mode: Optional[bool] = None
    # Step 19: per-launch ZX-pace flag. Same rule: True runs this
    # squad under the ZX-pace profile (5s between matches, 240/day;
    # death ends a bot's session, 22s idle timeout); False forces
    # the non-ZX-pace profile; None (omitted) lets the
    # GOODX_ZX_PACE env decide.
    zx_pace: Optional[bool] = None
    # Step 20: per-launch ZX MAX flag. Same rule: True runs this
    # squad under the ZX MAX profile (0s between matches,
    # 10000/day; same fast ends as ZX pace); False forces the
    # non-MAX profile; None (omitted) lets the GOODX_ZX_MAX env
    # decide. ZX MAX wins over ZX pace wins over fast mode.
    zx_max: Optional[bool] = None
    # Step 21: per-launch stacking flag. Same rule: True runs this
    # squad with concurrent match stacking (next match starts
    # while one is live); False forces sequential; None (omitted)
    # lets the GOODX_ZX_STACK env decide. Only meaningful with
    # ZX MAX on (the runner enforces it).
    zx_stack: Optional[bool] = None

class BuyRequest(BaseModel):
    pack_id: int
    method: Optional[str] = "bkash"
    txn_id: str = Field(..., min_length=1, max_length=128)

class DecidePurchaseRequest(BaseModel):
    approve: bool

class CreatePackRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    tokens: int = Field(..., ge=1, le=100000)
    price_bdt: int = Field(default=0, ge=0, le=1000000000)

class UpdateGuildNameRequest(BaseModel):
    guild_name: str


class TaskCommandRequest(BaseModel):
    command: str

class ConvertPointsRequest(BaseModel):
    points: int

class RedeemCouponRequest(BaseModel):
    code: str

class AdjustTokensRequest(BaseModel):
    delta: int = Field(..., ge=-1000000, le=1000000)


class SetTokensRequest(BaseModel):
    tokens: int = Field(..., ge=0, le=1000000)

class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=256)

class BulkCouponRequest(BaseModel):
    # Audit A8: count was unbounded — one admin call could mint
    # millions of coupons (DB bloat / DoS). Cap at 100 per call.
    count: int = Field(default=10, ge=1, le=100)
    points_each: int = Field(default=5, ge=1, le=10000)
    prefix: str = Field(default="GOJO", min_length=1, max_length=16)


# ═══════════════ SECURITY & BRUTE-FORCE RATE LIMITER ═══════════════
# Brute-force rate limiting is persistent (SQLite login_attempts table in
# db.py) so it survives restarts. Same policy as before: 5 fails = 15 min lock.
ADMIN_REQUEST_LOG = {}      # ip -> [timestamps]


def check_login_rate_limit(client_ip: str):
    locked, remaining = db.check_login_rate_limit_db(client_ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Security Alert: Too many failed login attempts! IP locked for {remaining} seconds."
        )


def record_failed_login(client_ip: str):
    if db.record_failed_login_db(client_ip):
        logger.warning("IP locked for 15 minutes due to 5 failed attempts")


def clear_failed_login(client_ip: str):
    db.clear_failed_login_db(client_ip)


# --- Per-action rate limiting (audit H6) ---
# Login/register already have the persistent 5-fails/15-min SQLite lock
# above. Coupon redeem, shop buy, squad launch, and admin endpoints had
# none, so they share this simple in-memory per-IP window limiter:
# same shape (a small attempt budget inside a time window), process-
# local only — a restart clears it, unlike the login lock. Limits are
# deliberately generous for real use and tight for guessing/brute force.
_ACTION_RATE_LIMITS = {}  # (client_ip, action_key) -> [epoch timestamps]


def _check_action_rate_limit(client_ip: str, action_key: str,
                             max_calls: int, window_seconds: int):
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
        raise HTTPException(
            status_code=429,
            detail=f"Too many {action_key} requests - try again later.")
    hits.append(now)
    _ACTION_RATE_LIMITS[key] = hits


def _client_ip(request: Request) -> str:
    # Audit A6 (2026-12-09): behind a Cloudflare tunnel every request
    # arrives from 127.0.0.1, so request.client.host alone makes the
    # login lockout (and every per-IP limiter) global — 5 failed
    # logins by anyone would lock out everyone. Honor X-Forwarded-For
    # ONLY when WEB_TRUST_PROXY=1 (the operator runs behind a trusted
    # proxy); otherwise the direct peer address is the only
    # trustworthy one. Only the first (client) entry is used, and
    # only when it looks like an IP literal.
    if os.environ.get("WEB_TRUST_PROXY", "0").strip() == "1":
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if re.match(r"^[0-9a-fA-F:.]{3,45}$", first):
                return first
    return request.client.host if request.client else "unknown"


def _bearer_token(authorization: Optional[str]) -> Optional[str]:
    """Parse an Authorization header: strip a single leading
    'Bearer ' prefix (case-insensitive) instead of replacing every
    occurrence of the string anywhere in the token (audit A7)."""
    if not authorization:
        return None
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return authorization.strip()


# --- Input validation for squad launch (audit M4) ---
# Region must be one the code actually supports: nggl_core
# REGION_ROTATION_LIST (IND/ID/SG/TH/MY/VN/PH) plus BD/ME, which
# gojox_gen.set_server_region() handles explicitly. Anything else is
# rejected here, before the region reaches squad_runner filenames or
# protocol payloads. Guild IDs are digits only (db also strips to
# digits); guild names are short plain text, no control characters.
SUPPORTED_REGIONS = {"IND", "BD", "ME", "ID", "SG", "TH", "MY", "VN", "PH"}
_GUILD_NAME_RE = re.compile(r"^[\w .\-']{1,64}$")


def _validate_guild_name(guild_name: str) -> str:
    name = (guild_name or "").strip()
    if len(name) > 64:
        raise HTTPException(status_code=400, detail="Guild name must be at most 64 characters")
    if name and not _GUILD_NAME_RE.match(name):
        raise HTTPException(
            status_code=400,
            detail="Guild name may only contain letters, digits, spaces, and . - _ '")
    return name


def _validate_launch_request(req: "LaunchSquadRequest"):
    region = (req.region or "").strip().upper()
    if region not in SUPPORTED_REGIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported region '{req.region}' - supported regions: {', '.join(sorted(SUPPORTED_REGIONS))}")
    guild_id = (req.guild_id or "").strip()
    if not guild_id.isdigit() or len(guild_id) > 20:
        raise HTTPException(
            status_code=400, detail="Guild ID must be 1-20 digits")
    guild_name = _validate_guild_name(req.guild_name or "")
    mode = (req.mode or "BR").strip().upper()
    if mode not in ("BR", "CS"):
        raise HTTPException(status_code=400, detail="Mode must be BR or CS")
    # Step 16: pydantic coerces the JSON flag; None means the
    # field was omitted and the env decides (see the model).
    fast_mode = req.fast_mode
    # Step 19: same rule for the ZX-pace flag.
    zx_pace = req.zx_pace
    # Step 20: same rule for the ZX MAX flag.
    zx_max = req.zx_max
    # Step 21: same rule for the stacking flag.
    zx_stack = req.zx_stack
    return region, guild_id, guild_name, mode, fast_mode, zx_pace, zx_max, zx_stack


# Cryptographic Session Auth Dependency (Anti-Cracking / Anti-ID Manipulation)
def get_current_user(authorization: Optional[str] = Header(None)):
    token = _bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing Authorization Header")
    if len(token) < 16:
        raise HTTPException(status_code=401, detail="Invalid session token")

    # Strict cryptographic session token lookup (prevents ID brute force / integer manipulation)
    user = db.get_user_by_session_token(token)
    if user:
        return user

    raise HTTPException(status_code=401, detail="Invalid or expired session token. Please re-authenticate.")


def require_admin(request: Request, user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        client_ip = _client_ip(request)
        logger.warning("Unauthorized Admin attempt blocked for a user from an IP")
        raise HTTPException(status_code=403, detail="Forbidden: Master Admin privileges required")
    # Audit H6: admin endpoints are rate-limited too (120 calls/min/IP),
    # so a stolen admin token cannot be hammered without limit.
    _check_action_rate_limit(_client_ip(request), "admin", 120, 60)
    return user


# --- 1. AUTH ROUTES ---
@app.post("/api/auth/register")
def register(req: RegisterRequest, request: Request):
# v7 multi-user: open signup can be closed with ALLOW_PUBLIC_REGISTER=false.
    # Default is CLOSED (audit H6): open registration let anyone claim
    # the free signup token. Set ALLOW_PUBLIC_REGISTER=true to re-open.
    # Sweep S8: fail CLOSED on any value that is not an explicit yes —
    # the old denylist ("false"/"0"/"no") opened registration on a
    # typo such as "flase" or "off".
    if os.environ.get("ALLOW_PUBLIC_REGISTER", "false").strip().lower() not in ("true", "1", "yes", "on"):
        raise HTTPException(status_code=403, detail="Registration is closed - ask the admin to create your account")
    client_ip = _client_ip(request)
    check_login_rate_limit(client_ip)
    # Sweep S5: length minima live here (after the gate), not in the
    # pydantic model — see RegisterRequest. Same bounds as Flask.
    if len(req.username.strip()) < 3 or len(req.username.strip()) > 64 \
            or len(req.password.strip()) < 8 or len(req.password.strip()) > 256:
        raise HTTPException(status_code=400, detail="Username 3-64 chars, password 8-256 chars")
    # v7: 1 free token on signup, so a new user can launch 1 squad immediately.
    user = db.create_user(req.username, req.password, role="client", initial_tokens=1)
    if not user:
        raise HTTPException(status_code=400, detail="Username already exists")
    token = user.get("session_token")
    if not token:
        raise HTTPException(status_code=500, detail="Session token was not created")
    return {"status": "ok", "user": user, "token": token}


@app.post("/api/auth/login")
def login(req: LoginRequest, request: Request):
    client_ip = _client_ip(request)
    check_login_rate_limit(client_ip)
    user = db.authenticate_user(req.username, req.password)
    if not user:
        record_failed_login(client_ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    clear_failed_login(client_ip)
    token = user.get("session_token")
    if not token:
        raise HTTPException(status_code=500, detail="Session token was not created")
    return {"status": "ok", "user": user, "token": token}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return {"status": "ok", "user": user}


@app.post("/api/auth/logout")
def logout(user: dict = Depends(get_current_user)):
    """Revoke the caller's session token. The token stops working at once;
    the user must log in again to get a new one (login also rotates it)."""
    db.invalidate_user_session(user["id"])
    return {"status": "ok", "message": "Logged out - session token revoked."}


# --- 2. CLIENT PANEL ROUTES ---
@app.get("/api/client/status")
def client_status(user: dict = Depends(get_current_user)):
    tasks = db.get_user_squad_tasks(user["id"])
    fresh_user = db.get_user_by_id(user["id"])
    enriched_tasks = []
    for t in tasks:
        td = dict(t)
        tid = td["id"]
        live_info = squad_runner.TELEMETRY["running_tasks"].get(tid, {})
        td["telemetry"] = {
            "round": live_info.get("round", 1),
            # Audit M8: ping/packets/homer-skill/movement are NOT measured
            # anywhere in the code (squad_runner only ever set a static
            # ping_ms). Report them as unknown instead of constants
            # (previously ping_ms 36, packets round*380, fixed strings).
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
            "remaining_seconds": max(0, int(live_info.get("deadline_at", time.time()) - time.time())) if live_info else 0
        }
        enriched_tasks.append(td)
    return {
        "status": "ok",
        "tokens": fresh_user["tokens"],
        "tasks": enriched_tasks
    }


@app.post("/api/client/launch-squad")
async def launch_squad(req: LaunchSquadRequest, request: Request, user: dict = Depends(get_current_user)):
    region, guild_id, guild_name, mode, fast_mode, zx_pace, zx_max, zx_stack = _validate_launch_request(req)
    # Step 15: a CS launch is refused HERE, before any task is created
    # or token deducted, when the real CS runner cannot run (fewer
    # than 4 accounts in homer_player/accounts.json, or no
    # protobuf_decoder). It must never silently become a BR squad.
    if mode == "CS":
        _ok, _msg, _n = cs_launch.check_cs_prerequisites()
        if not _ok:
            raise HTTPException(status_code=400, detail=_msg)
    # Reliability audit 2026-12-09: safe-mode launch gate (recorded
    # ban, login-failure stop, daily match limit). Termux already
    # had it; the web launches never checked it, so a banned bot or
    # a reached daily limit could still launch from the Hub. A
    # safe_mode failure must never break a launch by itself, so
    # errors fall through to the normal path.
    try:
        import safe_mode
        _gate_ok, _gate_why = safe_mode.can_start(
            fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max)
        if not _gate_ok:
            raise HTTPException(status_code=400, detail=_gate_why)
    except HTTPException:
        raise
    except Exception:
        pass
    # Audit H6: squad launch is rate-limited (10/hour/IP) on top of the
    # 3-active-squad cap enforced atomically in the DB.
    _check_action_rate_limit(_client_ip(request), "launch-squad", 10, 3600)
    fresh_user = db.get_user_by_id(user["id"])
    if fresh_user["tokens"] < 1:
        raise HTTPException(status_code=400, detail="Insufficient points! You need at least 1 token per squad.")
    # Stale-squad sweep (2026-12-09) before the fast-path cap count:
    # without it this pre-check refused launches on dead rows while
    # the monitor said "No active squads running". The DB function
    # sweeps again inside its transaction; this is only the fast path.
    try:
        db.sweep_stale_squads()
    except Exception:
        pass
    # v8: max 3 active squads per user (was 1 in v7). Each is 4 bots;
    # generation is still serialized (v7 lock) so account files don't mix.
    # This is only a fast path: the cap is enforced inside
    # db.create_squad_task_and_deduct (BEGIN IMMEDIATE), so two
    # concurrent launches cannot both slip past it.
    _active_statuses = {"pending", "matching", "generating", "joining", "running"}
    _my_tasks = db.get_user_squad_tasks(user["id"]) or []
    _active = [t for t in _my_tasks if str(t.get("status") or "").lower() in _active_statuses]
    if len(_active) >= 3:
        raise HTTPException(status_code=400, detail=db.format_squad_cap_message(
            user.get("username"), _active))

    # Task creation + 1-token deduction in ONE DB transaction
    # (db.create_squad_task_and_deduct): either both land or neither does.
    try:
        task = db.create_squad_task_and_deduct(
            user["id"], region, guild_id, guild_name, mode=mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create squad task: {str(e)}")

    # Spawn background task (Step 16: the per-launch fast flag
    # travels with the pipeline; None lets GOODX_FAST_MODE decide.
    # The env is never mutated here, so one fast launch cannot
    # flip another squad's profile. Step 19: same rule for the
    # per-launch ZX-pace flag and GOODX_ZX_PACE. Step 20: same
    # rule for the per-launch ZX MAX flag and GOODX_ZX_MAX.
    # Step 21: same rule for the per-launch stacking flag and
    # GOODX_ZX_STACK.)
    asyncio.create_task(squad_runner.execute_squad_pipeline(
        task["id"], fast_mode=fast_mode, zx_pace=zx_pace, zx_max=zx_max, zx_stack=zx_stack))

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
    return {
        "status": "ok",
        "message": "Squad verified & launched successfully! 1 token deducted.",
        "task": task,
        "fast_mode": _effective_fast,
        "zx_pace": _effective_zx,
        "zx_max": _effective_mx,
        "zx_stack": _effective_st,
    }


@app.patch("/api/client/task/{task_id}/guild-name")
def update_task_guild_name(task_id: int, req: UpdateGuildNameRequest, user: dict = Depends(get_current_user)):
    guild_name = _validate_guild_name(req.guild_name)
    task = db.get_squad_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized")
    updated = db.update_squad_guild_name(task_id, guild_name)
    if task_id in squad_runner.TELEMETRY["running_tasks"]:
        squad_runner.TELEMETRY["running_tasks"][task_id]["guild_name"] = guild_name
    return {"status": "ok", "task": updated}


@app.get("/api/client/task/{task_id}")
def get_task_details(task_id: int, user: dict = Depends(get_current_user)):
    task = db.get_squad_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized")
    return {"status": "ok", "task": task}


@app.delete("/api/client/task/{task_id}")
async def delete_task_route(task_id: int, user: dict = Depends(get_current_user)):
    task = db.get_squad_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized")
    await squad_runner.delete_squad(task_id)
    return {"status": "ok", "message": f"Squad #{task_id} stopped and deleted. The bot accounts stay saved."}


@app.post("/api/client/task/{task_id}/command")
def send_task_command(task_id: int, req: TaskCommandRequest, user: dict = Depends(get_current_user)):
    """Step 6 command channel — same route, auth and behaviour as the
    Flask version: writes one command file for the running squad's
    br_worker to poll (once per second). 409 when the squad is not
    running; 400 for an unknown command. Step 10 added "fire" (one
    burst with the weapon the bot picked up). "shoot" is still unknown."""
    import gojo_commands

    task = db.get_squad_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized")
    if task_id not in squad_runner.TELEMETRY.get("running_tasks", {}):
        raise HTTPException(status_code=409, detail="Squad is not running — no live match to command")
    command = (req.command or "").strip()
    try:
        gojo_commands.write_command(task_id, command)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "task_id": task_id, "command": command}


@app.post("/api/client/clear-failed")
def clear_failed_tasks(user: dict = Depends(get_current_user)):
    db.delete_failed_squad_tasks(user["id"])
    return {"status": "ok", "message": "Failed tasks cleared"}


@app.get("/api/client/history")
def get_task_history(user: dict = Depends(get_current_user)):
    history = db.get_user_task_history(user["id"])
    return {"status": "ok", "history": history}


@app.post("/api/client/convert-points")
def convert_points_to_coupon(req: ConvertPointsRequest, user: dict = Depends(get_current_user)):
    if req.points <= 0:
        raise HTTPException(status_code=400, detail="Points must be greater than 0")
    # Audit H10: balance check + deduct + coupon create run inside one
    # DB transaction (db.convert_points_to_coupon, BEGIN IMMEDIATE), so
    # two concurrent converts cannot both pass the balance check.
    try:
        coupon = db.convert_points_to_coupon(user["id"], req.points)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "status": "ok",
        "message": f"Successfully converted {req.points} tokens into a coupon voucher!",
        "coupon": coupon
    }


@app.post("/api/client/redeem-coupon")
def redeem_coupon(req: RedeemCouponRequest, request: Request, user: dict = Depends(get_current_user)):
    # Audit H6: coupon codes are guessable strings; limit redeem
    # attempts to 10 per 15 minutes per IP (same shape as the login
    # 5-fails/15-min lock). The redeem itself is already atomic in db.
    _check_action_rate_limit(_client_ip(request), "redeem-coupon", 10, 900)
    points, message = db.redeem_coupon_code(req.code, user["id"])
    if not points:
        raise HTTPException(status_code=400, detail=message)
    fresh_user = db.get_user_by_id(user["id"])
    return {
        "status": "ok",
        "message": f"Success! {points} token points added to your wallet.",
        "points_added": points,
        "new_balance": fresh_user["tokens"]
    }


@app.get("/api/client/glory")
async def client_glory(request: Request, user: dict = Depends(get_current_user)):
    """Live guild glory — same route, auth and behaviour as the Flask
    version (audit D: this endpoint existed only in web_flask.py).

    Reads the cached live value from glory_live.py (same reader the
    runner ticker uses). Triggers a background refresh; the numbers
    returned are the last ones read (null until the first read lands).
    Guild: ?guild_id=, else the user's first active squad's guild.
    """
    guild_id = (request.query_params.get("guild_id") or "").strip()
    if not guild_id:
        tasks = db.get_user_squad_tasks(user["id"]) or []
        active = [t for t in tasks
                  if str(t.get("status") or "").lower()
                  in ("pending", "matching", "generating", "joining", "running")]
        if active:
            guild_id = str(active[0].get("guild_id") or "")
    if not guild_id:
        raise HTTPException(status_code=400, detail="No active squad - pass ?guild_id=<digits>")
    if glory_live is not None:
        asyncio.create_task(glory_live.refresh(guild_id))
        total = glory_live.get_total()
        per_bot = glory_live.get_per_bot()
    else:
        total, per_bot = None, {}
    return {
        "status": "ok",
        "guild_id": guild_id,
        "total_glory": total,
        "per_bot": per_bot,
        "note": "Live glory from the server (cached, refreshes every 60s). "
                "Null until the first read lands.",
    }


# --- 3. ADMIN PANEL ROUTES ---
@app.get("/api/client/stats")
def client_stats(user: dict = Depends(get_current_user)):
    tasks = db.get_user_squad_tasks(user["id"]) or []
    # Audit C7: glory is NOT measured anywhere in the code — the old
    # total was fabricated (+100 per match from stdout/exit code) and
    # has been removed. Report null/unknown until a server-parsed glory
    # value exists. Live behaviour is UNVERIFIED: no such value exists
    # in the codebase today.
    active = [t for t in tasks if str(t.get("status") or "").lower() in ("pending", "matching", "generating", "joining", "running")]
    return {"status": "ok", "total_glory": None, "total_tasks": len(tasks),
            "active_squads": len(active), "glory_per_hour": None,
            "glory_note": "Glory is not measured: no server-parsed glory value exists in this build.",
            "tokens": db.get_user_by_id(user["id"])["tokens"]}

@app.get("/api/shop/packs")
def shop_packs(user: dict = Depends(get_current_user)):
    return {"status": "ok", "packs": db.list_token_packs(),
            "pay_to": os.environ.get("BKASH_NUMBER", ""), "pay_note": "Pay via bKash/Nagad to the admin number, then submit your txn ID below. Admin approves and tokens are added."}

@app.post("/api/shop/buy")
def shop_buy(req: BuyRequest, request: Request, user: dict = Depends(get_current_user)):
    # Audit H6: limit purchase-request submissions to 5 per 15 min/IP.
    _check_action_rate_limit(_client_ip(request), "shop-buy", 5, 900)
    if not req.txn_id.strip():
        raise HTTPException(status_code=400, detail="Transaction ID is required")
    try:
        pr = db.create_purchase_request(user["id"], req.pack_id, req.method, req.txn_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "message": "Purchase request sent - admin will approve and add your tokens.", "request": pr}

@app.get("/api/client/purchases")
def my_purchases(user: dict = Depends(get_current_user)):
    return {"status": "ok", "purchases": db.list_purchase_requests(user["id"])}

@app.get("/api/admin/purchases")
def admin_purchases(admin: dict = Depends(require_admin)):
    return {"status": "ok", "purchases": db.list_purchase_requests()}

@app.post("/api/admin/purchase/{request_id}/decide")
def admin_decide_purchase(request_id: int, req: DecidePurchaseRequest, admin: dict = Depends(require_admin)):
    try:
        status = db.decide_purchase_request(request_id, req.approve)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "decision": status}

@app.post("/api/admin/packs")
def admin_create_pack(req: CreatePackRequest, admin: dict = Depends(require_admin)):
    pid = db.create_token_pack(req.name, req.tokens, req.price_bdt)
    return {"status": "ok", "pack_id": pid}

@app.get("/api/admin/users")
def admin_get_users(admin: dict = Depends(require_admin)):
    users = db.get_all_users()
    return {"status": "ok", "users": users}


@app.post("/api/admin/user/{user_id}/tokens")
def admin_adjust_tokens(user_id: int, req: AdjustTokensRequest, admin: dict = Depends(require_admin)):
    target_user = db.get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    updated = db.update_user_tokens(user_id, req.delta)
    return {"status": "ok", "user": updated}


@app.post("/api/admin/user/{user_id}/set-tokens")
def admin_set_tokens(user_id: int, req: SetTokensRequest, admin: dict = Depends(require_admin)):
    target_user = db.get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    updated = db.set_user_tokens(user_id, req.tokens)
    return {"status": "ok", "user": updated}


@app.post("/api/admin/user/{user_id}/reset-password")
def admin_reset_password(user_id: int, req: ResetPasswordRequest, admin: dict = Depends(require_admin)):
    if len(req.new_password.strip()) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 chars")
    db.reset_user_password(user_id, req.new_password)
    return {"status": "ok", "message": f"Password reset successfully for user ID {user_id}"}


@app.post("/api/admin/reset-all-tokens")
def admin_reset_all_tokens(admin: dict = Depends(require_admin)):
    db.reset_all_non_admin_tokens_to_zero()
    return {"status": "ok", "message": "All non-admin users reset to 0 tokens"}


@app.post("/api/admin/squads/sweep-stale")
def admin_sweep_stale_squads(admin: dict = Depends(require_admin)):
    # Stale-squad cleanup (2026-12-09), admin-only, on demand: marks
    # squads whose worker died (no heartbeat for 10 minutes, or dead
    # worker pid) as failed and frees their 3-squad-cap slots. Same
    # refund rule as delete_squad: only early statuses get their
    # token back; a squad that reached "running" does not. Rows are
    # never deleted. The same sweep also runs automatically before
    # every launch cap count and at Hub startup before resume.
    result = db.sweep_stale_squads()
    return {"status": "ok",
            "cleared": result["cleared"],
            "refunded": result["refunded"],
            "task_ids": result["task_ids"],
            "details": result["details"],
            "message": (f"Cleared {result['cleared']} stale squad(s)"
                        f" ({result['refunded']} token(s) refunded)."
                        if result["cleared"] else
                        "No stale squads found - all active squads are alive.")}


@app.post("/api/admin/safe-mode/reset-today")
def admin_reset_safe_mode_today(admin: dict = Depends(require_admin)):
    # 2026-12-09 counting-bug clean-up: before the deep audit
    # (finding C2) every worker exit — crash, unconfirmed end,
    # fallback timer — was counted as a finished match, so today's
    # stored count is inflated and the launch gate locks the user
    # out on bad data. Admin-only; the Hub UI asks for confirmation
    # before calling this. Only today's match count is cleared —
    # bans, login failures and limits are untouched.
    import safe_mode
    result = safe_mode.reset_today_matches()
    return {"status": "ok",
            "date": result["date"],
            "cleared": result["cleared"],
            "matches_today": result["matches_today"],
            "message": (f"Cleared {result['cleared']} recorded "
                        f"matches for {result['date']}. "
                        f"Matches today: 0.")}



@app.delete("/api/admin/user/{user_id}")
async def admin_delete_user(user_id: int, admin: dict = Depends(require_admin)):
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")
    user_tasks = db.get_user_squad_tasks(user_id)
    for t in user_tasks:
        try:
            await squad_runner.delete_squad(t["id"])
        except Exception:
            pass
    db.delete_user(user_id)
    return {"status": "ok", "message": f"User ID {user_id} and associated squads deleted successfully"}


@app.get("/api/admin/coupons")
def admin_get_coupons(admin: dict = Depends(require_admin)):
    coupons = db.get_all_coupons()
    return {"status": "ok", "coupons": coupons}


@app.post("/api/admin/coupons/bulk-generate")
def admin_bulk_coupons(req: BulkCouponRequest, admin: dict = Depends(require_admin)):
    created = db.bulk_create_coupons(req.count, req.points_each, req.prefix, created_by_id=admin["id"])
    return {"status": "ok", "count": len(created), "coupons": created}


@app.get("/api/admin/telemetry")
def admin_telemetry(admin: dict = Depends(require_admin)):
    active_tasks = db.get_all_active_squad_tasks()
    _mem_used, _mem_total, _mem_pct, _cpu_pct, _stats_note = _system_stats()
    # Calculate active boosted guilds with details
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
                "glory_gained": None
            }
        guild_stats[gid]["squads_count"] += 1

    enriched_active_tasks = []
    for t in active_tasks:
        td = dict(t)
        tid = td["id"]
        live_info = squad_runner.TELEMETRY["running_tasks"].get(tid, {})
        td["telemetry"] = {
            "round": live_info.get("round", 1),
            # Audit M8: see client_status above — no measured values exist.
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
            "remaining_seconds": max(0, int(live_info.get("deadline_at", time.time()) - time.time())) if live_info else 0
        }
        enriched_active_tasks.append(td)

    return {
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
            "percent": _mem_pct
        },
        "system_cpu_percent": _cpu_pct,
        "system_stats_note": _stats_note,
        "active_tasks": enriched_active_tasks
    }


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


# --- 4. ROOT / FRONTEND ROUTE ---
@app.get("/", response_class=HTMLResponse)
def index_page():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return HTMLResponse("<h1>GOJO SQUAD OS - Static index.html not found</h1>")


# --- GOODx Hub Features page ---
# Public page (no login): it only lists what GOODx can do, no accounts,
# no tokens, no secrets. Same data as the Flask version.
@app.get("/features", response_class=HTMLResponse)
def features_page():
    return HTMLResponse(goodx_features.render_features_html())


@app.get("/api/features")
def features_api():
    return goodx_features.features_as_dict()


# --- Live Bot View: what the bot is doing right now ---
# Public aggregate only: telemetry counts, last glory read, redacted
# last-run log tail. No accounts, no tokens, no UIDs. No video feed
# exists, so none is claimed. Glory is read-only here (no refresh:
# a refresh logs in with a bot account, that stays behind login).
@app.get("/api/live")
def live_api():
    return goodx_features.live_snapshot_as_dict()


if __name__ == "__main__":
    # Audit M6 (2026-12-08): load .env here too, not only via main.py.
    from gojo_env import load_dotenv
    load_dotenv()
    import uvicorn
    import threading

    def run_secondary_port(p):
        try:
            uvicorn.run("web_server:app", host=os.environ.get("WEB_HOST", "127.0.0.1"), port=p, log_level="warning")
        except Exception:
            pass

    # Dual-port support: Local browser port 8000 + Cloudflare tunnel port 25022
    sec_thread = threading.Thread(target=run_secondary_port, args=(8000,), daemon=True)
    sec_thread.start()

    PORT = int(os.environ.get("PORT", 25022))
    logger.info("GOJO SQUAD OS WEB SERVER STARTING")
    logger.info("Access Dashboard at: http://localhost:8000 AND http://localhost:%s", PORT)
    logger.info("Proxied Cloudflare Port: :%s", PORT)
    logger.info("Master Admin: set via GOJO_ADMIN_USER (not shown)")
    uvicorn.run("web_server:app", host=os.environ.get("WEB_HOST", "127.0.0.1"), port=PORT, reload=False)
