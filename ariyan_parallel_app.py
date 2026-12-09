from gojo_secrets import AES_KEY, AES_IV, KEYSTREAM, HEX_KEY, API_KEY
import gojo_endpoints as _endpoints
# -*- coding: utf-8 -*-
from gojo_logging import get_logger

logger = get_logger(__name__)
# ==============================================================================
#  GOODx BR RANK GLORY — Master Web System & Core Automation
#  Brand: GOODx | Mode: Battle Royale (BR Rank Glory) | Architecture: AIOHTTP Web
# ==============================================================================

import asyncio
import base64
import hashlib
import hmac
import itertools
import json
import os
import random
import re
import secrets
import socket
import ssl
import string
import struct
import sys
import time
import traceback
import uuid
import warnings
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

warnings.filterwarnings("ignore")
try:
    import urllib3
    urllib3.disable_warnings()
except Exception as _exc:
    logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

import aiohttp
import aiohttp.web
import requests
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from google_play_scraper import app as play_scraper
import httpx
from protobuf_decoder.protobuf_decoder import Parser

# Optional protobuf modules: the originals were not in the pack.
# Guarded so the dashboard still starts; matchmaking that needs them
# fails with a clear message instead of an ImportError at startup.
try:
    import ARIYANFF_pb2
except ImportError:
    ARIYANFF_pb2 = None
try:
    import reqClan_pb2
except ImportError:
    # Audit C2 note (2026-12-08): this import sat unguarded between two
    # guarded ones, so the dashboard failed to start when the module was
    # missing. Guarded like its neighbours; reqClan_pb2 has no live use
    # in this file (only nggl_core.py:2826 uses the rebuilt module), so
    # None here only affects code that references it directly.
    reqClan_pb2 = None
try:
    import infoClan_pb2
except ImportError:
    infoClan_pb2 = None
from message_ids import MESSAGE_ID_TO_NAME
# Fixed 2026-12-08 (AccountGenerator blocker): guest_generator.py now
# defines AccountGenerator (thin wrapper over its module-level
# create_account()/get_token()/major_login() flow) and
# build_login_and_data_payloads, so this import succeeds. The guard stays
# so the dashboard still starts when the guest module itself cannot load
# (e.g. gojo_secrets raises RuntimeError when the GOJO_* env vars are
# missing); generation then fails fast with a clear message while
# AccountGenerator is None.
try:
    from guest_generator import AccountGenerator, build_login_and_data_payloads
except (ImportError, RuntimeError):
    AccountGenerator = None
    build_login_and_data_payloads = None

# ==================== CONFIGURATION ====================
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_HOST = os.environ.get("WEB_HOST", "127.0.0.1")
WEB_PORT = 20000
RELEASE_VERSION = "OB55"

ACCOUNTS_FILE = os.path.join(CURRENT_DIR, "accounts.json")
TOKEN_CACHE_FILE = os.path.join(CURRENT_DIR, "token_cache.json")
DEVICES_FILE = os.path.join(CURRENT_DIR, "devices.json")
GLORY_FILE = os.path.join(CURRENT_DIR, "glory.json")
CLAN_HISTORY_FILE = os.path.join(CURRENT_DIR, "clan_history.json")
USERS_FILE = os.path.join(CURRENT_DIR, "users.json")
COUPONS_FILE = os.path.join(CURRENT_DIR, "coupons.json")
NOTICES_FILE = os.path.join(CURRENT_DIR, "notices.json")
TEAMS_DIR = os.path.join(CURRENT_DIR, "teams")
TEMPLATES_DIR = os.path.join(CURRENT_DIR, "templates")
ASSETS_DIR = os.path.join(CURRENT_DIR, "assets")

os.makedirs(TEAMS_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(ASSETS_DIR, exist_ok=True)

TOKEN_CACHE_TTL = 3600
ADMIN_USER = os.environ.get("ADMIN_USER", "admin").strip().lower()
ADMIN_PASSWORD_FROM_ENV = bool(os.environ.get("ADMIN_PASSWORD"))
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
if not ADMIN_PASSWORD:
    ADMIN_PASSWORD = secrets.token_urlsafe(16)
    print("[SECURITY] ADMIN_PASSWORD not set - generated a one-time admin password for this run. Set ADMIN_PASSWORD env to keep it stable.", flush=True)
    print("[SECURITY] One-time admin password generated for this run only; it is not shown here. Set ADMIN_PASSWORD env to keep it stable.", flush=True)

# Battle Royale Configuration (Strictly BR Mode)
BR_MODE_ID = 1
BR_MAP_ID = 1

TEAM_MODE = True
TEAM_SIZE = 4
TEAM_BOTS = 4
START_MATCH_INTERVAL = 3.0
NEW_MATCH_DELAY = 2.0
MAX_MATCH_DURATION = 1500
MATCH_IDLE_TIMEOUT = 30.0

TEAM_PEER_WAIT_TIMEOUT = 25.0
TEAM_CREATE_WAIT = 1.0
TEAM_INVITE_CYCLE_WAIT = 1.0
TEAM_INVITE_MAX_TIME = 45.0
TEAM_HEARTBEAT_INTERVAL = 2.0
TEAM_IDLE_ITERS_TEAM = 120
TEAM_MEMBER_START_DELAY = 2.0
TEAM_FINAL_WAIT = 1.0
TEAM_READY_DELAY = 1.0

# AES & Keystreams


REGION_LANG = {
    "ME": "ar", "IND": "hi", "ID": "id", "VN": "vi", "TH": "th", "BD": "bn",
    "PK": "ur", "TW": "zh", "RU": "ru", "SAC": "es", "BR": "pt", "NA": "en",
    "SG": "en", "US": "en"
}

_sessions: Dict[str, dict] = {}
_team_states: Dict[str, dict] = {}
_global_match_counter: Dict[str, int] = {}
_global_match_lock = asyncio.Lock()


# ==================== TERMINAL OUTPUT & LOGGING ====================
class Colors:
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"
    RESET = "\033[0m"


class _NEO:
    R       = "\033[0m"
    B       = "\033[1m"
    DIM     = "\033[2m"
    CYAN    = "\033[38;5;51m"
    VIOLET  = "\033[38;5;141m"
    EMERALD = "\033[38;5;48m"
    GOLD    = "\033[38;5;220m"
    AMBER   = "\033[38;5;214m"
    CRIMSON = "\033[38;5;197m"
    ICE     = "\033[38;5;255m"
    SLATE   = "\033[38;5;245m"
    TEAL    = "\033[38;5;44m"


_ANSI_RE = re.compile(r"\033\[[0-9;]*m")


def _vis_len(text: str) -> int:
    clean = _ANSI_RE.sub("", str(text))
    w = 0
    for ch in clean:
        if ord(ch) >= 0x1F000 or unicodedata.east_asian_width(ch) in ("W", "F"):
            w += 2
        elif unicodedata.combining(ch):
            continue
        else:
            w += 1
    return w


def _print_mini_box(tag: str, msg: str, t: str, color: str):
    N = _NEO
    print(f"{N.SLATE}[{t}]{N.R} {color}[{tag}]{N.R} {N.ICE}{msg}{N.R}", flush=True)


def print_rule(title="", width=72, color=_NEO.VIOLET):
    if title:
        pad_len = max(0, width - _vis_len(title) - 6)
        left = pad_len // 2
        right = pad_len - left
        print(f"{color}{'═' * left}❰ {_NEO.B}{title}{_NEO.R}{color} ❱{'═' * right}{_NEO.R}", flush=True)
    else:
        print(f"{color}{'═' * width}{_NEO.R}", flush=True)


def print_colored(text: str, color: str = Colors.WHITE):
    print(f"{color}{text}{Colors.RESET}", flush=True)


def print_success(text: str):
    print_colored(f"[GOODx ✓] {text}", Colors.GREEN)


def print_error(text: str):
    print_colored(f"[GOODx ✗] {text}", Colors.RED)


def print_warning(text: str):
    print_colored(f"[GOODx !] {text}", Colors.YELLOW)


def print_info(text: str):
    print_colored(f"[GOODx i] {text}", Colors.CYAN)


# ==================== BOT STATE ====================
class BotState:
    def __init__(self):
        self.accounts: Dict[str, dict] = {}
        self.account_credentials: Dict[str, dict] = {}
        self.account_workers: Dict[str, asyncio.Task] = {}
        self.auth_to_game_id: Dict[str, str] = {}
        self.game_to_auth_id: Dict[str, str] = {}
        self.writers: Dict[str, list] = {}
        self.logs: List[dict] = []
        self.total_matches = 0
        self.matches_started = 0
        self.total_exp_gained = 0
        self.create_progress: List[str] = []
        self.creating = False
        self.create_meta: Dict[str, Any] = {
            "active": False,
            "step": 0,
            "done": 0,
            "total": 4,
            "region": "BD",
            "clan_id": "",
            "started_at": 0.0,
            "stage_text": "Idle",
        }
        self.start_time = time.time()
        self.paused: set = set()
        self.on_match_complete_cb = None

    def log(self, msg: str, level: str = "info"):
        try:
            N = _NEO
            t = datetime.now().strftime("%H:%M:%S")
            s = str(msg)
            self.logs.append({"t": time.time(), "time": t, "message": s, "level": level})
            if len(self.logs) > 600:
                self.logs = self.logs[-600:]

            lvl = (level or "info").lower()
            if lvl in ("success", "ok"):
                c, tag = N.EMERALD, "OK"
            elif lvl == "error":
                c, tag = N.CRIMSON, "ERR"
            elif lvl in ("warning", "warn"):
                c, tag = N.AMBER, "WARN"
            else:
                c, tag = N.CYAN, "INFO"
            print(f"{N.SLATE}[{t}]{N.R} {c}[{tag}]{N.R} {N.ICE}{s}{N.R}", flush=True)
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

    def _resolve_uid(self, uid: Any) -> str:
        s = str(uid)
        if s in self.accounts:
            return s
        mapped = self.auth_to_game_id.get(s)
        if mapped and mapped in self.accounts:
            return mapped
        mapped2 = self.game_to_auth_id.get(s)
        if mapped2 and mapped2 in self.accounts:
            return mapped2
        return mapped or s

    def get_account(self, uid: Any) -> dict:
        if not uid:
            return {}
        return self.accounts.get(self._resolve_uid(uid), {})

    def register_account(self, uid, nickname, region="BD", level=1, exp=0,
                         likes=0, token=None, auth_uid=None, group_id=None, clan_id=None):
        uid = str(uid)
        auth_s = str(auth_uid) if auth_uid else None
        existing = dict(self.accounts.get(uid, {}))
        if auth_s and auth_s != uid and auth_s in self.accounts:
            old_rec = self.accounts.pop(auth_s)
            for k, v in old_rec.items():
                existing.setdefault(k, v)
        if auth_s:
            self.auth_to_game_id[auth_s] = uid
            self.game_to_auth_id[uid] = auth_s
            if auth_s in self.paused:
                self.paused.add(uid)
        prev_status = existing.get("status")
        cur_status = prev_status if prev_status in ("PAUSED", "IN_MATCH", "SEARCHING", "IN_TEAM") else "ONLINE"
        self.accounts[uid] = {
            "uid": uid,
            "account_id": uid,
            "nickname": nickname,
            "region": region,
            "level": level,
            "exp": exp,
            "likes": likes,
            "token": token or existing.get("token"),
            "auth_uid": auth_s or existing.get("auth_uid"),
            "group_id": group_id or existing.get("group_id"),
            "clan_id": clan_id or existing.get("clan_id"),
            "status": cur_status,
            "current_exp": exp,
            "initial_exp": existing.get("initial_exp", exp),
            "gained_exp": existing.get("gained_exp", 0),
            "matches": existing.get("matches", 0),
            "matches_played": existing.get("matches", 0),
            "active_matches": existing.get("active_matches", 0),
            "last_match_time": existing.get("last_match_time", "Ready"),
            "is_paused": (cur_status == "PAUSED"),
            "updated_at": time.time(),
        }

    def update_status(self, uid, status, matches=0):
        key = self._resolve_uid(uid)
        if key in self.accounts:
            self.accounts[key]["status"] = status
            self.accounts[key]["active_matches"] = matches
            self.accounts[key]["is_paused"] = (status == "PAUSED")
            self.accounts[key]["updated_at"] = time.time()

    def update_exp(self, uid, exp, level=None):
        key = self._resolve_uid(uid)
        if key in self.accounts:
            a = self.accounts[key]
            old = a.get("current_exp", 0)
            if exp > old:
                diff = exp - old
                a["gained_exp"] = a.get("gained_exp", 0) + diff
                self.total_exp_gained += diff
            a["current_exp"] = exp
            a["exp"] = exp
            if level:
                a["level"] = level
            a["updated_at"] = time.time()

    def increment_match(self, uid):
        self.total_matches += 1
        key = self._resolve_uid(uid)
        if key in self.accounts:
            m = self.accounts[key].get("matches", 0) + 1
            self.accounts[key]["matches"] = m
            self.accounts[key]["matches_played"] = m
            self.accounts[key]["last_match_time"] = datetime.now().strftime("%H:%M:%S")
            self.accounts[key]["updated_at"] = time.time()

    def increment_match_started(self):
        self.matches_started += 1

    def is_paused(self, uid: str) -> bool:
        s = str(uid)
        key = self._resolve_uid(s)
        alt = self.game_to_auth_id.get(key)
        return (s in self.paused) or (key in self.paused) or (bool(alt) and alt in self.paused)

    def toggle_pause(self, uid: str, state: Optional[bool] = None) -> bool:
        s = str(uid)
        key = self._resolve_uid(s)
        alt = self.game_to_auth_id.get(key)
        if state is None:
            state = not self.is_paused(s)
        targets = {x for x in (s, key, alt) if x}
        if state:
            self.paused.update(targets)
            self.update_status(key, "PAUSED")
        else:
            self.paused.difference_update(targets)
            self.update_status(key, "ONLINE")
        return state

    def register_writer(self, uid, w):
        self.writers.setdefault(str(uid), []).append(w)

    def unregister_writer(self, uid, w):
        try:
            self.writers.get(str(uid), []).remove(w)
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

    def close_writers_for_account(self, uid):
        for w in list(self.writers.get(str(uid), [])):
            try:
                w.close()
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
        self.writers[str(uid)] = []


bot_state = BotState()

try:
    import ariyan_br_engine as br_engine
    br_engine.set_bot_state(bot_state)
    _BR_ENGINE_AVAILABLE = True
except ImportError as _br_exc:
    _BR_ENGINE_AVAILABLE = False
    print(f"[WARNING] Parallel BR engine unavailable: {_br_exc}. Web dashboard will start, but matchmaking is disabled until the original game.py and _pb2 files are restored.", flush=True)
    class _MissingBrEngine:
        def __getattr__(self, _name):
            raise RuntimeError("Parallel BR engine is unavailable (missing original game.py / _pb2 modules). Restore them to enable matchmaking.")
    br_engine = _MissingBrEngine()  # type: ignore


# ==================== GLORY PERSISTENCE ====================
def _load_glory() -> int:
    if os.path.exists(GLORY_FILE):
        try:
            with open(GLORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return int(data.get("glory", 0))
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return 0


def _save_glory(n: int) -> None:
    try:
        with open(GLORY_FILE, "w", encoding="utf-8") as f:
            json.dump({"glory": n, "updated_at": datetime.now().isoformat()}, f, indent=2)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


# NOTE (correctness sweep 2026-12-09): the old add_glory() here was
# deleted — it had no callers anywhere (the only add_glory call in
# the project is ariyan_br_engine.py's own, at its match-finish
# path), it wrote without a lock (a concurrent call could lose an
# increment), and it logged a "+N glory" line for a counter that
# counts finished matches, not server glory. _load_glory /
# _save_glory stay: api_stats reads the counter file.
# ==================== MATCH COUNTERS ====================
async def _inc_match(uid: str) -> int:
    async with _global_match_lock:
        val = _global_match_counter.get(str(uid), 0) + 1
        _global_match_counter[str(uid)] = val
        return val


async def _dec_match(uid: str) -> int:
    async with _global_match_lock:
        val = max(0, _global_match_counter.get(str(uid), 0) - 1)
        _global_match_counter[str(uid)] = val
        return val


async def _get_match_count(uid: str) -> int:
    async with _global_match_lock:
        return _global_match_counter.get(str(uid), 0)


async def _get_total_match_count() -> int:
    async with _global_match_lock:
        return sum(_global_match_counter.values())


# ==================== USERS & COUPONS ====================
def load_users() -> dict:
    # Admin credentials come from the environment only - no hardcoded default.
    if not os.path.exists(USERS_FILE):
        default_users = {
            ADMIN_USER: {
                "password": _hash_password(ADMIN_PASSWORD),
                "is_admin": True,
                "credits": 0,
                "guilds": [],
                "created": time.time(),
            }
        }
        save_users(default_users)
        return default_users
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            for _legacy in ("admin123", "admin"):
                if _legacy in data and _legacy != ADMIN_USER:
                    data.setdefault(ADMIN_USER, data.pop(_legacy))
            if ADMIN_PASSWORD_FROM_ENV:
                admin_pwd_hash = _hash_password(ADMIN_PASSWORD)
                old_admin = data.get(ADMIN_USER, {})
                if ADMIN_USER not in data or data.get(ADMIN_USER, {}).get("password") != admin_pwd_hash:
                    data[ADMIN_USER] = {
                        "password": admin_pwd_hash,
                        "is_admin": True,
                        "credits": old_admin.get("credits", 0),
                        "guilds": old_admin.get("guilds", []),
                        "created": old_admin.get("created", time.time()),
                    }
                    save_users(data)
            return data
    except Exception:
        return {}


def _write_json_private(path, data):
    """Write a JSON store (users/coupons/notices) with mode 0600.
    Audit A12: users.json holds PBKDF2 password hashes — it used to be
    written world-readable by default umask. Best-effort chmod."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_users(users: dict):
    _write_json_private(USERS_FILE, users)


def load_coupons() -> dict:
    # Audit H3 (2026-12-08): NO seeded default coupons. This function
    # used to create two redeemable coupons (500 and 50 credits) on
    # first run; anyone with the public repo could register and claim
    # them. Coupons now exist only when an admin creates them
    # (api_admin_create_coupon). The two seeded codes are also stripped
    # from an existing coupons.json, so a file written by the old code
    # cannot keep honouring them.
    try:
        with open(COUPONS_FILE, "r", encoding="utf-8") as f:
            coupons = json.load(f)
    except Exception:
        return {}
    if not isinstance(coupons, dict):
        return {}
    removed = [c for c in ("ARIYAN-PRO-GLORY", "ARIYAN-WELCOME") if c in coupons]
    if removed:
        for c in removed:
            coupons.pop(c, None)
        try:
            save_coupons(coupons)
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return coupons


def save_coupons(coupons: dict):
    _write_json_private(COUPONS_FILE, coupons)


def load_notices() -> list:
    if not os.path.exists(NOTICES_FILE):
        return []
    try:
        with open(NOTICES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_notices(notices: list):
    _write_json_private(NOTICES_FILE, notices)


def _hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200000)
    return f"pbkdf2$200000${salt}${dk.hex()}"


def _verify_password(pw: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, iters_s, salt, expected = stored.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), int(iters_s))
            return hmac.compare_digest(dk.hex(), expected)
        except Exception:
            return False
    # FAIL CLOSED (audit M2, matching db.py): the old plain unsalted-
    # SHA-256 fallback was removed. A legacy unsalted row no longer
    # logs in; its owner must reset the password (admin creates a new
    # account / change-password flow). Never accept a bare hex digest
    # as a password hash again. Salted-SHA-256 legacy rows are still
    # accepted and upgraded to PBKDF2 on login (see api_login).
    if "$" in stored:
        salt, expected_hash = stored.split("$", 1)
        actual_hash = hashlib.sha256((salt + pw).encode()).hexdigest()
        return hmac.compare_digest(actual_hash, expected_hash)
    return False


def _make_session_token() -> str:
    return secrets.token_urlsafe(32)


# ==================== SESSION AUTH & RATE LIMITING ====================
# Audit C4/H4 (2026-12-08): every bot-control API now requires an
# authenticated session, and sessions actually expire server-side.
# Pattern mirrors web_server.py / db.py: Bearer token (also accepted
# from the dashboard's "session" cookie), expiry-checked on every
# call, admin role enforced where the route is admin-only.
#   * SESSION_TTL_SECONDS = 7 days — the same 7-day default
#     db.create_user_session() uses for the web server.
#   * Auth rate limiting is IN-MEMORY (this app keeps its own JSON
#     stores — users.json, not gojo.db — so there is no persistent
#     login_attempts table to reuse). Same policy shape as the web
#     server's persistent lock: 5 failed attempts = 15-minute lock
#     per IP. A restart clears it, unlike the web server's SQLite lock.
#   * Logout/invalidate deletes the token at once (api_logout).
SESSION_TTL_SECONDS = 7 * 24 * 3600
_AUTH_FAIL_WINDOW_SECONDS = 900  # 15 minutes
_AUTH_MAX_FAILS = 5
_AUTH_ATTEMPTS: Dict[str, list] = {}  # client ip -> [epoch of failed auth attempt]


def _client_ip(request) -> str:
    try:
        return str(request.remote or "unknown")
    except Exception:
        return "unknown"


def _auth_locked(client_ip: str) -> bool:
    now = time.time()
    hits = [t for t in _AUTH_ATTEMPTS.get(client_ip, []) if now - t < _AUTH_FAIL_WINDOW_SECONDS]
    _AUTH_ATTEMPTS[client_ip] = hits
    return len(hits) >= _AUTH_MAX_FAILS


def _record_auth_failure(client_ip: str) -> None:
    now = time.time()
    hits = [t for t in _AUTH_ATTEMPTS.get(client_ip, []) if now - t < _AUTH_FAIL_WINDOW_SECONDS]
    hits.append(now)
    _AUTH_ATTEMPTS[client_ip] = hits


def _clear_auth_failures(client_ip: str) -> None:
    _AUTH_ATTEMPTS.pop(client_ip, None)


def _session_token_from_request(request) -> Optional[str]:
    # Bearer token first (web_server.py pattern), dashboard cookie second.
    auth = request.headers.get("Authorization", "") if request.headers is not None else ""
    if auth:
        parts = auth.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    return request.cookies.get("session")


def _current_user(request):
    token = _session_token_from_request(request)
    if not token or token not in _sessions:
        return None
    session = _sessions[token]
    # Audit H4: the stored "created" timestamp is now actually checked.
    # Sessions without one (pre-fix) are treated as expired — fail closed.
    created = session.get("created")
    if created is None or time.time() - float(created) > SESSION_TTL_SECONDS:
        _sessions.pop(token, None)
        return None
    return session


def _invalidate_session(request) -> None:
    token = _session_token_from_request(request)
    if token:
        _sessions.pop(token, None)


def _unauthorized_response():
    return aiohttp.web.json_response(
        {"ok": False, "error": "Not authenticated"}, status=401)


def _forbidden_response():
    return aiohttp.web.json_response(
        {"ok": False, "error": "Admin privileges required"}, status=403)


def _require_user(request):
    """Return the session user, or None (caller returns 401)."""
    return _current_user(request)


def _require_admin(request):
    """Return the session user if admin, else None (caller returns 403)."""
    user = _current_user(request)
    if not user or not user.get("is_admin"):
        return None
    return user


# ==================== TEAMS STORAGE ====================
def save_team_file(clan_id: str, region: str, accounts: list, group_id: Optional[str] = None) -> str:
    gid = group_id or str(clan_id)
    path = os.path.join(TEAMS_DIR, f"group_{gid}.json")
    data = {
        "clan_id": str(clan_id),
        "region": str(region).upper(),
        "group_id": str(gid),
        "created_at": time.time(),
        "accounts": accounts,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return str(gid)


def load_all_team_files() -> list:
    teams = []
    if not os.path.exists(TEAMS_DIR):
        return teams
    for f in os.listdir(TEAMS_DIR):
        if f.startswith("group_") and f.endswith(".json"):
            try:
                with open(os.path.join(TEAMS_DIR, f), "r", encoding="utf-8") as fp:
                    d = json.load(fp)
                    accs = d.get("accounts", [])
                    if accs:
                        d["uids"] = [str(a.get("uid")) for a in accs if a.get("uid")]
                        d["account_ids"] = [str(a.get("account_id")) for a in accs if a.get("account_id")]
                        d["count"] = len(accs)
                        teams.append(d)
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return teams


# ==================== TOKEN CACHE & DEVICES (LEVEL-UP-OUT) ====================
_token_cache_memo: Dict[str, Any] = {}
_token_cache_memo_time: float = 0.0
_TOKEN_CACHE_MEMO_TTL = 30.0

def _json_serializer(obj):
    if isinstance(obj, (bytes, bytearray)):
        return {"__bytes_hex__": bytes(obj).hex()}
    raise TypeError(f"Type {type(obj)} not serializable")

def _json_deserializer(obj):
    if isinstance(obj, dict):
        if "__bytes_hex__" in obj and len(obj) == 1:
            try:
                return bytes.fromhex(obj["__bytes_hex__"])
            except Exception:
                return b""
        return {k: _json_deserializer(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_deserializer(x) for x in obj]
    return obj

def _load_token_cache() -> dict:
    global _token_cache_memo, _token_cache_memo_time
    now = time.time()
    if _token_cache_memo and (now - _token_cache_memo_time) < _TOKEN_CACHE_MEMO_TTL:
        return _token_cache_memo
    if os.path.exists(TOKEN_CACHE_FILE):
        try:
            import gojo_storage
            content = gojo_storage.read_text_file(TOKEN_CACHE_FILE).strip()
            if content:
                parsed = _json_deserializer(json.loads(content))
                if isinstance(parsed, dict):
                    _token_cache_memo = parsed
                    _token_cache_memo_time = now
                    return parsed
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return {}


def _save_token_cache(cache: dict) -> None:
    global _token_cache_memo, _token_cache_memo_time
    try:
        import gojo_storage
        gojo_storage.write_text_file(
            TOKEN_CACHE_FILE, json.dumps(cache, indent=2, default=_json_serializer))
        _token_cache_memo = cache
        _token_cache_memo_time = time.time()
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


def cache_get(uid: str) -> Optional[dict]:
    cache = _load_token_cache()
    entry = cache.get(str(uid))
    if not entry:
        return None
    ts = entry.get("cached_at") or entry.get("timestamp") or 0
    if time.time() - ts > TOKEN_CACHE_TTL:
        del cache[str(uid)]
        _save_token_cache(cache)
        return None
    if isinstance(entry.get("aes_ak"), str) and entry["aes_ak"]:
        try: entry["aes_ak"] = bytes.fromhex(entry["aes_ak"])
        except Exception: entry["aes_ak"] = AES_KEY
    if isinstance(entry.get("iv_i"), str) and entry["iv_i"]:
        try: entry["iv_i"] = bytes.fromhex(entry["iv_i"])
        except Exception: entry["iv_i"] = AES_IV
    return entry


def cache_set(uid: str, data: dict) -> None:
    cache = _load_token_cache()
    entry = dict(data)
    jitter = random.uniform(-TOKEN_CACHE_TTL * 0.20, TOKEN_CACHE_TTL * 0.20)
    now_t = time.time() + jitter
    entry["timestamp"] = now_t
    entry["cached_at"] = now_t
    cache[str(uid)] = entry
    _save_token_cache(cache)


def cache_invalidate(uid: str) -> None:
    cache = _load_token_cache()
    if str(uid) in cache:
        del cache[str(uid)]
        _save_token_cache(cache)


def _get_device_for_uid(uid: str) -> dict:
    devs = {}
    if os.path.exists(DEVICES_FILE):
        try:
            with open(DEVICES_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    devs = d
        except Exception:
            devs = {}
    k = str(uid)
    if k in devs and isinstance(devs[k], dict) and devs[k].get("unique_device_id"):
        if not devs[k].get("client_ip"):
            devs[k]["client_ip"] = random.choice([
                f"103.{random.randint(4,15)}.{random.randint(0,255)}.{random.randint(1,254)}",
                f"27.{random.randint(123,147)}.{random.randint(0,255)}.{random.randint(1,254)}",
                f"202.{random.randint(134,140)}.{random.randint(0,255)}.{random.randint(1,254)}",
            ])
        return devs[k]
    nd = {
        "unique_device_id": f"Google|{uuid.uuid4()}",
        "client_ip": random.choice([
            f"103.{random.randint(4,15)}.{random.randint(0,255)}.{random.randint(1,254)}",
            f"27.{random.randint(123,147)}.{random.randint(0,255)}.{random.randint(1,254)}",
            f"202.{random.randint(134,140)}.{random.randint(0,255)}.{random.randint(1,254)}",
            f"110.{random.randint(232,235)}.{random.randint(0,255)}.{random.randint(1,254)}",
        ]),
        "brand": "Xiaomi",
        "model": "Xiaomi POCO X3",
        "gpu_renderer": "Adreno (TM) 618",
        "system_software": "Android OS 10 / API-29 (QQ3A.200805.001/135998ea76)",
    }
    devs[k] = nd
    try:
        tmp = DEVICES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(devs, f, indent=2)
        os.replace(tmp, DEVICES_FILE)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return nd


# ==================== NETWORK & DNS HELPERS ====================
async def resolve_host_cloudflare(hostname: str) -> str:
    try:
        socket.inet_aton(hostname)
        return hostname
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    url = f"https://cloudflare-dns.com/dns-query?name={hostname}&type=A"
    headers = {"accept": "application/dns-json"}
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                answers = resp.json().get("Answer", [])
                ips = [a["data"] for a in answers if a.get("type") == 1]
                if ips:
                    return random.choice(ips)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return hostname


def optimize_tcp_socket(sock: socket.socket):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


def optimize_udp_socket(sock: socket.socket):
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


# ==================== PROTOBUF & CRYPTO PRIMITIVES ====================
def encode_varint(n: int) -> bytes:
    if n < 0:
        return b""
    res = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            res.append(b | 0x80)
        else:
            res.append(b)
            break
    return bytes(res)


def decode_varint(data: bytes, offset: int) -> Tuple[Optional[int], int]:
    result = 0
    shift = 0
    while offset < len(data):
        b = data[offset]
        offset += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, offset
        shift += 7
        if shift > 64:
            return None, offset
    return None, offset


def decode_protobuf_dict(data: bytes) -> dict:
    result: Dict[str, Any] = {}
    offset = 0
    while offset < len(data):
        tag, offset = decode_varint(data, offset)
        if tag is None:
            break
        wire_type = tag & 0x07
        field_num = str(tag >> 3)
        if wire_type == 0:
            val, offset = decode_varint(data, offset)
            result[field_num] = {"type": "int", "data": val}
        elif wire_type == 2:
            length, offset = decode_varint(data, offset)
            if length is None or offset + length > len(data):
                break
            val_bytes = data[offset:offset + length]
            offset += length
            try:
                result[field_num] = {"type": "str", "data": val_bytes.decode("utf-8")}
            except Exception:
                result[field_num] = {"type": "bytes", "data": val_bytes}
        else:
            break
    return result


def decode_protobuf_2(data: bytes) -> dict:
    try:
        from protobuf_decoder.protobuf_decoder import Parser
        parsed = Parser().parse(data)
        out = {}
        for f in parsed:
            val = getattr(f, "data", None) or getattr(f, "value", None)
            out[f.id] = {"data": val}
        return out
    except Exception:
        return {}


def create_proto(fields: Dict[Any, Any]) -> bytes:
    buf = bytearray()
    for field_num, value in fields.items():
        fn = int(field_num)
        if isinstance(value, int):
            buf.extend(encode_varint((fn << 3) | 0))
            buf.extend(encode_varint(value))
        elif isinstance(value, str):
            enc = value.encode("utf-8")
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(enc)))
            buf.extend(enc)
        elif isinstance(value, (bytes, bytearray)):
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(value)))
            buf.extend(value)
        elif isinstance(value, dict):
            sub = create_proto(value)
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(sub)))
            buf.extend(sub)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    sub = create_proto(item)
                    buf.extend(encode_varint((fn << 3) | 2))
                    buf.extend(encode_varint(len(sub)))
                    buf.extend(sub)
    return bytes(buf)


async def aes_encrypt(payload: bytes, key: Any, iv: Any) -> bytes:
    if isinstance(key, str):
        try: key = bytes.fromhex(key)
        except Exception: key = AES_KEY
    elif isinstance(key, dict) and "__bytes_hex__" in key:
        try: key = bytes.fromhex(key["__bytes_hex__"])
        except Exception: key = AES_KEY
    elif not isinstance(key, (bytes, bytearray)) or len(key) != 16:
        key = AES_KEY
    if isinstance(iv, str):
        try: iv = bytes.fromhex(iv)
        except Exception: iv = AES_IV
    elif isinstance(iv, dict) and "__bytes_hex__" in iv:
        try: iv = bytes.fromhex(iv["__bytes_hex__"])
        except Exception: iv = AES_IV
    elif not isinstance(iv, (bytes, bytearray)) or len(iv) != 16:
        iv = AES_IV
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return cipher.encrypt(pad(payload, AES.block_size))


def encrypt_aes(hex_data: str) -> str:
    cipher = AES.new(AES_KEY, AES.MODE_CBC, AES_IV)
    return cipher.encrypt(pad(bytes.fromhex(hex_data), AES.block_size)).hex()


def create_packet(Pk: str, N: str, K: bytes, V: bytes) -> bytes:
    A = encrypt_aes(Pk)
    O = len(A) // 2
    H = hex(O)[2:]
    H = H if len(H) > 1 else "0" + H
    data = N + "0" * (8 - len(H)) + H + A
    return bytes.fromhex(data)


async def build_tcp_startup_packet(account_id, token, server_time, key, iv, region="BD", typ="OnLine") -> str:
    uid_hex = f"{int(account_id):016x}"
    ts_hex = f"{int(server_time):08x}"
    enc = (await aes_encrypt(token.encode(), key, iv)).hex()
    enc_len = f"{len(enc)//2:08x}"
    reg = str(region).upper() if region else "BD"
    if typ == "OnLine":
        pfx = "7219" if reg in ("BD", "ID") else ("7214" if reg == "IND" else "7215")
        return f"{pfx}{uid_hex}{ts_hex}00000000{enc_len}{enc}"
    pfx = "9219" if reg in ("BD", "ID") else ("9214" if reg == "IND" else "9215")
    return f"{pfx}{uid_hex}{ts_hex}{enc_len}{enc}"


async def send_keep_alive(region="BD") -> bytes:
    try:
        reg = str(region).upper() if region else "BD"
        return bytes.fromhex("0219" if reg in ("BD", "ID") else ("0214" if reg == "IND" else "0215"))
    except Exception:
        return bytes.fromhex("0219")


# ==================== ARIYAN BR RANK SQUAD PACKETS ====================
_BRR_14_1 = "08FBA33B0522052002041B0222220007000C00010004000547E265AE1080779546762514110104076fa2e8770e748c3f6a68ed75000000ff08080500cacfa16d"
_BRR_14_3 = "0107090a0b120f19202729"
_BRR_14_7 = "1002"
_BRR_14_11 = "0362625351"


def _ARIYAN_br_prefix(region="BD") -> str:
    reg = str(region or "BD").upper()
    if reg == "IND":
        return "0514"
    if reg == "BD":
        return "0519"
    return "0515"


def ARIYAN_create_team(key: bytes, iv: bytes, game_version="1.132.21", region="BD") -> bytes:
    """Create a BR Ranked squad room."""
    reg = str(region or "BD").upper()
    fields = {
        1: 1,
        2: {
            2: bytes.fromhex("01"), 3: 1, 4: 3, 5: "en",
            8: [{1: "IDC2", 3: reg}, {1: "IDC3", 3: reg}, {1: "IDC1", 3: reg}],
            9: 2,
            10: bytes.fromhex("01090a0b1219202729"),
            11: 1, 13: 1,
            14: {
                1: _BRR_14_1,
                2: 181,
                3: bytes.fromhex(_BRR_14_3),
                4: "vYY]", 6: 12,
                7: bytes.fromhex(_BRR_14_7),
                8: str(game_version or "1.132.21"), 9: 6, 10: 1,
                11: b"\x03" + _BRR_14_11.encode(),
            },
            19: 329, 21: bytes.fromhex("374f521955"),
            24: [{1: 3, 2: 394}, {1: 4, 2: 391}, {1: 5, 2: 192},
                 {1: 29, 2: 204}, {1: 22, 2: 120}, {1: 14, 2: 175}, {1: 21}],
        }
    }
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def ARIYAN_join_match(account_id: int, group_id: str, key: bytes, iv: bytes, region="BD", game_version="1.132.21") -> bytes:
    """BR Ranked - join match room packet."""
    reg = str(region or "BD").upper()
    fields = {
        1: 4,
        2: {
            1: int(account_id), 3: int(account_id),
            4: bytes.fromhex("0107090a0b120f19202729"), 8: 1,
            9: {
                1: _BRR_14_1,
                2: 235, 3: {14: 80, 11: 86}, 4: "{Y\\R", 6: 13, 7: {2: 4},
                8: str(game_version), 9: 2, 10: 1, 11: "0362625351"
            },
            10: str(group_id), 11: {1: "IDC3", 2: 107, 3: reg},
            13: "en", 16: "374f5219", 20: {1: 21}, 23: "a_6534489873065906362",
            24: "https://dl-sg-production.freefiremobile.com/", 27: {1: 2, 2: 4}
        }
    }
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def ARIYAN_start_match(account_id: int, key: bytes, iv: bytes, region="BD") -> bytes:
    """BR Ranked - leader starts matchmaking."""
    reg = str(region or "BD").upper()
    fields = {1: 9, 2: {1: int(account_id), 7: {1: "IDC3", 2: 410, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def ARIYAN_get_team(account_id: int, key: bytes, iv: bytes) -> bytes:
    """BR Ranked - refresh squad state."""
    return create_packet(create_proto({1: 72, 2: {1: int(account_id)}}).hex(), "0515", key, iv)


def invite_player_in_team(target_uid: int, key: bytes, iv: bytes, region="BD") -> bytes:
    reg = str(region or "BD").upper()
    fields = {1: 2, 2: {1: int(target_uid), 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def accept_team_invite(target_uid: int, group_id: str, key: bytes, iv: bytes, region="BD") -> bytes:
    reg = str(region or "BD").upper()
    fields = {1: 3, 2: {1: int(target_uid), 2: str(group_id), 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def ready_for_game(uid: int, key: bytes, iv: bytes, region="BD") -> bytes:
    reg = str(region or "BD").upper()
    fields = {1: 5, 2: {1: int(uid), 2: 1, 3: {1: "IDC1", 2: 500, 3: reg}}}
    return create_packet(create_proto(fields).hex(), _ARIYAN_br_prefix(reg), key, iv)


def team_fresh(account_id: int, key: bytes, iv: bytes) -> bytes:
    fields = {1: 17, 2: {1: int(account_id)}}
    return create_packet(create_proto(fields).hex(), "0515", key, iv)


def start_match_team(account_id: int, key: bytes, iv: bytes, region="BD") -> bytes:
    return ARIYAN_start_match(account_id, key, iv, region)


# ==================== BATTLE ROYALE START PACKET ====================
BR_HEX = (
    "080112ac0d0a0101100f3a0a0a04494443311a0242443a0a0a04494443321a0242443a0a0a04494443331a024244"
    "40064a0901090a0b1219202729580162bd0c0a800130384642413333423433323244433232303230333230303132"
    "32323130303031303038453030303330303841303032344235383634394234313330324437423434363736323531"
    "34303030313034303765306130643834383065373438633366366161303439643430303030303066663038306130"
    "353031636163666131366410c6011ab9037e585c541303054d51000b5c545102560057050309525a085207085303"
    "0057550101545600000b051204014f7d5c4045491a051d04191009034c01567c77025a6842627e7a63494477675b"
    "79770e7708647b007c7c081302447b5d635174567c4f7f677f76565074744c5a7b515c5a5b515063450812535f5d"
    "4c1e63791d754541044c646a6640014346504b594564134b7849470b6c7e7d5b466a1e46090d1104024908595078"
    "5761007e7e45067e410f5e0066567e427f520502734b000c130a494502601c5362621e6a0b71426f5a405343795a"
    "49197b1a5a4840790c13034c197349517642174051597f5c6f4342435e5a030008644a05435c790e1b084c606973"
    "791e40646217505d687b484c7f707a185269057943400005081302004d0700640a007370405d714943584261057a"
    "6655016c70797c6a7f7c0c16034f701a015563610475431b015e0558670553401a5a037413771b66000f16054956"
    "4a7f50477b697304606c0541696876046346561e464a047f74750c1300054d447705135059437e5579435e65674a"
    "434500074a7b0240597c4f700d12054e5a4746597b5e5f5b704250405c1e64745041537b61451a08616a44052204"
    "7b5f5d5d300c3a1a1101404b4202020201041511647b7163746e7c5b57725d5550534207312e3133322e39480650"
    "015ab1050362625351"
)


async def start_game_battle_royale(region: str, client_version: str, writer: asyncio.StreamWriter, key: bytes, iv: bytes):
    if ARIYANFF_pb2 is None:
        raise RuntimeError("ARIYANFF_pb2 is missing: restore the original ARIYANFF_pb2.py to enable parallel BR matchmaking.")
    packet = bytes.fromhex(BR_HEX)
    try:
        proto = ARIYANFF_pb2.StartMatch()
        proto.ParseFromString(packet)
        if hasattr(proto, "main") and hasattr(proto.main, "region_list") and len(proto.main.region_list) > 0:
            proto.main.region_list[0].region = region
            if len(proto.main.region_list) > 1:
                proto.main.region_list[1].region = region
        if hasattr(proto, "main") and hasattr(proto.main, "client_version"):
            proto.main.client_version.remote_version = client_version
        packet = proto.SerializeToString()
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

    enc = (await aes_encrypt(packet, key, iv)).hex()
    plen = len(enc) // 2
    hl = hex(plen)[2:]
    hl = hl if len(hl) > 1 else "0" + hl
    reg = str(region or "BD").upper()
    pfx = "0319" if reg == "BD" else ("0314" if reg == "IND" else "0315")
    final = bytes.fromhex(pfx + "0" * (8 - len(hl)) + hl + enc)
    writer.write(final)
    await writer.drain()
    bot_state.log(f"⚔️ BR Search Sent ({plen}B | Region: {reg})", "info")


# ==================== CLAN / GUILD JOIN ====================
def _create_clan_payload(clan_id: str) -> Optional[bytes]:
    try:
        raw = encode_varint(0x08) + encode_varint(int(clan_id))
        return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(raw, AES.block_size))
    except Exception:
        return None


async def join_clan(jwt_token: str, clan_id: str) -> Tuple[bool, str]:
    try:
        payload = _create_clan_payload(clan_id)
        if not payload:
            return False, "Payload construction failed"
        url = _endpoints.CLIENTBP_BASE + "/RequestJoinClan"
        hdrs = {
            "Expect": "100-continue",
            "Authorization": f"Bearer {jwt_token}",
            "X-Unity-Version": "2018.4.12f1",
            "X-GA": "v1 1",
            "ReleaseVersion": "OB55",
            "Content-Type": "application/octet-stream",
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F)",
            "Connection": "Keep-Alive",
        }
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            async with session.post(url, headers=hdrs, data=payload) as resp:
                if resp.status == 200:
                    bot_state.log(f"🏰 Clan Join Request Sent for Guild {clan_id}", "success")
                    return True, ""
                text = await resp.text()
                return False, text[:100]
    except Exception as e:
        return False, str(e)


# ==================== UDP MATCH RUNNER (BATTLE ROYALE) ====================
async def uleb_encode(n: int) -> bytes:
    res = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            res.append(b | 0x80)
        else:
            res.append(b)
            break
    return bytes(res)


async def zigzag_encode_signed(n: int) -> bytes:
    val = (n << 1) ^ (n >> 31)
    return await uleb_encode(val & 0xFFFFFFFF)


async def has_ssan_zig(n: int) -> bytes:
    return await uleb_encode(n)


async def tea_enc(v0: int, v1: int, k0: int, k1: int, k2: int, k3: int) -> Tuple[int, int]:
    delta = 0x9E3779B9
    s = 0
    MASK = 0xFFFFFFFF
    for _ in range(32):
        s = (s + delta) & MASK
        v0 = (v0 + ((((v1 << 4) & MASK) + k0) ^ ((v1 + s) & MASK) ^ (((v1 >> 5) & MASK) + k1))) & MASK
        v1 = (v1 + ((((v0 << 4) & MASK) + k2) ^ ((v0 + s) & MASK) ^ (((v0 >> 5) & MASK) + k3))) & MASK
    return v0, v1


async def tea_cbc_encrypt(padded: bytes, key_bytes: bytes) -> bytes:
    k = struct.unpack(">4I", key_bytes[:16])
    blocks = [padded[i:i + 8] for i in range(0, len(padded), 8)]
    out = bytearray()
    iv0 = iv1 = 0
    for blk in blocks:
        v0, v1 = struct.unpack(">2I", blk)
        v0 ^= iv0
        v1 ^= iv1
        ev0, ev1 = await tea_enc(v0, v1, *k)
        out += struct.pack(">2I", ev0, ev1)
        iv0, iv1 = ev0, ev1
    return bytes(out)


async def crc7_buff(crc: int, buf: bytes) -> int:
    for b in buf:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0x8C
            else:
                crc >>= 1
    return crc & 0x7F


async def sv_frame(msg_key: int, layout: list, so: int, cmd: int, oid: Optional[int], flags: int,
                   content: bytes, key: bytes, encrypted: bool = True) -> bytes:
    hdr = bytearray([msg_key, 0, cmd & 0xFF, (cmd >> 8) & 0xFF])
    if oid is not None:
        hdr.append(oid & 0xFF)
    hdr.append(flags & 0xFF)
    tot = len(content)
    hdr.extend([tot & 0xFF, (tot >> 8) & 0xFF])
    raw = bytes(hdr) + content
    pad_len = (8 - (len(raw) % 8)) % 8
    padded = raw + bytes([pad_len] * pad_len) if pad_len else raw
    body = await tea_cbc_encrypt(padded, key) if encrypted else padded
    pkt = bytearray([0x5A, 0, len(body) & 0xFF, (len(body) >> 8) & 0xFF]) + body
    pkt[1] = await crc7_buff(0, pkt[2:])
    return bytes(pkt)


async def build_hello_packet(text: str, key: bytes, match_code: Any) -> str:
    content = text.encode("utf-8")
    pkt = await sv_frame(0x5B, [1, 2], 0, 1, 0, 0, content, key, encrypted=True)
    return pkt.hex()


async def build_match_startup_packets(token: str, udp_key: str, match_code: Any, account_id: Any,
                                      block_val: Any, server_ip="", region="BD",
                                      client_version="1.132.21", access_token="") -> Tuple[str, str]:
    token = token.strip()
    key_bytes = bytes.fromhex(udp_key)
    code_digits = [int(ch) for ch in str(match_code).strip() if ch.isdigit()] or [3, 0, 1, 4, 2]
    thunder_jwt = token[:660] if len(token) > 660 else token
    sharma_jwt = token[660:] if len(token) > 660 else ""
    eth = thunder_jwt.encode() if isinstance(thunder_jwt, str) else thunder_jwt
    esh = sharma_jwt.encode() if isinstance(sharma_jwt, str) else sharma_jwt
    garena420 = await has_ssan_zig(len(eth)) + eth

    reg = str(region or "BD").upper()
    csoversea_block = bytes.fromhex(
        "ca0163736f7665727365612e7374726f6e67686f6c642e66726565666972656d6f62696c652e636f6d"
        "3b302e302e302e303b33342e3132362e37362e34353b33342e38372e3137372e31343b33342e38372e"
        "3137302e3233303b33352e3138352e3138332e35370000000000000100000000000000000000000001"
        "0000ae0600000100000000030200e4fbd3e4b0bea5df110200"
    )
    mid = bytes.fromhex("0000000001000102030101") + await has_ssan_zig(len(reg)) + reg.encode()
    mid += bytes.fromhex("0001030001000004")
    mid += await has_ssan_zig(len(client_version)) + client_version.encode()
    mid += await has_ssan_zig(len("2019121229")) + b"2019121229"
    mid += csoversea_block
    clean_ip = server_ip.split(":")[0] if server_ip else "0.0.0.0"
    mid += await has_ssan_zig(len(clean_ip)) + clean_ip.encode()
    if access_token:
        ca = access_token.strip()
        mid += await has_ssan_zig(len(ca)) + ca.encode()
    mid += await has_ssan_zig(len(esh)) + esh

    acc_int = int(account_id) if str(account_id).isdigit() else 0
    blk_int = int(block_val) if str(block_val).isdigit() else 0
    tg = (
        await uleb_encode(acc_int) + await uleb_encode(blk_int) +
        await uleb_encode(1) + await uleb_encode(BR_MODE_ID) +
        await uleb_encode(blk_int) + await uleb_encode(BR_MAP_ID) + mid
    )

    process = await sv_frame(0x5E, code_digits, 2, 447, 0, 1, garena420, key_bytes)
    loading = await sv_frame(0x5A, code_digits, 2, 448, 1, 1, tg, key_bytes)
    return process.hex(), loading.hex()


async def play_game(*args, **kwargs):
    return await br_engine.play_game(*args, **kwargs)


# ==================== AUTHENTICATION & LOGIN WORKFLOW (LEVEL-UP-OUT) ====================
_VER_CACHE: Optional[Tuple[str, str, str]] = None
_VER_CACHE_TIME: float = 0.0

async def _get_version_config_cached() -> Tuple[str, str, str]:
    global _VER_CACHE, _VER_CACHE_TIME
    if _VER_CACHE and (time.time() - _VER_CACHE_TIME) < 7200.0:
        return _VER_CACHE
    try:
        # Audit B: game traffic goes direct (see equip.py).
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as cli:
            r = await cli.get(
                _endpoints.VERSION_URL
                + "?version=1.132.21&lang=hi&device=android&channel=android"
                "&appstore=googleplay&region=BD&whitelist_version=1.3.0&whitelist_sp_version=1.0.0"
            )
            if r.status_code == 200:
                d = r.json()
                rel = d.get("latest_release_version") or "OB55"
                cv = d.get("remote_version") or "1.132.21"
                su = d.get("server_url") or _endpoints.LOGINBP_BASE_SLASH
                _VER_CACHE = (rel, cv, su)
                _VER_CACHE_TIME = time.time()
                return _VER_CACHE
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    if _VER_CACHE is not None:
        # Audit B: the fetch failed (or the server did not answer 200),
        # but a previous live read exists. Return those real server
        # values — stale, but read from the server — instead of the
        # hardcoded guesses below. Only a process that never read the
        # version config gets the defaults.
        logger.debug("version config fetch failed; reusing last live values")
        return _VER_CACHE
    return ("OB55", "1.132.21", _endpoints.LOGINBP_BASE_SLASH)


def _extract_raw_key_iv(resp_bytes: bytes, offset: int = 0) -> Tuple[bytes, bytes]:
    try:
        buf = resp_bytes[offset:]
        pos = 0
        raw_fields = {}
        while pos < len(buf):
            tag, pos = decode_varint(buf, pos)
            if tag is None:
                break
            fn, wt = tag >> 3, tag & 7
            if wt == 0:
                _, pos = decode_varint(buf, pos)
            elif wt == 2:
                ln, pos = decode_varint(buf, pos)
                if ln is None or pos + ln > len(buf):
                    break
                raw_fields[fn] = buf[pos:pos + ln]
                pos += ln
            elif wt == 1:
                pos += 8
            elif wt == 5:
                pos += 4
            else:
                break
        for kf, vf in ((22, 23), (24, 25), (6, 7)):
            k = raw_fields.get(kf)
            v = raw_fields.get(vf)
            if isinstance(k, (bytes, bytearray)) and len(k) == 16 and isinstance(v, (bytes, bytearray)) and len(v) == 16:
                return bytes(k), bytes(v)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return AES_KEY, AES_IV


def _mini_random_ip(region: str = "BD") -> str:
    if str(region).upper() in ("IND", "IN"):
        a, b = random.choice([(27, 56), (27, 61), (49, 36), (106, 200), (157, 48), (223, 178)])
    else:
        a, b = random.choice([(42, 0), (59, 152), (103, 108), (103, 230), (118, 179), (27, 147)])
    return f"{a}.{b}.{random.randint(1, 254)}.{random.randint(2, 253)}"


async def get_server_time_async() -> Tuple[int, str]:
    try:
        async with httpx.AsyncClient(timeout=3.0) as cli:
            r = await cli.head("https://www.google.com")
            sd = r.headers.get("Date")
            if sd:
                dt = datetime.strptime(sd, "%a, %d %b %Y %H:%M:%S GMT")
                return int(dt.replace(tzinfo=timezone.utc).timestamp()), dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return int(time.time()), time.strftime("%Y-%m-%d %H:%M:%S")


async def get_payload(access_token: str, open_id: str, platform: Any, version: str,
                      lang_code="en", region="BD", uid_hint: Optional[str] = None) -> Tuple[bytes, bytes]:
    _, server_time_str = await get_server_time_async()
    reg = str(region or "BD").upper()
    dev = _get_device_for_uid(str(uid_hint or open_id))
    rand_ip = dev.get("client_ip") or _mini_random_ip(reg)
    rand_ad_id = dev.get("unique_device_id") or f"Google|{uuid.uuid4()}"
    ARIYAN_A9X: Dict[int, Any] = {}

    if reg in ("IND", "IN"):
        ARIYAN_A9X[3] = server_time_str
        ARIYAN_A9X[4] = "free fire"
        ARIYAN_A9X[5] = 1
        ARIYAN_A9X[7] = "1.134.14"
        ARIYAN_A9X[8] = "Android OS 14 / API-34 (UP1A.231005.007/E156BXXS6AYD4)"
        ARIYAN_A9X[9] = "Handheld"
        ARIYAN_A9X[10] = "airtel"
        ARIYAN_A9X[11] = "CarrierDataNetwork"
        ARIYAN_A9X[12] = 2340
        ARIYAN_A9X[13] = 1080
        ARIYAN_A9X[14] = "295"
        ARIYAN_A9X[15] = "ARM64 FP ASIMD AES | 2200 | 8"
        ARIYAN_A9X[16] = 5586
        ARIYAN_A9X[17] = "Mali-G57 MC2"
        ARIYAN_A9X[18] = "OpenGL ES 3.2 v1.r38p1"
        ARIYAN_A9X[19] = rand_ad_id
        ARIYAN_A9X[20] = rand_ip
        ARIYAN_A9X[21] = "en"
        ARIYAN_A9X[22] = str(open_id)
        ARIYAN_A9X[23] = "4"
        ARIYAN_A9X[24] = "Handheld"
        ARIYAN_A9X[25] = "samsung SM-A155F"
        ARIYAN_A9X[26] = "IND"
        ARIYAN_A9X[29] = str(access_token)
        ARIYAN_A9X[30] = 1
        ARIYAN_A9X[41] = "airtel"
        ARIYAN_A9X[42] = "4G"
        ARIYAN_A9X[57] = "7428b253defc164018c604a1ebbfebdf"
        ARIYAN_A9X[60] = 108009
        ARIYAN_A9X[61] = 3859
        ARIYAN_A9X[62] = 5023
        ARIYAN_A9X[64] = 3987
        ARIYAN_A9X[65] = 108009
        ARIYAN_A9X[66] = 3987
        ARIYAN_A9X[67] = 108009
        ARIYAN_A9X[70] = 4
        ARIYAN_A9X[73] = 3
        ARIYAN_A9X[74] = "/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/lib/arm64"
        ARIYAN_A9X[76] = 3
        ARIYAN_A9X[77] = "dd9d4c174e0472d34b7fd34bd5924bc9|/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/base.apk"
        ARIYAN_A9X[78] = 3
        ARIYAN_A9X[79] = 2
        ARIYAN_A9X[81] = "64"
        ARIYAN_A9X[83] = "2019121269"
        ARIYAN_A9X[85] = 3
        ARIYAN_A9X[86] = "OpenGLES2"
        ARIYAN_A9X[87] = 8191
        ARIYAN_A9X[88] = 4
        ARIYAN_A9X[90] = "Coimbatore"
        ARIYAN_A9X[91] = "TN"
        ARIYAN_A9X[92] = 9570
        ARIYAN_A9X[93] = "android"
        ARIYAN_A9X[94] = "KqsHT54jON6bxITmlrRyOrXWBqKqZ4BoqPzT/mhtriAfRt2dt7gC8pnAJfj11alcEUA5sD8BshSYQhxXT9RFmU6YzcI1FKK4MwxJcF4+kvelPD1H"
        ARIYAN_A9X[95] = 111207
        ARIYAN_A9X[96] = '{"cur_rate":null,"support_etc2":false}'
        ARIYAN_A9X[97] = 1
        ARIYAN_A9X[99] = "4"
        ARIYAN_A9X[100] = "4"
        ARIYAN_A9X[104] = 11921
        ARIYAN_A9X[105] = 1
        ARIYAN_A9X[106] = "https://dl-tata.freefireind.in/live/ABHotUpdates/|https://core-tata.freefireind.in/live/ABHotUpdates/|dff941d41e6e3a9e76f05ed71fdc8d87"
        ARIYAN_A9X[107] = "1.6168622e0868ddbd"
    else:
        ARIYAN_A9X[3] = server_time_str
        ARIYAN_A9X[4] = "free fire"
        ARIYAN_A9X[5] = 1
        ARIYAN_A9X[7] = "1.132.21"
        ARIYAN_A9X[8] = "Android OS 15 / API-35 (HONORLGN-L42/9.0.0.226C636E10R2P2)"
        ARIYAN_A9X[9] = "Handheld"
        ARIYAN_A9X[10] = "airtel"
        ARIYAN_A9X[11] = "CarrierDataNetwork"
        ARIYAN_A9X[12] = 1610
        ARIYAN_A9X[13] = 720
        ARIYAN_A9X[14] = "272"
        ARIYAN_A9X[15] = "ARM64 FP ASIMD AES | 5606 | 8"
        ARIYAN_A9X[16] = 7659
        ARIYAN_A9X[17] = "Adreno (TM) 610"
        ARIYAN_A9X[18] = "OpenGL ES 3.2 V@0615.98 (GIT@0c393b63cf, I94e2bd5684, 1746191168) (Date:05/02/25)"
        ARIYAN_A9X[19] = rand_ad_id
        ARIYAN_A9X[20] = rand_ip
        ARIYAN_A9X[21] = "en"
        ARIYAN_A9X[22] = str(open_id)
        ARIYAN_A9X[23] = "8"
        ARIYAN_A9X[24] = "Handheld"
        ARIYAN_A9X[25] = "HONOR LGN-LX2"
        ARIYAN_A9X[26] = reg
        ARIYAN_A9X[29] = str(access_token)
        ARIYAN_A9X[30] = 1
        ARIYAN_A9X[41] = "airtel"
        ARIYAN_A9X[42] = "2G"
        ARIYAN_A9X[57] = "7428b253defc164018c604a1ebbfebdf"
        ARIYAN_A9X[60] = 105308
        ARIYAN_A9X[61] = 77339
        ARIYAN_A9X[62] = 2425
        ARIYAN_A9X[64] = 77467
        ARIYAN_A9X[65] = 105308
        ARIYAN_A9X[66] = 77467
        ARIYAN_A9X[67] = 105308
        ARIYAN_A9X[73] = 2
        ARIYAN_A9X[74] = "/data/app/~~vedwAbbHwtiShSYZg7WYSg==/com.dts.freefireth-wUl0d9zHDdl9ByuesHW2xQ==/lib/arm64"
        ARIYAN_A9X[76] = 1
        ARIYAN_A9X[77] = "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~vedwAbbHwtiShSYZg7WYSg==/com.dts.freefireth-wUl0d9zHDdl9ByuesHW2xQ==/base.apk"
        ARIYAN_A9X[78] = 3
        ARIYAN_A9X[79] = 2
        ARIYAN_A9X[81] = "64"
        ARIYAN_A9X[83] = "2019121229"
        ARIYAN_A9X[85] = 3
        ARIYAN_A9X[86] = "OpenGLES2"
        ARIYAN_A9X[87] = 4095
        ARIYAN_A9X[88] = 8
        ARIYAN_A9X[90] = "Dhaka"
        ARIYAN_A9X[91] = "C"
        ARIYAN_A9X[92] = 8275
        ARIYAN_A9X[93] = "android"
        ARIYAN_A9X[94] = "KqsHTykz1XBsfccARJSxYfdKw6dK6AInm/WiC1b9HlKGY07MKTY1Ox4IlqPSh0HL7zhh8rOXQaA5iQO8RQnaFYqWqVMogItwQCHAtpYtwIyhWJzQ"
        ARIYAN_A9X[95] = 111207
        ARIYAN_A9X[96] = '{"cur_rate":[60,90,120],"support_etc2":false}'
        ARIYAN_A9X[97] = 1
        ARIYAN_A9X[99] = "4"
        ARIYAN_A9X[100] = "4"
        ARIYAN_A9X[102] = bytes.fromhex("4a00124f025c0f0231")
        ARIYAN_A9X[103] = 1
        ARIYAN_A9X[104] = 44246
        ARIYAN_A9X[105] = 1
        ARIYAN_A9X[106] = "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|ac2c27398b1d5d95a4b6b6e04fa94066"
        ARIYAN_A9X[107] = "1.7808b26c4b1c200c"

    enc_payload = bytes.fromhex(encrypt_aes(create_proto(ARIYAN_A9X).hex()))
    return enc_payload, enc_payload


async def gl_major_login(payload: bytes, login_url: str, release_version: str) -> Optional[Any]:
    url = f"{login_url.rstrip('/')}/MajorLogin"
    _host = login_url.replace("https://", "").replace("http://", "").split("/")[0] or os.environ.get("FF_LOGINBP_HOST", _endpoints.LOGINBP_HOST)
    hdrs = {
        "Host": _host,
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": "Bearer ",
        "Content-Type": "application/x-www-form-urlencoded",
        "ReleaseVersion": release_version,
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "X-Unity-Version": "2018.4.12f1",
    }
    _BAN_STATUS = {2, 3, 8, 9, 10, 14, 15}
    _BAN_WORDS = ("protection bypass", "ban", "suspend", "frozen", "freeze", "terminated", "block", "disabled", "restricted")
    try:
        ssl_ctx = ssl.create_default_context()
        pass  # TLS verification on: default SSL context
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as s:
            async with s.post(url, headers=hdrs, data=payload, ssl=ssl_ctx) as r:
                if r.status != 200:
                    return None
                resp_bytes = await r.read()
                low_raw = resp_bytes.decode("latin1", errors="ignore").lower()
                if any(w in low_raw for w in ("protection bypass", "suspended", "account banned")):
                    return "BANNED"
                best = None
                best_score = -1
                best_off = 0
                for off in [0, 64, 48, 32, 80, 16, 128, 8, 96, 60, 56, 40, 24, 20]:
                    if off >= len(resp_bytes):
                        continue
                    cb = resp_bytes[off:]
                    cand = decode_protobuf_dict(cb)
                    if not cand:
                        continue
                    keys = set(cand.keys())
                    has_jwt = ("8" in keys) or (8 in keys)
                    has_url = ("10" in keys) or (10 in keys)
                    if not has_jwt:
                        st = cand.get("2", {}).get("data") if isinstance(cand.get("2"), dict) else cand.get("2")
                        msg = cand.get("5", {}).get("data") if isinstance(cand.get("5"), dict) else cand.get("5")
                        if st in _BAN_STATUS or (msg and any(w in str(msg).lower() for w in _BAN_WORDS)):
                            return "BANNED"
                    score = len(cand) + (100 if has_jwt else 0) + (50 if has_url else 0)
                    if score > best_score:
                        best = cand
                        best_score = score
                        best_off = off
                    if has_jwt and has_url:
                        break
                if best:
                    ak, iv = _extract_raw_key_iv(resp_bytes, best_off)
                    best["__AES_AK__"] = ak
                    best["__IV_I__"] = iv
                return best
    except Exception:
        return None


async def gl_get_login_data(payload: bytes, jwt_token: str, server_url: str, release_version: str) -> Optional[dict]:
    _base = (server_url or _endpoints.CLIENTBP_BASE).rstrip("/")
    url = f"{_base}/GetLoginData"
    _host = _base.replace("https://", "").replace("http://", "").split("/")[0] or os.environ.get("FF_CLIENTBP_HOST", _endpoints.CLIENTBP_HOST)
    hdrs = {
        "Host": _host,
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": f"Bearer {jwt_token}",
        "Content-Type": "application/x-www-form-urlencoded",
        "ReleaseVersion": release_version,
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "X-Unity-Version": "2018.4.12f1",
    }
    try:
        ssl_ctx = ssl.create_default_context()
        pass  # TLS verification on: default SSL context
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(url, headers=hdrs, data=payload, ssl=ssl_ctx) as r:
                if r.status != 200:
                    return None
                content = await r.read()
                for off in [0, 64, 48, 32, 80, 16, 128, 8]:
                    if off >= len(content):
                        continue
                    cand = decode_protobuf_dict(content[off:])
                    if cand and len(cand) >= 3:
                        return cand
        return None
    except Exception:
        return None


async def process_account_uid_pass(uid: str, password: str, region_override: Optional[str] = None) -> Optional[Any]:
    cached = cache_get(str(uid))
    if cached:
        return cached

    region = (region_override or "BD").upper()

    # Fast-path: Check accounts.json for freshly generated account token
    if os.path.exists(ACCOUNTS_FILE):
        try:
            # Audit A12 (2026-12-09): accounts.json is written encrypted
            # via gojo_storage — read it through the same module (legacy
            # plaintext files still load). A raw json.load failed on
            # encrypted files and silently skipped saved sessions.
            import gojo_storage
            acc_list = gojo_storage.load_json_file(ACCOUNTS_FILE, default=[])
            if isinstance(acc_list, list):
                for acc in acc_list:
                    if str(acc.get("uid")) == str(uid) and acc.get("jwt_token"):
                        ak = acc.get("aes_ak")
                        if isinstance(ak, str) and ak:
                            try: ak = bytes.fromhex(ak)
                            except Exception: ak = AES_KEY
                        elif not isinstance(ak, (bytes, bytearray)):
                            ak = AES_KEY
                        iv = acc.get("iv_i")
                        if isinstance(iv, str) and iv:
                            try: iv = bytes.fromhex(iv)
                            except Exception: iv = AES_IV
                        elif not isinstance(iv, (bytes, bytearray)):
                            iv = AES_IV
                        account_data = {
                            "uid": str(uid),
                            "password": password or str(acc.get("password")),
                            "account_id": str(acc.get("account_id") or uid),
                            "nickname": acc.get("name") or f"Goodx_{str(uid)[-4:]}",
                            "region": (region_override or acc.get("region") or region).upper(),
                            "level": int(acc.get("level", 2) or 2),
                            "exp": int(acc.get("exp", 48) or 48),
                            "likes": int(acc.get("likes", 0) or 0),
                            "token": acc["jwt_token"],
                            "server_url": acc.get("server_url") or _endpoints.CLIENTBP_BASE,
                            "functional_addrs": acc.get("functional_addrs") or _endpoints.FUNCTIONAL_ADDRS,
                            "informational_addrs": acc.get("informational_addrs") or _endpoints.INFORMATIONAL_ADDRS,
                            "access_token": acc.get("access_token", ""),
                            "aes_ak": ak,
                            "iv_i": iv,
                            "server_time": int(acc.get("server_time") or time.time()),
                        }
                        cache_set(str(uid), account_data)
                        return account_data
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

    release_v, app_version, login_url = await _get_version_config_cached()
    _BAN_CODES = {1013, 1014, 1015, 10013, 10014, 10015, 4026531857}
    _BAN_WORDS = ("ban", "suspend", "frozen", "freeze", "terminated", "blocked", "disabled", "restricted")

    try:
        # 1. Grant Token (LEVEL-UP-OUT path with ban check)
        access_token = open_id = None
        platform = 4
        async with httpx.AsyncClient(timeout=10.0) as cli:
            hdrs_grant = {
                "Host": _endpoints.GARENA_OAUTH_HOST,
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B Build/SP1A.210812.016)",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "close",
            }
            grant_data = {
                "uid": str(uid),
                "password": password,
                "response_type": "token",
                "client_type": "2",
                "client_secret": HEX_KEY,
                "client_id": "100067",
            }
            for attempt in range(4):
                resp = await cli.post(_endpoints.GARENA_OAUTH_BASE + "/oauth/guest/token/grant", headers=hdrs_grant, data=grant_data)
                if resp.status_code == 403:
                    return "BANNED"
                if resp.status_code == 200:
                    rj = resp.json()
                    open_id = rj.get("open_id")
                    access_token = rj.get("access_token")
                    platform = rj.get("platform", 4)
                    if open_id and access_token:
                        break
                    ec = rj.get("error_code") or rj.get("code") or rj.get("errno")
                    em = str(rj.get("error_message") or rj.get("msg") or "").lower()
                    if (ec in _BAN_CODES) or any(w in em for w in _BAN_WORDS):
                        return "BANNED"
                if resp.status_code == 429:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                await asyncio.sleep(0.4)

            if not (open_id and access_token):
                return None

            # 2. main3.py MajorLogin & GetLoginData Payloads
            major_payload, login_payload = await get_payload(
                access_token, open_id, platform, app_version, region=region, uid_hint=str(uid)
            )
            res_json = await gl_major_login(major_payload, login_url, release_v)
            if res_json == "BANNED":
                return "BANNED"
            if not res_json:
                return None

            def _gd(rj, k):
                v = rj.get(str(k))
                if isinstance(v, dict) and "data" in v:
                    return v["data"]
                if k in rj and not isinstance(rj[k], dict):
                    return rj[k]
                return None

            jwt_token = _gd(res_json, 8)
            server_url_raw = _gd(res_json, 10) or _endpoints.CLIENTBP_BASE
            account_id = _gd(res_json, 1)
            region_res = _gd(res_json, 2) or region
            server_time = _gd(res_json, 21)
            aes_ak = res_json.get("__AES_AK__") or AES_KEY
            iv_i = res_json.get("__IV_I__") or AES_IV

            if not jwt_token:
                return None

            # 3. GetLoginData (real functional_addrs, informational_addrs, level, exp, nickname)
            ld_res = await gl_get_login_data(login_payload, jwt_token, server_url_raw, release_v)
            def _gf(k, d=None):
                if not ld_res:
                    return d
                v = ld_res.get(str(k))
                if isinstance(v, dict) and "data" in v:
                    return v["data"]
                return v if v is not None else d

            nickname = _gf(4) or f"Goodx_{str(uid)[-4:]}"
            level = int(_gf(6, 1) or 1)
            exp = int(_gf(7, 0) or 0)
            likes = int(_gf(8, 0) or 0)
            func_addrs = _gf(14) or _endpoints.FUNCTIONAL_ADDRS
            info_addrs = _gf(32) or _endpoints.INFORMATIONAL_ADDRS

            account_data = {
                "uid": str(uid),
                "password": password,
                "account_id": str(account_id or uid),
                "nickname": nickname,
                "region": str(region_res or region).upper(),
                "level": level,
                "exp": exp,
                "likes": likes,
                "token": jwt_token,
                "server_url": server_url_raw,
                "functional_addrs": func_addrs,
                "informational_addrs": info_addrs,
                "access_token": access_token,
                "aes_ak": aes_ak,
                "iv_i": iv_i,
                "server_time": int(server_time) if (server_time and str(server_time).isdigit()) else int(time.time()),
            }

            cache_set(str(uid), account_data)
            return account_data

    except Exception as e:
        bot_state.log(f"Login error for {uid}: {e}", "error")
        return None


async def refresh_account_profile(account_data_or_uid: Any):
    try:
        uid = account_data_or_uid.get("uid") if isinstance(account_data_or_uid, dict) else str(account_data_or_uid)
        bot_state.log(f"Refreshing account profile: {uid}", "info")
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


#================ ACCOUNT WORKER & SQUAD COORDINATION ====================
run_account_worker = br_engine.run_account_worker
account_loop_guest = br_engine.account_loop_guest
async def create_four_accounts(region: str, clan_id: str, count: int = 4, password_prefix: str = "Goodx", owner_username: Optional[str] = None, group_id: Optional[str] = None):
    bot_state.creating = True
    bot_state.create_progress = []
    bot_state.create_meta = {
        "active": True,
        "step": 1,
        "done": 0,
        "total": count,
        "region": region,
        "clan_id": str(clan_id),
        "started_at": time.time(),
        "stage_text": f"Connecting to {region} guest service...",
    }

    def _prog(s: str):
        bot_state.create_progress.append(s)
        bot_state.create_meta["stage_text"] = str(s)
        low = str(s).lower()
        if any(k in low for k in ("generated", "active guest", "account ", "saving", "token")):
            bot_state.create_meta["step"] = max(2, bot_state.create_meta.get("step", 2))
        import re as _re
        m = _re.search(r"(\d+)\s*/\s*(\d+)", str(s))
        if m:
            try:
                bot_state.create_meta["done"] = min(count, int(m.group(1)))
                bot_state.create_meta["step"] = 2
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
        bot_state.log(s, "info")

    try:
        if AccountGenerator is None:
            _prog("❌ Account generation unavailable: guest_generator could not be loaded (check the GOJO_* env vars are set).")
            bot_state.create_meta["active"] = False
            return []
        _prog(f"🚀 [GOODx GENERATOR] Initializing Active Guest Generation ({count} bots, Region: {region})...")
        bot_state.create_meta["step"] = 2
        bot_state.create_meta["stage_text"] = f"Generating accounts · 0 of {count}"
        loop = asyncio.get_running_loop()

        # Generate accounts via AccountGenerator in executor (Active mode: Level 2, 48 EXP)
        accounts = await loop.run_in_executor(
            None,
            lambda: AccountGenerator.generate_batch(
                count=count,
                region=region,
                prefix="ARIYAN",
                active_mode=True,
                callback=_prog
            )
        )

        if not accounts:
            _prog("❌ Account generation failed. Please try again.")
            bot_state.create_meta["active"] = False
            return []

        bot_state.create_meta["done"] = len(accounts)
        bot_state.create_meta["step"] = 3
        bot_state.create_meta["stage_text"] = f"Preparing group for clan {clan_id}..."

        # Save to team file
        team_accounts = [
            {
                "uid": str(a["uid"]),
                "password": str(a["password"]),
                "account_id": str(a.get("account_id", "")),
                "nickname": str(a.get("name", "")),
                "jwt_token": str(a.get("jwt_token") or a.get("token") or ""),
                "server_url": str(a.get("server_url") or ""),
                "functional_addrs": str(a.get("functional_addrs") or ""),
                "informational_addrs": str(a.get("informational_addrs") or ""),
                "server_time": int(a.get("server_time") or time.time()),
                "aes_ak": a.get("aes_ak", ""),
                "iv_i": a.get("iv_i", "")
            }
            for a in accounts
        ]
        gid = save_team_file(clan_id, region, team_accounts, group_id=group_id)
        _prog(f"📦 [TEAM SAVED] Created Group {gid} ({len(accounts)} bots)")

        # Pre-seed session cache with active tokens and real session keys (only when JWT exists)
        for a in accounts:
            uid_s = str(a["uid"])
            tok_val = a.get("jwt_token") or a.get("token")
            if not tok_val:
                continue
            ak_val = a.get("aes_ak")
            if isinstance(ak_val, str) and ak_val:
                try: ak_val = bytes.fromhex(ak_val)
                except Exception: ak_val = AES_KEY
            elif not isinstance(ak_val, (bytes, bytearray)):
                ak_val = AES_KEY

            iv_val = a.get("iv_i")
            if isinstance(iv_val, str) and iv_val:
                try: iv_val = bytes.fromhex(iv_val)
                except Exception: iv_val = AES_IV
            elif not isinstance(iv_val, (bytes, bytearray)):
                iv_val = AES_IV

            st_val = int(a.get("server_time") or time.time())

            entry = {
                "uid": uid_s,
                "password": str(a["password"]),
                "account_id": str(a.get("account_id") or uid_s),
                "nickname": str(a.get("name") or a.get("nickname") or f"Goodx_{uid_s[-4:]}"),
                "region": region,
                "level": int(a.get("level", 2) or 2),
                "exp": int(a.get("exp", 48) or 48),
                "likes": 0,
                "token": tok_val,
                "server_url": a.get("server_url") or _endpoints.CLIENTBP_BASE,
                "functional_addrs": a.get("functional_addrs") or _endpoints.FUNCTIONAL_ADDRS,
                "informational_addrs": a.get("informational_addrs") or _endpoints.INFORMATIONAL_ADDRS,
                "access_token": a.get("access_token"),
                "auth_type": "guest",
                "auth_uid": uid_s,
                "auth_password": str(a["password"]),
                "release_version": "OB55",
                "client_version": "1.132.21",
                "aes_ak": ak_val,
                "iv_i": iv_val,
                "server_time": st_val,
            }
            _existing_c = br_engine.cache_get(uid_s) or cache_get(uid_s)
            if isinstance(_existing_c, dict):
                if not entry.get("access_token") and _existing_c.get("access_token"):
                    entry["access_token"] = _existing_c["access_token"]
                if not a.get("aes_ak") and _existing_c.get("aes_ak"):
                    entry["aes_ak"] = _existing_c["aes_ak"]
                if not a.get("iv_i") and _existing_c.get("iv_i"):
                    entry["iv_i"] = _existing_c["iv_i"]
            if entry.get("access_token") and (a.get("aes_ak") or (isinstance(_existing_c, dict) and _existing_c.get("aes_ak"))):
                cache_set(uid_s, entry)
                br_engine.cache_set(uid_s, entry)

        if not getattr(br_engine, "USER_GAME_UID", "") and len(accounts) != br_engine.TEAM_BOTS:
            br_engine.TEAM_BOTS = len(accounts)
            br_engine.TEAM_SIZE = len(accounts)

        # Launch workers for each bot
        _prog(f"⚡ Launching {len(accounts)} BR Glory bot workers into lobby...")
        for i, a in enumerate(accounts):
            uid_s = str(a["uid"])
            acc_id_s = str(a.get("account_id") or uid_s)
            bot_state.register_account(
                uid=acc_id_s,
                nickname=str(a.get("name") or a.get("nickname") or f"Goodx_{uid_s[-4:]}"),
                region=region,
                level=int(a.get("level", 2) or 2),
                exp=int(a.get("exp", 48) or 48),
                likes=0,
                token=a.get("jwt_token") or a.get("token"),
                auth_uid=uid_s,
                group_id=gid,
                clan_id=str(clan_id),
            )
            bot_state.update_status(acc_id_s, "CONNECTING", 0)
            task = asyncio.create_task(br_engine.account_loop_guest(
                uid_s, a["password"],
                region_override=region, clan_override=clan_id,
                group_id=gid
            ))
            bot_state.account_workers[uid_s] = task
            _prog(f"   ✓ Bot worker {i+1}/{len(accounts)} active (UID: {a['uid']})")
            await asyncio.sleep(0.2)

        bot_state.create_meta["stage_text"] = f"Group ready · {len(accounts)}/{count} bots live!"
        _prog(f"🎉 All {len(accounts)} GOODx BR Rank Glory bots active & matchmaking!")
        return accounts

    except Exception as e:
        _prog(f"❌ Error during squad creation: {e}")
        return []
    finally:
        bot_state.creating = False
        bot_state.create_meta["active"] = False


# ==================== WEB HANDLERS & ROUTING ====================
async def serve_index(request):
    path = os.path.join(TEMPLATES_DIR, "index.html")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/html")
    return aiohttp.web.Response(text="<h1>GOODx CONTROL CENTER</h1><p>index.html not found</p>", content_type="text/html")


async def serve_dashboard(request):
    path = os.path.join(TEMPLATES_DIR, "dashboard.html")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/html")
    return aiohttp.web.Response(text="<h1>GOODx GLORY DASHBOARD</h1><p>dashboard.html not found</p>", content_type="text/html")


async def serve_login(request):
    path = os.path.join(TEMPLATES_DIR, "login.html")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/html")
    return aiohttp.web.Response(text="<h1>GOODx GLORY LOGIN</h1><p>login.html not found</p>", content_type="text/html")


async def serve_admin(request):
    path = os.path.join(TEMPLATES_DIR, "admin.html")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/html")
    return aiohttp.web.Response(text="<h1>GOODx GLORY ADMIN</h1><p>admin.html not found</p>", content_type="text/html")


async def api_ping(request):
    return aiohttp.web.json_response({"pong": True, "app": "GOODx BR RANK GLORY", "version": "OB55"})


async def api_stats(request):
    # Audit C4: fleet state is authenticated — it lists live accounts.
    if not _require_user(request):
        return _unauthorized_response()
    accs = list(bot_state.accounts.values())
    online = sum(
        1 for a in accs
        if not a.get("is_paused")
        and any(k in str(a.get("status", "")).upper() for k in ("ONLINE", "IN_MATCH", "SEARCHING", "IN_TEAM", "JOINING", "CONNECTING"))
    )
    active_matches = sum(int(a.get("active_matches", 0) or 0) for a in accs)
    uptime = max(1, int(time.time() - bot_state.start_time))
    uptime_h = max(0.016, uptime / 3600.0)
    clan_hist = _load_clan_history()
    teams_raw = load_all_team_files()
    clan_summaries = {}
    for cid in {str(t.get("clan_id") or "") for t in teams_raw if t.get("clan_id")}:
        ch = clan_hist.get(cid, {})
        latest = dict(_clan_info_cache.get(cid, {}).get("data") or ch.get("last_info") or {})
        if not latest:
            latest = {
                "clan_id": cid,
                "clan_name": f"Guild {cid}",
                "level": 1,
                "member_count": 0,
                "capacity": 55,
                "captain_uid": 0,
                "slogan": "",
                "total_glory": 0,
                "weekly_glory": 0,
                "initial_total_glory": 0,
                "initial_weekly_glory": 0,
                "total_gained": 0,
                "weekly_gained": 0,
                "history": [],
            }
        else:
            init_t = int(ch.get("initial_total_glory", latest.get("total_glory", 0)) or 0)
            init_w = int(ch.get("initial_weekly_glory", latest.get("weekly_glory", 0)) or 0)
            cur_t = int(latest.get("total_glory", 0) or 0)
            cur_w = int(latest.get("weekly_glory", 0) or 0)
            latest["initial_total_glory"] = init_t
            latest["initial_weekly_glory"] = init_w
            latest["total_gained"] = max(0, cur_t - init_t)
            latest["weekly_gained"] = max(0, cur_w - init_w)
            latest["history"] = ch.get("history", [])[-40:]
        clan_summaries[cid] = latest

    data = {
        "accounts": accs,
        "logs": bot_state.logs[-150:],
        "total_accounts": len(accs),
        "total_online": online,
        "total_matches": bot_state.total_matches,
        "total_matches_started": bot_state.matches_started,
        "total_active_matches": active_matches,
        "total_gained_exp": bot_state.total_exp_gained,
        # Sweep 2026-12-09: _load_glory() is a finished-matches
        # counter (add_glory +1 per finished match), NOT glory —
        # the old "total_glory" key lied. Glory is not measured
        # here; the counter is reported honestly and glory is null.
        "total_matches_finished": _load_glory(),
        "total_glory": None,
        "uptime": uptime,
        "exp_per_hour": int(bot_state.total_exp_gained / uptime_h),
        "matches_per_hour": int(bot_state.matches_started / uptime_h),
        "creating": bot_state.creating,
        "create_meta": bot_state.create_meta,
        "create_progress": bot_state.create_progress[-30:],
        "team_size": sum(len(ts["peers"]) for ts in br_engine._team_states.values()),
        "max_concurrent_matches": br_engine.MAX_CONCURRENT_MATCHES,
        "clans": clan_summaries,
    }
    return aiohttp.web.Response(
        text=json.dumps(data, default=str, ensure_ascii=False),
        content_type="application/json",
        charset="utf-8"
    )


async def api_state(request):
    # Audit C4: fleet state is authenticated.
    if not _require_user(request):
        return _unauthorized_response()
    data = {
        "creating": bot_state.creating,
        "create_meta": bot_state.create_meta,
        "create_progress": bot_state.create_progress[-40:],
        "accounts": list(bot_state.accounts.values()),
        "team_groups": list(br_engine._team_states.keys()),
    }
    return aiohttp.web.json_response(data)


async def api_progress(request):
    # Audit C4: creation progress is authenticated.
    if not _require_user(request):
        return _unauthorized_response()
    return aiohttp.web.json_response({
        "creating": bot_state.creating,
        "create_meta": bot_state.create_meta,
        "create_progress": bot_state.create_progress[-50:],
    })


async def api_logs_clear(request):
    # Audit C4: admin-only — wiping the fleet log is a control action.
    if not _require_admin(request):
        return _forbidden_response()
    bot_state.logs = []
    return aiohttp.web.json_response({"ok": True})


async def api_create_team(request):
    # Audit C4: admin-only — spawns guest-account generation.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        region = str(body.get("region", "BD")).upper()
        clan_id = str(body.get("clan_id", "")).strip() or "3101807266"
        count = int(body.get("count", 4))
        if bot_state.creating:
            return aiohttp.web.json_response({"ok": False, "error": "Creation already in progress"})
        count = max(1, min(4, count))
        asyncio.create_task(create_four_accounts(region, clan_id, count, "Goodx"))
        return aiohttp.web.json_response({"ok": True, "msg": f"Creating {count} GOODx bots for {region}..."})
    except Exception as e:
        return aiohttp.web.json_response({"ok": False, "error": str(e)})


async def api_account_add(request):
    # Audit C4: admin-only — starts a worker for an arbitrary uid+password.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        uid = str(body.get("uid", "")).strip()
        pwd = str(body.get("password", "")).strip()
        if not uid or not pwd:
            return aiohttp.web.json_response({"status": "error", "error": "UID and password required"})
        task = asyncio.create_task(br_engine.account_loop_guest(uid, pwd))
        bot_state.account_workers[uid] = task
        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        return aiohttp.web.json_response({"status": "error", "error": str(e)})


async def api_account_delete(request):
    # Audit C4: admin-only — cancels workers and drops accounts.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        uid = str(body.get("uid", "")).strip()
        auth_uid = str(body.get("auth_uid", "")).strip()
        for k in (uid, auth_uid, bot_state.game_to_auth_id.get(uid), bot_state.auth_to_game_id.get(uid)):
            if not k:
                continue
            if k in bot_state.account_workers:
                bot_state.account_workers[k].cancel()
                bot_state.account_workers.pop(k, None)
            bot_state.accounts.pop(k, None)
            cache_invalidate(k)
            try:
                br_engine.cache_invalidate(k)
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        return aiohttp.web.json_response({"status": "error", "error": str(e)})


async def api_account_refresh(request):
    # Audit C4: admin-only — triggers a live profile refresh.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        uid = str(body.get("uid", "")).strip()
        asyncio.create_task(br_engine.refresh_account_profile(bot_state._resolve_uid(uid)))
        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        return aiohttp.web.json_response({"status": "error", "error": str(e)})


async def api_account_pause(request):
    # Audit C4: admin-only — pauses a bot worker.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        uid = str(body.get("uid", "")).strip()
        new_state = bot_state.toggle_pause(uid)
        return aiohttp.web.json_response({"status": "ok", "is_paused": new_state})
    except Exception as e:
        return aiohttp.web.json_response({"status": "error", "error": str(e)})


async def api_account_pause_all(request):
    # Audit C4: admin-only — pauses the whole fleet.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        accs = list(bot_state.accounts.keys())
        all_paused = all(bot_state.is_paused(u) for u in accs) if accs else False
        new_state = not all_paused
        for u in accs:
            bot_state.toggle_pause(u, new_state)
        return aiohttp.web.json_response({"status": "ok", "all_paused": new_state})
    except Exception as e:
        return aiohttp.web.json_response({"status": "error", "error": str(e)})


async def api_account_restart(request):
    # Audit C4: admin-only — restarts a bot worker with stored credentials.
    if not _require_admin(request):
        return _forbidden_response()
    try:
        body = await request.json()
        uid = str(body.get("uid", "")).strip()
        if not uid:
            return aiohttp.web.json_response({"ok": False, "error": "UID required"})
        resolved_key = bot_state._resolve_uid(uid)
        alt_auth = bot_state.game_to_auth_id.get(resolved_key) or uid
        for k in {uid, resolved_key, alt_auth}:
            if k in bot_state.account_workers:
                try:
                    bot_state.account_workers[k].cancel()
                except Exception as _exc:
                    logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
                bot_state.account_workers.pop(k, None)

        pwd = ""
        reg = None
        clan = None
        gid = "default"
        launch_uid = alt_auth
        for a in br_engine.load_accounts():
            if str(a.get("uid")) in (uid, alt_auth) or str(a.get("account_id")) in (uid, resolved_key):
                pwd = a.get("password", "")
                launch_uid = str(a.get("uid") or launch_uid)
                break
        if not pwd:
            for t in load_all_team_files():
                for a in t.get("accounts", []):
                    if str(a.get("uid")) in (uid, alt_auth) or str(a.get("account_id")) in (uid, resolved_key):
                        pwd = str(a.get("password", ""))
                        reg = t.get("region")
                        clan = t.get("clan_id")
                        gid = str(t.get("group_id") or t.get("clan_id") or "default")
                        launch_uid = str(a.get("uid") or launch_uid)
                        break
                if pwd:
                    break
        if not pwd:
            cred = bot_state.account_credentials.get(uid) or bot_state.account_credentials.get(resolved_key) or {}
            pwd = str(cred.get("auth_password") or cred.get("password") or "")
            launch_uid = str(cred.get("auth_uid") or cred.get("uid") or launch_uid)
            reg = reg or cred.get("region")
        if pwd:
            task = asyncio.create_task(br_engine.account_loop_guest(
                launch_uid, pwd, region_override=reg, clan_override=clan, group_id=gid
            ))
            bot_state.account_workers[launch_uid] = task
            bot_state.update_status(resolved_key, "CONNECTING", 0)
            bot_state.log(f"🔄 Restarted bot worker for UID {launch_uid}", "info")
            return aiohttp.web.json_response({"ok": True, "message": f"Worker restarted for {launch_uid}"})
        return aiohttp.web.json_response({"ok": False, "error": "Account not found"})
    except Exception as e:
        return aiohttp.web.json_response({"ok": False, "error": str(e)})


# User Auth APIs
async def api_register(request):
    # Audit H4: rate-limited (5 fails / 15 min per IP, in-memory —
    # see _auth_locked) and password floor raised 4 -> 8 chars to match
    # the web server (web_server.py login/register, min 8).
    ip = _client_ip(request)
    if _auth_locked(ip):
        return aiohttp.web.json_response(
            {"ok": False, "error": "Too many failed attempts - try again later"}, status=429)
    body = await request.json()
    u = str(body.get("username", "")).strip().lower()
    p = str(body.get("password", "")).strip()
    if not u or len(p) < 8:
        _record_auth_failure(ip)
        return aiohttp.web.json_response({"ok": False, "error": "Invalid username or password (min 8 chars)"})
    users = load_users()
    if u in users:
        _record_auth_failure(ip)
        return aiohttp.web.json_response({"ok": False, "error": "Username already exists"})
    users[u] = {
        "password": _hash_password(p),
        "is_admin": False,
        "credits": 20,
        "guilds": [],
        "created": time.time(),
    }
    save_users(users)
    return aiohttp.web.json_response({"ok": True})


async def api_login(request):
    # Audit H4: rate-limited (5 fails / 15 min per IP, in-memory).
    ip = _client_ip(request)
    if _auth_locked(ip):
        return aiohttp.web.json_response(
            {"ok": False, "error": "Too many failed login attempts - try again later"}, status=429)
    body = await request.json()
    u = str(body.get("username", "")).strip().lower()
    p = str(body.get("password", "")).strip()
    users = load_users()
    user_rec = users.get(u)
    if not user_rec or not _verify_password(p, user_rec.get("password", "")):
        _record_auth_failure(ip)
        return aiohttp.web.json_response({"ok": False, "error": "Invalid credentials"})
    _clear_auth_failures(ip)
    if not str(user_rec.get("password", "")).startswith("pbkdf2$"):
        try:
            users[u]["password"] = _hash_password(p)
            save_users(users)
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    tok = _make_session_token()
    # Audit H4: sessions carry their creation time; _current_user
    # enforces the 7-day expiry (SESSION_TTL_SECONDS).
    _sessions[tok] = {"username": u, "is_admin": user_rec.get("is_admin", False), "created": time.time()}
    resp = aiohttp.web.json_response({"ok": True, "is_admin": user_rec.get("is_admin", False)})
    # SameSite=Lax like the admin cookie; no Secure flag — the default
    # bind is loopback HTTP (WEB_HOST 127.0.0.1), where Secure would
    # break the cookie outright.
    resp.set_cookie("session", tok, max_age=86400 * 7, httponly=True, samesite="Lax")
    return resp


async def api_logout(request):
    # Audit H4: logout invalidates the session at once, whether it
    # arrived as a cookie or a Bearer token.
    _invalidate_session(request)
    resp = aiohttp.web.json_response({"ok": True})
    resp.del_cookie("session")
    return resp


async def api_me(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not authenticated"})
    users = load_users()
    user_rec = users.get(s["username"], {})
    return aiohttp.web.json_response({
        "ok": True,
        "username": s["username"],
        "is_admin": s.get("is_admin", False),
        "credits": user_rec.get("credits", 0),
        "guilds": user_rec.get("guilds", []),
    })


async def api_redeem(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not logged in"})
    body = await request.json()
    code = str(body.get("code", "")).strip().upper()
    coupons = load_coupons()
    if code not in coupons or coupons[code].get("used_by"):
        return aiohttp.web.json_response({"ok": False, "error": "Invalid or expired coupon"})
    credits = coupons[code].get("credits", 0)
    coupons[code]["used_by"] = s["username"]
    coupons[code]["used_at"] = time.time()
    save_coupons(coupons)
    users = load_users()
    users[s["username"]]["credits"] = users[s["username"]].get("credits", 0) + credits
    save_users(users)
    return aiohttp.web.json_response({"ok": True, "credits_added": credits, "new_balance": users[s["username"]]["credits"]})


async def api_start_guild(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not logged in"})
    body = await request.json()
    guild_id = str(body.get("clan_id") or body.get("guild_id", "")).strip()
    count = int(body.get("count", 4))
    region = str(body.get("region", "BD")).upper()
    if not guild_id:
        return aiohttp.web.json_response({"ok": False, "error": "Guild / Clan ID is required"})
    users = load_users()
    u = users.get(s["username"])
    if not u or u.get("credits", 0) < count:
        return aiohttp.web.json_response({"ok": False, "error": f"Insufficient credits (Need {count}, Have {u.get('credits', 0)})"})
    u["credits"] -= count
    u.setdefault("guilds", []).append({
        "guild_id": guild_id,
        "clan_id": guild_id,
        "count": count,
        "region": region,
        "at": time.time()
    })
    save_users(users)
    asyncio.create_task(create_four_accounts(region, guild_id, count, "Goodx", owner_username=s["username"]))
    return aiohttp.web.json_response({"ok": True, "credits_left": u["credits"]})


async def api_teams(request):
    # Audit C4: team/account listings are authenticated.
    if not _require_user(request):
        return _unauthorized_response()
    teams = load_all_team_files()
    hist = _load_clan_history()
    now = time.time()
    enriched = []
    stale_clans = set()
    for t in teams:
        t_copy = dict(t)
        cid = str(t.get("clan_id") or "")
        reg = str(t.get("region") or "BD").upper()
        cached_c = _clan_info_cache.get(cid)
        if cid and (not cached_c or (now - cached_c.get("ts", 0)) >= _CLAN_CACHE_TTL):
            stale_clans.add((cid, reg))
        c_data = dict((cached_c or {}).get("data") or hist.get(cid, {}).get("last_info") or {})
        ch_rec = hist.get(cid, {})
        member_glory_map = ch_rec.get("member_glory", {})
        init_member_glory_map = ch_rec.get("initial_member_glory", {})

        bots_live = []
        active_list = []
        played_list = []
        total_exp_gained = 0
        group_member_glory = 0
        group_member_gained = 0
        alive = 0
        for a in t.get("accounts", []):
            auid = str(a.get("uid", ""))
            gid = str(a.get("account_id", "") or auid)
            live = bot_state.get_account(auid) or bot_state.get_account(gid)
            st = str(live.get("status") or "CONNECTING").upper()
            paused = bool(live.get("is_paused") or st == "PAUSED")
            am = int(live.get("active_matches", 0) or 0)
            mp = int(live.get("matches_played", live.get("matches", 0)) or 0)
            gx = int(live.get("gained_exp", 0) or 0)
            mg = int(member_glory_map.get(gid) or member_glory_map.get(auid) or 0)
            img = int(init_member_glory_map.get(gid) or init_member_glory_map.get(auid) or 0)
            mg_gain = max(0, mg - img) if img > 0 else mg
            group_member_glory += mg
            group_member_gained += mg_gain
            if not paused and any(k in st for k in ("ONLINE", "IN_MATCH", "SEARCHING", "IN_TEAM", "JOINING", "CONNECTING")):
                alive += 1
            active_list.append(am)
            played_list.append(mp)
            total_exp_gained += gx
            bots_live.append({
                "uid": str(live.get("uid") or gid),
                "auth_uid": auid,
                "nickname": live.get("nickname") or a.get("nickname") or f"Goodx_{auid[-4:]}",
                "status": st,
                "is_paused": paused,
                "active_matches": am,
                "matches_played": mp,
                "level": int(live.get("level") or a.get("level") or 2),
                "exp": int(live.get("exp") or a.get("exp") or 48),
                "gained_exp": gx,
                "clan_glory": mg,
                "gained_glory": mg_gain,
                "last_match_time": live.get("last_match_time") or "Ready",
            })

        # 4 bots share 1 squad match -> deduplicate squad active/done counts using max across squad bots
        active_matches = max(active_list) if active_list else 0
        matches_played = max(played_list) if played_list else 0

        cur_t = int(c_data.get("total_glory", 0) or 0)
        cur_w = int(c_data.get("weekly_glory", 0) or 0)
        init_t = int(ch_rec.get("initial_total_glory", cur_t) or 0)
        init_w = int(ch_rec.get("initial_weekly_glory", cur_w) or 0)
        c_summary = {
            "clan_id": cid,
            "clan_name": c_data.get("clan_name") or f"Guild {cid}",
            "level": int(c_data.get("level", 1) or 1),
            "slogan": str(c_data.get("slogan") or ""),
            "captain_uid": int(c_data.get("captain_uid", 0) or 0),
            "member_count": int(c_data.get("member_count", 0) or 0),
            "capacity": int(c_data.get("capacity", 55) or 55),
            "region": str(c_data.get("region") or reg),
            "total_glory": cur_t,
            "weekly_glory": cur_w,
            "initial_total_glory": init_t,
            "initial_weekly_glory": init_w,
            "total_gained": max(0, cur_t - init_t),
            "weekly_gained": max(0, cur_w - init_w),
            # Correctness sweep 2026-12-09: the totals are the
            # type-1 event-window sum (fetch_clan_info_live), not a
            # lifetime total. The source label says so; absent when
            # no live read has ever landed.
            "glory_source": c_data.get("glory_source"),
            "history": ch_rec.get("history", [])[-40:],
        }

        t_copy["clan_name"] = c_summary["clan_name"]
        t_copy["clan_info"] = c_summary
        # Correctness sweep 2026-12-09: group_glory used to fall back
        # to (total_exp_gained + matches_played * 40) when no member
        # glory had ever been read — an invented number (40 glory per
        # match is made up) served as if measured. With no live member
        # glory read, group glory is UNKNOWN (None), never a formula.
        # member_glory_map non-empty means a live read landed (bots
        # with no events in the window honestly sum to 0).
        has_member_glory = bool(member_glory_map)
        t_copy["group_glory"] = (group_member_glory
                                 if has_member_glory else None)
        t_copy["group_glory_gained"] = (group_member_gained
                                        if has_member_glory else None)
        t_copy["bots_live"] = bots_live
        t_copy["alive_bots"] = alive
        t_copy["active_matches"] = active_matches
        t_copy["matches_played"] = matches_played
        t_copy["total_gained_exp"] = total_exp_gained
        t_copy["uptime_seconds"] = max(1, int(now - max(float(t.get("created_at") or bot_state.start_time), bot_state.start_time)))
        enriched.append(t_copy)

    for cid, reg in stale_clans:
        try:
            asyncio.create_task(fetch_clan_info_live(cid, region=reg))
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return aiohttp.web.json_response({"ok": True, "teams": enriched, "max_concurrent_matches": br_engine.MAX_CONCURRENT_MATCHES})


async def api_team_delete(request):
    # Audit C4: admin-only — cancels workers and deletes team files.
    if not _require_admin(request):
        return _forbidden_response()
    body = await request.json()
    gid = str(body.get("group_id") or body.get("clan_id") or "").strip()
    if not gid:
        return aiohttp.web.json_response({"ok": False, "error": "group_id or clan_id required"})
    paths = [os.path.join(TEAMS_DIR, f"group_{gid}.json")]
    if os.path.exists(TEAMS_DIR):
        for fname in os.listdir(TEAMS_DIR):
            if fname.startswith("group_") and fname.endswith(".json"):
                fp = os.path.join(TEAMS_DIR, fname)
                if fp in paths:
                    continue
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    if str(d.get("clan_id", "")) == gid or str(d.get("group_id", "")) == gid:
                        paths.append(fp)
                except Exception as _exc:
                    logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    for path in paths:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    for a in d.get("accounts", []):
                        u = str(a.get("uid", ""))
                        aid = str(a.get("account_id", ""))
                        for k in {u, aid, bot_state.auth_to_game_id.get(u)}:
                            if not k:
                                continue
                            if k in bot_state.account_workers:
                                bot_state.account_workers[k].cancel()
                                bot_state.account_workers.pop(k, None)
                            bot_state.accounts.pop(k, None)
                os.remove(path)
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return aiohttp.web.json_response({"ok": True})


# ==================== ADDITIONAL USER & ADMIN APIS ====================
async def api_change_password(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not logged in"})
    body = await request.json()
    old_pw = str(body.get("old_password", "")).strip()
    new_pw = str(body.get("new_password", "")).strip()
    if not old_pw or not new_pw:
        return aiohttp.web.json_response({"ok": False, "error": "Password required"})
    if len(new_pw) < 8:
        return aiohttp.web.json_response({"ok": False, "error": "New password too short (min 8)"})
    users = load_users()
    u = users.get(s["username"])
    # Fixed 2026-12-08: the old code compared the stored hash against
    # _hash_password(old_pw), which mints a fresh random salt every
    # call, so the comparison could never match and password change
    # always failed. Verify with the constant-time checker instead.
    if not u or not _verify_password(old_pw, u.get("password", "")):
        return aiohttp.web.json_response({"ok": False, "error": "Incorrect current password"})
    u["password"] = _hash_password(new_pw)
    users[s["username"]] = u
    save_users(users)
    return aiohttp.web.json_response({"ok": True})


async def api_squad_info(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not logged in"})
    clan_id = str(request.rel_url.query.get("clan_id", "")).strip()
    if not clan_id:
        return aiohttp.web.json_response({"ok": False, "error": "clan_id is required"})
    bots = []
    token_cache = _load_token_cache()
    for t in load_all_team_files():
        if str(t.get("clan_id", "")) != clan_id:
            continue
        for a in t.get("accounts", []):
            auth_uid = str(a.get("uid", "")).strip()
            account_id = str(a.get("account_id", "")).strip()
            acc_info = bot_state.get_account(auth_uid) or bot_state.get_account(account_id)
            token = acc_info.get("token") or (token_cache.get(auth_uid) or {}).get("token") or ""
            nickname = acc_info.get("nickname") or a.get("nickname") or f"Goodx_{auth_uid[-4:]}"
            bots.append({
                "nickname": nickname,
                "account_id": account_id or auth_uid,
                "auth_uid": auth_uid,
                "password": str(a.get("password", "")),
                "token": token,
                "level": int(acc_info.get("level") or a.get("level") or 2),
                "region": str(acc_info.get("region") or t.get("region") or "BD"),
            })
    return aiohttp.web.json_response({"ok": True, "clan_id": clan_id, "bots": bots})


async def api_history(request):
    s = _current_user(request)
    if not s:
        return aiohttp.web.json_response({"ok": False, "error": "Not logged in"})
    users = load_users()
    u = users.get(s["username"], {})
    guilds = list(u.get("guilds", []))
    guilds.sort(key=lambda g: g.get("at", 0), reverse=True)
    all_teams = load_all_team_files()
    for g in guilds:
        gid = str(g.get("clan_id") or g.get("guild_id", ""))
        g["current_bots"] = sum(len(t["accounts"]) for t in all_teams if str(t["clan_id"]) == gid)
    return aiohttp.web.json_response({"ok": True, "history": guilds})


async def api_notices(request):
    return aiohttp.web.json_response({
        "ok": True,
        "notices": [n for n in load_notices() if n.get("active", True)],
    })


_clan_info_cache: Dict[str, dict] = {}
_CLAN_CACHE_TTL = 10.0


async def _fast_refresh_clan_for_uid(uid: str):
    try:
        acc = bot_state.get_account(uid)
        cid = str(acc.get("clan_id") or "")
        reg = str(acc.get("region") or "BD").upper()
        if cid and cid.isdigit():
            await fetch_clan_info_live(cid, region=reg, force=True)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


bot_state.on_match_complete_cb = _fast_refresh_clan_for_uid


def _load_clan_history() -> dict:
    if os.path.exists(CLAN_HISTORY_FILE):
        try:
            with open(CLAN_HISTORY_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return {}


def _save_clan_history(data: dict) -> None:
    try:
        tmp = CLAN_HISTORY_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, CLAN_HISTORY_FILE)
    except Exception as _exc:
        logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


def _pick_clan_auth(region: str = "BD") -> Tuple[str, str]:
    reg = str(region or "BD").upper()
    default_url = _endpoints.CLIENT_IND_BASE if reg == "IND" else (
        _endpoints.CLIENT_US_BASE if reg in ("BR", "US", "NA") else _endpoints.CLIENTBP_BASE
    )
    for src in (list(bot_state.account_credentials.values()), list(_load_token_cache().values())):
        for item in src:
            if not isinstance(item, dict):
                continue
            tok = item.get("token") or item.get("jwt_token")
            if tok:
                srv = item.get("server_url") or default_url
                return str(tok), str(srv).rstrip("/")
    for acc in bot_state.accounts.values():
        tok = acc.get("token")
        if tok:
            return str(tok), default_url
    return "", default_url


def _parse_guild_events(raw):
    """(info, events) from a GetClanMainPageInfo response, via the
    wire-direct reader (glory_read.parse_guild) — the proven parse
    (live wire dump 2026-12-09). Falls back to the corrected
    infoClan_pb2 events field (same proven numbers) if glory_read
    cannot be imported. Never raises: a parse failure is ([], [])
    and the caller falls back to cached info.
    """
    try:
        import glory_read
        return glory_read.parse_guild(raw)
    except Exception:
        pass
    try:
        resp_pb = infoClan_pb2.GuildInfoResponse()
        resp_pb.ParseFromString(raw)
        events = [{"uid": str(e.uid), "amount": int(e.amount),
                   "type": int(e.type), "time": int(e.timestamp)}
                  for e in resp_pb.events]
        gi = resp_pb.guildInfo
        info = {"clan_id": int(gi.clanId or 0),
                "clan_name": str(gi.clanName or ""),
                "member_num": int(gi.memberNum or 0)}
        return info, events
    except Exception:
        return {}, []


async def fetch_clan_info_live(clan_id: str, region: str = "BD", force: bool = False) -> dict:
    if infoClan_pb2 is None:
        raise RuntimeError("infoClan_pb2 is missing: restore the original infoClan_pb2.py to enable live clan info.")
    cid = str(clan_id or "").strip()
    if not cid or not cid.isdigit():
        return {"ok": False, "clan_id": cid, "clan_name": f"Guild {cid}"}

    now = time.time()
    cached = _clan_info_cache.get(cid)
    if not force and cached and (now - cached.get("ts", 0)) < _CLAN_CACHE_TTL:
        return cached["data"]

    hist = _load_clan_history()
    ch = hist.setdefault(cid, {
        "initial_total_glory": None,
        "initial_weekly_glory": None,
        "started_at": now,
        "history": [],
        "last_info": {},
    })

    info_res: Dict[str, Any] = {}
    member_glory_map: Dict[str, int] = {}
    tok, base_url = _pick_clan_auth(region)
    if tok:
        try:
            req_msg = infoClan_pb2.GuildReq()
            req_msg.guildId = int(cid)
            req_msg.garena = 1
            payload = AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(req_msg.SerializeToString(), AES.block_size))
            hdrs = {
                "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/x-www-form-urlencoded",
                "X-GA": "v1 1",
                "X-GA-SV": str(int(now)),
                "ReleaseVersion": "OB55",
                "X-Unity-Version": "2018.4.12f1",
                "Host": base_url.replace("https://", "").replace("http://", "").split("/")[0],
            }
            async with httpx.AsyncClient(timeout=8.0) as hc:
                r = await hc.post(f"{base_url}/GetClanMainPageInfo", headers=hdrs, content=payload)
                if r.status_code == 200 and r.content and len(r.content) >= 10:
                    resp_pb = infoClan_pb2.GuildInfoResponse()
                    resp_pb.ParseFromString(r.content)
                    gi = resp_pb.guildInfo
                    # Glory + per-member glory come from the WIRE-DIRECT
                    # event parse (glory_read.parse_guild), NOT from
                    # gi.totalActivity / gi.weeklyActivity: those field
                    # numbers were sequential guesses and are proven
                    # wrong (proto/infoClan.proto) — reading them served
                    # 0 glory and misread every guild field on live
                    # responses. The type-1 activity events are the
                    # only proven glory source (same source the ticker
                    # uses); their sum is a bounded recent window, not
                    # a lifetime total, and the response says so.
                    _info2, events = _parse_guild_events(r.content)
                    per_bot = {}
                    for ev in events:
                        if ev.get("type", 1) != 1:
                            continue
                        uid = ev.get("uid")
                        if uid is None:
                            continue
                        per_bot[str(uid)] = (per_bot.get(str(uid), 0)
                                             + int(ev.get("amount", 0)))
                    member_glory_map = per_bot
                    event_total = sum(per_bot.values())
                    if gi and (gi.clanName or gi.clanId):
                        info_res = {
                            "clan_id": str(gi.clanId or cid),
                            "clan_name": str(gi.clanName or f"Guild {cid}"),
                            "captain_uid": int(gi.captainUid or 0),
                            "level": int(gi.clanLevel or 1),
                            "capacity": int(gi.capacity or 0),
                            "member_count": int(gi.memberNum or 0),
                            "slogan": str(gi.slogan or ""),
                            "region": str(gi.region or region or "BD"),
                            "total_glory": event_total,
                            "weekly_glory": event_total,
                            "glory_source": "events_window",
                            "next_reward_at": int(resp_pb.nextRewardAt or 0),
                        }
                    # GetClanMembers is NOT parsed here any more: its
                    # response layout is unproven, and the old code
                    # parsed it into GuildInfoResponse.members (field
                    # 3) — but field 3 of the MainPageInfo response is
                    # the activity-events list, not members, so the
                    # "members" it returned were mis-parsed events
                    # (weekly = event amount, contribution = event
                    # type). Per-member glory above already comes from
                    # those same events. A real member list stays To
                    # build until a GetClanMembers response is decoded
                    # by hand.
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)

    if not info_res:
        info_res = dict(ch.get("last_info") or {})
        info_res.setdefault("clan_id", cid)
        info_res.setdefault("clan_name", f"Guild {cid}")
        info_res.setdefault("captain_uid", 0)
        info_res.setdefault("level", 1)
        info_res.setdefault("capacity", 0)
        info_res.setdefault("member_count", 0)
        info_res.setdefault("slogan", "")
        info_res.setdefault("region", str(region or "BD").upper())
        info_res.setdefault("total_glory", 0)
        info_res.setdefault("weekly_glory", 0)
        info_res.setdefault("next_reward_at", 0)

    cur_t = int(info_res.get("total_glory", 0) or 0)
    cur_w = int(info_res.get("weekly_glory", 0) or 0)

    if ch.get("initial_total_glory") is None and cur_t > 0:
        ch["initial_total_glory"] = cur_t
    if ch.get("initial_weekly_glory") is None or (cur_w > 0 and cur_w < int(ch.get("initial_weekly_glory") or 0)):
        ch["initial_weekly_glory"] = cur_w

    init_t = int(ch.get("initial_total_glory") or 0)
    init_w = int(ch.get("initial_weekly_glory") or 0)
    total_gained = max(0, cur_t - init_t)
    weekly_gained = max(0, cur_w - init_w)

    pts = list(ch.get("history") or [])
    last_pt = pts[-1] if pts else None
    should_append = (
        last_pt is None
        or (now - float(last_pt.get("t", 0))) >= 45
        or last_pt.get("weekly_glory") != cur_w
        or last_pt.get("total_glory") != cur_t
    )
    if should_append:
        pts.append({
            "t": int(now),
            "time": datetime.now().strftime("%H:%M"),
            "total_glory": cur_t,
            "weekly_glory": cur_w,
            "weekly_gained": weekly_gained,
            "total_gained": total_gained,
        })
        if len(pts) > 40:
            pts = pts[-40:]
    ch["history"] = pts
    ch["last_info"] = info_res
    if member_glory_map:
        ch["member_glory"] = member_glory_map
        init_mg = ch.setdefault("initial_member_glory", {})
        for muid, mval in member_glory_map.items():
            if muid not in init_mg or (mval > 0 and init_mg.get(muid, 0) == 0):
                init_mg[muid] = int(mval)
    hist[cid] = ch
    _save_clan_history(hist)

    out = {
        "ok": True,
        **info_res,
        "initial_total_glory": init_t,
        "initial_weekly_glory": init_w,
        "total_gained": total_gained,
        "weekly_gained": weekly_gained,
        "history": pts,
        "member_glory": ch.get("member_glory", {}),
        "updated_at": int(now),
    }
    _clan_info_cache[cid] = {"ts": now, "data": out}
    return out


async def api_clan_info(request):
    # Audit C4: live clan info is authenticated.
    if not _require_user(request):
        return _unauthorized_response()
    clan_id = str(request.rel_url.query.get("clan_id", "")).strip()
    region = str(request.rel_url.query.get("region", "BD")).strip() or "BD"
    force = request.rel_url.query.get("refresh") in ("1", "true", "yes")
    data = await fetch_clan_info_live(clan_id, region=region, force=force)
    return aiohttp.web.json_response(data)


# Admin Panel APIs
async def api_admin_login(request):
    # Audit H4: rate-limited like the user login (5 fails / 15 min/IP).
    ip = _client_ip(request)
    if _auth_locked(ip):
        return aiohttp.web.json_response(
            {"ok": False, "error": "Too many failed login attempts - try again later"}, status=429)
    try:
        body = await request.json()
        if not hmac.compare_digest(str(body.get("password", "")), ADMIN_PASSWORD):
            _record_auth_failure(ip)
            return aiohttp.web.json_response({"ok": False, "error": "Incorrect admin password"})
        _clear_auth_failures(ip)
        token = _make_session_token()
        _sessions[token] = {"username": "__admin__", "is_admin": True, "created": time.time()}
        resp = aiohttp.web.json_response({"ok": True})
        # Cookie lifetime matches the 7-day server-side session TTL.
        resp.set_cookie("session", token, max_age=86400 * 7, httponly=True, samesite="Lax")
        return resp
    except Exception as e:
        return aiohttp.web.json_response({"ok": False, "error": str(e)})


async def api_admin_create_coupon(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    body = await request.json()
    credits = int(body.get("credits", 1))
    code = "GOODX-" + secrets.token_hex(4).upper()
    coupons = load_coupons()
    coupons[code] = {"credits": credits, "created": time.time(), "used_by": None}
    save_coupons(coupons)
    return aiohttp.web.json_response({"ok": True, "code": code, "credits": credits})


async def api_admin_coupons(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    out = [{"code": k, **v} for k, v in load_coupons().items()]
    out.sort(key=lambda x: x.get("created", 0), reverse=True)
    return aiohttp.web.json_response({"ok": True, "coupons": out})


async def api_admin_users(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    out = [
        {"username": k, "credits": v.get("credits", 0), "guilds": v.get("guilds", []), "created": v.get("created", 0)}
        for k, v in load_users().items()
    ]
    out.sort(key=lambda x: x.get("created", 0), reverse=True)
    return aiohttp.web.json_response({"ok": True, "users": out})


async def api_admin_add_credits(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    body = await request.json()
    username = str(body.get("username", "")).strip().lower()
    amount = int(body.get("amount", 0))
    users = load_users()
    if username not in users:
        return aiohttp.web.json_response({"ok": False, "error": "User not found"})
    users[username]["credits"] = users[username].get("credits", 0) + amount
    save_users(users)
    return aiohttp.web.json_response({"ok": True, "new_balance": users[username]["credits"]})


async def api_admin_notices(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    return aiohttp.web.json_response({"ok": True, "notices": load_notices()})


async def api_admin_notice_create(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    body = await request.json()
    title = str(body.get("title", "")).strip()
    msg = str(body.get("message", "")).strip()
    if not title or not msg:
        return aiohttp.web.json_response({"ok": False, "error": "Title and message required"})
    notices = load_notices()
    notices.append({"id": secrets.token_hex(6), "title": title, "message": msg, "active": True, "created": time.time()})
    save_notices(notices)
    return aiohttp.web.json_response({"ok": True})


async def api_admin_notice_dismiss(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    body = await request.json()
    nid = str(body.get("id", "")).strip()
    save_notices([n for n in load_notices() if n.get("id") != nid])
    return aiohttp.web.json_response({"ok": True})


async def api_admin_stats(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    users = load_users()
    coupons = load_coupons()
    return aiohttp.web.json_response({
        "ok": True,
        "total_users": len(users),
        "total_credits": sum(int(u.get("credits", 0)) for u in users.values()),
        "total_coupons": len(coupons),
        "total_coupon_credits": sum(int(c.get("credits", 0)) for c in coupons.values()),
        # Sweep 2026-12-09: _load_glory() counts finished matches,
        # not glory — same lie as the stats dict above.
        "total_matches_finished": _load_glory(),
        "total_glory": None,
        "total_matches": bot_state.total_matches,
    })


async def api_admin_history(request):
    s = _current_user(request)
    if not s or not s.get("is_admin"):
        return aiohttp.web.json_response({"ok": False, "error": "Unauthorized"})
    users = load_users()
    rows = []
    for uname, u in users.items():
        for g in u.get("guilds", []):
            rows.append({
                "username": uname,
                "guild_id": g.get("clan_id") or g.get("guild_id"),
                "count": g.get("count"),
                "region": g.get("region", "BD"),
                "at": g.get("at", 0),
            })
    rows.sort(key=lambda x: x.get("at", 0), reverse=True)
    return aiohttp.web.json_response({"ok": True, "history": rows[:500]})


# ==================== WEB APPLICATION INITIALIZATION ====================
def create_web_app() -> aiohttp.web.Application:
    app = aiohttp.web.Application()

    # Route mappings
    app.router.add_get("/", serve_login)
    app.router.add_get("/login", serve_login)
    app.router.add_get("/dashboard", serve_dashboard)
    app.router.add_get("/index", serve_index)
    app.router.add_get("/admin-panel", serve_admin)
    app.router.add_get("/admin-panel/", serve_admin)

    # Static assets
    if os.path.exists(ASSETS_DIR):
        app.router.add_static("/assets/", ASSETS_DIR, name="assets")

    # REST APIs
    app.router.add_get("/api/ping", api_ping)
    app.router.add_get("/api/stats", api_stats)
    app.router.add_get("/api/state", api_state)
    app.router.add_get("/api/progress", api_progress)
    app.router.add_post("/api/logs/clear", api_logs_clear)

    # Account and Squad APIs
    app.router.add_post("/api/create_team", api_create_team)
    app.router.add_post("/api/account/add", api_account_add)
    app.router.add_post("/api/account/delete", api_account_delete)
    app.router.add_post("/api/account/refresh", api_account_refresh)
    app.router.add_post("/api/account/pause", api_account_pause)
    app.router.add_post("/api/account/pause_all", api_account_pause_all)
    app.router.add_post("/api/account/restart", api_account_restart)
    app.router.add_get("/api/teams", api_teams)
    app.router.add_post("/api/team/delete", api_team_delete)
    app.router.add_get("/api/clan/info", api_clan_info)

    # User & Auth APIs
    app.router.add_post("/api/auth/register", api_register)
    app.router.add_post("/api/auth/login", api_login)
    app.router.add_post("/api/auth/logout", api_logout)
    app.router.add_get("/api/auth/me", api_me)
    app.router.add_post("/api/user/redeem", api_redeem)
    app.router.add_post("/api/user/start_guild", api_start_guild)
    app.router.add_post("/api/user/change_password", api_change_password)
    app.router.add_get("/api/user/squad_info", api_squad_info)
    app.router.add_get("/api/user/history", api_history)
    app.router.add_get("/api/notices", api_notices)

    # Admin APIs
    app.router.add_post("/api/admin/login", api_admin_login)
    app.router.add_post("/api/admin/coupon/create", api_admin_create_coupon)
    app.router.add_get("/api/admin/coupons", api_admin_coupons)
    app.router.add_get("/api/admin/users", api_admin_users)
    app.router.add_post("/api/admin/credits/add", api_admin_add_credits)
    app.router.add_get("/api/admin/notices", api_admin_notices)
    app.router.add_post("/api/admin/notice/create", api_admin_notice_create)
    app.router.add_post("/api/admin/notice/dismiss", api_admin_notice_dismiss)
    app.router.add_get("/api/admin/stats", api_admin_stats)
    app.router.add_get("/api/admin/history", api_admin_history)

    return app


async def _load_and_start_existing_bots() -> int:
    started = 0
    existing_teams = load_all_team_files()
    if existing_teams:
        print_info(f"Auto-loading {len(existing_teams)} squad team(s) from {TEAMS_DIR}...")
        for team in existing_teams:
            gid = team.get("group_id", "default")
            reg = team.get("region", "BD")
            clan = team.get("clan_id", "")
            for a in team.get("accounts", []):
                uid = str(a.get("uid", "")).strip()
                pwd = str(a.get("password", "")).strip()
                if uid and pwd and uid not in bot_state.account_workers:
                    ak_val = a.get("aes_ak")
                    if isinstance(ak_val, str) and ak_val:
                        try: ak_val = bytes.fromhex(ak_val)
                        except Exception: ak_val = AES_KEY
                    elif not isinstance(ak_val, (bytes, bytearray)):
                        ak_val = AES_KEY

                    iv_val = a.get("iv_i")
                    if isinstance(iv_val, str) and iv_val:
                        try: iv_val = bytes.fromhex(iv_val)
                        except Exception: iv_val = AES_IV
                    elif not isinstance(iv_val, (bytes, bytearray)):
                        iv_val = AES_IV

                    st_val = int(a.get("server_time") or time.time())
                    tok_val = a.get("jwt_token") or a.get("token")

                    cached_entry = {
                        "uid": uid,
                        "password": pwd,
                        "account_id": str(a.get("account_id") or uid),
                        "nickname": str(a.get("nickname") or f"Goodx_{uid[-4:]}"),
                        "region": reg,
                        "level": int(a.get("level", 2) or 2),
                        "exp": int(a.get("exp", 48) or 48),
                        "likes": 0,
                        "token": tok_val,
                        "server_url": a.get("server_url") or _endpoints.CLIENTBP_BASE,
                        "functional_addrs": a.get("functional_addrs") or _endpoints.FUNCTIONAL_ADDRS,
                        "informational_addrs": a.get("informational_addrs") or _endpoints.INFORMATIONAL_ADDRS,
                        "access_token": a.get("access_token"),
                        "auth_type": "guest",
                        "auth_uid": uid,
                        "auth_password": pwd,
                        "release_version": "OB55",
                        "client_version": "1.132.21",
                        "aes_ak": ak_val,
                        "iv_i": iv_val,
                        "server_time": st_val,
                    }
                    _existing_c = br_engine.cache_get(uid) or cache_get(uid)
                    if isinstance(_existing_c, dict):
                        if not cached_entry.get("access_token") and _existing_c.get("access_token"):
                            cached_entry["access_token"] = _existing_c["access_token"]
                        if not a.get("aes_ak") and _existing_c.get("aes_ak"):
                            cached_entry["aes_ak"] = _existing_c["aes_ak"]
                        if not a.get("iv_i") and _existing_c.get("iv_i"):
                            cached_entry["iv_i"] = _existing_c["iv_i"]
                    if tok_val and cached_entry.get("access_token") and (a.get("aes_ak") or (isinstance(_existing_c, dict) and _existing_c.get("aes_ak"))):
                        cache_set(uid, cached_entry)
                        br_engine.cache_set(uid, cached_entry)
                    bot_state.register_account(
                        uid=str(cached_entry["account_id"]),
                        nickname=cached_entry["nickname"],
                        region=reg,
                        level=cached_entry["level"],
                        exp=cached_entry["exp"],
                        likes=0,
                        token=tok_val,
                        auth_uid=uid,
                        group_id=gid,
                        clan_id=str(clan),
                    )
                    bot_state.update_status(str(cached_entry["account_id"]), "CONNECTING", 0)

                    task = asyncio.create_task(br_engine.account_loop_guest(
                        uid, pwd, region_override=reg, clan_override=clan, group_id=gid
                    ))
                    bot_state.account_workers[uid] = task
                    started += 1
                    print_success(f"Loaded squad bot UID: {uid} | Group: {gid} | Clan: {clan}")
                    await asyncio.sleep(0.2)

    if started == 0 and os.path.exists(ACCOUNTS_FILE):
        try:
            import gojo_storage  # Audit A12: encrypted-aware read.
            raw_accs = gojo_storage.load_json_file(ACCOUNTS_FILE, default=[]) or []
            if isinstance(raw_accs, list) and raw_accs:
                print_info(f"Auto-loading {len(raw_accs)} account(s) from {ACCOUNTS_FILE}...")
                for idx, a in enumerate(raw_accs):
                    if not isinstance(a, dict):
                        continue
                    uid = str(a.get("uid", "")).strip()
                    pwd = str(a.get("password", "")).strip()
                    if not uid or not pwd or uid in bot_state.account_workers:
                        continue
                    reg = str(a.get("region") or "BD").upper()
                    clan = str(a.get("clan_id") or "").strip()
                    gid = f"squad_{(idx // 4) + 1}"
                    task = asyncio.create_task(br_engine.account_loop_guest(
                        uid, pwd, region_override=reg, clan_override=clan or None, group_id=gid
                    ))
                    bot_state.account_workers[uid] = task
                    started += 1
                    print_success(f"Loaded bot UID: {uid} | Group: {gid}")
                    await asyncio.sleep(0.2)
        except Exception as e:
            print_error(f"Failed loading {ACCOUNTS_FILE}: {e}")

    return started


# ==================== NEON CYBER TERMINAL WIZARD (main3.py style) ====================
def _mini_clear():
    os.system("clear" if os.name == "posix" else "cls")


def _mini_banner():
    N = _NEO
    print(f"""{N.CYAN}{N.B}
   ╔═════════════════════════════════════════════════════════════╗
   ║  {N.GOLD}⚡ G O O D x   S Q U A D   E N G I N E   v 2 . 0  ⚡{N.CYAN}       ║
   ║  {N.VIOLET}▸ Account Generator · Auto Setup · BR Rank Glory{N.CYAN}           ║
   ╠═════════════════════════════════════════════════════════════╣
   ║  {N.EMERALD}Servers: BD / IND{N.CYAN}   │   {N.ICE}Auto: Bio · Banner · Homer{N.CYAN}        ║
   ╚═════════════════════════════════════════════════════════════╝{N.R}
""")


def _mini_box(title, lines, color=_NEO.CYAN, width=66):
    N = _NEO
    print(f"  {color}╔═[ {N.B}{N.ICE}{title}{N.R}{color} ]{'═' * max(1, width - len(title) - 7)}╗{N.R}")
    for ln in lines:
        clean = _ANSI_RE.sub("", ln)
        pd = max(0, width - 4 - len(clean))
        print(f"  {color}║{N.R} {ln}{' ' * pd} {color}║{N.R}")
    print(f"  {color}╚{'═' * (width - 2)}╝{N.R}")


def _mini_ok(m):   print(f"  {_NEO.EMERALD}[✔]{_NEO.R} {_NEO.ICE}{m}{_NEO.R}", flush=True)
def _mini_err(m):  print(f"  {_NEO.CRIMSON}[✘]{_NEO.R} {_NEO.CRIMSON}{m}{_NEO.R}", flush=True)
def _mini_warn(m): print(f"  {_NEO.AMBER}[!]{_NEO.R} {_NEO.AMBER}{m}{_NEO.R}", flush=True)


def _mini_ask(p, d=""):
    try:
        v = input(f"  {_NEO.CYAN}╰─▶{_NEO.R} {p}").strip()
        return v if v else d
    except EOFError:
        return d


def _mini_progress_bar(current, total, prefix="Progress", width=30):
    N = _NEO
    pct = current / total if total else 0
    filled = int(width * pct)
    bar = "▓" * filled + "░" * (width - filled)
    color = N.EMERALD if pct == 1 else N.CYAN
    print(f"\r  {N.SLATE}{prefix}{N.R} {N.VIOLET}[{color}{bar}{N.VIOLET}]{N.R} {N.ICE}{current}/{total}{N.R}", end="", flush=True)


def _mini_typing(msg, delay=0.012, color=_NEO.EMERALD):
    for ch in msg:
        print(f"{color}{ch}{_NEO.R}", end="", flush=True)
        time.sleep(delay)
    print()


_MINI_SUP = {'0':'\u2070','1':'\u00B9','2':'\u00B2','3':'\u00B3',
             '4':'\u2074','5':'\u2075','6':'\u2076','7':'\u2077',
             '8':'\u2078','9':'\u2079'}
_MINI_API_BASE = _endpoints.GARENA_OAUTH_BASE
_MINI_MAJOR_BASE = _endpoints.LOGINBP_BASE
_MINI_CLAN_JOIN_API = "https://ariyan-join-a9x.vercel.app/join"
_MINI_LANG_MAP = {"BD": "bn", "IND": "hi"}
_MINI_ALIASES  = {"BD": ["BD"], "IND": ["IND", "IN"]}

_MINI_AUTO_BIO     = "[b][c][ff00ae] Admin @AriyanPrime_A9x"
_MINI_SKILL_HOMOR  = 5506
_MINI_CLAIM_AVATAR = bytes.fromhex("27 D2 78 C5 57 91 4A 29 99 12 90 FC 2D C8 F6 D2")
_MINI_CHOOSE_PIC   = bytes.fromhex("9B B7 A3 17 CD 23 52 54 FE D7 1E C2 EB A1 E7 18")

_MINI_REG_HEADERS = {
    "Connection": "Keep-Alive", "Accept": "application/json", "Accept-Encoding": "gzip",
    "Content-Type": "application/json; charset=utf-8", "Host": _endpoints.GARENA_OAUTH_HOST,
}
_MINI_COOKIE = ("datadome=y23Z3X17pgkMHEt5zY8dqxC6BIf7WJMgC0RXNbqifHT7t9zajKe_hegFb1Ie9_7Jix"
                "Xpz7FRGVodOn~mWPk_NrqIIhUOXDYqKOahzoRQcyEy77GWEMcdA9_MqPJeM5qv")
_MINI_MAJOR_HEADERS = {
    "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
    "Accept-Encoding": "deflate, gzip", "X-GA-SV": "1789535859", "Authorization": "Bearer",
    "X-GA": "v1 1", "ReleaseVersion": "OB55", "Content-Type": "application/octet-stream",
    "X-Unity-Version": "2018.4.12f1",
}
_MINI_FIELD_22 = bytes.fromhex(
    "4747524501010100620200001052aa0d669c6a368f08338060d2ee0690053af84a41edcd3558556ec10f24f4"
    "6c93ac64ca41a16732c46a2cb071246a79b8929032f9e1b6f4ef331bd53cabf29b09b97349a46e9863c0314e"
    "1a0d80819fef8aabf03876b3d037db354a7ccb5c1bce96411fb3753f6f50e44c69c4ed617fa30efb8ffc0517"
    "ff2f636739be1f304d999cfd6fd48bf69454199794c3dc88f55a4bdbd66534d5a061359cdfd1fb680cd37918"
    "df9fdb3cf7d80067b0a3506c90063cf62b2ccec11e23913a2fd7c4ef091331967bb518a5ad1e551146b90821"
    "be800883abadde39d6c80a5d798611466c748f075481806c5842ce45e6bd4e3368ec08fe2ec41ceb880cd862"
    "49eb71693f79f0bccf9e590c3fae12519fe08c7a1905d0927690109e0df28574bb14847225db1a59230e6662"
    "ed7730e15ff9a6c815cb41b420edeada735a4b03e181037c37c2c850257311df2f07b0a56e759372cbd0268e"
    "3f13a292ee4373e38ab5096e0342a5e0d7fec6da2bbc265d74baadd2b24ee4f74862f82c21d6694bac53f8ce"
    "80312a30068a6276a641c19b11d0305c6fe2f531ac7de578b29f543697f5c73663e6f23aa15277b6122dcd4d"
    "4171e38f9ac0b173f39c58416a16c5c1f4a35acd065ce78f449cf538a249339e763272d458e4ed86c976591a"
    "9c066b3a37111e44091eb6b5a795249f3e5145db022a6055f2cc675936391312f688f89627845df222a91156"
    "555225be36f9714a0ba50246d0f003bda3c9c1292ab73b4f79635ddd023218eda93a302d79e023404c143965"
    "44a930b98ed54771aca7fec10d095587685b473e81a9619764fad9256529dcd6e911f4f4629612287d4ee3ec"
    "5389f6ec4ec020b0e2aac017232a9197be9e46239ce690fe5d4872b2e98e651510c971667f3aca8b59f3e9d5"
    "0e43"
)


def _mini_make_name():
    d = "".join(random.choice(string.digits) for _ in range(6))
    return "Goodx" + "".join(_MINI_SUP[c] for c in d)


def _mini_gen_password():
    s = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(8))
    return f"FOUK_BY_GOODX_{s}"


def _mini_sign(payload_str: str) -> str:
    return hmac.new(API_KEY, payload_str.encode(), hashlib.sha256).hexdigest()


def _mini_encode_f14(s: str) -> bytes:
    return bytes(ord(c) ^ KEYSTREAM[i % 32] for i, c in enumerate(s))


def _mini_get_app_version() -> str:
    try:
        return play_scraper("com.dts.freefireth").get("version") or "1.134.14"
    except Exception:
        return "1.134.14"


def _mini_extract_raw_fields(data: bytes) -> dict:
    result = {}; offset = 0; data_len = len(data)
    while offset < data_len:
        header, offset = decode_varint(data, offset)
        if header is None:
            break
        fn = header >> 3; wt = header & 0x7
        if wt == 0:
            v, offset = decode_varint(data, offset)
            if v is not None:
                result[fn] = v
        elif wt == 2:
            length, offset = decode_varint(data, offset)
            if length is None or offset + length > data_len:
                break
            result[fn] = bytes(data[offset:offset + length])
            offset += length
        elif wt == 1:
            offset += 8
        elif wt == 5:
            offset += 4
        else:
            break
    return result


def _mini_decode_pb(data: bytes) -> dict:
    result = {}; offset = 0; data_len = len(data)
    while offset < data_len:
        header, offset = decode_varint(data, offset)
        if header is None:
            break
        fn = header >> 3; wt = header & 0x7
        if wt == 0:
            v, offset = decode_varint(data, offset)
            if v is not None:
                result[fn] = v
        elif wt == 2:
            length, offset = decode_varint(data, offset)
            if length is None or offset + length > data_len:
                break
            value = data[offset:offset + length]; offset += length
            try:
                s = value.decode("utf-8")
                result[fn] = s if s else value.hex()
            except UnicodeDecodeError:
                nested = _mini_decode_pb(value)
                result[fn] = nested if nested else value.hex()
        elif wt == 1:
            offset += 8
        elif wt == 5:
            offset += 4
        else:
            break
    return result


def _mini_make_session():
    s = requests.Session()
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    r = Retry(total=0, connect=0, read=0, redirect=0, status=0,
              backoff_factor=0.0, status_forcelist=[], allowed_methods=None)
    ad = HTTPAdapter(max_retries=r, pool_connections=20, pool_maxsize=40)
    s.mount("https://", ad); s.mount("http://", ad)
    return s


def _mini_random_ua(region="BD", appv="1.134.14"):
    if str(region).upper() in ("IND", "IN"):
        dev = random.choice(["SM-A155F", "SM-S918B", "OnePlus 11", "Xiaomi 13 Pro"])
        return f"GarenaMSDK/4.0.44({dev} ;Android 14;hi;IND;app {appv} 2019118525;)"
    return f"GarenaMSDK/4.0.44(HONOR LGN-LX2 ;Android 15;bn;BD;app {appv} 2019118525;)"


def _mini_build_proto(d):
    out = bytearray()
    for fn, v in d.items():
        if isinstance(v, int):
            if v >= 0:
                out.extend(encode_varint((fn << 3) | 0) + encode_varint(v))
        elif isinstance(v, (str, bytes)):
            ev = v.encode() if isinstance(v, str) else v
            out.extend(encode_varint((fn << 3) | 2) + encode_varint(len(ev)) + ev)
    return bytes(out)


def _mini_extract_major_login(ml_resp):
    if not ml_resp or len(ml_resp) <= 32:
        return None
    cands = [ml_resp[64:], ml_resp] if (len(ml_resp) > 64 and ml_resp[0] != 0x0a) else [ml_resp, ml_resp[64:]]
    for cand in cands:
        if not cand:
            continue
        rf = _mini_extract_raw_fields(cand)
        jb = rf.get(8)
        if isinstance(jb, bytes) and len(jb) > 50:
            ub = rf.get(10)
            return {
                "account_id": rf.get(1) if isinstance(rf.get(1), int) else None,
                "jwt": jb.decode("utf-8", "ignore"),
                "url": ub.decode("utf-8", "ignore") if isinstance(ub, bytes) else None,
            }
    return None


def _mini_check_version(region="BD"):
    reg = str(region or "BD").upper()
    appv = _mini_get_app_version()
    for reg_code in _MINI_ALIASES.get(reg, [reg]):
        lang = _MINI_LANG_MAP.get(reg_code, "en")
        urls = [
            f"{_endpoints.VERSION_URL}?version={appv}&lang={lang}"
            f"&device=android&channel=android&appstore=googleplay&region={reg_code}"
            f"&whitelist_version=1.3.0&whitelist_sp_version=1.0.0",
            f"{_endpoints.VERSION_URL}?version={appv}&lang=en"
            f"&device=android&channel=android&appstore=googleplay&region=ID"
            f"&whitelist_version=1.3.0&whitelist_sp_version=1.0.0",
        ]
        for url in urls:
            try:
                r = requests.get(url, timeout=6)
                if r.status_code != 200:
                    continue
                j = r.json()
                su = (j.get("server_url") or "").strip().rstrip("/")
                if not su:
                    continue
                rel = j.get("latest_release_version") or RELEASE_VERSION
                rv = j.get("remote_version") or appv
                gops = [u.strip().rstrip("/") for u in j.get("gop_url", "").split(";") if u.strip()]
                gop1 = gops[0] if gops else _MINI_API_BASE
                return rel, rv, su, gop1, appv
            except Exception as _exc:
                logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
    return RELEASE_VERSION, appv, _MINI_MAJOR_BASE, _MINI_API_BASE, appv


def _mini_build_major_login(open_id, access_token, region="BD", client_ver=None):
    reg = str(region or "BD").upper()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rand_ip = _mini_random_ip(reg)
    rand_ad_id = f"Google|{uuid.uuid4()}"
    ARIYAN_A9X = {}
    if reg in ("IND", "IN"):
        ARIYAN_A9X.update({
            3: ts, 4: "free fire", 5: 1, 7: client_ver or "1.134.14",
            8: "Android OS 14 / API-34 (UP1A.231005.007/E156BXXS6AYD4)",
            9: "Handheld", 10: "airtel", 11: "CarrierDataNetwork",
            12: 2340, 13: 1080, 14: "295", 15: "ARM64 FP ASIMD AES | 2200 | 8",
            16: 5586, 17: "Mali-G57 MC2", 18: "OpenGL ES 3.2 v1.r38p1",
            19: rand_ad_id, 20: rand_ip, 21: "en", 22: str(open_id), 23: "4",
            24: "Handheld", 25: "samsung SM-A155F", 26: "IND", 29: str(access_token),
            30: 1, 41: "airtel", 42: "4G", 57: "7428b253defc164018c604a1ebbfebdf",
            60: 108009, 61: 3859, 62: 5023, 64: 3987, 65: 108009, 66: 3987, 67: 108009,
            70: 4, 73: 3,
            74: "/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/lib/arm64",
            76: 3,
            77: "dd9d4c174e0472d34b7fd34bd5924bc9|/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/base.apk",
            78: 3, 79: 2, 81: "64", 83: "2019121269", 85: 3, 86: "OpenGLES2",
            87: 8191, 88: 4, 90: "Coimbatore", 91: "TN", 92: 9570, 93: "android",
            94: "KqsHT54jON6bxITmlrRyOrXWBqKqZ4BoqPzT/mhtriAfRt2dt7gC8pnAJfj11alcEUA5sD8BshSYQhxXT9RFmU6YzcI1FKK4MwxJcF4+kvelPD1H",
            95: 111207, 96: '{"cur_rate":null,"support_etc2":false}', 97: 1, 99: "4", 100: "4",
            104: 11921, 105: 1,
            106: "https://dl-tata.freefireind.in/live/ABHotUpdates/|https://core-tata.freefireind.in/live/ABHotUpdates/|dff941d41e6e3a9e76f05ed71fdc8d87",
            107: "1.6168622e0868ddbd",
        })
    else:
        ARIYAN_A9X.update({
            3: ts, 4: "free fire", 5: 1, 7: client_ver or "1.132.21",
            8: "Android OS 15 / API-35 (HONORLGN-L42/9.0.0.226C636E10R2P2)",
            9: "Handheld", 10: "airtel", 11: "CarrierDataNetwork",
            12: 1610, 13: 720, 14: "272", 15: "ARM64 FP ASIMD AES | 5606 | 8",
            16: 7659, 17: "Adreno (TM) 610",
            18: "OpenGL ES 3.2 V@0615.98 (GIT@0c393b63cf, I94e2bd5684, 1746191168) (Date:05/02/25)",
            19: rand_ad_id, 20: rand_ip, 21: "en", 22: str(open_id), 23: "8",
            24: "Handheld", 25: "HONOR LGN-LX2", 26: "BD", 29: str(access_token),
            30: 1, 41: "airtel", 42: "2G", 57: "7428b253defc164018c604a1ebbfebdf",
            60: 105308, 61: 77339, 62: 2425, 64: 77467, 65: 105308, 66: 77467, 67: 105308,
            73: 2,
            74: "/data/app/~~vedwAbbHwtiShSYZg7WYSg==/com.dts.freefireth-wUl0d9zHDdl9ByuesHW2xQ==/lib/arm64",
            76: 1,
            77: "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~vedwAbbHwtiShSYZg7WYSg==/com.dts.freefireth-wUl0d9zHDdl9ByuesHW2xQ==/base.apk",
            78: 3, 79: 2, 81: "64", 83: "2019121229", 85: 3, 86: "OpenGLES2",
            87: 4095, 88: 8, 90: "Dhaka", 91: "C", 92: 8275, 93: "android",
            94: "KqsHTykz1XBsfccARJSxYfdKw6dK6AInm/WiC1b9HlKGY07MKTY1Ox4IlqPSh0HL7zhh8rOXQaA5iQO8RQnaFYqWqVMogItwQCHAtpYtwIyhWJzQ",
            95: 111207, 96: '{"cur_rate":[60,90,120],"support_etc2":false}', 97: 1, 99: "4", 100: "4",
            102: bytes.fromhex("4a00124f025c0f0231"), 103: 1, 104: 44246, 105: 1,
            106: "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|ac2c27398b1d5d95a4b6b6e04fa94066",
            107: "1.7808b26c4b1c200c",
        })
    p = _mini_build_proto(ARIYAN_A9X)
    try:
        return bytes.fromhex(encrypt_aes(p.hex())), rand_ip
    except Exception:
        return p, rand_ip


def _mini_client_headers(jwt, surl, rel_ver):
    host = surl.replace("https://", "").replace("http://", "").split("/")[0]
    return {
        "authorization": f"Bearer {jwt}", "x-ga": "v1 1",
        "content-type": "application/x-www-form-urlencoded",
        "accept-encoding": "deflate, gzip", "releaseversion": str(rel_ver),
        "user-agent": "UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "accept": "*/*", "x-unity-version": "2022.3.47f1", "host": host,
    }


def _mini_auto_homer(session, jwt, surl, rel_ver):
    try:
        hdrs = _mini_client_headers(jwt, surl, rel_ver)
        p1 = bytes.fromhex(encrypt_aes(create_proto({1: 1}).hex()))
        r1 = session.post(f"{surl}/GiveAccountNewbieRoles", headers=hdrs, data=p1, timeout=12)
        time.sleep(0.3)
        homer_fields = {
            1: {1: 102000037},
            2: {1: 102000037, 2: 50462976, 3: 414929892933512066, 4: 0},
            6: {1: {1: 1, 2: 102000037, 3: {1: 3, 2: _MINI_SKILL_HOMOR}, 6: "PRESET 1", 7: 1}},
            11: 1,
        }
        p2 = bytes.fromhex(encrypt_aes(create_proto(homer_fields).hex()))
        r2 = session.post(f"{surl}/SelectPresetLoadout", headers=hdrs, data=p2, timeout=12)
        return r1.status_code == 200 and r2.status_code == 200
    except Exception:
        return False


def _mini_auto_banner(session, jwt, surl, rel_ver):
    try:
        hdrs = _mini_client_headers(jwt, surl, rel_ver)
        r1 = session.post(f"{surl}/ClaimAvatarProficiencyAward", headers=hdrs, data=_MINI_CLAIM_AVATAR, timeout=12)
        r2 = session.post(f"{surl}/ChooseHeadPic", headers=hdrs, data=_MINI_CHOOSE_PIC, timeout=12)
        return r1.status_code == 200 and r2.status_code == 200
    except Exception:
        return False


def _mini_auto_bio(session, jwt, surl, rel_ver, bio_text=_MINI_AUTO_BIO):
    try:
        hdrs = _mini_client_headers(jwt, surl, rel_ver)
        hdrs["user-agent"] = "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)"
        hdrs["x-unity-version"] = "2018.4.12f1"
        hdrs["x-ga-sv"] = str(int(time.time()))
        p = bytes.fromhex(encrypt_aes(create_proto({2: 17, 8: bio_text, 9: 1}).hex()))
        r = session.post(f"{surl}/UpdateSocialBasicInfo", headers=hdrs, data=p, timeout=12)
        return r.status_code == 200
    except Exception:
        return False


def _mini_register_one(region="BD", vc=None):
    reg = str(region or "BD").upper()
    lang_reg = _MINI_LANG_MAP.get(reg, "bn")
    aliases = _MINI_ALIASES.get(reg, [reg])
    server_name = "INDIA" if reg == "IND" else "BANGLADESH"
    if vc:
        rel_ver, remote_v, major_base, api_base, appv = vc
    else:
        rel_ver, remote_v, major_base, api_base, appv = (
            RELEASE_VERSION, "1.134.14", _MINI_MAJOR_BASE, _MINI_API_BASE, "1.134.14"
        )
    client_ver = remote_v or appv
    session = _mini_make_session()
    try:
        name = _mini_make_name()
        password = _mini_gen_password()
        ua = _mini_random_ua(reg, appv)
        dev_id = f"02-{uuid.uuid4()}"

        reg_payload = '{"app_id":100067,"client_type":2,"password":"%s","source":2}' % password
        rh = dict(_MINI_REG_HEADERS)
        rh["Host"] = api_base.replace("https://", "").replace("http://", "").split("/")[0]
        rh["User-Agent"] = ua
        rh["Cookie"] = _MINI_COOKIE
        rh["Authorization"] = f"Signature {_mini_sign(reg_payload)}"
        r = session.post(f"{api_base}/api/v2/oauth/guest:register",
                         headers=rh, data=reg_payload, timeout=15)
        if r.status_code in (429, 503):
            return "RATE_LIMIT"
        if r.status_code != 200:
            return None
        j = r.json()
        if j.get("code") != 0:
            return None
        uid = j["data"]["uid"]

        tok_payload = ('{"client_id":100067,"client_secret":"%s","client_type":2,'
                       '"device_id":"%s","password":"%s","response_type":"token","uid":%s}'
                       ) % (HEX_KEY, dev_id, password, uid)
        th = dict(rh)
        th["Authorization"] = f"Signature {_mini_sign(tok_payload)}"
        r = session.post(f"{api_base}/api/v2/oauth/guest/token:grant",
                         headers=th, data=tok_payload, timeout=15)
        if r.status_code in (429, 503):
            return "RATE_LIMIT"
        if r.status_code != 200:
            return None
        j = r.json()
        if j.get("code") != 0:
            return None
        access_token = j["data"]["access_token"]
        open_id = j["data"]["open_id"]

        proto = _mini_build_proto({
            1: name, 2: access_token, 3: open_id, 5: 102000007, 6: 4, 7: 1, 13: 1,
            14: _mini_encode_f14(open_id), 15: lang_reg, 16: 1, 22: _MINI_FIELD_22,
        })
        enc_reg = bytes.fromhex(encrypt_aes(proto.hex()))
        mh = dict(_MINI_MAJOR_HEADERS)
        mh["User-Agent"] = ua
        mh["ReleaseVersion"] = str(rel_ver)
        mh["X-GA-SV"] = str(int(time.time()))
        mh["Authorization"] = f"Bearer {access_token}"
        r = session.post(f"{major_base}/MajorRegister",
                         headers=mh, data=enc_reg, timeout=15)
        if r.status_code != 200:
            return None

        enc_login, used_ip = _mini_build_major_login(open_id, access_token, region=reg, client_ver=client_ver)
        r = session.post(f"{major_base}/MajorLogin",
                         headers=mh, data=enc_login, timeout=15)
        if r.status_code != 200:
            return None

        parsed = _mini_extract_major_login(r.content)
        if parsed and parsed.get("jwt"):
            token = parsed["jwt"]; surl = parsed.get("url"); acc_id = parsed.get("account_id")
        else:
            m = re.search(rb"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+", r.content)
            if not m:
                return None
            token = m.group(0).decode("utf-8", errors="ignore"); surl = None; acc_id = None

        if not surl:
            chosen = None
            ch_hdr = dict(_MINI_MAJOR_HEADERS)
            ch_hdr["User-Agent"] = ua; ch_hdr["ReleaseVersion"] = str(rel_ver)
            ch_hdr["X-GA-SV"] = str(int(time.time())); ch_hdr["Authorization"] = f"Bearer {token}"
            for reg_try in aliases:
                cr_enc = bytes.fromhex(encrypt_aes(_mini_build_proto({1: reg_try}).hex()))
                cr = session.post(f"{major_base}/ChooseRegion",
                                  headers=ch_hdr, data=cr_enc, timeout=15)
                if cr.status_code == 200:
                    chosen = reg_try
                    break
            if not chosen:
                return None
            time.sleep(0.3)
            r2 = session.post(f"{major_base}/MajorLogin",
                              headers=mh, data=enc_login, timeout=15)
            p2 = _mini_extract_major_login(r2.content) if r2.status_code == 200 else None
            if p2 and p2.get("url"):
                token = p2.get("jwt") or token; surl = p2["url"]
                acc_id = p2.get("account_id") or acc_id
            else:
                return None

        if not surl.startswith(("http://", "https://")):
            surl = "https://" + surl
        surl = surl.rstrip("/")

        gld_hdr = dict(_MINI_MAJOR_HEADERS)
        gld_hdr["User-Agent"] = ua; gld_hdr["ReleaseVersion"] = str(rel_ver)
        gld_hdr["X-GA-SV"] = str(int(time.time())); gld_hdr["Authorization"] = f"Bearer {token}"
        gr = session.post(f"{surl}/GetLoginData",
                          headers=gld_hdr, data=enc_login, timeout=15)
        if gr.status_code != 200 or not gr.content:
            return None

        ld = None
        for off in [0, 64, 48, 32, 80, 16, 128, 8, 96]:
            if off >= len(gr.content):
                continue
            c = _mini_decode_pb(gr.content[off:])
            if c and len(c) >= 3:
                ld = c
                break
        if not ld:
            return None

        try:
            level = int(ld.get(6, 1) or 1)
        except Exception:
            level = 1
        acc_id = acc_id or ld.get(1) or ld.get(5)
        if not acc_id:
            try:
                pb_part = token.split(".")[1]
                dj = json.loads(base64.urlsafe_b64decode(pb_part + "=" * (-len(pb_part) % 4)))
                acc_id = dj.get("account_id") or dj.get("external_id") or dj.get("uid")
            except Exception:
                acc_id = None
        if not acc_id:
            return None

        homer_ok  = _mini_auto_homer(session, token, surl, rel_ver)
        banner_ok = _mini_auto_banner(session, token, surl, rel_ver)
        bio_ok    = _mini_auto_bio(session, token, surl, rel_ver, _MINI_AUTO_BIO)

        return {
            "uid": str(uid), "password": password, "account_id": str(acc_id),
            "name": name, "region": reg, "server": server_name, "level": level,
            "ip": used_ip, "device_id": dev_id, "jwt_token": token,
            "bio_ok": bio_ok, "banner_ok": banner_ok, "homer_ok": homer_ok,
            "date_created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    except Exception:
        return None
    finally:
        try:
            session.close()
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


async def _mini_join_async(uid, password, clan_id, region="BD"):
    # Security fix 2026-12-09: the join call used to send uid +
    # password as URL query params over a GET with TLS verification
    # disabled (ssl=False) — credentials in the URL are logged by
    # proxies/servers, and unverified TLS lets anyone in the middle
    # read them. It now POSTs the same fields as a form body over
    # default verified TLS (no ssl= argument). The endpoint is a
    # third-party Vercel app (ariyan-join-a9x.vercel.app), so its
    # POST support is UNPROVEN until a phone test confirms a join
    # still lands — if it 404s/405s, the join service must be fixed
    # server-side, never by going back to GET + ssl=False.
    for attempt in range(5):
        form = {"uid": str(uid), "pass": str(password),
                "clan_id": str(clan_id), "region": str(region).upper()}
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(_MINI_CLAN_JOIN_API, data=form,
                                 timeout=aiohttp.ClientTimeout(total=45)) as r:
                    if r.status != 200:
                        continue
                    d = await r.json(content_type=None)
                    if d.get("success"):
                        nick = (d.get("player") or {}).get("nickname", uid)
                        return True, nick
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
        if attempt < 4:
            await asyncio.sleep(2)
    return False, None


def _mini_join_sync(uid, password, clan_id, region="BD"):
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(_mini_join_async(uid, password, clan_id, region))
        finally:
            loop.close()
    except Exception:
        return False, None


def _mini_save_json_only(accounts):
    # Audit A12: accounts.json holds uid+password records — write it
    # encrypted via gojo_storage (AES-256-GCM, atomic, 0600). Raises
    # RuntimeError without GOJO_STORAGE_KEY: fail fast, never plaintext.
    import gojo_storage
    existing = []
    if os.path.exists(ACCOUNTS_FILE):
        try:
            existing = gojo_storage.load_json_file(ACCOUNTS_FILE, default=[]) or []
        except Exception:
            existing = []
    have = {str(a.get("uid")) for a in existing if isinstance(a, dict)}
    added = 0
    for a in accounts:
        if a["uid"] in have:
            continue
        clean_acc = {k: v for k, v in a.items() if k not in ("bio_ok", "banner_ok", "homer_ok")}
        existing.append(clean_acc)
        have.add(a["uid"])
        added += 1
    gojo_storage.save_json_file(ACCOUNTS_FILE, existing)
    return added, len(existing)


def _mini_load_existing_accounts():
    if not os.path.exists(ACCOUNTS_FILE):
        return []
    try:
        import gojo_storage  # Audit A12: encrypted-aware read.
        data = gojo_storage.load_json_file(ACCOUNTS_FILE, default=[]) or []
        if not isinstance(data, list):
            return []
        return [
            a for a in data
            if isinstance(a, dict) and str(a.get("uid", "")).strip() and str(a.get("password", "")).strip()
        ]
    except Exception:
        return []


def _mini_terminal_wizard():
    N = _NEO
    _mini_clear()
    _mini_banner()
    _mini_box("SQUAD LAUNCHER MENU", [
        f"{N.EMERALD}[1]{N.R}  ▸  Create {N.ICE}4{N.R} Verified Accounts  {N.SLATE}(1 BR Squad){N.R}",
        f"{N.CYAN}[2]{N.R}  ▸  Create {N.ICE}8{N.R} Verified Accounts  {N.SLATE}(2 BR Squads){N.R}",
        f"{N.AMBER}[3]{N.R}  ▸  {N.ICE}Skip{N.R} & Load Existing {N.VIOLET}accounts.json{N.R}",
    ], color=N.CYAN)
    print()

    while True:
        ch = _mini_ask(f"{N.ICE}Select option{N.R} {N.VIOLET}(1 / 2 / 3){N.R} : ")
        if ch == "1":
            total = 4; break
        if ch == "2":
            total = 8; break
        if ch == "3":
            existing_accs = _mini_load_existing_accounts()
            if existing_accs:
                print()
                _mini_ok(f"Loaded {N.EMERALD}{len(existing_accs)}{N.ICE} account(s) from {N.VIOLET}accounts.json{N.ICE}! Launching squads...")
                time.sleep(0.6)
                return "SKIP", existing_accs
            print()
            _mini_warn("No valid accounts found in accounts.json!")
            _mini_warn("Please choose [1] for 4 or [2] for 8 new accounts.")
            print()
            continue
        _mini_warn("Invalid choice! Enter 1, 2, or 3.")

    print()
    _mini_box("SERVER SELECTION", [
        f"{N.EMERALD}[1]{N.R}  ▸  {N.ICE}Bangladesh (BD){N.R}",
        f"{N.CYAN}[2]{N.R}  ▸  {N.ICE}India (IND){N.R}",
    ], color=N.VIOLET)
    print()
    while True:
        rc = _mini_ask(f"{N.ICE}Choose Server{N.R} {N.VIOLET}(1 / 2){N.R} : ", "1")
        if rc == "1":
            region = "BD"; break
        if rc == "2":
            region = "IND"; break
        _mini_warn("Please enter 1 (BD) or 2 (IND).")

    print()
    _mini_box("GUILD / CLAN AUTO JOIN", [
        f"{N.SLATE}Enter a numeric Guild ID or press 0/Enter to skip.{N.R}"
    ], color=N.TEAL)
    print()
    while True:
        clan_id = _mini_ask(f"{N.ICE}Guild ID{N.R} {N.VIOLET}(0 to skip){N.R} : ", "0")
        if clan_id in ("0", ""):
            clan_id = None; break
        if clan_id.isdigit():
            break
        _mini_warn("Guild ID must contain numbers only!")

    print()
    _mini_ok(f"Checking live game version for {N.CYAN}{region}{N.ICE}...")
    vc = _mini_check_version(region)
    rel_ver, remote_v, _, _, _ = vc
    _mini_ok(f"Version Locked: {N.EMERALD}{rel_ver}{N.ICE} | Client: {N.CYAN}{remote_v}{N.R}")
    time.sleep(0.4)

    _mini_clear()
    _mini_banner()
    _mini_box(f"CREATING {total} VERIFIED {region} ACCOUNTS", [
        f"{N.CYAN}Server{N.R}   : {N.EMERALD}{region} ({rel_ver} / {remote_v}){N.R}",
        f"{N.CYAN}Verify{N.R}   : {N.ICE}ChooseRegion + GetLoginData (In-Game){N.R}",
        f"{N.CYAN}Auto{N.R}     : {N.GOLD}Bio · Banner · Homer{N.R}",
        f"{N.CYAN}Guild ID{N.R} : {N.GOLD}{clan_id if clan_id else 'Skipped'}{N.R}",
        f"{N.CYAN}Workers{N.R}  : {N.VIOLET}3 Threads (Silent Retry){N.R}",
    ], color=N.VIOLET)
    print()

    accounts = []
    lock = threading.Lock()
    stop = threading.Event()
    state_ctl = {"fails": 0, "rl_rounds": 0, "cooldown_until": 0.0}

    def worker():
        while not stop.is_set():
            with lock:
                if len(accounts) >= total:
                    stop.set(); return
                wait_sec = state_ctl["cooldown_until"] - time.time()
            if wait_sec > 0:
                time.sleep(min(wait_sec, 1.0)); continue

            res = _mini_register_one(region=region, vc=vc)
            if isinstance(res, dict):
                with lock:
                    state_ctl["fails"] = 0; state_ctl["rl_rounds"] = 0
                    if len(accounts) >= total:
                        stop.set(); return
                    accounts.append(res)
                    n = len(accounts)
                    b_tag  = f"{N.EMERALD}B ✓{N.R}"      if res.get("bio_ok")    else f"{N.CRIMSON}B ✘{N.R}"
                    bn_tag = f"{N.EMERALD}Banner ✓{N.R}" if res.get("banner_ok") else f"{N.CRIMSON}Banner ✘{N.R}"
                    hm_tag = f"{N.EMERALD}Homer ✓{N.R}"  if res.get("homer_ok")  else f"{N.CRIMSON}Homer ✘{N.R}"
                    print(f"  {N.EMERALD}[✔ {n}/{total}]{N.R} {N.ICE}{res['name']}{N.R}  "
                          f"{N.SLATE}|{N.R}  {N.CYAN}UID:{res['uid']}{N.R}  "
                          f"{N.SLATE}|{N.R}  {b_tag}  {bn_tag}  {hm_tag}", flush=True)
            elif res == "RATE_LIMIT":
                with lock:
                    now = time.time()
                    if now >= state_ctl["cooldown_until"]:
                        state_ctl["rl_rounds"] += 1
                        if state_ctl["rl_rounds"] > 4:
                            stop.set(); return
                        state_ctl["cooldown_until"] = now + min(15 * state_ctl["rl_rounds"], 45)
                time.sleep(1.0)
            else:
                with lock:
                    state_ctl["fails"] += 1
                    if state_ctl["fails"] >= 20:
                        stop.set(); return
                time.sleep(0.3)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(3)]
    for t in threads: t.start()
    for t in threads: t.join()

    if len(accounts) > total:
        accounts = accounts[:total]
    if not accounts:
        _mini_err("Account creation failed. No verified accounts were created.")
        return [], set()

    print()
    _mini_ok(f"Verified & created {N.EMERALD}{len(accounts)}{N.ICE} account(s)!")
    time.sleep(0.4)

    start = time.time()
    joined = 0
    failed_join_uids = set()
    if clan_id:
        print()
        _mini_box(f"AUTO JOINING GUILD {clan_id}", [
            f"{N.CYAN}Accounts{N.R} : {N.ICE}{len(accounts)}{N.R}",
            f"{N.CYAN}Region{N.R}   : {N.EMERALD}{region}{N.R}",
            f"{N.CYAN}Guild ID{N.R} : {N.GOLD}{clan_id}{N.R}",
            f"{N.CYAN}Workers{N.R}  : {N.VIOLET}{min(len(accounts), 10)}{N.R}",
        ], color=N.CYAN)
        print()
        with ThreadPoolExecutor(max_workers=min(len(accounts), 10)) as ex:
            futures = {ex.submit(_mini_join_sync, a["uid"], a["password"], clan_id, region): a for a in accounts}
            done = 0
            for fut in as_completed(futures):
                a = futures[fut]
                success, nick = fut.result()
                done += 1
                if success:
                    joined += 1
                    print(f"\r{' ' * 68}\r  {N.EMERALD}[✔]{N.R} Joined: {N.ICE}{nick}{N.R} {N.SLATE}({a['uid']}){N.R}")
                else:
                    failed_join_uids.add(str(a["uid"]))
                _mini_progress_bar(done, len(accounts), prefix="Guild Join")
        print()
        for a in accounts:
            a["clan_id"] = str(clan_id)

    added, total_in_json = _mini_save_json_only(accounts)
    elapsed = time.time() - start
    b_cnt  = sum(1 for a in accounts if a.get("bio_ok"))
    bn_cnt = sum(1 for a in accounts if a.get("banner_ok"))
    hm_cnt = sum(1 for a in accounts if a.get("homer_ok"))

    print()
    _mini_box("SESSION SUMMARY", [
        f"{N.CYAN}Server{N.R}           : {N.EMERALD}{region} ({rel_ver}/{remote_v}){N.R}",
        f"{N.CYAN}Accounts Created{N.R} : {N.ICE}{len(accounts)} (Region & In-Game Verified){N.R}",
        f"{N.CYAN}Setup Status{N.R}     : {N.EMERALD}B:{b_cnt}/{len(accounts)}  Banner:{bn_cnt}/{len(accounts)}  Homer:{hm_cnt}/{len(accounts)}{N.R}",
        f"{N.CYAN}Guild Joined{N.R}     : {N.EMERALD}{f'{joined}/{len(accounts)}' if clan_id else 'Skipped'}{N.R}",
        f"{N.CYAN}Added to JSON{N.R}    : {N.EMERALD}+{added}{N.R}",
        f"{N.CYAN}Total Saved{N.R}      : {N.GOLD}{total_in_json}{N.R}",
        f"{N.CYAN}Saved File{N.R}       : {N.VIOLET}{ACCOUNTS_FILE}{N.R}",
        f"{N.CYAN}Time Taken{N.R}       : {N.AMBER}{elapsed:.1f}s{N.R}",
    ], color=N.EMERALD)
    print()
    _mini_typing("  ⚡ Everything is verified and ready! Launching Battle Royale (BR) bots...", 0.012, N.CYAN)
    print()
    return accounts, failed_join_uids


async def main():
    if "--autoload" in sys.argv:
        _mini_banner()
        cnt = await _load_and_start_existing_bots()
        if cnt == 0:
            print_warning("No existing accounts found to autoload.")
    else:
        wizard_res, wizard_extra = await asyncio.to_thread(_mini_terminal_wizard)
        if wizard_res == "SKIP":
            _mini_banner()
            launch_list = [
                (str(a["uid"]).strip(), str(a["password"]).strip(),
                 str(a.get("region", "")).strip() or "BD",
                 str(a.get("clan_id", "")).strip() or None,
                 str(a.get("account_id") or a["uid"]),
                 str(a.get("name") or f"Goodx_{str(a['uid'])[-4:]}"),
                 int(a.get("level", 2) or 2),
                 int(a.get("exp", 48) or 48))
                for a in wizard_extra
            ]
        elif not wizard_res:
            _mini_err("No accounts were created. Exiting...")
            return
        else:
            created_accounts = wizard_res
            failed_join_uids = wizard_extra
            _mini_banner()
            launch_list = [
                (a["uid"], a["password"], a.get("region", "BD"),
                 a.get("clan_id") if str(a["uid"]) in failed_join_uids else None,
                 str(a.get("account_id") or a["uid"]),
                 str(a.get("name") or f"Goodx_{str(a['uid'])[-4:]}"),
                 int(a.get("level", 2) or 2),
                 int(a.get("exp", 48) or 48))
                for a in created_accounts
            ]

        if 0 < len(launch_list) < 4 and not getattr(br_engine, "USER_GAME_UID", ""):
            br_engine.TEAM_BOTS = len(launch_list)
            br_engine.TEAM_SIZE = len(launch_list)
        total_squads = max(1, (len(launch_list) + 3) // 4)
        for s_idx in range(total_squads):
            gid_s = f"squad_{s_idx + 1}"
            chunk = launch_list[s_idx * 4:(s_idx + 1) * 4]
            c_ids = [str(item[4]) for item in chunk if item[4] and str(item[4]) != str(item[0])]
            if len(c_ids) == len(chunk) and c_ids:
                ts_s = br_engine._get_team_state(gid_s)
                ts_s["known_uids"].update(c_ids)
                ts_s["fixed_leader"] = min(c_ids)
                ts_s["leader_uid"] = ts_s["fixed_leader"]
        _print_mini_box("SQUAD BOOT", f"Launching {len(launch_list)} bot(s) -> {total_squads} BR Squad(s)", datetime.now().strftime("%H:%M:%S"), _NEO.CYAN)
        for idx, (uid, password, region, fallback_clan, acc_id, nick, lv, ex) in enumerate(launch_list):
            gid = f"squad_{(idx // 4) + 1}"
            bot_state.register_account(
                uid=acc_id, nickname=nick, region=region,
                level=lv, exp=ex, likes=0, auth_uid=uid,
                group_id=gid, clan_id=fallback_clan or "",
            )
            bot_state.update_status(acc_id, "CONNECTING", 0)
            task = asyncio.create_task(br_engine.account_loop_guest(
                uid, password, region_override=region,
                clan_override=fallback_clan, group_id=gid
            ))
            bot_state.account_workers[uid] = task
            await asyncio.sleep(0.35)

    web_app = create_web_app()
    runner = aiohttp.web.AppRunner(web_app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, WEB_HOST, WEB_PORT)
    await site.start()
    print_success(f"Web Dashboard Online -> http://localhost:{WEB_PORT}")

    print_rule(" ⚡ Neon Terminal Studio · All Systems Online ⚡ ", color=_NEO.VIOLET)
    try:
        while True:
            await asyncio.sleep(1)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print_warning("Shutting down all bots...")
        for t in list(bot_state.account_workers.values()):
            t.cancel()
        await asyncio.gather(*bot_state.account_workers.values(), return_exceptions=True)
    finally:
        try:
            await runner.cleanup()
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)
        try:
            await br_engine.client.aclose()
        except Exception as _exc:
            logger.debug("Suppressed error in ariyan_parallel_app.py: %s", _exc)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print_warning("GOODx BR System stopped.")
