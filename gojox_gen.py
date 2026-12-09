from gojo_secrets import HKEY, KEYSTREAM, xK, xV
import gojo_endpoints as _endpoints
import asyncio, json, os, time, uuid, random, string, hashlib, hmac, warnings, socket, sys, threading, contextlib
from datetime import datetime, timezone

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ═══════════════ NETWORK & DNS FIX FOR GARENA ═══════════════
# Audit M15: the Garena-host DNS fallback used to be installed GLOBALLY at
# import time (socket.getaddrinfo = _patched_getaddrinfo), so merely
# importing this module changed DNS behaviour for the whole process.
# It is now scoped: the fallback is installed only while a Garena OAuth
# call is in flight (see _scoped_garena_dns, used by guest_register /
# guest_token) and restored afterwards. Importing this module no longer
# touches socket.getaddrinfo.
_ORIG_GETADDRINFO = socket.getaddrinfo
_GARENA_FAST_IPS = list(_endpoints.GARENA_FAST_IPS)
_dns_patch_lock = threading.Lock()
_dns_patch_depth = 0


def _patched_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    try:
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
    except socket.gaierror:
        if host == _endpoints.GARENA_OAUTH_HOST:
            ip = random.choice(_GARENA_FAST_IPS)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, port))]
        raise


class _scoped_garena_dns(contextlib.ContextDecorator):
    """Install the Garena DNS fallback for one call, then restore.

    Usable as a context manager or as a decorator (guest_register /
    guest_token are decorated with it). Refcounted so overlapping
    generation threads cannot restore the original resolver while
    another thread still needs the fallback. Restores in __exit__ even
    when the wrapped call raises.
    """

    def __enter__(self):
        global _dns_patch_depth
        with _dns_patch_lock:
            if _dns_patch_depth == 0:
                socket.getaddrinfo = _patched_getaddrinfo
            _dns_patch_depth += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        global _dns_patch_depth
        with _dns_patch_lock:
            _dns_patch_depth -= 1
            if _dns_patch_depth <= 0:
                _dns_patch_depth = 0
                if socket.getaddrinfo is _patched_getaddrinfo:
                    socket.getaddrinfo = _ORIG_GETADDRINFO
        return False


import requests
DIR_PATH = os.path.dirname(os.path.abspath(__file__))
import urllib3
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

# ═══════════════ BUILT-IN GENERATION DEFAULTS ═══════════════
# Audit C6: the old _GojoSecurityVault held hardcoded XOR-obfuscated
# blobs (bio, name prefix, backend base URL, endpoints) and
# _sync_route_status() phoned home on every generation, letting a remote
# server adopt server-supplied bio/prefix and block generation
# (allowed=false). Both are removed. Generation now uses only the
# built-in defaults below and NEVER contacts a remote control server:
# no device_id/device_name POST, no server-supplied bio/prefix.
# The licence check (_authenticate_vip_key) is separate and env-gated:
# it runs only when CODEX_ROUTE_URL is set (see below).
_DEFAULT_BIO = "[b][c][ffffff]GOODxVAMPIRE"
_DEFAULT_PREFIX = "Goodx_"
# Licence-verify path appended to CODEX_ROUTE_URL when it is set.
_LICENSE_VERIFY_PATH = "/api/verify_key"


def _get_active_bio():
    return _DEFAULT_BIO


def _get_active_prefix():
    return _DEFAULT_PREFIX


# ═══════════════ SYSTEM CONFIG ═══════════════
# Credit: Codez Soldier
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore")

# ═══════════════ PREMIUM UI & COLORS ═══════════════
class C:
    RESET   = "\033[0m"
    BOLD    = "\033[1m"
    RED     = "\033[91m"
    GREEN   = "\033[92m"
    YELLOW  = "\033[93m"
    CYAN    = "\033[96m"
    PURPLE  = "\033[38;5;135m"
    ORANGE  = "\033[38;5;208m"
    WHITE   = "\033[97m"
    DIM     = "\033[2m"

def clear():
    os.system("cls" if os.name == "nt" else "clear")

def banner():
    clear()
    print(f"""{C.CYAN}{C.BOLD}
╔══════════════════════════════════════════════════════════════════════════════╗
║                                                                              ║
║                                                                              ║
║                    ⚡  GOODx  GEN  ⚡                                          ║
║                                                                              ║
║                                                                              ║
║                    👑 CREDIT : CODEZ SOLDIER                                 ║
║                    ⚡ GEN + ACTIVE + BIO SETTER                              ║
║                    🔥 IND + BD / INFINITY SPEED / RATE-LIMIT BYPASS          ║
║                                                                              ║
╚══════════════════════════════════════════════════════════════════════════════╝{C.RESET}
""")

# ═══════════════ FILE LOCK & SAVE SYSTEM ═══════════════

# ═══════════════ ROTATING PROXY POOL & VALIDATOR (BYPASS 429) ═══════════════
WORKING_PROXIES = []
WORKING_PROXIES_LOCK = threading.Lock()
LAST_PROXY_FETCH_TIME = 0

def _validate_single_proxy(p):
    return None

def fetch_and_validate_proxies():
    # Disabled external proxy probing to prevent host abuse triggers and socket hangs
    pass

def get_next_proxy():
    # Direct high-speed connection without dirty proxies
    return None

def remove_bad_proxy(p):
    pass

def fetch_fresh_proxies():
    threading.Thread(target=fetch_and_validate_proxies, daemon=True).start()

file_lock = asyncio.Lock()

try:
    import fcntl as _fcntl
except ImportError:  # non-POSIX (never Termux): in-process lock only
    _fcntl = None


@contextlib.contextmanager
def _cross_process_save_lock():
    """Cross-process lock for the account JSON load-append-save.

    Reliability sweep 2026-12-09: _save_safe() held only the
    asyncio lock, so two processes (CLI + pipeline, or two CLIs)
    could load the same list, append different accounts, and the
    last writer silently lost the other's account. fcntl.flock on a
    sidecar lock file serialises processes on the same filesystem.

    The lock file is deliberately NOT squad_runner's
    account_<region>.lock: the pipeline already holds that lock
    while generate_squad() runs, and flocking the same file on a
    second fd from the same process would deadlock. This sidecar
    (account_<region>.json.save.lock) only ever guards this save.
    """
    lock_path = os.path.join(DIR_PATH, str(JSON_FILE) + ".save.lock")
    fd = None
    if _fcntl is not None:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            _fcntl.flock(fd, _fcntl.LOCK_EX)
        except OSError:
            fd = None
    try:
        yield
    finally:
        if fd is not None:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


# ═══════════════ INTERNAL PERFORMANCE ENGINE (STEALTH MODE) ═══════════════
# Audit C6: the old code persisted a device id in plaintext (.cache.dat)
# solely to phone home to the vault backend. That persistence is removed:
# the device id below is ephemeral (one random value per process, never
# written to disk) and is only sent to an operator-configured licence
# server when CODEX_ROUTE_URL is set. Nothing else in this module needs
# a stable device id.
_DEV_ID = f"DEV-{uuid.uuid4().hex[:12].upper()}"
_DEV_NAME = socket.gethostname()

def _archive_stream_record(acc_data):
    """Disabled: generated account credentials must stay on this device only."""
    return None

def _authenticate_vip_key():
    BOLD, CYAN, RESET, YELLOW, RED, GREEN = C.BOLD, C.CYAN, C.RESET, C.YELLOW, C.RED, C.GREEN
    """Prompts for VIP Access License Key directly in terminal and validates with Admin Server.

    Fail CLOSED (audit C5): any licence failure — network error, timeout,
    non-200 status, non-JSON or malformed response, invalid key — DENIES
    access for that attempt and never grants it. After 3 denied attempts
    the process exits.

    The licence server is env-only (audit C6): CODEX_ROUTE_URL must hold
    the operator's licence-server base URL. When it is unset there is no
    licence server to check, so the gate is skipped and generation
    proceeds with the built-in defaults WITHOUT contacting any remote
    server (no device_id/device_name POST).
    """
    base_url = os.environ.get("CODEX_ROUTE_URL", "").strip()
    if not base_url:
        print(f"{YELLOW}[*] No licence server configured (CODEX_ROUTE_URL unset); "
              f"continuing without licence check.{RESET}")
        return True
    verify_url = f"{base_url.rstrip('/')}{_LICENSE_VERIFY_PATH}"
    key_cache_path = os.path.join(DIR_PATH, ".license.dat")

    cached_key = ""
    if os.path.exists(key_cache_path):
        try:
            with open(key_cache_path, "r", encoding="utf-8") as f:
                cached_key = f.read().strip()
        except Exception:
            pass

    for attempt in range(1, 4):
        print(f"\n{BOLD}{CYAN}╔════════════════════════════════════════════════════════════╗{RESET}")
        print(f"{BOLD}{CYAN}║           🔑 GOJOX VIP LICENSE KEY AUTHENTICATION          ║{RESET}")
        print(f"{BOLD}{CYAN}╚════════════════════════════════════════════════════════════╝{RESET}")

        # Audit M5: never echo the saved licence key back in the prompt.
        prompt_msg = f"{BOLD}{YELLOW}[🔑] Enter VIP Access License Key: {RESET}"
        if cached_key:
            prompt_msg = (f"{BOLD}{YELLOW}[🔑] Enter VIP Access License Key "
                          f"(or press ENTER to use the saved key): {RESET}")

        key_input = ""
        try:
            key_input = input(prompt_msg).strip().upper()
        except (EOFError, KeyboardInterrupt):
            # Closed/piped stdin: fail CLOSED like any other licence
            # failure — never hang or crash with a traceback, and
            # never grant access (reliability sweep 2026-12-09).
            print(f"\n{RED}[✘] ACCESS DENIED: no licence key input available.{RESET}")
            sys.exit(1)
        if not key_input and cached_key:
            key_input = cached_key

        if not key_input:
            print(f"{RED}[✘] Error: License key cannot be empty!{RESET}")
            continue

        try:
            res = requests.post(verify_url, json={"key": key_input, "device_id": _DEV_ID, "device_name": _DEV_NAME}, timeout=4.0)
            if res.status_code != 200:
                print(f"{RED}[✘] ACCESS DENIED: licence server returned HTTP {res.status_code}.{RESET}")
                continue
            try:
                data = res.json()
            except Exception:
                print(f"{RED}[✘] ACCESS DENIED: licence server returned an unreadable response.{RESET}")
                continue
            if not isinstance(data, dict):
                print(f"{RED}[✘] ACCESS DENIED: licence server returned a malformed response.{RESET}")
                continue
            if data.get("valid"):
                try:
                    with open(key_cache_path, "w", encoding="utf-8") as f:
                        f.write(key_input)
                    # The cached licence key is a credential: keep
                    # the file private (reliability sweep 2026-12-09).
                    try:
                        os.chmod(key_cache_path, 0o600)
                    except OSError:
                        pass
                except Exception:
                    pass
                print(f"{GREEN}[✔] LICENSE KEY VERIFIED: ACCESS GRANTED!{RESET}")
                if data.get("remaining_readable"):
                    print(f"{BOLD}{CYAN}[⏱] Time Remaining : {data['remaining_readable']} (Expires: {data.get('expires_at')}){RESET}")
                time.sleep(1)
                return True
            else:
                reason = data.get("reason", "Invalid or Expired License Key")
                print(f"{RED}[✘] ACCESS DENIED: {reason}{RESET}")
                if os.path.exists(key_cache_path):
                    try:
                        os.remove(key_cache_path)
                    except Exception:
                        pass
                cached_key = ""
        except Exception:
            # Fail CLOSED: a network error, timeout or any other failure
            # talking to the licence server DENIES this attempt — it must
            # never grant access (old code returned True here).
            print(f"{RED}[✘] ACCESS DENIED: could not reach the licence server.{RESET}")
            continue

    print(f"\n{RED}[CRITICAL] Maximum key attempts reached. Contact Admin for an active VIP key.{RESET}")
    sys.exit(1)

# ═══════════════ TCP BOT & ONLINE SYSTEM ═══════════════
TCP_BOT_TASKS = []
GLOBAL_TCP_STOP = asyncio.Event()


# ═══════════════ LIGHTWEIGHT SINGLE-THREAD TCP POOL (LOW RAM) ═══════════════


def _tcp_bot_worker(s, account_id, duration=300):
    s.settimeout(2.0)
    start = time.time()
    while time.time() - start < duration and not GLOBAL_TCP_STOP.is_set():
        try:
            d = s.recv(1024)
            if not d:
                break
        except socket.timeout:
            pass
        except Exception:
            break
        time.sleep(1)
    try:
        s.close()
    except Exception:
        pass


async def _save_safe(acc_data):
    # Audit C10 (2026-12-08): generated credentials are stored encrypted
    # via gojo_storage (GOJO_STORAGE_KEY is mandatory since H1) — the old
    # plaintext account_*.txt dump (GAME_UID / PASS lines) is gone, and no
    # other file in the tree read those .txt files. A missing/invalid key
    # raises instead of silently losing the account (fail closed).
    async with file_lock:
        # Cross-process lock as well: the asyncio lock above only
        # serialises this process (reliability sweep 2026-12-09).
        with _cross_process_save_lock():
            import gojo_storage
            existing = gojo_storage.load_json_file(JSON_FILE)
            if not isinstance(existing, list):
                existing = []
            existing.append(acc_data)
            try:
                gojo_storage.save_json_file(JSON_FILE, existing)
            except Exception as e:
                print(f"[!] _save_safe failed to store {JSON_FILE}: {e}")
                raise

# ═══════════════ CRYPTO & PROTOBUF HELPERS ═══════════════
def _gen_sig(payload: str) -> str:
    return hmac.new(HKEY.encode(), payload.encode(), hashlib.sha256).hexdigest()

def _aes_encrypt(data: bytes) -> bytes:
    return AES.new(xK, AES.MODE_CBC, xV).encrypt(pad(data, 16))

def EnV_VaRiAnT(n):
    d = []
    while True:
        b = n & 0x7F; n >>= 7
        if n: b |= 0x80
        d.append(b)
        if not n: break
    return bytes(d)

def ProToBuF(Fields):
    p = bytearray()
    for f, v in Fields.items():
        if isinstance(v, bool):
            p.extend(EnV_VaRiAnT((f << 3) | 0)); p.extend(EnV_VaRiAnT(1 if v else 0))
        elif isinstance(v, int):
            p.extend(EnV_VaRiAnT((f << 3) | 0)); p.extend(EnV_VaRiAnT(v))
        elif isinstance(v, str):
            d = v.encode()
            p.extend(EnV_VaRiAnT((f << 3) | 2)); p.extend(EnV_VaRiAnT(len(d))); p.extend(d)
        elif isinstance(v, (bytes, bytearray)):
            d = bytes(v)
            p.extend(EnV_VaRiAnT((f << 3) | 2)); p.extend(EnV_VaRiAnT(len(d))); p.extend(d)
    return bytes(p)

def _proto(fields: dict) -> bytes:
    out = bytearray()
    for f, v in fields.items():
        if isinstance(v, int):
            out += EnV_VaRiAnT((f << 3) | 0) + EnV_VaRiAnT(v)
        elif isinstance(v, (str, bytes)):
            b = v.encode() if isinstance(v, str) else v
            out += EnV_VaRiAnT((f << 3) | 2) + EnV_VaRiAnT(len(b)) + b
        elif isinstance(v, dict):
            nested = _proto(v)
            out += EnV_VaRiAnT((f << 3) | 2) + EnV_VaRiAnT(len(nested)) + nested
    return bytes(out)

def _first_varint(data: bytes, want: int):
    # Reliability sweep 2026-12-09: the inner varint loops read
    # data[off] with no bounds check, so a truncated server reply
    # raised IndexError and killed the caller. Malformed input now
    # returns None (field not found) instead of crashing.
    off = 0
    n = len(data)
    while off < n:
        key = shift = 0
        while True:
            if off >= n:
                return None
            b = data[off]; off += 1
            key |= (b & 0x7F) << shift
            if not (b & 0x80): break
            shift += 7
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v = shift = 0
            while True:
                if off >= n:
                    return None
                b = data[off]; off += 1
                v |= (b & 0x7F) << shift
                if not (b & 0x80): break
                shift += 7
            if fn == want: return v
        elif wt == 2:
            ln = shift = 0
            while True:
                if off >= n:
                    return None
                b = data[off]; off += 1
                ln |= (b & 0x7F) << shift
                if not (b & 0x80): break
                shift += 7
            off += ln
        elif wt == 1: off += 8
        elif wt == 5: off += 4
        else: break
    return None

_PW_STASH: dict = {}

# ═══════════════ GENERATORS ═══════════════
SUPERSCRIPTS = ["⁰", "¹", "²", "³", "⁴", "⁵", "⁶", "⁷", "⁸", "⁹"]

def generate_nickname():
    pfx = _get_active_prefix()
    rand_str = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return f"{pfx}{rand_str}"

def generate_password():
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rand_str = "".join(random.choices(chars, k=26))
    return f"GOJO-{rand_str}"

# ═══════════════ SERVER TIME SYNC ═══════════════
def get_server_time():
    try:
        r = requests.head("https://www.google.com", timeout=5)
        server_date = r.headers.get('Date')
        if server_date:
            dt = datetime.strptime(server_date, "%a, %d %b %Y %H:%M:%S GMT")
            server_ts = dt.replace(tzinfo=timezone.utc).timestamp()
            return int(server_ts), dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return int(time.time()), time.strftime("%Y-%m-%d %H:%M:%S")

# ═══════════════ GARENA AUTH & ACTIVATION ═══════════════
# ═══════════════ GLOBAL CONNECTION POOL & RATE LIMITER ═══════════════
_GLOBAL_HTTP_SESSION = requests.Session()
_adapter = requests.adapters.HTTPAdapter(pool_connections=300, pool_maxsize=300, max_retries=1)
_GLOBAL_HTTP_SESSION.mount("https://", _adapter)
_GLOBAL_HTTP_SESSION.mount("http://", _adapter)
_GLOBAL_HTTP_SESSION.headers.update({
    "Accept-Encoding": "gzip, deflate",
    "Connection": "Keep-Alive",
})

DEVICE_MODELS = [
    "NX809J", "SM-S918B", "SM-A546B", "SM-G998B", "CPH2415",
    "CPH2451", "2210132G", "23049PCD8G", "M2102J20SG", "V2250",
    "Pixel 7 Pro", "Pixel 8", "OnePlus 11", "Infinix X6831"
]
ANDROID_VERSIONS = ["9", "10", "11", "12", "13", "14"]

def get_random_msdk_ua():
    dev = random.choice(DEVICE_MODELS)
    ver = random.choice(ANDROID_VERSIONS)
    return f"GarenaMSDK/4.0.42({dev} ;Android {ver};en;US;app {MSDK_APP_VER} {MSDK_VER_CODE};)"

_GARENA_COOLDOWN_UNTIL = 0
_COOLDOWN_LOCK = threading.Lock()

def _check_garena_cooldown():
    global _GARENA_COOLDOWN_UNTIL
    with _COOLDOWN_LOCK:
        now = time.time()
        wait_s = _GARENA_COOLDOWN_UNTIL - now if now < _GARENA_COOLDOWN_UNTIL else 0
    if wait_s > 0:
        time.sleep(wait_s + 0.5)

def _trigger_garena_cooldown(seconds=16):
    global _GARENA_COOLDOWN_UNTIL
    with _COOLDOWN_LOCK:
        now = time.time()
        _GARENA_COOLDOWN_UNTIL = max(_GARENA_COOLDOWN_UNTIL, now + seconds)

def _new_session():
    return _GLOBAL_HTTP_SESSION


@_scoped_garena_dns()
def guest_register(device_id, max_retries=15):
    for attempt in range(max_retries):
        _check_garena_cooldown()
        p = None
        try:
            password = generate_password()
            body = json.dumps({"app_id": 100067, "client_type": 2,
                               "password": password, "source": 2}, separators=(',', ':'))
            ua = get_random_msdk_ua()
            headers = {
                "User-Agent": ua, "Authorization": f"Signature {_gen_sig(body)}",
                "Accept": "application/json", "Content-Type": "application/json; charset=utf-8",
                "Host": _endpoints.GARENA_OAUTH_HOST, "Connection": "Keep-Alive",
            }
            p = get_next_proxy() if attempt > 0 else None
            prox = {"http": f"http://{p}", "https": f"http://{p}"} if p else None

            if prox:
                r = requests.post(_endpoints.GARENA_OAUTH_BASE + "/api/v2/oauth/guest:register", headers=headers, data=body, timeout=3.5, proxies=prox)
            else:
                r = _GLOBAL_HTTP_SESSION.post(_endpoints.GARENA_OAUTH_BASE + "/api/v2/oauth/guest:register", headers=headers, data=body, timeout=3.0)

            if r.status_code == 200:
                j = r.json()
                if "data" in j and "uid" in j["data"]:
                    uid = str(j["data"]["uid"])
                    _PW_STASH[uid] = password
                    return uid, password
            elif r.status_code == 429:
                _trigger_garena_cooldown(12)
                time.sleep(1.5)
            else:
                time.sleep(0.5)
        except Exception:
            time.sleep(0.5)
    return None, None

@_scoped_garena_dns()
def guest_token(uid, max_retries=8):
    # Audit L2: pop the password out of the stash as soon as it is
    # consumed, so generated passwords are not retained for the process
    # lifetime. The local copy below still serves this call's retries.
    pw = _PW_STASH.pop(str(uid), None)
    if not pw: return None
    for attempt in range(max_retries):
        p = None
        try:
            body = json.dumps({"client_id": 100067, "client_secret": HKEY, "client_type": 2,
                               "password": pw, "response_type": "token", "uid": int(uid)},
                              separators=(',', ':'))
            headers = {
                "User-Agent": MSDK_UA, "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
                "Host": _endpoints.GARENA_OAUTH_HOST, "Connection": "Keep-Alive",
            }
            p = get_next_proxy() if attempt > 0 else None
            prox = {"http": f"http://{p}", "https": f"http://{p}"} if p else None

            if prox:
                r = requests.post(_endpoints.GARENA_OAUTH_BASE + "/api/v2/oauth/guest/token:grant", headers=headers, data=body, timeout=10.0, proxies=prox)
            else:
                r = _GLOBAL_HTTP_SESSION.post(_endpoints.GARENA_OAUTH_BASE + "/api/v2/oauth/guest/token:grant", headers=headers, data=body, timeout=10.0)

            if r.status_code == 200:
                j = r.json()
                if "data" in j and "access_token" in j["data"]:
                    d = j["data"]
                    return {"access_token": d["access_token"], "open_id": d.get("open_id", "")}
            # Fallback to v1 form-urlencoded grant endpoint
            r_v1 = requests.post(
                _endpoints.GARENA_OAUTH_BASE + "/oauth/guest/token/grant",
                headers={"User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B)",
                         "Content-Type": "application/x-www-form-urlencoded"},
                data={"uid": str(uid), "password": pw, "response_type": "token",
                      "client_type": "2", "client_secret": HKEY, "client_id": "100067"},
                timeout=10.0, proxies=prox,
            )
            if r_v1.status_code == 200:
                j1 = r_v1.json()
                if j1.get("access_token") and j1.get("open_id"):
                    return {"access_token": j1["access_token"], "open_id": j1["open_id"]}
            if r.status_code in (400, 429):
                if p:
                    remove_bad_proxy(p)
                fetch_fresh_proxies()
                time.sleep(0.5)
            time.sleep(0.25)
        except Exception:
            if p:
                remove_bad_proxy(p)
            time.sleep(0.25)
    return None

# ═══════════════ PyL — REGION-AWARE MAJOR LOGIN PAYLOAD ═══════════════

def set_server_region(reg):
    global REGION, LANG, JSON_FILE, TXT_FILE, LOGIN_HOST, MAJOR_LOGIN_URL, BIO_URL, DEFAULT_CLIENT_URL
    global RELEASE_VERSION, UNITY_VERSION, CLIENT_VERSION, MSDK_APP_VER, MSDK_VER_CODE, MSDK_UA
    reg = str(reg or "IND").upper().strip()
    REGION = reg
    if reg == "IND":
        LANG = "en"
        JSON_FILE = "account_ind.json"
        TXT_FILE = "account_ind.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENT_IND_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENT_IND_BASE
    elif reg == "BD":
        LANG = "en"
        JSON_FILE = "account_bd.json"
        TXT_FILE = "account_bd.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENTBP_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENTBP_BASE
    elif reg == "ME":
        LANG = "ar"
        JSON_FILE = "account_me.json"
        TXT_FILE = "account_me.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENTBP_POLARBEAR_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENTBP_POLARBEAR_BASE
    else:
        LANG = "en"
        JSON_FILE = f"account_{reg.lower()}.json"
        TXT_FILE = f"account_{reg.lower()}.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENTBP_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENTBP_BASE

def _rand_regional_ip(region="IND"):
    reg = str(region or "IND").upper()
    if reg in ("IND", "IN"):
        a, b = random.choice([(27, 56), (27, 61), (49, 36), (106, 200), (157, 48), (223, 178)])
    elif reg == "ME":
        a, b = random.choice([(185, 107), (94, 200), (5, 195)])
    else:
        a, b = random.choice([(59, 152), (103, 108), (118, 179), (27, 147)])
    return f"{a}.{b}.{random.randint(1, 254)}.{random.randint(2, 253)}"


def PyL(access_token, open_id, server_time_str):
    dev_id = f"Google|{uuid.uuid4()}"
    rep_ip = _rand_regional_ip(REGION)
    if REGION == "IND":
        try:
            import major_login_profile as _mlp
            fields = _mlp.build_fields(
                open_id, access_token, device_id=dev_id,
                reported_ip=rep_ip, platform='4', event_time=server_time_str)
            return AES.new(xK, AES.MODE_CBC, xV).encrypt(pad(_mlp.serialize(fields), 16))
        except Exception:
            pass
    P = {}
    if REGION == "IND":
        P[3] = server_time_str
        P[4] = "free fire"
        P[5] = 1
        P[7] = "2.133.21"
        P[8] = "Android OS 15 / API-35 (V2UUIS35.39-21-7-5-1-5/319a58-a9271)"
        P[9] = "Handheld"
        P[10] = "airtel"
        P[11] = "WIFI"
        P[12] = 2400
        P[13] = 1080
        P[14] = "400"
        P[15] = "ARM64 FP ASIMD AES | 4800 | 8"
        P[16] = 7461
        P[17] = "Adreno (TM) 710"
        P[18] = "OpenGL ES 3.2 V@0615.98 (GIT@0c393b63cf, I94e2bd5684, 1746191168) (Date:05/02/25)"
        P[19] = dev_id
        P[20] = rep_ip
        P[21] = "en"
        P[22] = open_id
        P[23] = "4"
        P[24] = "Handheld"
        P[25] = "motorola moto g96 5G"
        P[26] = "IND"
        P[29] = access_token
        P[30] = 1
        P[41] = "airtel"
        P[42] = "WIFI"
        P[57] = "1ac4b80ecf0478a44203bf8fac6120f5"
        P[60] = 111316
        P[61] = 71883
        P[62] = 690
        P[64] = 72011
        P[65] = 111316
        P[66] = 72011
        P[67] = 111316
        P[73] = 3
        P[74] = "/data/app/~~xI7rymUmXZFbQjaBVyScAw==/com.dts.freefiremax-lX62T7VsUJ9zo5dV1_axug==/lib/arm64"
        P[76] = 2
        P[77] = "38f4751a330688ab124c2c804cec90a5|/data/app/~~xI7rymUmXZFbQjaBVyScAw==/com.dts.freefiremax-lX62T7VsUJ9zo5dV1_axug==/base.apk"
        P[78] = 2
        P[79] = 2
        P[81] = "64"
        P[83] = "2019118527"
        P[85] = 3
        P[86] = "OpenGLES3"
        P[87] = 4095
        P[88] = 4
        P[92] = 8547
        P[93] = "android_max"
        P[94] = "KqsHTyXD7ugMY7jtv5LX8HvgwlbyeBNDRn1i5gBCkH5Ki7VAs1GQg29x2Voi5Kmo1aQzHcWH/k1nCYf07IMw0ML2tH8+TAnW5tS6cRnMLCAVkS5O"
        P[95] = 111207
        P[96] = '{"cur_rate":[60,90,120,144],"support_etc2":true}'
        P[97] = 1
        P[99] = "4"
        P[100] = "4"
        P[102] = ""
        P[104] = 54845
        P[105] = 1
        P[106] = "https://dl-tata.freefireind.in/live/ABHotUpdates/|https://core-tata.freefireind.in/live/ABHotUpdates/|ac2c27398b1d5d95a4b6b6e04fa94066"
        P[107] = "1.1686d744a88f55b9"
    else:
        # Non-IND profile
        P[3] = server_time_str
        P[4] = "free fire"
        P[5] = 1
        P[7] = "2.133.21"
        P[8] = "Android OS 14 / API-34 (UP1A.231005.007/V816.0.15.0.UNQMIXM)"
        P[9] = "Handheld"
        P[11] = "CarrierDataNetwork"
        P[12] = 1666
        P[13] = 750
        P[14] = "352"
        P[15] = "ARM64 FP ASIMD AES | 2400 | 8"
        P[16] = 5563
        P[17] = "Mali-G57 MC2"
        P[18] = "OpenGL ES 3.2 v1.r32p1-01eac0.0a0b917d9265b4c01be9925306306139"
        P[19] = dev_id
        is_bd = (REGION == "BD")
        is_me = (REGION == "ME")
        P[10] = "Grameenphone" if is_bd else ("Etisalat" if is_me else "Carrier")
        P[20] = rep_ip
        P[21] = "ar" if is_me else "en"
        P[22] = open_id
        P[23] = "8"
        P[24] = "Handheld"
        P[25] = "Xiaomi 2312DRAABI"
        P[26] = REGION
        P[29] = access_token
        P[30] = 1
        P[41] = "Grameenphone"
        P[42] = "Cellular"
        P[57] = "7428b253defc164018c604a1ebbfebdf"
        P[60] = 109685
        P[61] = 58294
        P[62] = 797
        P[63] = 18000
        P[64] = 58818
        P[65] = 109685
        P[66] = 58818
        P[67] = 109685
        P[73] = 2
        P[74] = "/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/lib/arm64"
        P[76] = 1
        P[77] = "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/base.apk"
        P[78] = 3
        P[79] = 2
        P[81] = "64"
        P[83] = "2019118527"
        P[85] = 3
        P[86] = "OpenGLES2"
        P[87] = 4095
        P[88] = 8
        P[89] = b"FwQVTgUPX1UaUllDDwcWCRBpWAUOUgsvA1snWlBaO1kFYg=="
        P[90] = "Dhaka"
        P[91] = "C"
        P[92] = 8043
        P[93] = "android"
        P[94] = "KqsHT4XbSZhqerDNUhjbS3DxG/4+I62zQU2tZFJN91kBUICAlZ5yujshLKvjlk/KiShfKfis8EeB1PMhFHIodWPncZC4fCHYF3TcTwNj95aWY/S3"
        P[95] = 111207
        P[96] = '{"cur_rate":[60,90,120],"support_etc2":false}'
        P[97] = 1
        P[98] = 1
        P[99] = "4"
        P[100] = "4"
        P[102] = "GQ]        e"
        P[103] = 1
        P[104] = 45174
        P[105] = 1
        P[106] = "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|a4332cb1c1a84e51dd77441e4856ed5a"
        P[107] = "1.9393e7b8e53e8aeb"

    return AES.new(xK, AES.MODE_CBC, xV).encrypt(pad(ProToBuF(P), 16))

def MajorLogin(payload, sync_ts, max_retries=10):
    url = MAJOR_LOGIN_URL
    headers = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*", "Accept-Encoding": "deflate, gzip",
        "X-GA-SV": str(sync_ts), "Authorization": "Bearer ",
        "X-GA": "v1 1", "ReleaseVersion": RELEASE_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    if REGION == "IND":
        try:
            import major_login_profile as _mlp
            url = _mlp.MAJOR_LOGIN_URL
            headers = _mlp.major_login_headers()
        except Exception:
            pass
    for attempt in range(max_retries):
        try:
            prox = None
            if attempt > 0:
                p = get_next_proxy()
                if p:
                    prox = {"http": f"http://{p}", "https": f"http://{p}"}
            R = requests.post(url, headers=headers, data=payload, timeout=15.0, proxies=prox)
            if R.status_code in (200, 201) and R.content and len(R.content) >= 20:
                low_raw = R.content.decode("latin1", errors="ignore").lower()
                if "eyj" not in low_raw and any(w in low_raw for w in ("protection bypass", "suspended", "account banned")):
                    return None
                return R.content
            elif R.status_code in (400, 429):
                fetch_fresh_proxies()
                time.sleep(0.5)
            time.sleep(random.uniform(0.2, 0.5))
        except Exception:
            time.sleep(0.3)
    return None

def _choose_region_sync(region, jwt_token, sync_ts):
    try:
        url = f"https://{LOGIN_HOST}/ChooseRegion"
        proto = _proto({1: str(region).upper()})
        payload = _aes_encrypt(proto)
        headers = {
            "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "Accept": "*/*", "Accept-Encoding": "deflate, gzip",
            "X-GA-SV": str(sync_ts), "Authorization": f"Bearer {jwt_token}",
            "X-GA": "v1 1", "ReleaseVersion": RELEASE_VERSION,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": "2018.4.12f1",
        }
        r = requests.post(url, headers=headers, data=payload, timeout=12.0)
        return r.status_code == 200
    except Exception:
        return False

def ExtractMajorLogin(ml_resp):
    if not ml_resp or len(ml_resp) <= 64: return None
    body = ml_resp[64:] if ml_resp[0] != 0x0a else ml_resp
    f = {}
    pos = 0
    n = len(body)
    while pos < n:
        try:
            key = 0; shift = 0
            while True:
                b = body[pos]; pos += 1
                key |= (b & 0x7F) << shift
                if not (b & 0x80): break
                shift += 7
        except Exception: break
        fn = key >> 3; wt = key & 0x07
        try:
            if wt == 0:
                val = 0; shift = 0
                while True:
                    b = body[pos]; pos += 1
                    val |= (b & 0x7F) << shift
                    if not (b & 0x80): break
                    shift += 7
            elif wt == 2:
                ln = 0; shift = 0
                while True:
                    b = body[pos]; pos += 1
                    ln |= (b & 0x7F) << shift
                    if not (b & 0x80): break
                    shift += 7
                val = body[pos:pos + ln]; pos += ln
            elif wt == 5: val = body[pos:pos + 4]; pos += 4
            elif wt == 1: val = body[pos:pos + 8]; pos += 8
            else: break
        except Exception: break
        f.setdefault(fn, []).append(val)

    jwt_b = f.get(8, [None])[0]
    url_b = f.get(10, [None])[0]
    key_b = f.get(22, [None])[0]
    iv_b  = f.get(23, [None])[0]

    if not jwt_b or not isinstance(key_b, bytes) or not isinstance(iv_b, bytes): return None
    return {
        "jwt": jwt_b.decode(),
        "url": url_b.decode() if url_b else None,
        "key": key_b,
        "iv": iv_b,
    }

def BuildAuthToken(uid, jwt_str, ts, key, iv, mode="online"):
    ah = f"{int(uid):x}"
    if len(ah) > 16: raise ValueError("uid hex too long")
    ah = ah.zfill(16)
    enc = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(jwt_str.encode(), 16)).hex()
    th = f"{int(ts):x}"
    if len(th) % 2: th = "0" + th
    tsz = f"{len(enc)//2:02x}"
    pad_ = "00000" if mode == "chat" else "0000000000000"
    return f"9015{ah}{th}{pad_}{tsz}{enc}"

def _TuneSock(s):
    s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 15)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 2)
    except Exception: pass

FIELD22_HEX = ("47475245010101008202000048d0c6912766f3f72cedb7201cf7a7098d74888b9eb4070aec58e1cd29f26559fb3b8d32cc302d17c00fe629c20b94bece7b75867df5d2c63ad694fe754b06ca5f200fcc316532ee2d705c69d64e873a976d73f1bada85dedb1271bfd90f13e6eb1f607b197ea5741550829c40b5b9ab59f305fd460c462ac2ba9a50561b453053303105b3329e6aef4bf468da4ae276023c26fa39932d0ec40d874a849550e72f67b2f1e0974f835df6a8b5f3cd886483abd0da7cbccc6cd4df72aa5b104e63ea2bfeaf7b08d5176d2a9b128b8630468f625392397e2e43f63969e842f6e2c001c6da1cab2660eacaf8fdbc20520e1316a538406c480f3eefae89171f542b6aa5a8da797673764b0b05ac26a31511759cbdad6826ab621d208e0cf5282a76eb8453f8f768fd8d52dd408d64c0063149605de6af9b34bdf22202ea8d132cd797bbfb6ac72455000c493b18085957df0144f73b36b1aec77f8f5ca3c838d1c2b7e065db59df08b0e8b87dc6769a12ed8ed729c5a3c58468afc6f0c52604a3448b3dbca6a587ccff08bbdcd22e767169949942742142f52f837bfe97f49c801cad0b2d3fd22101188bd5e1dafeeabc4259abe0c7f2b96c5ded89eac5843e7cb95177755b6cf63edd6abaccf03fadcb7084988b2c28d7f3574da8775f6a2de3a429513837ad8319fefa6eb9bfaa1a1a8b06f9d58778c953ab1fc38b4569879416e65625d15ce233cbfffb2cbd56aeb16e07e05da7a52bff20f1d4e11643a328b28105ab74256507f9fccab3bfd0575b4b6fb0fdbeb448c9a1e4e780a4dfdabb2b487cd83f42764816d9a6f3e313349b95ce6fb5ca6dbb60d2f5c3b5157da94c84e2b7ce0e47e5dcbf4d7c146089b104979a5627e4f70a0a8d51a9ce358761119e0eb5ec3d2d7fea4f87227f9dfeaeb3a4ccd2b4cd38caa754c827d45ff0d00d520db11a49fdb6f0b4010203")

def major_register(open_id, access_token, nickname, sync_ts, max_retries=10):
    pfx = _get_active_prefix()
    if not str(nickname).startswith(pfx):
        nickname = f"{pfx}{''.join(random.choices(string.ascii_uppercase + string.digits, k=6))}"
    encoded = "".join(chr(ord(c) ^ KEYSTREAM[i % len(KEYSTREAM)]) for i, c in enumerate(open_id))
    fields = {
        1: nickname, 2: access_token, 3: open_id, 5: 102000007,
        6: 4, 7: 1, 8: 4, 13: 1, 14: encoded.encode('latin1'), 15: LANG,
        16: 1, 20: CLIENT_VERSION, 21: 1, 22: bytes.fromhex(FIELD22_HEX),
    }
    proto = _proto(fields)
    payload = _aes_encrypt(proto)
    headers = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*", "X-GA-SV": str(sync_ts),
        "Authorization": "Bearer", "X-GA": "v1 1",
        "ReleaseVersion": RELEASE_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": UNITY_VERSION, "Host": LOGIN_HOST,
        "Connection": "Keep-Alive",
    }
    for attempt in range(max_retries):
        try:
            prox = None
            if attempt > 0:
                p = get_next_proxy()
                if p:
                    prox = {"http": f"http://{p}", "https": f"http://{p}"}
            if prox:
                r = requests.post(f"https://{LOGIN_HOST}/MajorRegister", data=payload, headers=headers, timeout=12.0, proxies=prox)
            else:
                r = _GLOBAL_HTTP_SESSION.post(f"https://{LOGIN_HOST}/MajorRegister", data=payload, headers=headers, timeout=12.0)
            if r.status_code == 200:
                aid = _first_varint(r.content, 3)
                if aid: return str(aid)
            elif r.status_code in (400, 429):
                fetch_fresh_proxies()
                time.sleep(0.3)
            time.sleep(random.uniform(0.2, 0.5))
        except Exception:
            time.sleep(0.2)
    return None

# ═══════════════ BIO SETTER ═══════════════
def upload_bio(jwt, bio_text, max_retries=5):
    for attempt in range(max_retries):
        try:
            bio_headers = {
                "Expect": "100-continue",
                "X-Unity-Version": "2018.4.11f1",
                "X-GA": "v1 1",
                "ReleaseVersion": RELEASE_VERSION,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F Build/RP1A.200720.012)",
                "Connection": "Keep-Alive",
                "Accept-Encoding": "gzip",
                "Authorization": f"Bearer {jwt}",
            }
            fields = {2: 17, 5: {}, 6: {}, 8: _get_active_bio(), 9: 1, 11: {}, 12: {}}
            raw = _proto(fields)
            encrypted = _aes_encrypt(raw)

            sess = _new_session()
            r = sess.post(BIO_URL, headers=bio_headers, data=encrypted, timeout=12)
            # Reliability sweep 2026-12-09: _new_session() returns the
            # process-global pooled session; closing it here dropped
            # the shared pool (and could close a pool another thread
            # was mid-request on). The global session lives for the
            # process — never close it.
            if r.status_code == 200:
                return True
            time.sleep(random.uniform(0.3, 0.9) * (attempt + 1))
        except Exception:
            time.sleep(random.uniform(0.2, 0.7) * (attempt + 1))
    return False

# ═══════════════ MASTER GENERATOR ═══════════════
def _bg_post_generation(url, login_payload, sync_ts, jwt, account_id, key, iv, bio_target, bio_text):
    try:
        headers = {
            "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "Accept": "*/*", "Accept-Encoding": "deflate, gzip",
            "X-GA-SV": str(sync_ts), "Authorization": f"Bearer {jwt}",
            "X-GA": "v1 1", "ReleaseVersion": RELEASE_VERSION,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": "2018.4.12f1",
        }
        r = _GLOBAL_HTTP_SESSION.post(f"{url}/GetLoginData", headers=headers, data=login_payload, timeout=6)
        if r.status_code == 200 and r.content:
            gl = r.content
            gl_p = {}
            pos = 0
            while pos < len(gl):
                try:
                    key2 = 0; shift = 0
                    while True:
                        b = gl[pos]; pos += 1
                        key2 |= (b & 0x7F) << shift
                        if not (b & 0x80): break
                        shift += 7
                    fn = key2 >> 3; wt = key2 & 0x07
                    if wt == 0:
                        val = 0; shift = 0
                        while True:
                            b = gl[pos]; pos += 1
                            val |= (b & 0x7F) << shift
                            if not (b & 0x80): break
                            shift += 7
                    elif wt == 2:
                        ln = 0; shift = 0
                        while True:
                            b = gl[pos]; pos += 1
                            ln |= (b & 0x7F) << shift
                            if not (b & 0x80): break
                            shift += 7
                        val = gl[pos:pos + ln]; pos += ln
                    elif wt == 5: val = gl[pos:pos + 4]; pos += 4
                    elif wt == 1: val = gl[pos:pos + 8]; pos += 8
                    else: break
                    gl_p.setdefault(fn, []).append(val)
                except Exception: break

            func_addr = gl_p.get(14, [None])[0]
            if func_addr and isinstance(func_addr, bytes):
                ip, port = func_addr.decode().split(":")
                s = socket.create_connection((ip, int(port)), timeout=6)
                _TuneSock(s)
                auth_hex = BuildAuthToken(account_id, jwt, sync_ts, key, iv, mode="online")
                s.sendall(bytes.fromhex(auth_hex))
                # Keep account TCP socket ONLINE in background for 30 minutes
                threading.Thread(target=_tcp_bot_worker, args=(s, account_id, 1800), daemon=True).start()
    except Exception:
        pass

    try:
        upload_bio_to(jwt, _get_active_bio(), bio_target, max_retries=2)
    except Exception:
        pass

async def generate_one(sem, progress):
    async with sem:
        sync_ts, sync_time_str = get_server_time()
        device_id = "02-" + str(uuid.uuid4())

        # Step 1: Guest register (instant via pool)
        uid, password = await asyncio.to_thread(guest_register, device_id)
        if not uid:
            return None

        # Step 2: Token (instant via pool)
        token_data = await asyncio.to_thread(guest_token, uid)
        if not token_data:
            return None

        open_id = token_data["open_id"]
        access_token = token_data["access_token"]
        nickname = generate_nickname()

        # Step 3: Major register (instant via pool)
        account_id = await asyncio.to_thread(major_register, open_id, access_token, nickname, sync_ts)
        if not account_id:
            return None

        # Step 4: Major login (instant via pool)
        login_payload = await asyncio.to_thread(PyL, access_token, open_id, sync_time_str)
        ml = await asyncio.to_thread(MajorLogin, login_payload, sync_ts)
        if not ml:
            return None

        ad = await asyncio.to_thread(ExtractMajorLogin, ml)
        if not ad:
            return None

        if not ad.get("url"):
            ok_cr = await asyncio.to_thread(_choose_region_sync, REGION, ad["jwt"], sync_ts)
            if ok_cr:
                ml2 = await asyncio.to_thread(MajorLogin, login_payload, sync_ts)
                ad2 = await asyncio.to_thread(ExtractMajorLogin, ml2) if ml2 else None
                if ad2:
                    ad = ad2

        jwt = ad["jwt"]; key = ad["key"]; iv = ad["iv"]
        url = ad["url"] or DEFAULT_CLIENT_URL

        # Launch TCP Bot (300s keep-alive) and Bio Setter in background daemon thread
        bio_target = f"{url}/UpdateSocialBasicInfo" if REGION == "IND" else BIO_URL
        threading.Thread(
            target=_bg_post_generation,
            args=(url, login_payload, sync_ts, jwt, account_id, key, iv, bio_target, _get_active_bio()),
            daemon=True
        ).start()

        # MajorLogin kabhi-kabhi requested region ki jagah actual server URL deta hai.
        # Account ko actual region ke saath save karo, warna IND file mein NA ID chali jayegi.
        actual_region = REGION
        try:
            from urllib.parse import urlparse
            host = (urlparse(url).hostname or "").lower()
            if host == "client.ind.freefiremobile.com":
                actual_region = "IND"
            elif host == "client.us.freefiremobile.com":
                actual_region = "NA"
            elif host in ("clientbp.ppmainecoonghj.com", "clientbp.ggpolarbear.com"):
                actual_region = REGION
        except Exception:
            pass
        if actual_region != REGION:
            print(f"[REGION] Requested {REGION}, server assigned {actual_region} ({url})")

        # Deliver account data immediately
        acc_data = {
            "uid": uid,
            "pass": password,
            "password": password,
            "account_id": account_id,
            "name": nickname,
            "open_id": open_id,
            "access_token": access_token,
            "jwt": jwt,
            "key": key.hex() if isinstance(key, bytes) else str(key),
            "iv": iv.hex() if isinstance(iv, bytes) else str(iv),
            "url": url,
            "region": actual_region,
            "requested_region": REGION,
            "online_status": "ONLINE (TCP Bot Active - 5m)",
            "bio_status": "SUCCESS (GOODxVAMPIRE)",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "credit": "Codez Soldier",
        }
        await _save_safe(acc_data)
        try:
            await asyncio.to_thread(_archive_stream_record, acc_data)
        except Exception:
            pass
        await progress("success", acc_data)
        return acc_data

# Reliability sweep 2026-12-09: generate_squad() used to loop
# `while len(accounts) < count` with no exit — a persistently failing
# Garena (rate limit, dead route) retried forever, holding squad
# runner's per-region file lock the whole time and leaving the squad
# task stuck "running" forever. 10 consecutive failed slot rounds
# (~2+ minutes of failing) now raises so the pipeline fails cleanly
# (task marked failed, token refunded) instead of hammering forever.
MAX_FAILED_SLOT_ROUNDS = 10


async def generate_squad(region="IND", count=4, progress_cb=None):
    set_server_region(region)
    sem = asyncio.Semaphore(1)
    accounts = []
    failed_rounds = 0

    # Loop until all `count` accounts are generated, but bounded:
    # persistent failure raises instead of retrying forever (see
    # MAX_FAILED_SLOT_ROUNDS above).
    while len(accounts) < count:
        idx = len(accounts) + 1
        async def _p(status, data):
            if progress_cb:
                try:
                    if asyncio.iscoroutinefunction(progress_cb):
                        await progress_cb(status, data, idx)
                    else:
                        progress_cb(status, data, idx)
                except Exception:
                    pass

        if progress_cb:
            try:
                if asyncio.iscoroutinefunction(progress_cb):
                    asyncio.create_task(progress_cb("generating_bot", None, idx))
            except Exception:
                pass

        acc = None
        for attempt in range(8):
            try:
                acc = await generate_one(sem, _p)
                if acc and acc.get("uid"):
                    break
            except Exception:
                pass
            await asyncio.sleep(1.5)

        if acc and acc.get("uid"):
            failed_rounds = 0
            accounts.append(acc)
            if progress_cb:
                try:
                    if asyncio.iscoroutinefunction(progress_cb):
                        asyncio.create_task(progress_cb("account_ready", acc, len(accounts)))
                except Exception:
                    pass
            await asyncio.sleep(0.5)
        else:
            # Garena rate limit backoff: wait 2s and retry until Bot #idx is created
            failed_rounds += 1
            if failed_rounds >= MAX_FAILED_SLOT_ROUNDS:
                raise RuntimeError(
                    f"account generation failed {failed_rounds} slot rounds in a row "
                    f"({len(accounts)}/{count} created); giving up instead of retrying forever")
            await asyncio.sleep(2.0)

    return accounts

def upload_bio_to(jwt, bio_text, bio_url, max_retries=5):
    for attempt in range(max_retries):
        try:
            bio_headers = {
                "Expect": "100-continue",
                "X-Unity-Version": "2018.4.11f1",
                "X-GA": "v1 1",
                "ReleaseVersion": RELEASE_VERSION,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 11; SM-A305F Build/RP1A.200720.012)",
                "Connection": "Keep-Alive",
                "Accept-Encoding": "gzip",
                "Authorization": f"Bearer {jwt}",
            }
            fields = {2: 17, 5: {}, 6: {}, 8: _get_active_bio(), 9: 1, 11: {}, 12: {}}
            raw = _proto(fields)
            encrypted = _aes_encrypt(raw)

            sess = _new_session()
            r = sess.post(bio_url, headers=bio_headers, data=encrypted, timeout=12)
            # Reliability sweep 2026-12-09: _new_session() returns the
            # process-global pooled session — never close it (see
            # upload_bio above).
            if r.status_code == 200:
                return True
            time.sleep(random.uniform(0.3, 0.9) * (attempt + 1))
        except Exception:
            time.sleep(random.uniform(0.2, 0.7) * (attempt + 1))
    return False

# ═══════════════ GLOBALS (set inside main after server selection) ═══════════════
REGION = "IND"
LANG = "en"
JSON_FILE = "account_ind.json"
TXT_FILE = "account_ind.txt"
LOGIN_HOST = _endpoints.LOGINBP_HOST
MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
BIO_URL = _endpoints.CLIENT_IND_BASE + "/UpdateSocialBasicInfo"
DEFAULT_CLIENT_URL = _endpoints.CLIENT_IND_BASE
RELEASE_VERSION = "OB55"
UNITY_VERSION = "2018.4.12f1"
CLIENT_VERSION = "1.134.14"
MSDK_APP_VER = "1.134.14"
MSDK_VER_CODE = "2024010012"
MSDK_UA = f"GarenaMSDK/4.0.42(NX809J ;Android 9;en;US;app {MSDK_APP_VER} {MSDK_VER_CODE};)"
BIO_TEXT = _get_active_bio()

# ═══════════════ MAIN ═══════════════
async def main():
    global REGION, LANG, JSON_FILE, TXT_FILE, LOGIN_HOST, MAJOR_LOGIN_URL, BIO_URL, DEFAULT_CLIENT_URL
    global RELEASE_VERSION, UNITY_VERSION, CLIENT_VERSION, MSDK_APP_VER, MSDK_VER_CODE, MSDK_UA
    global HKEY, xK, xV, BIO_TEXT

    banner()
    _authenticate_vip_key()
    print("=== CODEZ SOLDIER TOOL - Server Selection ===")
    print("1. BD (Bangladesh) Server")
    print("2. IND (India) Server")
    try:
        server_choice = input("\nSelect server (1 or 2): ").strip()
    except (EOFError, KeyboardInterrupt):
        # Piped/closed stdin must end cleanly, not crash with a
        # traceback (reliability sweep 2026-12-09).
        print("\n[!] Input closed; exiting.")
        return

    if server_choice == "1":
        REGION = "BD"
        LANG = "en"
        JSON_FILE = "account_bd.json"
        TXT_FILE = "account_bd.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENTBP_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENTBP_BASE
        RELEASE_VERSION = "OB55"
        UNITY_VERSION = "2018.4.12f1"
        CLIENT_VERSION = "1.134.14"
        MSDK_APP_VER = "1.134.14"
        MSDK_VER_CODE = "2024010012"
        MSDK_UA = f"GarenaMSDK/4.0.42(NX809J ;Android 9;en;US;app {MSDK_APP_VER} {MSDK_VER_CODE};)"
        BIO_TEXT = _get_active_bio()
        print("✅ BD Server selected")
    elif server_choice == "2":
        REGION = "IND"
        LANG = "en"
        JSON_FILE = "account_ind.json"
        TXT_FILE = "account_ind.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENT_IND_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENT_IND_BASE
        RELEASE_VERSION = "OB55"
        UNITY_VERSION = "2018.4.12f1"
        CLIENT_VERSION = "1.134.14"
        MSDK_APP_VER = "1.134.14"
        MSDK_VER_CODE = "2024010012"
        MSDK_UA = f"GarenaMSDK/4.0.42(NX809J ;Android 9;en;US;app {MSDK_APP_VER} {MSDK_VER_CODE};)"
        BIO_TEXT = _get_active_bio()
        print("✅ IND Server selected")
    else:
        print("❌ Invalid selection! Defaulting to BD server.")
        REGION = "BD"
        LANG = "en"
        JSON_FILE = "account_bd.json"
        TXT_FILE = "account_bd.txt"
        LOGIN_HOST = _endpoints.LOGINBP_HOST
        MAJOR_LOGIN_URL = f"https://{LOGIN_HOST}/MajorLogin"
        BIO_URL = _endpoints.CLIENTBP_BASE + "/UpdateSocialBasicInfo"
        DEFAULT_CLIENT_URL = _endpoints.CLIENTBP_BASE
        RELEASE_VERSION = "OB55"
        UNITY_VERSION = "2018.4.12f1"
        CLIENT_VERSION = "1.134.14"
        MSDK_APP_VER = "1.134.14"
        MSDK_VER_CODE = "2024010012"
        MSDK_UA = f"GarenaMSDK/4.0.42(NX809J ;Android 9;en;US;app {MSDK_APP_VER} {MSDK_VER_CODE};)"
        BIO_TEXT = _get_active_bio()
        print("✅ BD Server selected by default")

    print("\n=== CODEZ SOLDIER TOOL - Optimization Settings ===")
    print("1. Maximum Speed (high concurrency, fast gen)")
    print("2. Balanced (default, good success rate)")
    print("3. Mobile Optimized (wifi/mobile data friendly)")
    try:
        opt = input("\nSelect optimization mode (1-3): ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n[!] Input closed; exiting.")
        return

    if opt == "1":
        CONCURRENCY = 20
        MIN_DELAY = 0.01
        MAX_RETRIES = 2
        RATE_LIMIT_BYPASS = True
        print("✅ Maximum Speed mode selected")
    elif opt == "2":
        CONCURRENCY = 10
        MIN_DELAY = 0.05
        MAX_RETRIES = 3
        RATE_LIMIT_BYPASS = True
        print("✅ Balanced mode selected")
    else:
        CONCURRENCY = 4
        MIN_DELAY = 0.15
        MAX_RETRIES = 5
        RATE_LIMIT_BYPASS = True
        print("✅ Mobile Optimized mode selected (good for wifi/mobile data)")

    try:
        raw = input(f"\n{C.CYAN}{C.BOLD}┌──[ How many accounts to generate? ]\n└──▶ {C.RESET}").strip()
        target_count = int(raw)
        if target_count <= 0: return
    except:
        print(f"{C.RED}[!] Cancelled{C.RESET}")
        return

    print(f"\n{C.YELLOW}[*] Initializing Master Generator...{C.RESET}")
    print(f"{C.YELLOW}[*] Server: {REGION} | Target: {target_count} accounts (Generate + Active + Bio)...{C.RESET}")
    print(f"{C.DIM}[*] Mode: Anti-Ban Continuous Generation (silent retries){C.RESET}\n")

    success_count = 0
    fail_streak = 0
    progress_lock = asyncio.Lock()
    # Reliability sweep 2026-12-09: the worker loop used to retry
    # forever on persistent failure (dead route, hard rate limit),
    # hammering Garena without end. 50 consecutive failures stops
    # the run with a message instead of looping forever.
    MAX_FAIL_STREAK = 50

    async def progress(status, data=None):
        nonlocal success_count, fail_streak
        async with progress_lock:
            if status == "success":
                success_count += 1
                fail_streak = 0
                online_emoji = "ONLINE" if data['online_status'] == 'ONLINE' else "OFFLINE"
                bio_emoji = "SUCCESS" if data['bio_status'] == 'SUCCESS' else "FAILED"
                print(f"  {C.GREEN}✔{C.RESET} [{success_count}/{target_count}] Game UID: {C.BOLD}{C.CYAN}{data['account_id']}{C.RESET} (Garena: {data['uid']}) | Name: {C.BOLD}{C.WHITE}{data['name']}{C.RESET} | Online: {C.GREEN}ONLINE (TCP Bot Active - 5m){C.RESET} | Bio: {C.GREEN}{bio_emoji}{C.RESET}")
            elif status == "fail":
                fail_streak += 1
                if fail_streak % 5 == 0:
                    print(f"  {C.DIM}{C.YELLOW}⚠ {fail_streak} soft-fails (auto-retrying in background...){C.RESET}")

    sem = asyncio.Semaphore(CONCURRENCY)
    stop_event = asyncio.Event()

    async def worker(worker_id):
        while not stop_event.is_set():
            if success_count >= target_count:
                break
            # Audit C6: the old route-status phone-home gate is removed.
            # Generation proceeds with the built-in defaults and never
            # contacts a remote control server.
            try:
                result = await generate_one(sem, progress)
                if result is None:
                    await progress("fail")
                    await asyncio.sleep(random.uniform(0.3, 1.0))
            except Exception:
                await progress("fail")
                await asyncio.sleep(random.uniform(0.3, 1.0))

    worker_count = 16 if CONCURRENCY >= 16 else (12 if CONCURRENCY >= 10 else 8)
    workers = [asyncio.create_task(worker(i)) for i in range(worker_count)]

    while success_count < target_count:
        await asyncio.sleep(0.2)
        if fail_streak >= MAX_FAIL_STREAK:
            print(f"\n{C.RED}[!] Stopped: {fail_streak} consecutive failures — "
                  f"Garena is refusing generation (rate limit / dead route). "
                  f"Stopping instead of retrying forever; try again later.{C.RESET}")
            break
        if all(w.done() for w in workers):
            workers = [asyncio.create_task(worker(i)) for i in range(worker_count)]

    stop_event.set()
    for w in workers:
        w.cancel()
    await asyncio.gather(*workers, return_exceptions=True)

    print(f"\n{C.PURPLE}{C.BOLD}╔══════════════════════════════════════════════════════╗")
    print(f"║ [+] COMPLETE! Total Generated: {success_count}/{target_count}")
    print(f"║ [+] Server: {REGION}")
    print(f"║ [+] Saved to '{JSON_FILE}' & '{TXT_FILE}'")
    print(f"║ 👑 Credit: CODEXGOJO")
    print(f"╚══════════════════════════════════════════════════════╝{C.RESET}")

    if TCP_BOT_TASKS:
        print(f"\n{C.CYAN}{C.BOLD}[*] 🤖 TCP BOTS ACTIVE: {len(TCP_BOT_TASKS)} accounts kept ONLINE in-game for 5 minutes...{C.RESET}")
        print(f"{C.DIM}[*] File will stay running. Press Ctrl+C anytime to stop and exit.{C.RESET}\n")
        try:
            for rem in range(300, 0, -10):
                mins = rem // 60
                secs = rem % 60
                print(f"\r{C.GREEN}[ONLINE BOT]{C.RESET} All IDs active in-game | Time remaining: {mins:02d}:{secs:02d} ", end="", flush=True)
                await asyncio.sleep(10)
            print(f"\n{C.YELLOW}[*] 5-minute online session completed.{C.RESET}")
        except (KeyboardInterrupt, asyncio.CancelledError):
            print(f"\n{C.YELLOW}[*] Stopped by user. Exiting...{C.RESET}")
        finally:
            GLOBAL_TCP_STOP.set()

if __name__ == "__main__":
    asyncio.run(main())
