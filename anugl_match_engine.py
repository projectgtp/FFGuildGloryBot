from br_shared import APP_ID, AUTH_CMD, CHASE_Y_LERP, CHAT_FOLLOW_TRIGGERS, CLIENT_TYPE, CMD_PLAYER_STATE_UPLOAD, CMD_TABLES, CRC7_TABLE, DASH_VEL, GROUP_CMD, HARDCODED_CONFIG, HDR_RELIABLE, LANG_CODE, LEAVE_REASONS, MATCHMAKING_CMD, MOVE_INTERVAL, MTU_LIMIT, POSE_DASHING, POSE_STANDING, PROTOCOL, RECONNECTION_CMD, REGION, REGION_GROUP, REGION_LANG, REGION_LIST, REGION_URLS, SESSION_HASH, SETTLE_AFTER_ALL_JOIN, SOURCE, SQUAD_PLAYERS, STATS_CMD, UDP_HEAD_AND_ENCRY_SIZE, UDP_LOG_FILE, USER_AGENT_MSDK, USER_AGENT_UNITY, USER_AGENT_WEB, _C_14_1, _C_14_11, _C_14_3, _C_14_7, _DELTA, _FIELD_NAMES, _FIELD_SIZES, _OB_VERSION, _ROUNDS
from gojo_secrets import SECRET, KEY, IV, _KEYSTREAM, AUTH_AES_KEY, AUTH_AES_IV
import gojo_endpoints as _endpoints
# Direct engine launch also uses the same strict process-local resolver.
if __name__ == '__main__':
    from google_dns import install as _install_google_dns
    _install_google_dns()

import os
import sys
import re
import ssl
import json
import time
import uuid
import hmac
import string
import base64
import random
import hashlib
import asyncio
import socket
import struct
import threading
import traceback
import math
from datetime import datetime

import aiohttp
import requests
import urllib3
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

os.environ.setdefault('PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION', 'python')
import major_login_profile
import MajorloginReqBuild_pb2
import PorTs_pb2
from MajorloginResp_pb2 import MajorLoginRes as MajorLoginResponse
from gojo_logging import get_logger

logger = get_logger(__name__)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    from protobuf_decoder.protobuf_decoder import Parser
    HAS_PARSER = True
except ImportError:
    HAS_PARSER = False
    Parser = None






GARENA_BASE = _endpoints.GARENA_OAUTH_BASE + "/api/v2/oauth"
REGISTER_URL = f"{GARENA_BASE}/guest:register"
GRANT_URL = f"{GARENA_BASE}/guest/token:grant"
DATADOME_URL = _endpoints.DATADOME_URL
VER_URL_BASE = _endpoints.VERSION_URL
PLAYSTORE_URL = "https://play.google.com/store/apps/details?id=com.dts.freefireth&hl=en&gl=US"

MIN_REGISTER_INTERVAL = 1.0
REGISTER_BACKOFF_START = 10.0
REGISTER_BACKOFF_MAX = 60.0
REGISTER_MAX_RETRIES = 6
DATADOME_MAX_RETRIES = 4
VER_MAX_ATTEMPTS = 3





ACCOUNTS_FILE = "accs.txt"
CLAN_TRACKER_FILE = "clan_tracker.json"



_PLAY_VERSION = "2.133.21"      # match/UDP content line (kept at 2.133 per request).


_print_lock = threading.Lock()
_file_lock = threading.Lock()
_gate_lock = threading.Lock()
_dd_lock = threading.Lock()
_count_lock = threading.Lock()

_last_register_time = 0.0
_success_count = 0
_failure_count = 0

_dd_session_cookie = None
_dd_expires_at = 0.0

_log_lock = threading.Lock()

MOVE_HZ = 10.0
STEP_PER_TICK = DASH_VEL / (MOVE_HZ * 0.1)
STICK_DIST = 150.0

JHUND_MAX_AGE = 10.0
JHUND_DASH_DIST = 6000.0
JHUND_SLOT_MIN = 120.0
JHUND_SLOT_MAX = 260.0
LEADER_DEADZONE = 220.0

def _log(line):
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    with _log_lock:
        print(f"[{ts}] {line}", flush=True)
        try:
            with open(UDP_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] {line}\n")
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)

def _tag(i, n):
    return f"{i:>2}/{n}"

def gen_nickname(prefix="vai"):
    chars = string.ascii_lowercase + string.digits
    suffix = ''.join(random.choices(chars, k=4))
    return f"{prefix}_{suffix}"

def enc_aes(data):
    return AES.new(KEY, AES.MODE_CBC, IV).encrypt(pad(data, 16))

def dec_aes(data):
    try:
        return unpad(AES.new(KEY, AES.MODE_CBC, IV).decrypt(data), 16)
    except ValueError:
        return AES.new(KEY, AES.MODE_CBC, IV).decrypt(data)

def sign_body(body):
    return hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()

def encode_open_id(open_id):
    return bytes(ord(open_id[i]) ^ _KEYSTREAM[i % len(_KEYSTREAM)] for i in range(len(open_id)))

def decode_jwt_payload(token):
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        p2 = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(p2))
    except Exception:
        return {}

def enc_varint(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)

def read_varint(data, off):
    v, s = 0, 0
    while True:
        b = data[off]
        off += 1
        v |= (b & 0x7F) << s
        if not (b & 0x80):
            return v, off
        s += 7

def ptag(f, wt):
    return enc_varint((f << 3) | wt)

def f_vint(f, n):
    return ptag(f, 0) + enc_varint(n)

def f_bytes(f, b):
    return ptag(f, 2) + enc_varint(len(b)) + b

def f_str(f, s):
    b = s.encode("utf-8")
    return ptag(f, 2) + enc_varint(len(b)) + b

def parse_proto(data):
    fields = {}
    i = 0
    while i < len(data):
        try:
            key, i = read_varint(data, i)
        except Exception:
            break
        fn, wt = key >> 3, key & 7
        try:
            if wt == 0:
                v, i = read_varint(data, i)
                fields.setdefault(fn, []).append(("varint", v))
            elif wt == 1:
                v = int.from_bytes(data[i:i+8], "little")
                i += 8
                fields.setdefault(fn, []).append(("u64", v))
            elif wt == 2:
                ln, i = read_varint(data, i)
                raw = data[i:i+ln]
                i += ln
                s_ok = False
                try:
                    s = raw.decode("utf-8")
                    if s.isprintable():
                        fields.setdefault(fn, []).append(("string", s))
                        s_ok = True
                except UnicodeDecodeError:
                    pass
                if not s_ok:
                    fields.setdefault(fn, []).append(("bytes", raw.hex()))
            elif wt == 5:
                v = int.from_bytes(data[i:i+4], "little")
                i += 4
                fields.setdefault(fn, []).append(("u32", v))
            else:
                break
        except Exception:
            break
    return fields

def first_value(fields, field_num, want_kind=None):
    for kind, v in fields.get(field_num, []):
        if want_kind is None or kind == want_kind:
            return v
    return None

def _load_json_dict(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

from shared_accounts import load_accounts, append_account


def load_clan_tracker():
    return _load_json_dict(CLAN_TRACKER_FILE)

def save_clan_tracker(tracker):
    with _file_lock:
        with open(CLAN_TRACKER_FILE, "w", encoding="utf-8") as f:
            json.dump(tracker, f, indent=2, ensure_ascii=False)

def track_account_clan(uid, clan_id, account_name="", ingame_id=""):
    tracker = load_clan_tracker()
    if "clans" not in tracker:
        tracker["clans"] = {}
    if "accounts" not in tracker:
        tracker["accounts"] = {}
    clan_key = str(clan_id)
    if clan_key not in tracker["clans"]:
        tracker["clans"][clan_key] = {"accounts": [], "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    if uid not in tracker["clans"][clan_key]["accounts"]:
        tracker["clans"][clan_key]["accounts"].append(uid)
    tracker["accounts"][uid] = {
        "clan_id": clan_key,
        "name": account_name,
        "ingame_id": ingame_id,
        "joined_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_clan_tracker(tracker)
    return True

def get_play_store_version():
    headers = {"User-Agent": USER_AGENT_WEB, "Accept-Language": "en-US,en;q=0.9"}
    html = requests.get(PLAYSTORE_URL, headers=headers, timeout=15).text
    versions = re.findall(r"\b(1\.\d{1,3}\.\d{1,3})\b", html)
    if not versions:
        raise RuntimeError("no version on playstore page")
    real = [v for v in versions if v != "1.000.000"]
    return (real or versions)[-1]

def fetch_ver_config(initial_version, region=None, lang=None):
    region = region or REGION
    lang = lang or REGION_LANG.get(region, "en")
    version = initial_version
    last = None
    for attempt in range(1, VER_MAX_ATTEMPTS + 1):
        url = (
            f"{VER_URL_BASE}?version={version}"
            f"&lang={lang}&device=android&channel=3rd_party&appstore=thirdparty"
            f"&region={region}&whitelist_version=1.7.0&whitelist_sp_version=1.0.0"
            f"&device_name=vivo%20V2538"
            f"&device_CPU=ARM64%20FP%20ASIMD%20AES"
            f"&device_GPU=Adreno%20%28TM%29%20722"
            f"&device_mem=7282"
        )
        try:
            cfg = requests.get(url, timeout=15).json()
        except Exception as e:
            last = e
            time.sleep(1.0 * attempt)
            continue
        if cfg.get("code") == 0:
            grp = REGION_GROUP.get(region, "OTHERS")
            cfg["region"] = region
            cfg["lang"] = lang
            cfg["country_code"] = region
            cfg["server_url"] = REGION_URLS[grp]["server"]
            cfg["client_url"] = REGION_URLS[grp]["client"]
            return cfg
        if cfg.get("remote_version"):
            version = cfg["remote_version"]
        last = cfg
        time.sleep(1.0 * attempt)
    raise RuntimeError(f"ver.php failed: {last}")

def get_datadome(tag, force=False):
    global _dd_session_cookie, _dd_expires_at
    with _dd_lock:
        now = time.time()
        if not force and _dd_session_cookie and _dd_expires_at > now:
            return _dd_session_cookie
        headers = {
            "User-Agent": USER_AGENT_WEB,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://sso.garena.com/universal/register?locale=en-SG",
            "Origin": "https://sso.garena.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }
        payload = {
            "jsType": "le",
            "eventCounters": '{"mousemove":1,"click":1,"keydown":11}',
            "ddk": "AE3F04AD3F0D3A462481A337485081",
            "Referer": "https://sso.garena.com/universal/register?locale=en-SG",
            "request": "/universal/register?locale=en-SG",
            "responsePage": "origin",
            "ddv": "5.7.0",
        }
        last = None
        for attempt in range(1, DATADOME_MAX_RETRIES + 1):
            try:
                r = requests.post(_endpoints.DATADOME_URL, data=payload, headers=headers, timeout=15)
                r.raise_for_status()
                result = r.json()
            except Exception as e:
                last = e
                time.sleep(1.5 * attempt)
                continue
            if result.get("status") == 200 and result.get("cookie"):
                for part in result["cookie"].split(";"):
                    if "datadome=" in part:
                        dd = part.replace("datadome=", "").strip()
                        if dd:
                            _dd_session_cookie = dd
                            _dd_expires_at = now + 300.0
                            return dd
            last = result
            time.sleep(1.5 * attempt)
        raise RuntimeError(f"DataDome failed: {last}")

def _normalize_uid(uid):
    s = str(uid).strip()
    if s.isdigit():
        return int(s)
    return s

def _wait_register_slot(tag):
    global _last_register_time
    while True:
        with _gate_lock:
            now = time.time()
            wait = MIN_REGISTER_INTERVAL - (now - _last_register_time)
            if wait <= 0:
                _last_register_time = now
                return
        time.sleep(min(wait, 0.5))

def guest_register(tag, device_id, max_retries=REGISTER_MAX_RETRIES):
    pwd = ''.join(random.choices(string.ascii_uppercase + string.digits, k=64))
    payload = {"app_id": APP_ID, "client_type": CLIENT_TYPE, "password": pwd, "source": SOURCE}
    body = json.dumps(payload, separators=(",", ":"))
    last_err = None
    for attempt in range(1, max_retries + 1):
        _wait_register_slot(tag)
        datadome = get_datadome(tag, force=(attempt > 1 and attempt % 3 == 0))
        headers = {
            "User-Agent": USER_AGENT_MSDK,
            "Authorization": f"Signature {sign_body(body)}",
            "Cookie": f"datadome={datadome}",
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        }
        try:
            r = requests.post(REGISTER_URL, data=body, headers=headers, timeout=25)
            data = r.json()
        except Exception as e:
            last_err = e
            time.sleep(2.0 * attempt)
            continue
        code = data.get("code")
        if code == 0:
            return str(data["data"]["uid"]), pwd
        if code in (1006, 1005):
            wait = min(REGISTER_BACKOFF_START * (2 ** (attempt - 1)), REGISTER_BACKOFF_MAX)
            last_err = data
            time.sleep(wait)
            continue
        raise RuntimeError(f"guest:register failed: {data}")
    raise RuntimeError(f"guest:register gave up: {last_err}")

def guest_token(tag, uid, device_id, password):
    uid_val = _normalize_uid(uid)
    payload = {
        "client_id": APP_ID, "client_secret": SECRET, "client_type": CLIENT_TYPE,
        "device_id": device_id, "password": password, "response_type": "token", "uid": uid_val,
    }
    body = json.dumps(payload, separators=(",", ":"))
    datadome = get_datadome(tag)
    last_err = None
    for attempt in range(1, 5):
        headers = {
            "User-Agent": USER_AGENT_MSDK,
            "Authorization": f"Signature {sign_body(body)}",
            "Cookie": f"datadome={datadome}",
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        }
        try:
            r = requests.post(GRANT_URL, data=body, headers=headers, timeout=20)
            data = r.json()
        except Exception as e:
            last_err = e
            time.sleep(2.0 * attempt)
            continue
        code = data.get("code")
        if code == 0:
            return data["data"]
        if code in (1006, 1005):
            wait = min(REGISTER_BACKOFF_START * (2 ** (attempt - 1)), REGISTER_BACKOFF_MAX)
            last_err = data
            time.sleep(wait)
            continue
        last_err = data
        if attempt < 4:
            datadome = get_datadome(tag, force=True)
            time.sleep(1.5 * attempt)
            continue
    raise RuntimeError(f"guest/token:grant failed: {last_err}")

def major_register(tag, open_id, access_token, name, password, cfg):
    url = cfg["server_url"].rstrip("/") + "/MajorRegister"
    lang = cfg.get("lang", "en")
    body = f_str(1, name)
    body += f_str(2, access_token)
    body += f_str(3, open_id)
    body += f_vint(5, 102000007)
    body += f_vint(6, 4)
    body += f_vint(7, 1)
    body += f_vint(13, 1)
    body += f_bytes(14, encode_open_id(open_id))
    body += f_str(15, lang)
    body += f_vint(16, 2)
    body += f_str(22, password)
    headers = {
        "User-Agent": USER_AGENT_UNITY,
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": "Bearer",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "ReleaseVersion": cfg["latest_release_version"],
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    r = requests.post(url, data=enc_aes(body), headers=headers, timeout=20)
    try:
        fields = parse_proto(dec_aes(r.content))
    except Exception:
        fields = parse_proto(r.content)
    result = first_value(fields, 1, "varint")
    return result == 1

def build_major_login_pb2(open_id, access_token, platform, client_version, region="IND",
                          country="IND", lang="en"):
    p = MajorloginReqBuild_pb2.MajorLogin()
    p.open_id = open_id
    p.access_token = access_token
    p.client_version = client_version
    p.event_time = str(int(time.time()))
    p.game_name = "free fire"
    p.platform_id = 1
    p.system_software = "Android OS 16 / API-36 (BP4A.251205.006/M066BXXS8CZI1)"
    p.system_hardware = "Handheld"
    p.telecom_operator = "WIFI"
    p.network_type = "WIFI"
    p.screen_width = 1600
    p.screen_height = 720
    p.screen_dpi = "300"
    p.processor_details = "ARM64 FP ASIMD AES | 2400 | 8"
    p.memory = 3507
    p.gpu_renderer = "Mali-G57 MC2"
    p.gpu_version = "OpenGL ES 3.2 v1.r38p1"
    p.unique_device_id = "Google|6acc6a56-b955-42d6-9920-7c3faa8992e3"
    p.client_ip = _endpoints.REPORTED_CLIENT_IP
    p.language = lang
    p.open_id_type = "4"
    p.device_type = "Handheld"
    p.device_model = "samsung SM-M066B"
    p.country_code = country
    p.platform_sdk_id = 1
    p.network_operator_a = "WIFI"
    p.network_type_a = "WIFI"
    p.client_using_version = SESSION_HASH
    p.external_storage_total = 47195
    p.external_storage_available = 19418
    p.internal_storage_total = 5135
    p.internal_storage_available = 5135
    p.game_disk_storage_available = 19546
    p.game_disk_storage_total = 47195
    p.external_sdcard_avail_storage = 19546
    p.external_sdcard_total_storage = 47195
    p.field_70 = 4
    p.login_by = 3
    p.library_path = "/data/app/~~bsxEK2UVui2u9YoL_QKi_w==/com.garena.game.ffi-p7Uh_JDc-8hCjRgLvsaRqg==/lib/arm64"
    p.reg_avatar = 3
    p.library_token = ("dd9d4c174e0472d34b7fd34bd5924bc9|"
                       "/data/app/~~bsxEK2UVui2u9YoL_QKi_w==/com.garena.game.ffi-p7Uh_JDc-8hCjRgLvsaRqg==/base.apk")
    p.channel_type = 3
    p.cpu_type = 2
    p.cpu_architecture = "64"
    p.client_version_code = "2019121269"
    p.field_85 = 3
    p.graphics_api = "OpenGLES2"
    p.supported_astc_bitset = 8191
    p.login_open_id_type = 4
    p.loading_time = 13070
    p.release_channel = "android"
    p.extra_info = ("KqsHT3kf8XDT3vqFEnlSSQFMl5SRiWL2SxIxcx47LozWRI7AqvwWJ9eJ/"
                    "fXX0amawG9xA6DLOyWSJCij9Fp7M5o3bzp7/MjO1jDqX8PwDD8qq5vO")
    p.android_engine_init_flag = 111107
    p.field_96 = json.dumps({"cur_rate": [90, 60], "support_etc2": False},
                            separators=(",", ":"))
    p.if_push = 1
    p.is_vpn = 1
    p.origin_platform_type = "4"
    p.primary_platform_type = "4"
    p.field_102 = b""
    p.field_104 = 80395
    p.field_105 = 1
    p.field_106 = ("https://dl-tata.freefireind.in/live/ABHotUpdates/"
                   "|https://core-tata.freefireind.in/live/ABHotUpdates/"
                   "|dff941d41e6e3a9e76f05ed71fdc8d87")
    p.field_107 = "1.6168622e0868ddbd"
    if str(region or country).upper() == "IND":
        # Reuse this engine's existing reported device/IP rather than copying
        # the individual device identifier and IP from the reference script.
        fields = major_login_profile.build_fields(
            open_id, access_token, device_id=p.unique_device_id,
            reported_ip=p.client_ip, platform=platform)
        return enc_aes(major_login_profile.serialize(fields))
    return enc_aes(p.SerializeToString())

def build_get_login_data_pb2(open_id, access_token, platform, client_version, jwt,
                             server_url, region="IND", country="IND", lang="en"):
    p = MajorloginReqBuild_pb2.MajorLogin()
    p.open_id = open_id
    p.access_token = access_token
    p.client_version = client_version
    p.event_time = str(int(time.time()))
    p.game_name = "free fire"
    p.platform_id = 1
    p.system_software = "Android OS 16 / API-36 (BP4A.251205.006/M066BXXS8CZI1)"
    p.system_hardware = "Handheld"
    p.telecom_operator = "WIFI"
    p.network_type = "WIFI"
    p.screen_width = 1600
    p.screen_height = 720
    p.screen_dpi = "300"
    p.processor_details = "ARM64 FP ASIMD AES | 2400 | 8"
    p.memory = 3507
    p.gpu_renderer = "Mali-G57 MC2"
    p.gpu_version = "OpenGL ES 3.2 v1.r38p1"
    p.unique_device_id = "Google|6acc6a56-b955-42d6-9920-7c3faa8992e3"
    p.client_ip = _endpoints.REPORTED_CLIENT_IP
    p.language = lang
    p.open_id_type = "4"
    p.device_type = "Handheld"
    p.device_model = "samsung SM-M066B"
    p.country_code = country
    p.platform_sdk_id = 1
    p.network_operator_a = "WIFI"
    p.network_type_a = "WIFI"
    p.client_using_version = SESSION_HASH
    p.external_storage_total = 47195
    p.external_storage_available = 19418
    p.internal_storage_total = 5135
    p.internal_storage_available = 5135
    p.game_disk_storage_available = 19546
    p.game_disk_storage_total = 47195
    p.external_sdcard_avail_storage = 19546
    p.external_sdcard_total_storage = 47195
    p.field_70 = 4
    p.login_by = 3
    p.library_path = "/data/app/~~bsxEK2UVui2u9YoL_QKi_w==/com.garena.game.ffi-p7Uh_JDc-8hCjRgLvsaRqg==/lib/arm64"
    p.reg_avatar = 3
    p.library_token = ("dd9d4c174e0472d34b7fd34bd5924bc9|"
                       "/data/app/~~bsxEK2UVui2u9YoL_QKi_w==/com.garena.game.ffi-p7Uh_JDc-8hCjRgLvsaRqg==/base.apk")
    p.channel_type = 3
    p.cpu_type = 2
    p.cpu_architecture = "64"
    p.client_version_code = "2019121269"
    p.field_85 = 3
    p.graphics_api = "OpenGLES2"
    p.supported_astc_bitset = 8191
    p.login_open_id_type = 4
    p.loading_time = 13070
    p.release_channel = "android"
    p.extra_info = ("KqsHT3kf8XDT3vqFEnlSSQFMl5SRiWL2SxIxcx47LozWRI7AqvwWJ9eJ/"
                    "fXX0amawG9xA6DLOyWSJCij9Fp7M5o3bzp7/MjO1jDqX8PwDD8qq5vO")
    p.android_engine_init_flag = 111107
    p.field_96 = json.dumps({"cur_rate": [90, 60], "support_etc2": False},
                            separators=(",", ":"))
    p.if_push = 1
    p.is_vpn = 1
    p.origin_platform_type = "4"
    p.primary_platform_type = "4"
    p.field_102 = b""
    p.field_104 = 80395
    p.field_105 = 1
    p.field_106 = ("https://dl-tata.freefireind.in/live/ABHotUpdates/"
                   "|https://core-tata.freefireind.in/live/ABHotUpdates/"
                   "|dff941d41e6e3a9e76f05ed71fdc8d87")
    p.field_107 = "1.6168622e0868ddbd"
    return enc_aes(p.SerializeToString())

def _choose_region_sync(cfg, jwt_token, region):
    try:
        url = cfg["server_url"].rstrip("/") + "/ChooseRegion"
        reg_b = str(region).upper().encode("utf-8")
        proto = bytes([0x0A, len(reg_b)]) + reg_b
        headers = {
            "User-Agent": USER_AGENT_UNITY,
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": f"Bearer {jwt_token}",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            "ReleaseVersion": cfg["latest_release_version"],
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": "2018.4.12f1",
        }
        r = requests.post(url, data=enc_aes(proto), headers=headers, timeout=15)
        return r.status_code == 200
    except Exception:
        return False


def major_login(tag, open_id, access_token, cfg, platform, region=None):
    url = cfg["server_url"].rstrip("/") + "/MajorLogin"
    selected_region = str(cfg.get("region") or region or "IND").upper()
    plain = build_major_login_pb2(open_id, access_token, platform,
                                  cfg["remote_version"], selected_region,
                                  cfg.get("country_code", "IN"), cfg.get("lang", "en"))
    headers = {
        "User-Agent": USER_AGENT_UNITY,
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": "Bearer",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "ReleaseVersion": cfg["latest_release_version"],
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    reference_profile = selected_region == "IND"
    if reference_profile:
        url = major_login_profile.MAJOR_LOGIN_URL
        headers = major_login_profile.major_login_headers()

    def _parse_resp(body):
        def _try(blob):
            if len(blob) < 10:
                return None
            try:
                m = MajorLoginResponse()
                m.ParseFromString(blob)
                if getattr(m, "token", "") or getattr(m.blacklist, "ban_msg", ""):
                    return m
            except Exception:
                return None
        c = _try(body)
        if not c and len(body) > 64:
            c = _try(body[64:])
        if not c:
            for off in range(1, min(128, len(body))):
                c = _try(body[off:])
                if c:
                    break
        return c

    r = requests.post(url, data=plain, headers=headers,
                      timeout=30 if reference_profile else 20)
    if r.status_code != 200:
        raise RuntimeError(f"MajorLogin HTTP {r.status_code}")
    cand = _parse_resp(r.content)
    if cand and not getattr(cand, "token", ""):
        ban_msg = getattr(cand.blacklist, "ban_msg", "")
        if ban_msg:
            raise RuntimeError(f"MajorLogin rejected: {ban_msg}")
    if cand and getattr(cand, "token", "") and not getattr(cand, "server_url", ""):
        if _choose_region_sync(cfg, cand.token, selected_region):
            r2 = requests.post(url, data=plain, headers=headers,
                               timeout=30 if reference_profile else 20)
            if r2.status_code == 200:
                c2 = _parse_resp(r2.content)
                if c2 and getattr(c2, "token", ""):
                    cand = c2
    if not cand or not getattr(cand, "token", "") or not getattr(cand, "account_id", 0):
        raise RuntimeError("MajorLogin parse failed")
    return {
        "account_id": cand.account_id,
        "jwt": cand.token,
        "game_url": getattr(cand, "server_url", "") or cfg["server_url"],
        "region": getattr(cand, "lock_region", "") or selected_region,
        "aes_key": getattr(cand, "ak", b""),
        "aes_iv": getattr(cand, "aiv", b""),
        "server_time": getattr(cand, "kts", 0),
    }

def get_login_data(tag, open_id, access_token, cfg, platform, jwt):
    url = cfg["client_url"].rstrip("/") + "/GetLoginData"
    plain = build_get_login_data_pb2(open_id, access_token, platform,
                                     cfg["remote_version"], jwt,
                                     cfg["client_url"], cfg.get("region", "IND"),
                                     cfg.get("country_code", "IN"), cfg.get("lang", "en"))
    headers = {
        "User-Agent": USER_AGENT_UNITY,
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": f"Bearer {jwt}",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "ReleaseVersion": cfg["latest_release_version"],
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    r = requests.post(url, data=plain, headers=headers, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"GetLoginData HTTP {r.status_code}")
    body = r.content

    def _try(blob):
        try:
            m = PorTs_pb2.GetLoginData()
            m.ParseFromString(blob)
            if getattr(m, "AccountUID", 0) or getattr(m, "Online_IP_Port", ""):
                return m
        except Exception:
            return None

    cand = _try(body)
    if not cand and len(body) > 64:
        cand = _try(body[64:])
    if not cand:
        for off in range(1, min(128, len(body))):
            cand = _try(body[off:])
            if cand:
                break
    if not cand:
        raise RuntimeError("GetLoginData parse failed")
    return {
        "account_id": getattr(cand, "AccountUID", 0),
        "region": getattr(cand, "Region", "") or cfg.get("region", "IND"),
        "nickname": getattr(cand, "Nickname", ""),
        "game_server": getattr(cand, "Online_IP_Port", ""),
        "chat_server": getattr(cand, "Chat_IP_Port", ""),
        "event_url": getattr(cand, "Event_URL", ""),
    }

def build_region_cfg(region):
    region = region.upper()
    grp = REGION_GROUP.get(region, "OTHERS")
    cfg = dict(HARDCODED_CONFIG)
    cfg["region"] = region
    cfg["lang"] = REGION_LANG.get(region, "en")
    cfg["country_code"] = region
    cfg["server_url"] = REGION_URLS[grp]["server"]
    cfg["client_url"] = REGION_URLS[grp]["client"]
    return cfg


def create_one_account(index, total, cfg, custom_name=None):
    tag = _tag(index, total)
    time.sleep(random.uniform(0.05, 0.5))
    try:
        print(f"  [{tag}] register...", end="", flush=True)
        device_id = "02-" + str(uuid.uuid4())
        uid, password = guest_register(tag, device_id)
        print(f" uid={uid}", end="", flush=True)

        print(f"  token...", end="", flush=True)
        tokens = guest_token(tag, uid, device_id, password)
        open_id = tokens["open_id"]
        access_token = tokens["access_token"]
        platform = int(tokens.get("platform", tokens.get("main_active_platform", 4)) or 4)
        print(f" ok", end="", flush=True)

        print(f"  nick...", end="", flush=True)
        nickname = gen_nickname(custom_name if custom_name else "vai")
        print(f" {nickname}", end="", flush=True)

        print(f"  majreg...", end="", flush=True)
        ok = major_register(tag, open_id, access_token, nickname, password, cfg)
        if not ok:
            print(f" skip", end="", flush=True)
        else:
            print(f" ok", end="", flush=True)

        print(f"  login...", end="", flush=True)
        login = major_login(tag, open_id, access_token, cfg, platform, region=cfg["country_code"])
        payload = decode_jwt_payload(login["jwt"]) if login.get("jwt") else {}
        lock_reg = (payload.get("lock_region") or cfg["country_code"]).upper()

        cfg_use = cfg
        if lock_reg != cfg.get("country_code", cfg["region"]):
            cfg_use = build_region_cfg(lock_reg)
            login = major_login(tag, open_id, access_token, cfg_use, platform, region=lock_reg)

        print(f"  data...", end="", flush=True)
        ld = get_login_data(tag, open_id, access_token, cfg_use, platform, login["jwt"])
        print(f" done", flush=True)

        account = {
            "uid": uid,
            "pass": password,
            "name": nickname,
            "ingame_id": login.get("account_id"),
            "region": lock_reg,
            "open_id": open_id,
            "access_token": access_token,
            "refresh_token": tokens.get("refresh_token"),
            "jwt": login.get("jwt"),
            "game_server": ld.get("game_server"),
            "chat_server": ld.get("chat_server"),
            "game_url": login.get("game_url") or cfg_use["server_url"],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        append_account(account)
        global _success_count
        with _count_lock:
            _success_count += 1
        return account
    except Exception as e:
        global _failure_count
        with _count_lock:
            _failure_count += 1
        print(f"  X [{tag}] FAILED: {e}")
        return None

def ask_region_menu(default="IND"):
    print(f"\n  Choose Region:")
    row = []
    for i, r in enumerate(REGION_LIST, 1):
        row.append(f"{i:>2}. {r}")
        if i % 3 == 0:
            print(f"      " + "      ".join(row))
            row = []
    if row:
        print(f"      " + "      ".join(row))
    while True:
        try:
            raw = input("  > ").strip().upper()
        except (EOFError, KeyboardInterrupt):
            sys.exit(0)
        if not raw:
            return default
        if raw in REGION_LIST:
            return raw
        if raw.isdigit() and 1 <= int(raw) <= len(REGION_LIST):
            return REGION_LIST[int(raw) - 1]
        print(f"  ! invalid, try again")

def generate_accounts_interactive():
    print(f"\n  Gen Count => ", end="")
    try:
        count = int(input().strip())
    except (ValueError, EOFError, KeyboardInterrupt):
        return []
    if count <= 0:
        return []

    print(f"  Name => ", end="")
    try:
        name_prefix = input().strip()
    except (EOFError, KeyboardInterrupt):
        return []
    if not name_prefix:
        name_prefix = "GOJO"

    global REGION, LANG_CODE
    REGION = ask_region_menu(default=REGION)
    LANG_CODE = REGION_LANG.get(REGION, "en")
    print(f"\n  Region => {REGION}\n")

    cfg = build_region_cfg(REGION)

    try:
        pv = get_play_store_version()
        fresh = fetch_ver_config(pv, region=REGION, lang=LANG_CODE)
        for k, v in fresh.items():
            # Pin the login client_version to the hardcoded seed (1.132.13);
            # never let ver.php override it. Other negotiated fields (cdn, sign) kept.
            if v and k != "remote_version":
                cfg[k] = v
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)

    accounts = []
    for i in range(1, count + 1):
        try:
            acc = create_one_account(i, count, cfg, name_prefix)
            if acc:
                accounts.append(acc)
                print(f"  Gen => {acc['name']}")
        except Exception as e:
            print(f"  X [{i}/{count}] failed: {e}")
        time.sleep(0.5)

    return accounts

async def EnC_Vr(N):
    if N < 0:
        return b''
    H = []
    while True:
        BesTo = N & 0x7F
        N >>= 7
        if N:
            BesTo |= 0x80
        H.append(BesTo)
        if not N:
            break
    return bytes(H)

async def CrEaTe_VarianT(field_number, value):
    field_header = (field_number << 3) | 0
    return await EnC_Vr(field_header) + await EnC_Vr(value)

async def CrEaTe_LenGTh(field_number, value):
    field_header = (field_number << 3) | 2
    encoded_value = value.encode() if isinstance(value, str) else value
    return await EnC_Vr(field_header) + await EnC_Vr(len(encoded_value)) + encoded_value

async def CrEaTe_ProTo(fields):
    packet = bytearray()
    for field, value in fields.items():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    nested = await CrEaTe_ProTo(item)
                    packet.extend(await CrEaTe_LenGTh(field, nested))
                elif isinstance(item, int):
                    packet.extend(await CrEaTe_VarianT(field, item))
                elif isinstance(item, (str, bytes)):
                    packet.extend(await CrEaTe_LenGTh(field, item))
        elif isinstance(value, dict):
            nested_packet = await CrEaTe_ProTo(value)
            packet.extend(await CrEaTe_LenGTh(field, nested_packet))
        elif isinstance(value, int):
            packet.extend(await CrEaTe_VarianT(field, value))
        elif isinstance(value, (str, bytes)):
            packet.extend(await CrEaTe_LenGTh(field, value))
    return packet

async def encrypted_proto(encoded_hex):
    key = KEY
    iv = IV
    cipher = AES.new(key, AES.MODE_CBC, iv)
    padded_message = pad(bytes(encoded_hex), AES.block_size)
    return cipher.encrypt(padded_message)

async def GeNeRaTeAccEss(uid, password):
    url = _endpoints.GARENA_OAUTH_BASE + "/oauth/guest/token/grant"
    versions = ['4.0.18P6', '4.0.19P7', '4.0.20P1', '4.1.0P3', '4.1.5P2', '4.2.1P8',
                '4.2.3P1', '5.0.1B2', '5.0.2P4', '5.1.0P1', '5.2.0B1', '5.2.5P3',
                '5.3.0B1', '5.3.2P2', '5.4.0P1', '5.4.3B2', '5.5.0P1', '5.5.2P3']
    models = ['SM-A125F', 'SM-A225F', 'SM-A325M', 'SM-A515F', 'SM-A725F', 'SM-M215F', 'SM-M325FV',
              'Redmi 9A', 'Redmi 9C', 'POCO M3', 'POCO M4 Pro', 'RMX2185', 'RMX3085',
              'moto g(9) play', 'CPH2239', 'V2027', 'OnePlus Nord', 'ASUS_Z01QD']
    android_versions = ['9', '10', '11', '12', '13', '14']
    languages = ['en-US', 'es-MX', 'pt-BR', 'id-ID', 'ru-RU', 'hi-IN']
    countries = ['USA', 'MEX', 'BRA', 'IDN', 'RUS', 'IND']
    ua = (f"GarenaMSDK/{random.choice(versions)}({random.choice(models)};"
          f"Android {random.choice(android_versions)};"
          f"{random.choice(languages)};{random.choice(countries)};)")
    headers = {
        "Host": _endpoints.GARENA_OAUTH_HOST,
        "User-Agent": ua,
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "close"
    }
    data = {
        "uid": uid, "password": password,
        "response_type": "token", "client_type": "2",
        "client_secret": SECRET,
        "client_id": "100067"
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, data=data) as response:
                if response.status != 200:
                    return None, None, None
                response_data = await response.json()
                open_id = response_data.get("open_id")
                access_token = response_data.get("access_token")
                platform = response_data.get("platform")
                if open_id and access_token:
                    return open_id, access_token, platform
                return None, None, None
    except Exception:
        return None, None, None

async def SendRequestJoinClan(base_url, jwt, clan_id, region):
    url = f"{base_url}/RequestJoinClan"
    proto_body = await CrEaTe_ProTo({1: int(clan_id)})
    payload = await encrypted_proto(proto_body)
    headers = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "X-Ga-Sv": "1789534056",
        "Authorization": f"Bearer {jwt}",
        "X-Ga": "v1 1",
        "ReleaseVersion": _OB_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
        "Connection": "Keep-Alive",
        "Expect": "100-continue",
        "X-Region": region,
    }
    ssl_context = ssl.create_default_context()
    pass  # TLS verification on: default SSL context
    async with aiohttp.ClientSession() as session:
        async with session.post(url, data=payload, headers=headers, ssl=ssl_context) as response:
            resp = await response.read()
            return response.status, resp

async def join_clan_for_account(account, clan_id):
    uid = str(account.get("uid") or "").strip()
    password = account.get("pass") or account.get("password")
    if not uid or not password:
        return False, "Missing uid or password"

    account_region = (account.get("region") or REGION).upper()

    try:
        open_id, access_token, platform = await GeNeRaTeAccEss(uid, password)
    except Exception as e:
        return False, f"Token grant failed: {e}"
    if not open_id or not access_token:
        return False, "Failed to get token"

    platform = int(platform or 4)
    cfg_local = build_region_cfg(account_region)

    try:
        login = await asyncio.to_thread(
            major_login, "[clan]", open_id, access_token,
            cfg_local, platform, account_region
        )
    except Exception as e:
        return False, f"MajorLogin failed: {e}"

    jwt = login.get("jwt")
    base_url = login.get("game_url") or cfg_local["server_url"]

    payload = decode_jwt_payload(jwt) if jwt else {}
    region_from_jwt = (payload.get("lock_region") or account_region).upper()

    try:
        status, resp = await SendRequestJoinClan(base_url, jwt, clan_id, region_from_jwt)
    except Exception as e:
        return False, f"JoinClan failed: {e}"

    if status == 200:
        track_account_clan(uid, clan_id, account.get("name", ""), account.get("ingame_id", ""))
        return True, "Successfully sent join request"
    return False, f"HTTP {status}"

async def join_clan_interactive():
    print(f"\n  Enter Guild Uid => ", end="")
    try:
        clan_id = input().strip()
    except (EOFError, KeyboardInterrupt):
        return
    if not clan_id or not clan_id.isdigit():
        print(f"  X Guild Uid must be numeric")
        return

    accounts = load_accounts()
    if not accounts:
        print(f"  X No accounts found.")
        return

    tracker = load_clan_tracker()
    accounts_in_clans = tracker.get("accounts", {})
    available = [a for a in accounts if a.get("uid") not in accounts_in_clans]

    if not available:
        print(f"  ! All accounts already in clans.")
        return

    print()
    for acc in available:
        ok_flag, msg = await join_clan_for_account(acc, clan_id)
        if ok_flag:
            print(f"  Joined => {acc.get('name', '?')}")
        else:
            print(f"  X {acc.get('name', '?')} => {msg}")
        await asyncio.sleep(1.0)

def _to_bytes(v):
    if isinstance(v, bytes):
        return v
    if isinstance(v, str):
        try:
            return bytes.fromhex(v)
        except ValueError:
            return v.encode()
    if v is None:
        raise ValueError("cannot convert None")
    return bytes(v)


def _auth_region_byte(region):
    reg = str(region or "IND").upper()
    if reg == "IND":
        return 0x14
    if reg == "BD":
        return 0x19
    if reg == "ME":
        return 0x15
    return 0x15

async def build_auth_datagram(token, account_id, region=REGION):
    payload = token.encode("utf-8") if isinstance(token, str) else token
    p = 16 - (len(payload) % 16)
    data = AES.new(AUTH_AES_KEY, AES.MODE_CBC, AUTH_AES_IV).encrypt(
        payload + bytes([p]) * p)
    out = bytearray()
    out.append(AUTH_CMD & 0xFF)
    out.append(_auth_region_byte(region) & 0xFF)
    out += struct.pack(">Q", int(account_id) & 0xFFFFFFFFFFFFFFFF)
    out += struct.pack(">I", int(time.time()) & 0xFFFFFFFF)
    out += struct.pack(">i", len(data))
    out += data
    return bytes(out)

async def build_auth_packet(account_id, token, server_time, key, iv, region=REGION, typ="OnLine"):
    uid_hex = f"{int(account_id):016x}"
    ts_hex = f"{int(server_time):08x}"
    enc = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(token.encode(), 16)).hex()
    enc_len = f"{len(enc) // 2:08x}"
    reg = str(region).upper()
    if reg == "BD":
        pre_on, pre_chat = "7119", "9219"
    elif reg == "IND":
        pre_on, pre_chat = "7114", "9214"
    else:
        pre_on, pre_chat = "7115", "9215"
    if typ == "OnLine":
        return bytes.fromhex(pre_on + uid_hex + ts_hex + "00000000" + enc_len + enc)
    return bytes.fromhex(pre_chat + uid_hex + ts_hex + enc_len + enc)

async def send_keep_alive(region=REGION):
    reg = str(region).upper()
    return bytes.fromhex("0214" if reg == "IND" else ("0219" if reg == "BD" else "0215"))



_SALT_LEN, _ZERO_LEN = 2, 7

def optimize_udp_socket(sock):
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)

async def crc7_buff(crc, buf):
    c = crc & 0x7F
    for b in buf:
        c = CRC7_TABLE[((2 * (c & 0xFF)) ^ (b & 0xFF)) & 0xFF] & 0x7F
    return c & 0x7F

async def uleb_encode(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            b |= 0x80
        out.append(b)
        if not n:
            break
    return bytes(out)

async def tea_enc(v0, v1, k0, k1, k2, k3):
    s = 0
    for _ in range(_ROUNDS):
        s = (s + _DELTA) & 0xFFFFFFFF
        v0 = (v0 + (((((v1 << 4) & 0xFFFFFFFF) + k0) & 0xFFFFFFFF ^ ((v1 + s) & 0xFFFFFFFF) ^ (((v1 >> 5) + k1) & 0xFFFFFFFF)))) & 0xFFFFFFFF
        v1 = (v1 + (((((v0 << 4) & 0xFFFFFFFF) + k2) & 0xFFFFFFFF ^ ((v0 + s) & 0xFFFFFFFF) ^ (((v0 >> 5) + k3) & 0xFFFFFFFF)))) & 0xFFFFFFFF
    return v0, v1

async def tea_dec(v0, v1, k0, k1, k2, k3):
    s = (_DELTA * _ROUNDS) & 0xFFFFFFFF
    for _ in range(_ROUNDS):
        v1 = (v1 - (((((v0 << 4) & 0xFFFFFFFF) + k2) & 0xFFFFFFFF ^ ((v0 + s) & 0xFFFFFFFF) ^ (((v0 >> 5) + k3) & 0xFFFFFFFF)))) & 0xFFFFFFFF
        v0 = (v0 - (((((v1 << 4) & 0xFFFFFFFF) + k0) & 0xFFFFFFFF ^ ((v1 + s) & 0xFFFFFFFF) ^ (((v1 >> 5) + k1) & 0xFFFFFFFF)))) & 0xFFFFFFFF
        s = (s - _DELTA) & 0xFFFFFFFF
    return v0, v1

async def tea_cbc_encrypt(padded, key_bytes):
    k0, k1, k2, k3 = (struct.unpack_from("<I", key_bytes, o)[0] for o in (0, 4, 8, 12))
    out = bytearray(len(padded))
    prev_cipher = bytearray(8)
    prev_intermediate = bytearray(8)
    for i in range(0, len(padded), 8):
        xored = bytearray(8)
        for j in range(8):
            xored[j] = padded[i + j] ^ prev_cipher[j]
        e0, e1 = await tea_enc(struct.unpack_from("<I", xored, 0)[0],
                               struct.unpack_from("<I", xored, 4)[0], k0, k1, k2, k3)
        enc = bytearray(8)
        struct.pack_into("<I", enc, 0, e0)
        struct.pack_into("<I", enc, 4, e1)
        for j in range(8):
            out[i + j] = enc[j] ^ prev_intermediate[j]
        prev_cipher[:] = out[i:i + 8]
        prev_intermediate[:] = xored
        if i % 64 == 0:
            await asyncio.sleep(0)
    return bytes(out)

async def tea_cbc_decrypt(body, key_bytes):
    k0, k1, k2, k3 = (struct.unpack_from("<I", key_bytes, o)[0] for o in (0, 4, 8, 12))
    out = bytearray(len(body))
    prev_intermediate = bytearray(8)
    prev_cipher = bytearray(8)
    xored = bytearray(8)
    dec = bytearray(8)
    for i in range(0, len(body), 8):
        for j in range(8):
            xored[j] = body[i + j] ^ prev_intermediate[j]
        d0, d1 = await tea_dec(struct.unpack_from("<I", xored, 0)[0],
                               struct.unpack_from("<I", xored, 4)[0], k0, k1, k2, k3)
        struct.pack_into("<I", dec, 0, d0)
        struct.pack_into("<I", dec, 4, d1)
        for j in range(8):
            out[i + j] = dec[j] ^ prev_cipher[j]
        prev_cipher[:] = body[i:i + 8]
        prev_intermediate[:] = dec
        if i % 64 == 0:
            await asyncio.sleep(0)
    return bytes(out)

async def build_padded(content):
    pad_len = (8 - (len(content) + 10) % 8) % 8
    return bytes([pad_len, 0, 0]) + b"\x00" * pad_len + content + b"\x00" * 7

async def oicq_unpad(padded):
    if not padded or len(padded) < 8:
        return None
    if not all(padded[-1 - i] == 0 for i in range(7)):
        return None
    pad_len = padded[0] & 0x07
    s = 3 + pad_len
    e = len(padded) - 7
    return padded[s:e] if s < e else b""

async def encode_header(layout, so, cmd, oid, flags, length, k, v80):
    out = bytearray()
    for code in layout:
        value = {0: so, 1: cmd, 2: oid, 3: flags, 4: length}[code]
        if _FIELD_SIZES[code] == 1:
            out.append((value & 0xFF) ^ k)
        else:
            v = ((value & 0xFFFF) ^ v80) & 0xFFFF
            out.append(v & 0xFF)
            out.append((v >> 8) & 0xFF)
    return bytes(out)

async def layouts_from_mask(mask):
    s = str(mask).strip()
    try:
        ru = [int(c) for c in s]
    except ValueError:
        ru = [0, 1, 2, 3, 4]
    if sorted(ru) != [0, 1, 2, 3, 4]:
        ru = [0, 1, 2, 3, 4]
    return ru, [c for c in ru if c != 2]

async def build_packet(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=True):
    k = key[0]
    v80 = ((k << 8) | k) & 0xFFFF
    body = await tea_cbc_encrypt(await build_padded(content), key) if encrypted else content
    hdr = bytearray([msg_key, 0])
    for code in layout:
        value = {0: so, 1: cmd, 2: oid, 3: flags, 4: len(body)}[code]
        if _FIELD_SIZES[code] == 1:
            hdr.append((value & 0xFF) ^ k)
        else:
            v = ((value & 0xFFFF) ^ v80) & 0xFFFF
            hdr.append(v & 0xFF)
            hdr.append((v >> 8) & 0xFF)
    packet = bytearray(hdr + body)
    packet[1] = await crc7_buff(0, bytes(packet[2:])) & 0x7F
    return bytes(packet)

async def build_hello_packet(text, key, layout):
    data = text.encode("utf-8")[:25]
    content = len(data).to_bytes(4, "little") + data + b"\x00" * 9
    k = key[0]
    v80 = ((k << 8) | k) & 0xFFFF
    layout = [int(c) for c in str(layout).strip()]
    enc_body = await tea_cbc_encrypt(await build_padded(content), key)
    header_bytes = await encode_header(layout, 1, 1, 0, 1, len(enc_body), k, v80)
    packet = bytearray([0x63, 0x00]) + header_bytes + enc_body
    packet[1] = await crc7_buff(0, bytes(packet[2:])) & 0x7F
    return bytes(packet).hex()

def _put_varint(out, v):
    v = int(v)
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v & 0x7F)

def _put_zigvarint(out, v):
    z = (int(v) << 1) ^ (int(v) >> 63)
    _put_varint(out, z & 0xFFFFFFFFFFFFFFFF)

def _put_string(out, s):
    raw = s.encode("utf-8") if isinstance(s, str) else s
    _put_zigvarint(out, len(raw))
    out += raw

def _rd_varint(b, p):
    v = i = 0
    while True:
        c = b[p + i]
        v |= (c & 0x7F) << (7 * i)
        i += 1
        if not c & 0x80:
            return v, p + i

def _zag(v):
    return (v >> 1) ^ -(v & 1)

def _tea_encrypt_len(n):
    t = 1 + _SALT_LEN + n + _ZERO_LEN
    r = t % 8
    return t + (8 - r if r else 0)

def _dg_size(token_len, reliable=True):
    zv = bytearray()
    _put_zigvarint(zv, token_len)
    body = len(zv) + token_len
    return (HDR_RELIABLE if reliable else 8) + _tea_encrypt_len(body)

def split_token_bytes(token_bytes):
    n = len(token_bytes)
    raw = int(n * 0.85)
    p1 = raw - (raw % 40)
    while UDP_HEAD_AND_ENCRY_SIZE + _dg_size(p1) > MTU_LIMIT and p1 > 40:
        p1 -= 40
    return token_bytes[:p1], token_bytes[p1:]

def build_join_info_head(account_id, game_mode=15, match_mode=1, map_id=1,
                         country="IN", client_version="2.133.21",
                         client_version_code="2019118527",
                         client_url=_endpoints.UDP_CLIENT_URLS,
                         room_id=0, match_id=0,
                         drift_bottle_owner_id=0, drift_bottle_owner_name="",
                         enable_antihack_tick=1, friend_count=0,
                         client_ip="", client_fingerprint="",
                         session_tag=0, is_emulator=1):
    room = int(match_id or room_id)
    b = bytearray()
    _put_varint(b, int(account_id))
    _put_varint(b, room)
    b.append(1)
    b.append(int(game_mode) & 0xFF)
    _put_varint(b, room)
    b.append(int(map_id) & 0xFF)
    b.append(0)
    _put_varint(b, 0)
    _put_varint(b, 0)
    b.append(0)
    b.append(int(is_emulator) & 0xFF)
    b.append(0)
    b.append(1)
    b.append(2)
    b.append(3)
    b.append(int(enable_antihack_tick) & 0xFF)
    b.append(1)
    _put_string(b, country)
    _put_varint(b, 0)
    b.append(1)
    b.append(2)
    b.append(0)
    b.append(1)
    b.append(0)
    b.append(0)
    b.append(4)
    _put_string(b, client_version)
    _put_string(b, client_version_code)
    _put_string(b, client_url)
    b.append(0)
    b.append(0)
    _put_varint(b, int(friend_count))
    b.append(0)
    _put_varint(b, int(drift_bottle_owner_id))
    _put_string(b, drift_bottle_owner_name or "")
    b.append(1)
    _put_string(b, "")
    _put_string(b, "")
    b.append(0)
    _put_varint(b, 0)
    _put_varint(b, 0)
    b.append(0)
    b.append(0)
    b.append(0)
    _put_varint(b, 0)
    _put_string(b, "")
    _put_varint(b, 0)
    b.append(0)
    b.append(1)
    b.append(0)
    b.append(0)
    _put_varint(b, 0)
    _put_varint(b, 0)
    b.append(0)
    b.append(1)
    _put_string(b, "")
    _put_varint(b, 0)
    b.append(0)
    b.append(0)
    b.append(0)
    b.append(int(match_mode) & 0xFF)
    b.append(0)
    _put_varint(b, int(session_tag))
    b.append(2)
    b.append(0)
    _put_string(b, client_ip or "")
    _put_string(b, client_fingerprint or "")
    return bytes(b)

def build_join_post_body(account_id, token_part2, **kw):
    body = bytearray()
    body += build_join_info_head(account_id, **kw)
    _put_string(body, token_part2)
    return bytes(body)

async def build_join_match_startup(join_token, udp_key, match_code, account_id, block_val,
                                   server_ip="", region="BD",
                                   client_version="2.133.21",
                                   client_version_code="2019118527",
                                   access_token="",
                                   match_id=0, country="IN",
                                   map_id=1, game_mode=15, match_mode=1):
    join_token = join_token.strip()
    udp_key_b = bytes.fromhex(udp_key)
    match_code = [int(c) for c in str(match_code).strip()]
    enc_token = join_token.encode("utf-8") if isinstance(join_token, str) else join_token
    part1, part2 = split_token_bytes(enc_token)
    prepare_body = bytearray()
    _put_string(prepare_body, part1)
    prepare_pkt = (await build_packet(0x5E, match_code, 2, 447, 0, 1,
                                      bytes(prepare_body), udp_key_b)).hex()
    post_body = build_join_post_body(
        account_id, part2,
        game_mode=game_mode, match_mode=match_mode, map_id=map_id,
        country=country,
        client_version=client_version,
        client_version_code=client_version_code,
        match_id=int(match_id or block_val),
        client_ip=server_ip.split(":")[0] if server_ip else "",
    )
    post_pkt = await build_packet(0x5A, match_code, 2, 448, 1, 1, post_body, udp_key_b)
    return [prepare_pkt], post_pkt.hex()

async def decode_packet(packet, key, mask=None):
    import itertools
    data = bytes(packet) if isinstance(packet, bytes) else bytes.fromhex(packet)
    if len(data) < 8:
        return None
    k = key[0]
    v80 = ((k << 8) | k) & 0xFFFF
    crc_ok = (data[1] & 0x7F) == await crc7_buff(0, data[2:])
    if mask:
        ru, nr = await layouts_from_mask(mask)
        layouts = [("RUDP", ru), ("nonRUDP", nr)]
    else:
        layouts = [("RUDP", list(p)) for p in itertools.permutations([0, 1, 2, 3, 4])]
        layouts += [("nonRUDP", list(p)) for p in itertools.permutations([0, 1, 3, 4])]
    cands = []
    for kind, layout in layouts:
        off = 2
        f = {}
        ok = True
        for code in layout:
            size = _FIELD_SIZES[code]
            if off + size > len(data):
                ok = False
                break
            f[_FIELD_NAMES[code]] = (data[off] ^ k) if size == 1 else \
                ((data[off] | (data[off + 1] << 8)) ^ v80) & 0xFFFF
            off += size
        if not ok:
            continue
        if f["flags"] > 7 or f["sendOption"] > 7:
            continue
        extra = 3 if (f["flags"] & 4) else 0
        if off + extra > len(data):
            continue
        if f["length"] != len(data) - off - extra:
            continue
        ack_order = None
        if extra == 3:
            ack_order = ((data[off] | (data[off + 1] << 8)) ^ v80) & 0xFFFF
        body = data[off + extra:off + extra + f["length"]]
        content = None
        if f["flags"] & 1:
            if len(body) < 8 or len(body) % 8 != 0:
                continue
            content = await oicq_unpad(await tea_cbc_decrypt(body, key))
            if content is None:
                continue
        else:
            content = body
        score = (1 if crc_ok else 0) + (1 if content is not None else 0)
        cands.append({"kind": kind, "layout": layout, "headerLen": off, "msgKey": data[0],
                      "cmd": f["cmd"], "flags": f["flags"], "sendOrder": f["sendOption"],
                      "orderId": f.get("orderId"), "ackOrder": ack_order, "length": f["length"],
                      "content": content, "crcOk": crc_ok, "score": score})
    if not cands:
        return None
    cands.sort(key=lambda c: c["score"], reverse=True)
    return cands[0]







UDP_CMD = {1: "UDP_HELLO", 2: "UDP_ACK", 3: "UDP_PING", 4: "UDP_BYEBYE", 5: "UDP_LONGTIMENOSEE",
           6: "MUDP_CONNECT_ACK", 100: "RUDP_JOIN_MATCH", 101: "RUDP_PLAYER_JOIN",
           102: "RUDP_PLAYER_QUIT", 103: "RUDP_MATCH_END", 107: "RUDP_DEAD",
           110: "RUDP_BATTLE_START", 116: "RUDP_SYNC_SCENE_INFO", 117: "RUDP_SAFE_ZONE",
           130: "RUDP_JOIN_MATCH_FINISHED", 551: "RUDP_QUICK_CHAT",
           1901: "RUDP_GRI_SYNC", 2000: "RUDP_SERVER_TIME",
           2001: "RUDP_MY_STATE", 2012: "RUDP_OTHER_STATES",
           447: "RUDP_JOIN_MATCH_PREPARE", 448: "RUDP_JOIN_MATCH_POST"}


def describe(ptype, cmd):
    p = PROTOCOL.get(ptype, f"UNKNOWN_{ptype}")
    if isinstance(cmd, int):
        return f"{p}/{CMD_TABLES.get(ptype, {}).get(cmd, f'CMD_{cmd}')}"
    return p

def udp_cmd_name(cmd):
    return UDP_CMD.get(cmd, f"CMD_{cmd}")

def _rbyte(region):
    reg = str(region or "IND").upper()
    return 0x14 if reg == "IND" else (0x19 if reg == "BD" else 0x15)

def _idc_entries(region):
    reg = str(region or REGION).upper()
    return [{1: "IDC1", 2: 75, 3: reg}, {1: "IDC2", 2: 123, 3: reg}]

def _vi(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)

def _one(field, v):
    if isinstance(v, dict):
        body = _pb(v)
        return _vi((field << 3) | 2) + _vi(len(body)) + body
    if isinstance(v, int):
        return _vi(field << 3) + _vi(v)
    if isinstance(v, (str, bytes)):
        b = v.encode() if isinstance(v, str) else v
        return _vi((field << 3) | 2) + _vi(len(b)) + b
    raise TypeError(type(v))

def _pb(fields):
    out = bytearray()
    for f, v in fields.items():
        if isinstance(v, list):
            for it in v:
                out += _one(f, it)
        else:
            out += _one(f, v)
    return bytes(out)

def _br_rbyte(region):
    r = str(region or "BD").upper()
    return 0x19 if r == "BD" else (0x14 if r == "IND" else 0x15)

def _br_frame(ptype, region, proto, key, iv):
    enc = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(proto, 16))
    return bytes([ptype, _br_rbyte(region)]) + len(enc).to_bytes(4, "big") + enc

def _br_idc(reg, pings=(75, 123)):
    return [{1: "IDC1", 2: pings[0], 3: reg},
            {1: "IDC2", 2: pings[1], 3: reg}]

_C_S1 = "0200044B122D3B02010000000000000000000000000000E3172CED00"

# Original NGGL BR squad-create encoding (fixed 0515 opcode, as in NGGL).
def _nggl_group_frame(plain, key, iv):
    encrypted = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(plain, 16))
    return bytes.fromhex("0515") + len(encrypted).to_bytes(4, "big") + encrypted

def nggl_create_team(key, iv, game_version="2.133.21"):
    fields = {
        1: 1, 2: {2: bytes.fromhex("01"), 3: 1, 4: 3, 5: "en",
            8: {1: "IDC3", 2: 123, 3: "IND"}, 9: 1,
            10: bytes.fromhex("01090a0b1219202729"), 11: 2, 13: 1,
            14: {1: "08FBA33B4BABE2790205390333330000009700050092005F72697EB2134DCBB2467625142201040e38e848dc0e748c3f6aa04d81000000ff1113090dcacfa16d",
                 2: 478, 3: "7e585d55", 4: "y[Z]", 6: 12, 7: "15686677735a7506101c",
                 8: str(game_version), 9: 3, 10: 1, 11: "03626253513637754174"},
            19: 329, 21: bytes.fromhex("374f521955"), 24: {1: 21},
            27: "a_6534489873065906362"}}
    return _nggl_group_frame(_pb(fields), key, iv)

def br_create_squad_pkt(region, client_version, key, iv):
    reg = str(region or "IND").upper()
    f = {
        1: 1,
        2: {
            2: b"\x01", 3: 15, 4: SQUAD_PLAYERS - 1, 5: "en",
            8: _br_idc(reg), 9: 1,
            10: bytes.fromhex("01090a0b12191a202729"),
            11: 1, 13: 1,
            14: {1: _C_14_1, 2: 40, 3: _C_14_3, 4: "w\\Z]", 6: 12, 7: _C_14_7,
                 8: client_version or "2.133.21", 9: 6, 10: 2, 11: _C_14_11},
            19: 329, 21: bytes.fromhex("374f521955"),
            24: [{1: 3, 2: 360}, {1: 4, 2: 391}, {1: 5, 2: 156},
                 {1: 29, 2: 204}, {1: 22, 2: 118}, {1: 14, 2: 139}, {1: 21}],
            30: ("https://dl-ind-production.freefiremobile.com/"
                 "2832022628717E276054_7104117490_107_1767713981_0"),
        },
    }
    return _br_frame(0x05, reg, _pb(f), key, iv)

def br_join_team_pkt(code, region, client_version, key, iv):
    reg = str(region or "IND").upper()
    field9 = {1: _C_14_1, 2: 40, 3: _C_14_3, 4: "w\\Z]", 6: 12, 7: _C_14_7,
              8: client_version or "2.133.21", 9: 6, 10: 2, 11: _C_14_11}
    f = {1: 4, 2: {
        4: bytes.fromhex("01090a0b121619201d2729"),
        5: str(code), 6: 6, 8: 1,
        9: field9,
        11: _br_idc(reg, (99, 136)),
        13: "en", 16: bytes.fromhex("374f521955"),
        20: [{1: 3, 2: 360}, {1: 4, 2: 391}, {1: 5, 2: 156},
             {1: 29, 2: 204}, {1: 22, 2: 118}, {1: 14, 2: 139}, {1: 21}],
        27: {1: 2, 2: 4}}}
    return _br_frame(0x05, reg, _pb(f), key, iv)

def br_start_squad_pkt(uid, region, key, iv):
    reg = str(region or "IND").upper()
    return _br_frame(0x05, reg,
                     _pb({1: 9, 2: {1: int(uid), 7: _br_idc(reg)}}),
                     key, iv)

async def send_op31(group_id, region, key, iv):
    fields = {1: 31, 2: {1: int(group_id)}}
    pkt = f"05{_rbyte(region):02x}"
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), pkt, key, iv)

async def GeneRaTePk(Pk, N, K, V):
    PkEnc = await EnC_PacKeT(Pk, K, V)
    _ = await DecodE_HeX(int(len(PkEnc) // 2))
    if len(_) == 2:
        HeadEr = N + "000000"
    elif len(_) == 3:
        HeadEr = N + "00000"
    elif len(_) == 4:
        HeadEr = N + "0000"
    elif len(_) == 5:
        HeadEr = N + "000"
    else:
        HeadEr = N + "0000"
    return bytes.fromhex(HeadEr + _ + PkEnc)

async def EnC_PacKeT(HeX, K, V):
    return AES.new(K, AES.MODE_CBC, V).encrypt(pad(bytes.fromhex(HeX), 16)).hex()

async def DecodE_HeX(H):
    R = hex(H)
    F = str(R)[2:]
    if len(F) == 1:
        F = "0" + F
        return F
    else:
        return F

def _decode_frame_payload(payload):
    if not HAS_PARSER:
        return None
    try:
        parsed = Parser().parse(payload.hex())
        decoded = {}
        for r in parsed:
            wt = r.wire_type
            if wt == "length_delimited":
                try:
                    sub = r.data.results
                    nested = {}
                    for sr in sub:
                        if sr.wire_type == "length_delimited":
                            try:
                                inner = sr.data.results
                                nested_inner = {}
                                for ir in inner:
                                    if ir.wire_type == "length_delimited":
                                        nested_inner[str(ir.field)] = {"data": "nested"}
                                    else:
                                        nested_inner[str(ir.field)] = {"data": ir.data}
                                nested[str(sr.field)] = nested_inner
                            except Exception:
                                nested[str(sr.field)] = {"data": str(sr.data)}
                        else:
                            nested[str(sr.field)] = {"data": sr.data}
                    decoded[str(r.field)] = nested
                except Exception:
                    decoded[str(r.field)] = {"data": str(r.data)}
            else:
                decoded[str(r.field)] = {"data": r.data}
        return decoded
    except Exception:
        return None

def _extract_team_code(decoded, master_id):
    if not isinstance(decoded, dict):
        return None
    candidates = []
    r5 = decoded.get("5")
    if isinstance(r5, dict):
        for k in ("1", "2", "3", "4", "5", "6", "11"):
            v = r5.get(k)
            if isinstance(v, dict):
                v = v.get("data")
            if isinstance(v, (str, int)):
                candidates.append(str(v))
    for k in ("1", "2", "3"):
        v = decoded.get(k)
        if isinstance(v, dict):
            v = v.get("data")
        if isinstance(v, (str, int)):
            candidates.append(str(v))
    for c in candidates:
        if not c or c == str(master_id):
            continue
        if c.isdigit() and len(c) >= 12 and c != str(master_id):
            continue
        return c
    for c in candidates:
        if c and c != str(master_id):
            return c
    return None

def _match_info_from_frame(ptype, cmd, decoded, payload=None):
    is_matchmaking = (ptype == 0x03 and cmd == 5)
    is_reconnect = (ptype == 0x11 and cmd == 3)
    if not (is_matchmaking or is_reconnect):
        return None

    def _extract(d):
        if not isinstance(d, dict):
            return None
        r5 = d.get("5") or d.get(5) or {}
        if not isinstance(r5, dict):
            return None
        ip_port = r5.get("2") or r5.get(2)
        udp_key = r5.get("3") or r5.get(3)
        token = r5.get("4") or r5.get(4)
        mcode = r5.get("42") or r5.get(42)
        if isinstance(ip_port, dict):
            ip_port = ip_port.get("data")
        if isinstance(udp_key, dict):
            udp_key = udp_key.get("data")
        if isinstance(token, dict):
            token = token.get("data")
        if isinstance(mcode, dict):
            mcode = mcode.get("data")
        if (isinstance(ip_port, str) and ":" in ip_port
                and isinstance(udp_key, str)
                and isinstance(token, str) and mcode is not None):
            r5_clean = dict(r5)
            r5_clean["2"] = ip_port
            r5_clean["3"] = udp_key
            r5_clean["4"] = token
            r5_clean["42"] = str(mcode)
            return r5_clean
        return None

    result = _extract(decoded)
    if result:
        return result

    if payload is not None:
        try:
            alt = parse_proto(payload)
            alt_norm = {}
            for k, vals in alt.items():
                for kind, v in vals:
                    if kind == "bytes":
                        try:
                            nested = parse_proto(bytes.fromhex(v))
                            alt_norm[str(k)] = {
                                str(nk): [{"data": nv} for _, nv in nv_list]
                                for nk, nv_list in nested.items()
                            }
                            break
                        except Exception as _exc:
                            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
                    else:
                        alt_norm.setdefault(str(k), []).append({"data": v})
            return _extract(alt_norm)
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    return None

def _pput_varint(out, v):
    v = int(v)
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v & 0x7F)

def _pput_zig(out, v):
    z = (int(v) << 1) ^ (int(v) >> 63)
    _pput_varint(out, z & 0xFFFFFFFFFFFFFFFF)

def _pput_float(o, f):
    bits = struct.unpack("<I", struct.pack("<f", f))[0]
    _pput_varint(o, bits)

def _prd_varint(b, p):
    v = i = 0
    while True:
        c = b[p + i]
        v |= (c & 0x7F) << (7 * i)
        i += 1
        if not c & 0x80:
            return v, p + i

def _pzag(v):
    return (v >> 1) ^ -(v & 1)

def _decode_other_states(body):
    players = {}
    if body is None or len(body) < 4:
        return players
    p = 2
    while p < len(body) - 1:
        try:
            sid = body[p]; p += 1
            x, p = _prd_varint(body, p); y, p = _prd_varint(body, p); z, p = _prd_varint(body, p)
            vx, p = _prd_varint(body, p); vy, p = _prd_varint(body, p); vz, p = _prd_varint(body, p)
            yr = body[p]; p += 1; ay = body[p]; p += 1; axz = body[p]; p += 1
            ps = body[p]; p += 1; pp = body[p]; p += 1
            plat, p = _prd_varint(body, p); cus = body[p]; p += 1
        except (IndexError, ValueError):
            break
        pos = (_pzag(x), _pzag(y), _pzag(z))
        if not (1 <= sid <= 64) or any(abs(v) > 4000000 for v in pos):
            break
        players[sid] = {
            "pos": pos,
            "vel": (_pzag(vx), _pzag(vy), _pzag(vz)),
            "yrot": yr, "aim_y": ay, "aim_xz": axz,
            "physx_state": ps, "physx_pose": pp,
            "platform": plat, "custom": cus,
        }
    return players

def _decode_my_state(body):
    if body is None or len(body) < 4:
        return None
    try:
        if len(body) >= 9 and body[0] == 0 and 1 <= body[1] <= 8 and 1 <= body[2] <= 32:
            p = 3
        else:
            p = 0
            _pid, p = _prd_varint(body, p)
        x, p = _prd_varint(body, p)
        y, p = _prd_varint(body, p)
        z, p = _prd_varint(body, p)
    except (IndexError, ValueError):
        return None
    return (_pzag(x), _pzag(y), _pzag(z))

def _decode_player_join(body):
    if body is None or len(body) < 4:
        return None
    try:
        p = 0
        uid, p = _prd_varint(body, p); _s, p = _prd_varint(body, p)
        pid, p = _prd_varint(body, p); rl, p = _prd_varint(body, p)
        n = _pzag(rl)
        name = body[p:p+n].decode("utf-8", "replace")
    except (IndexError, ValueError):
        return None
    return uid, pid, name

def _cs_capture_identity(cs_session, content, account_id):
    """Feed a cmd-101 (S2C_RUDP_PlayerJoin_Res) body into the CS gameplay
    session state. Returns True when this join established OUR identity.

    Mirrors the BR engine: every join builds the roster, and the join whose
    user_id equals our account_id sets state.my_id. Without that, my_id stays
    None and CSGameplay.tick() bails at its first gate -> the CS-rank bot joins
    (447/448) but never sends a single movement packet.
    """
    state = getattr(cs_session, "state", None)
    if state is None:
        return False
    info = _decode_player_join(content)
    if not info:
        return False
    uid, full_id, pname = info
    try:
        state.add_player(full_id, pname)
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    try:
        if uid == int(account_id):
            cur_id = state.snapshot().my_id
            if cur_id is None or cur_id != full_id:
                state.set_identity(full_id)
                return True
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    return False

def _sync_squad_slot_bus(cs_session, my_slot=None):
    bus_path = getattr(cs_session, "squad_bus_path", None)
    state = getattr(cs_session, "state", None)
    acct = str(getattr(cs_session, "account_id", "") or "")
    if not bus_path or state is None:
        return
    now = time.time()
    # The four squad accounts run in separate processes on one machine, so the
    # read-modify-write below races: two bots that both read before either
    # writes would drop one entry forever until that process re-published.
    # A sidecar flock serialises the critical section so every squadmate's
    # slot always lands in the bus.
    lock_file = None
    try:
        try:
            import fcntl
            lock_file = open(bus_path + ".lock", "a+")
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        except Exception:
            if lock_file is not None:
                try:
                    lock_file.close()
                except Exception as _exc:
                    logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
            lock_file = None
        data = {}
        if os.path.exists(bus_path):
            try:
                with open(bus_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = {k: v for k, v in raw.items()
                            if isinstance(v, dict) and now - float(v.get("ts", 0)) < 1800.0}
            except Exception:
                data = {}
        changed = False
        if my_slot is not None and acct:
            prev = data.get(acct)
            if not prev or prev.get("slot") != int(my_slot):
                data[acct] = {"slot": int(my_slot), "ts": now}
                changed = True
        if changed:
            tmp = f"{bus_path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, bus_path)
        for k, v in data.items():
            if k != acct and "slot" in v:
                try:
                    state.add_squad_mate(int(v["slot"]))
                except Exception as _exc:
                    logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    finally:
        if lock_file is not None:
            try:
                import fcntl
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            except Exception as _exc:
                logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
            try:
                lock_file.close()
            except Exception as _exc:
                logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)


def _cs_pick_enemy(state, players, my_pos):
    """Nearest live enemy short-id from a cmd-2012 players dict, excluding
    teammates and self. Uses roster teams, shared squad slots, and spawn-side
    classification; falls back to excluding close-spawn clusters if bimodal.
    """
    if my_pos is None:
        return None
    snap = state.snapshot()
    if snap.my_id is None:
        return None
    mates = state.teammates()
    my_short = snap.my_short
    # Mid-round safety fallback if teammates are still unknown: if there are
    # players far across the CS map (>28k) AND players right next to us (<16k),
    # prefer the far enemy side instead of walking to a nearby teammate.
    cands = []
    for short, info in players.items():
        if short == my_short or short in mates:
            continue
        # Knocked/downed players (physx_pose == 8) are never chase targets -
        # in particular a knocked teammate we failed to classify must not be
        # walked into. Knocked enemies are skipped too: walking to a corpse
        # instead of a live enemy is never the intent.
        if info.get("physx_pose") == 8:
            continue
        pos = info.get("pos")
        if not pos:
            continue
        d2 = (pos[0] - my_pos[0]) ** 2 + (pos[2] - my_pos[2]) ** 2
        cands.append((short, info, d2))
    if not cands:
        return None
    if not mates and any(d2 > 28000.0 ** 2 for _, _, d2 in cands) and any(d2 < 16000.0 ** 2 for _, _, d2 in cands):
        far_cands = [c for c in cands if c[2] >= 20000.0 ** 2]
        if far_cands:
            cands = far_cands
    best_up, best_up_d = None, None
    best_any, best_any_d = None, None
    for short, info, d2 in cands:
        if best_any_d is None or d2 < best_any_d:
            best_any_d, best_any = d2, short
        if info.get("physx_pose") != 8 and (best_up_d is None or d2 < best_up_d):
            best_up_d, best_up = d2, short
    return best_up if best_up is not None else best_any

def _cs_feed_target(cs_session, players, now):
    """Bridge live enemy positions (cmd 2012) into the CS gameplay session state.

    Always locks onto the nearest live enemy from cmd 2012 so MovementPlanner
    and Homer both track and move directly toward the closest enemy.
    """
    state = getattr(cs_session, "state", None)
    if state is None:
        return False
    _sync_squad_slot_bus(cs_session)
    # spawn-distance teammate heuristic removed: it permanently tagged the
    # entire enemy team as mates on CS-size maps, so no enemy was ever a
    # chase candidate. Mates now come from the squad bus / roster only.
    snap = state.snapshot()
    if snap.my_id is None or snap.my_pos is None:
        return False
    short = _cs_pick_enemy(state, players, snap.my_pos)
    if short is None:
        if snap.target_short is not None:
            state.set_target(None)
        return False
    if snap.target_short != short:
        state.set_target(short)
    state.update_target(players[short], now)
    return True

def _decode_quick_chat(body):
    if body is None or len(body) < 3:
        return None
    try:
        p = 0
        cid, p = _prd_varint(body, p)
        _iid, p = _prd_varint(body, p)
        sender, p = _prd_varint(body, p)
    except (IndexError, ValueError):
        return None
    return cid, sender & 0xFF, sender

def _decode_server_time(body):
    if body is None or len(body) < 1:
        return None
    try:
        tick, _ = _prd_varint(body, 0)
    except (IndexError, ValueError):
        return None
    return tick

def _build_player_state(pid, pos, rot, tdir, vel, aim, ps=0, pp=0, plat=0, ping=0):
    o = bytearray()
    _pput_varint(o, pid)
    _pput_zig(o, pos[0]); _pput_zig(o, pos[1]); _pput_zig(o, pos[2])
    _pput_zig(o, rot[0]); _pput_zig(o, rot[1]); _pput_zig(o, rot[2])
    _pput_zig(o, tdir[0]); _pput_zig(o, tdir[1])
    _pput_zig(o, vel[0]); _pput_zig(o, vel[1]); _pput_zig(o, vel[2])
    o.append(ps & 0xFF); o.append(pp & 0xFF)
    _pput_float(o, aim[0]); _pput_float(o, aim[1]); _pput_float(o, aim[2])
    _pput_varint(o, plat); o.append(0); _pput_varint(o, ping)
    o.append(0); _pput_varint(o, 0); o.append(0)
    return bytes(o)

def _build_c2s_state(pid, pos, rot, tdir, vel, aim, server_time, ps=0, pp=0, ping=0):
    o = bytearray()
    o += _build_player_state(pid, pos, rot, tdir, vel, aim, ps=ps, pp=pp, ping=ping)
    _pput_varint(o, server_time & 0xFFFFFFFF)
    return bytes(o)

def _captured_own_fields(body):
    # Matches cs_rank_udpxrishu parse_server_pos + captured S2C cmd 2001:
    # body[0]==0, 1<=team<=8, 1<=slot<=32, followed by zigzag x, y, z (and optional fields).
    if not body or len(body) < 9 or body[0] != 0 or not (1 <= body[1] <= 8) or not (1 <= body[2] <= 32):
        return None
    team = body[1]
    slot = body[2]
    try:
        values = []
        p = 0
        while p < len(body) and len(values) < 23:
            val, p = _prd_varint(body, p)
            values.append(val)
        if len(values) >= 15:
            return {"team": team, "slot": slot, "stick_a": values[6], "stick_aux": values[7], "stick_b": values[8],
                    "input_a": values[9], "input_b": values[10], "physx_state": values[14]}
        return {"team": team, "slot": slot, "stick_a": 0, "stick_aux": 0, "stick_b": 0,
                "input_a": 0, "input_b": 0, "physx_state": 0}
    except (IndexError, ValueError):
        return {"team": team, "slot": slot, "stick_a": 0, "stick_aux": 0, "stick_b": 0,
                "input_a": 0, "input_b": 0, "physx_state": 0}


def _cs_adopt_own_state(cs_session, content, brain=None):
    """Adopt the plaintext S2C cmd-2001 own-state echo onto the live CS session.

    Mirrors css3's _on_own_state (the user-attested working reference), which
    runs with NO crc gate - the body is shape-validated by _decode_my_state and
    _captured_own_fields (fixed 00 02 prefix, 23 varints). This echo is the
    authoritative source of our in-match identity for movement: css3 builds the
    cmd-2001 upload entity as (1 << 24) | slot from it (slot = v[2]) and never
    derives movement identity from the encrypted cmd-101 join. Returns
    (my_pos, own_fields) so the receive loop can keep its own bookkeeping.
    """
    mp = _decode_my_state(content)
    own_fields = _captured_own_fields(content)
    state = getattr(cs_session, "state", None)
    if own_fields is not None:
        try:
            cs_session.own_fields = own_fields
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
        # The movement entity id is (team << 24) | slot. css3 hardcodes team 1
        # and takes the slot from this echo; cmd 101 is encrypted and never
        # yields a usable identity, so the echo slot is authoritative. The
        # echo id is tracked separately so death/revive matching works even
        # when cmd 101 grabbed an identity from another id space first.
        echo_id = (1 << 24) | own_fields["slot"]
        if state is not None:
            try:
                set_echo = getattr(state, "set_echo_identity", None)
                if set_echo is not None:
                    set_echo(echo_id)
                elif state.my_id is None:
                    state.set_identity(echo_id)
            except Exception as _exc:
                logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
        _sync_squad_slot_bus(cs_session, own_fields["slot"])
    if mp is not None and state is not None:
        # RESYNC, do not overwrite. css3 drives its position locally and only
        # rebases when the server moves it FAR (AUTO_MOVE_RESYNC_DISTANCE); the
        # router's on_my_state already uses seed_my_pos for the same reason. An
        # unconditional set_my_pos here yanked the bot back to the server's
        # (lagging) echo every packet, so its own planned advance never
        # accumulated and it never actually walked.
        try:
            state.seed_my_pos(mp)
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    if mp is not None and brain is not None:
        brain.my_pos = mp
    return mp, own_fields


def _captured_move_body(entity_id, pos, sticks, inputs, velocity, pose, aim,
                        net_tick, counter_ms, physx_state=0, stick_aux=0):
    # C2S 2001: exact 24-varint field ordering in the user's capture.
    # net_tick and input/stick semantics remain inferred, not proven.
    o = bytearray()
    _pput_varint(o, entity_id)
    for v in pos: _pput_zig(o, v)
    for v in (sticks[0], stick_aux, sticks[1], inputs[0], inputs[1]): _pput_varint(o, v)
    for v in velocity: _pput_zig(o, v)
    for v in (physx_state, pose): _pput_varint(o, v)
    for v in aim: _pput_float(o, v)
    for v in (0, 0, net_tick, 0, 0, 0, counter_ms): _pput_varint(o, v)
    return bytes(o)


async def _send_position(loop, sock, remote, udp_key_b, nr, pid, old_pos, new_pos,
                         server_time, aim_yaw=0.0, speed=500, ping=90, own_fields=None):
    if own_fields is None:
        return
    new_pos = tuple(int(v) for v in new_pos)
    old_pos = tuple(int(v) for v in old_pos)
    dx, dz = new_pos[0] - old_pos[0], new_pos[2] - old_pos[2]
    dist = math.sqrt(dx * dx + dz * dz)
    if dist >= 1:
        ux, uz = dx / dist, dz / dist
        velocity = (int(ux * speed), 0, int(uz * speed))
        aim = (ux, 0.0, uz)
        pose = POSE_DASHING
    else:
        rad = math.radians(aim_yaw)
        velocity = (0, 0, 0)
        aim = (math.sin(rad), 0.0, math.cos(rad))
        pose = POSE_STANDING
    entity = (1 << 24) | own_fields["slot"]
    body = _captured_move_body(entity, new_pos,
              (own_fields["stick_a"], own_fields["stick_b"]),
              (own_fields["input_a"], own_fields["input_b"]), velocity, pose, aim,
              int(ping) & 0xFFFFFFFF, int(server_time) & 0xFFFFFFFF,
              physx_state=own_fields["physx_state"], stick_aux=own_fields["stick_aux"])
    # The supplied capture uses plaintext flags=0 for most movement packets.
    # Reuse this match's negotiated header layout, key byte and CRC instead
    # of hard-coding the capture's fc key or precomputed checksum. Do not send
    # piggyback ACKs: their three-byte format is not yet fully established.
    pkt = await build_packet(0x6A, nr, 0, CMD_PLAYER_STATE_UPLOAD, None, 0,
                             body, udp_key_b, encrypted=False)
    try:
        await loop.sock_sendto(sock, pkt, remote)
    except OSError:
        pass

class _BotBrain:
    def __init__(self, pid, squad_ids, squad_count):
        self.pid = pid
        self.squad_ids = set(squad_ids)
        self.squad_count = max(1, squad_count)
        self.slot_index = 0
        idx = 0
        for sid in sorted(self.squad_ids):
            if sid == pid:
                self.slot_index = idx
                break
            idx += 1

        slot_ang = (2 * math.pi / self.squad_count) * self.slot_index
        er = random.uniform(JHUND_SLOT_MIN, JHUND_SLOT_MAX)
        self.enemy_off = (math.cos(slot_ang) * er, math.sin(slot_ang) * er)

        lead_ang = (2 * math.pi / self.squad_count) * self.slot_index + math.pi
        lr = random.uniform(120.0, 260.0)
        self.leader_off = (math.cos(lead_ang) * lr, math.sin(lead_ang) * lr)

        self.my_pos = None
        self.server_time_ms = 0
        self.joined_at = time.time()
        self.target_short = None
        self.target_pos = None
        self.target_vel = (0.0, 0.0)
        self.target_seen = 0.0
        self.teammates = {}
        self.enemies = {}
        self.yaw = 0.0
        self.my_short = pid & 0xFF
        self.my_team = (pid >> 24) & 0xFF
        self.random_goal = None
        self.random_until = 0.0
        self.leader_pos = None
        self.identity_set = False

    def set_identity(self, full_id):
        self.my_short = full_id & 0xFF
        self.my_team = (full_id >> 24) & 0xFF
        self.pid = int(full_id)
        self.identity_set = True

    def is_teammate(self, short_id, roster):
        if short_id == self.my_short:
            return False
        ent = roster.get(short_id)
        if not ent:
            return False
        return ((ent[0] >> 24) & 0xFF) == self.my_team

    def update_positions(self, players, roster):
        self.teammates.clear()
        self.enemies.clear()
        for sid, info in players.items():
            if sid == self.my_short:
                continue
            pos = info.get("pos")
            if not pos:
                continue
            if self.is_teammate(sid, roster):
                self.teammates[sid] = pos
            else:
                if info.get("physx_pose") != 8:
                    self.enemies[sid] = pos
        if self.teammates and self.my_pos is not None:
            best = None
            best_d = None
            for sid, p in self.teammates.items():
                d = (p[0] - self.my_pos[0])**2 + (p[2] - self.my_pos[2])**2
                if best_d is None or d < best_d:
                    best_d = d
                    best = p
            self.leader_pos = best
        else:
            self.leader_pos = None

    def set_target(self, short_id):
        if short_id == self.my_short:
            return
        if short_id != self.target_short:
            self.target_pos = None
            self.target_seen = 0.0
            self.target_vel = (0.0, 0.0)
        self.target_short = short_id

    def clear_target(self):
        self.target_short = None
        self.target_pos = None
        self.target_seen = 0.0
        self.target_vel = (0.0, 0.0)

    def update_target_pos(self, info, now):
        prev = self.target_pos
        prev_seen = self.target_seen
        self.target_pos = info["pos"]
        self.target_seen = now
        if prev is not None and prev_seen > 0:
            dt = now - prev_seen
            if 0.01 < dt < 2.0:
                vx = (info["pos"][0] - prev[0]) / dt
                vz = (info["pos"][2] - prev[2]) / dt
                if abs(vx) < 30000 and abs(vz) < 30000:
                    self.target_vel = (vx, vz)

    def nearest_enemy(self):
        if self.my_pos is None or not self.enemies:
            return None
        my = self.my_pos
        best_sid = None
        best_d = 1e18
        for sid, pos in self.enemies.items():
            dx = pos[0] - my[0]; dz = pos[2] - my[2]
            d = dx * dx + dz * dz
            if d < best_d:
                best_d = d
                best_sid = sid
        return best_sid

    def server_time_now(self, now):
        if self.server_time_ms:
            return (self.server_time_ms + int((now - self.joined_at) * 1000.0)) & 0xFFFFFFFF
        return int((now - self.joined_at) * 1000.0) & 0xFFFFFFFF

    def plan(self, now):
        if self.my_pos is None:
            return None
        my = self.my_pos
        eox, eoz = self.enemy_off
        lox, loz = self.leader_off

        if (self.target_short is None
                or self.target_pos is None
                or (now - self.target_seen) > JHUND_MAX_AGE):
            auto = self.nearest_enemy()
            if auto is not None:
                self.set_target(auto)

        if (self.target_short is not None
                and self.target_pos is not None
                and (now - self.target_seen) <= JHUND_MAX_AGE):
            tx, ty, tz = self.target_pos
            age = now - self.target_seen
            if 0.05 < age < 1.0:
                vx, vz = self.target_vel
                tx += vx * age
                tz += vz * age
            tx += eox
            tz += eoz
            dx = tx - my[0]; dz = tz - my[2]
            dist = math.sqrt(dx * dx + dz * dz)
            new_y = int(my[1] + (ty - my[1]) * CHASE_Y_LERP)
            if dist <= STICK_DIST:
                if dist >= 1:
                    self.yaw = math.degrees(math.atan2(dx, dz))
                return (my[0], new_y, my[2]), dist, False
            step = STEP_PER_TICK
            if dist > JHUND_DASH_DIST:
                step = DASH_VEL * (MOVE_INTERVAL / 0.1)
            move = step if dist > step else dist
            self.yaw = math.degrees(math.atan2(dx, dz))
            nx = int(my[0] + dx / dist * move)
            nz = int(my[2] + dz / dist * move)
            return (nx, new_y, nz), dist, True

        if self.leader_pos is not None:
            tx = self.leader_pos[0] + lox
            tz = self.leader_pos[2] + loz
            ty = self.leader_pos[1]
            dx = tx - my[0]; dz = tz - my[2]
            dist = math.sqrt(dx * dx + dz * dz)
            if dist < LEADER_DEADZONE:
                return (my[0], my[1], my[2]), dist, False
            new_y = int(my[1] + (ty - my[1]) * CHASE_Y_LERP)
            step = STEP_PER_TICK
            if dist > JHUND_DASH_DIST:
                step = DASH_VEL * (MOVE_INTERVAL / 0.1)
            move = step if step < dist else dist
            self.yaw = math.degrees(math.atan2(dx, dz))
            nx = int(my[0] + dx / dist * move)
            nz = int(my[2] + dz / dist * move)
            return (nx, new_y, nz), dist, True

        if self.random_goal is None or now >= self.random_until:
            ang = random.uniform(0, 2 * math.pi)
            r = random.uniform(1500.0, 3000.0)
            self.random_goal = (int(my[0] + math.cos(ang) * r),
                                my[1],
                                int(my[2] + math.sin(ang) * r))
            self.random_until = now + random.uniform(1.0, 2.0)
        tx, ty, tz = self.random_goal
        dx = tx - my[0]; dz = tz - my[2]
        dist = math.sqrt(dx * dx + dz * dz)
        if dist < 50.0:
            self.random_goal = None
            return (my[0], my[1], my[2]), 0.0, False
        step = STEP_PER_TICK
        move = step if dist > step else dist
        self.yaw = math.degrees(math.atan2(dx, dz))
        nx = int(my[0] + dx / dist * move)
        nz = int(my[2] + dz / dist * move)
        return (nx, my[1], nz), dist, True

# TCP transport barrier: ready means connected and startup writes drained, not
# a server-side authentication acknowledgement.
TCP_READY_TIMEOUT = 90.0
TCP_CONNECT_TIMEOUT = 10.0
TCP_STABLE_SECONDS = 1.0

class TcpSquadBarrier:
    def __init__(self, expected_ids):
        self.expected = {int(uid) for uid in expected_ids}
        self.connections = {}
        self.changed = asyncio.Event()
        self.generation = 0

    def register(self, uid, reader, writer):
        self.connections[int(uid)] = (reader, writer)
        self.generation += 1
        self.changed.set()

    def unregister(self, uid, writer):
        item = self.connections.get(int(uid))
        if item and item[1] is writer:
            del self.connections[int(uid)]
            self.generation += 1
            self.changed.set()

    def ready(self):
        for uid in self.expected:
            item = self.connections.get(uid)
            if (item is None or item[1].is_closing() or item[0].at_eof()
                    or getattr(item[0], "_eof", False)):
                return False
        return True

    async def wait_ready(self, timeout=TCP_READY_TIMEOUT, stable=TCP_STABLE_SECONDS):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        ready_since = None
        last_generation = self.generation
        while True:
            now = loop.time()
            if last_generation != self.generation:
                ready_since = None
                last_generation = self.generation
            if self.ready():
                if ready_since is None:
                    ready_since = now
                if now - ready_since >= stable:
                    return True
            else:
                ready_since = None
            remaining = deadline - now
            if remaining <= 0:
                return False
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), min(0.25, remaining))
            except asyncio.TimeoutError:
                pass


async def _open_account_tcp(ip, port, auth_online, ka_bytes):
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(ip, int(port)), timeout=TCP_CONNECT_TIMEOUT)
    try:
        writer.write(auth_online)
        await asyncio.wait_for(writer.drain(), timeout=TCP_CONNECT_TIMEOUT)
        writer.write(ka_bytes)
        await asyncio.wait_for(writer.drain(), timeout=TCP_CONNECT_TIMEOUT)
        if writer.is_closing() or reader.at_eof() or getattr(reader, "_eof", False):
            raise ConnectionError("TCP closed during startup")
        return reader, writer
    except BaseException:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
        raise


async def _account_tcp_keepalive(writer, ka_bytes):
    try:
        while True:
            await asyncio.sleep(15)
            writer.write(ka_bytes)
            await writer.drain()
    except asyncio.CancelledError:
        raise
    except Exception:
        writer.close()


async def slave_loop(acct, holder, match_infos, stop_evt):
    tag = acct["tag"]
    region = acct.get("region", REGION)
    ip, port = acct["game_server"].split(":")
    key, iv = acct["key"], acct["iv"]
    ingame_id = int(acct["ingame_id"])
    auth_online = await build_auth_packet(ingame_id, acct["jwt"], acct["ts"], key, iv, region, "OnLine")
    ka_bytes = await send_keep_alive(region)
    remote_version = _PLAY_VERSION
    barrier = holder["tcp_barrier"]
    while not stop_evt.is_set():
        writer = None
        ka_task = None
        try:
            reader, writer = await _open_account_tcp(ip, port, auth_online, ka_bytes)
            barrier.register(ingame_id, reader, writer)
            _log(f"Tcp Connected => {acct.get('name', tag)}")
            ka_task = asyncio.create_task(_account_tcp_keepalive(writer, ka_bytes))
            # Keep waiting while this transport is alive; do not let an early
            # member time out while another account is still connecting.
            while not holder["team_code_ready"].is_set() and not stop_evt.is_set():
                if (writer.is_closing() or reader.at_eof()
                        or getattr(reader, "_eof", False) or ka_task.done()):
                    raise ConnectionError("TCP closed before team code")
                try:
                    await asyncio.wait_for(holder["team_code_ready"].wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
            if stop_evt.is_set():
                break
            team_code = holder["team_code"]
            writer.write(br_join_team_pkt(team_code, region, remote_version, key, iv))
            await writer.drain()
            joined = False
            buf = bytearray()
            while not stop_evt.is_set():
                try:
                    chunk = await asyncio.wait_for(reader.read(65536), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    break
                if not chunk:
                    break
                buf.extend(chunk)
                while len(buf) >= 5:
                    ptype = buf[0]
                    plen = int.from_bytes(buf[1:5], "big")
                    if plen > 100_000 or len(buf) < 5 + plen:
                        break
                    payload = bytes(buf[5:5 + plen])
                    del buf[:5 + plen]
                    decoded = _decode_frame_payload(payload)
                    cmd = None
                    if isinstance(decoded, dict):
                        v = decoded.get("4")
                        if isinstance(v, dict):
                            v = v.get("data")
                        if isinstance(v, int):
                            cmd = v
                    if ptype == 0x05 and plen >= 200 and not joined:
                        joined = True
                        holder["slave_joined"].add(ingame_id)
                        print(f"  Team response observed => {acct.get('name', tag)} (membership inferred)")
                    minfo = _match_info_from_frame(ptype, cmd, decoded, payload)
                    if minfo is not None and tag not in match_infos:
                        match_infos[tag] = minfo
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not stop_evt.is_set():
                print(f"  {tag} TCP reconnect: {type(exc).__name__}")
        finally:
            holder["slave_joined"].discard(ingame_id)
            if writer is not None:
                barrier.unregister(ingame_id, writer)
            if ka_task is not None:
                ka_task.cancel()
                await asyncio.gather(ka_task, return_exceptions=True)
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception as _exc:
                    logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
        if not stop_evt.is_set():
            await asyncio.sleep(2.0)

async def master_loop(acct, slave_ids, holder, match_infos):
    tag = acct["tag"]
    region = acct.get("region", REGION)
    ip, port = acct["game_server"].split(":")
    key, iv = acct["key"], acct["iv"]
    jwt = acct["jwt"]
    ingame_id = int(acct["ingame_id"])
    ts = acct["ts"]
    slave_set = {int(x) for x in slave_ids}
    remote_version = _PLAY_VERSION
    auth_online = await build_auth_packet(ingame_id, jwt, ts, key, iv, region, "OnLine")
    ka_bytes = await send_keep_alive(region)
    barrier = holder["tcp_barrier"]
    writer = None
    ka_task = None
    start_task = None
    deadline = asyncio.get_running_loop().time() + TCP_READY_TIMEOUT
    while writer is None and asyncio.get_running_loop().time() < deadline:
        try:
            reader, writer = await _open_account_tcp(ip, port, auth_online, ka_bytes)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"  {tag} TCP reconnect: {type(exc).__name__}")
            await asyncio.sleep(2.0)
    if writer is None:
        print("  Leader TCP connection failed; team not created.")
        return
    barrier.register(ingame_id, reader, writer)
    _log(f"Tcp Connected => {acct.get('name', tag)}")
    ka_task = asyncio.create_task(_account_tcp_keepalive(writer, ka_bytes))
    try:
        remaining = max(0.0, deadline - asyncio.get_running_loop().time())
        print(f"  Waiting for all {len(barrier.expected)} TCP connections...")
        if not await barrier.wait_ready(timeout=remaining):
            print("  TCP connection barrier timed out; team not created.")
            raise TimeoutError("TCP barrier timeout")
        if not barrier.ready():
            print("  A TCP connection dropped; team not created.")
            raise ConnectionError("TCP barrier lost")
        print("  All TCP connections ready; creating team.")
        c = br_create_squad_pkt(region, remote_version, key, iv)
        writer.write(c)
        await writer.drain()
        print("  Team create packet sent")
    except BaseException:
        barrier.unregister(ingame_id, writer)
        ka_task.cancel()
        await asyncio.gather(ka_task, return_exceptions=True)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
        raise
    else:
        if not barrier.ready():
            print("  A TCP connection dropped during team creation; stopping.")
            barrier.unregister(ingame_id, writer)
            ka_task.cancel()
            await asyncio.gather(ka_task, return_exceptions=True)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception as _exc:
                logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
            return
    created = False
    op31_sent = False
    buf = bytearray()
    async def start_watcher():
        try:
            await asyncio.wait_for(holder["team_code_ready"].wait(), 25)
        except asyncio.TimeoutError:
            return
        t0 = time.time()
        while time.time() - t0 < 25:
            if holder["slave_joined"] >= slave_set:
                break
            await asyncio.sleep(0.4)
        if not holder["slave_joined"] >= slave_set:
            print("  Team responses incomplete; not starting a match.")
            return
        await asyncio.sleep(SETTLE_AFTER_ALL_JOIN)
        if not barrier.ready() or not holder["slave_joined"] >= slave_set:
            print("  TCP or team response lost; not starting a match.")
            return
        print(f"  Starting Match...")
        s = br_start_squad_pkt(ingame_id, region, key, iv)
        try:
            writer.write(s)
            await writer.drain()
        except Exception:
            return
    start_task = asyncio.create_task(start_watcher())
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(reader.read(65536), timeout=30)
            except asyncio.TimeoutError:
                continue
            except Exception:
                break
            if not chunk:
                break
            buf.extend(chunk)
            while len(buf) >= 5:
                ptype = buf[0]
                plen = int.from_bytes(buf[1:5], "big")
                if plen > 100_000 or len(buf) < 5 + plen:
                    break
                payload = bytes(buf[5:5 + plen])
                del buf[:5 + plen]
                decoded = _decode_frame_payload(payload)
                cmd = None
                if isinstance(decoded, dict):
                    v = decoded.get("4")
                    if isinstance(v, dict):
                        v = v.get("data")
                    if isinstance(v, int):
                        cmd = v
                if ptype == 0x05 and isinstance(decoded, dict):
                    data = decoded.get("5", {})
                    if cmd == 1 and not created and plen >= 100:
                        gid = None
                        if isinstance(data, dict):
                            g = data.get("1")
                            if isinstance(g, dict):
                                g = g.get("data")
                            if isinstance(g, int):
                                gid = g
                        if gid is None:
                            gid = ingame_id
                        created = True
                        holder["group_id"] = gid
                    elif cmd == 32 and not holder["team_code"]:
                        tc_val = _extract_team_code(decoded, ingame_id)
                        if tc_val:
                            holder["team_code"] = tc_val
                            holder["team_code_ready"].set()
                            print(f"  Teamcode => {tc_val}")
                    if created and not op31_sent and holder["group_id"]:
                        op31_sent = True
                        try:
                            p31 = await send_op31(holder["group_id"], region, key, iv)
                            writer.write(p31)
                            await writer.drain()
                        except Exception as _exc:
                            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
                    if cmd == 10:
                        print(f"  Match Started")
                minfo = _match_info_from_frame(ptype, cmd, decoded, payload)
                if minfo is not None and tag not in match_infos:
                    match_infos[tag] = minfo
    finally:
        start_task.cancel()
        try:
            await start_task
        except asyncio.CancelledError:
            pass
        barrier.unregister(ingame_id, writer)
        ka_task.cancel()
        await asyncio.gather(ka_task, return_exceptions=True)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception as _exc:
            logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)

# NGGL BR UDP: original token split, 447/448 serialization, hello, and replies.
async def has_ssan_zig(n):
    z = (n << 1) & 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while z >= 0x80: out.append((z & 0x7F) | 0x80); z >>= 7
    out.append(z); return bytes(out)

async def nggl_build_hello_packet(text, key, layout):
    data = text.encode("utf-8")
    if len(data) > 25: raise ValueError("too long")
    content = b"\x10\x00\x00\x00" + data + b"\x00" * (29 - 4 - len(data))
    k = key[0] if key else 10
    v80 = ((k << 8) | k) & 0xFFFF
    layout = [int(c) for c in str(layout).strip()] if isinstance(layout, str) else list(layout)
    padded = await build_padded(content)
    enc_body = await tea_cbc_encrypt(padded, key)
    hdr = await encode_header(layout, 1, 1, 0, 1, len(enc_body), k, v80)
    pkt = bytearray([0x63, 0x00]) + hdr + enc_body
    pkt[1] = await crc7_buff(0, pkt[2:]) & 0x7F
    return bytes(pkt).hex()

async def nggl_build_match_startup_packets(token, udp_key, match_code, account_id, block_val,
                                      server_ip="", region="IND", client_version="2.133.21",
                                      client_version_code="2019118527", access_token="",
                                      mode_id=1, map_id=1):
    token = token.strip()
    udp_key = bytes.fromhex(udp_key)
    match_code = [int(ch) for ch in str(match_code).strip()]
    # Controlled experiment: preserve Anugl join body; use CS token splitting.
    # Official ranked capture uses 1060-byte chunks. This test's token is
    # expected to fit one prepare chunk; refuse rather than truncate.
    # The reference CS-rank join carries token[1060:] in a single cmd-448 body and
    # the Anugl framer has no MTU guard, so long tokens are allowed (the live OB55
    # CS-rank JWT is ~3.3 KB). Kept permissive for the BR path as well.
    if len(token) > 100000:
        raise ValueError("Token implausibly long")
    thunder_jwt, sharma_jwt = token[:1060], token[1060:]
    eth = thunder_jwt.encode() if isinstance(thunder_jwt, str) else thunder_jwt
    esh = sharma_jwt.encode() if isinstance(sharma_jwt, str) else sharma_jwt
    garena420 = await has_ssan_zig(len(eth)) + eth
    reg = str(region).upper() if region else "IND"
    csoversea_block = bytes.fromhex(
        "ca0163736f7665727365612e7374726f6e67686f6c642e66726565666972656d6f62696c652e636f6d"
        "3b302e302e302e303b33342e3132362e37362e34353b33342e38372e3137372e31343b33342e38372e"
        "3137302e3233303b33352e3138352e3138332e35370000000000000100000000000000000000000001"
        "00000800000100000000000100a8a2d7bebd8d8bdf110200")
    mid = bytes.fromhex('0000000001000102030101') + await has_ssan_zig(len(reg)) + reg.encode()
    mid += bytes.fromhex('0001030003000004')
    mid += await has_ssan_zig(len(client_version)) + client_version.encode()
    mid += await has_ssan_zig(len(client_version_code)) + client_version_code.encode()
    mid += csoversea_block
    clean_ip = server_ip.split(':')[0] if server_ip else "0.0.0.0"
    mid += await has_ssan_zig(len(clean_ip)) + clean_ip.encode()
    if access_token:
        clean_acc = access_token.strip()
        mid += await has_ssan_zig(len(clean_acc)) + clean_acc.encode()
    mid += await has_ssan_zig(len(esh)) + esh
    tg = (await uleb_encode(int(account_id)) + await uleb_encode(int(block_val)) +
          await uleb_encode(1) + await uleb_encode(int(mode_id)) +
          await uleb_encode(int(block_val)) + await uleb_encode(int(map_id)) + mid)
    process = await build_packet(0x5E, match_code, 2, 447, 0, 1, garena420, udp_key)
    loading = await build_packet(0x5A, match_code, 2, 448, 1, 1, tg, udp_key)
    return process.hex(), loading.hex()

async def nggl_classify(frame):
    return {1: "HELLO", 2: "ACK", 3: "PING", 100: "JOIN_MATCH"}.get(frame["cmd"], "DATA")

async def nggl_reply_for(frame, key, mask, ack_key=0x68, ping_key=0x6D, hello_key=0x5B, ack_style="short"):
    _, nr = await layouts_from_mask(mask)
    typ = await nggl_classify(frame)
    if typ == "HELLO":
        if ack_style == "echo":
            content = frame["content"] if frame["content"] else b"\x10\x00\x00\x00"
            return typ, await build_packet(hello_key, nr, 1, 1, None, 1, content, key)
        return typ, await build_packet(ack_key, nr, 0, 2, None, 1, b"\x01\x00", key)
    if typ == "ACK":
        content = frame["content"] if frame["content"] else b"\x01\x00"
        return typ, await build_packet(ack_key, nr, 0, 2, None, 1, content, key)
    if typ == "PING":
        c = frame["content"]
        counter = c[:4] if len(c) >= 4 else c
        return typ, await build_packet(ping_key, nr, 0, 3, None, 0, counter + b"\x00\x00\x00", key, encrypted=False)
    if typ == "JOIN_MATCH":
        return typ, await build_packet(ack_key, nr, 0, 2, None, 1, b"\x02\x00", key)
    return typ, None

async def nggl_keepalive_ping(sock, addr, key_bytes, mask, stop_event):
    nr = (await layouts_from_mask(mask))[1]
    ping_keys = [0x66, 0x6D, 0x69, 0x6C, 0x6B, 0x6E, 0x6F, 0x70]
    loop = asyncio.get_running_loop()
    t0 = time.monotonic()
    i = 0
    while not stop_event.is_set():
        el_ms = int((time.monotonic() - t0) * 1000.0)
        tick = (0xFFFFFFFF - 2 * el_ms) & 0xFFFFFFFF
        body = bytearray()
        _pput_varint(body, tick)
        body += b"\x00\x00\x00"
        pkt = await build_packet(ping_keys[i % len(ping_keys)], nr, 0, 3, None, 0,
                                 bytes(body), key_bytes, encrypted=False)
        try:
            await loop.sock_sendto(sock, pkt, addr)
        except OSError:
            pass
        i += 1
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=max(0.1, 3.0 + random.uniform(-1.2, 1.2)))
        except asyncio.TimeoutError:
            pass


async def play_game_idle(server_ip_port, prepare_packets, post_packet, udp_key, match_code,
                        account_id, player_region, client_version, tag="[?]",
                        account_jwt="", sleep_ms=0, squad_done=None, name="",
                        squad_ids=None, cs_session=None):
    homer_life = getattr(cs_session, "homer_life", None)
    trace_file = None
    end_reason = "error"
    startup_mono = None
    seen_match_state = False
    captured_own_fields = None
    disconnect_mono = None
    ping_task = move_task = sock = None
    stop_event = asyncio.Event()
    brain = _BotBrain(int(account_id), squad_ids or [int(account_id)],
                      len(squad_ids or [int(account_id)]))
    roster = {}
    try:
        ip, port = server_ip_port.rsplit(":", 1)
        port = int(port)
        loop = asyncio.get_running_loop()
        resolved_ip = await loop.getaddrinfo(ip, port, family=socket.AF_INET, type=socket.SOCK_DGRAM)
        remote = resolved_ip[0][4]
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0", 0))
        except OSError:
            pass
        optimize_udp_socket(sock)
        sock.setblocking(False)
        trace_dir = os.environ.get('MID_PRIVATE_UDP_TRACE')
        trace_file = None
        if trace_dir:
            os.makedirs(trace_dir, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(trace_dir, f"session_{account_id}_{time.time_ns()}.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            trace_file = os.fdopen(fd, 'w', buffering=1)
            def record_trace(event, **fields):
                trace_file.write(json.dumps(dict(event=event, time=time.time(), **fields)) + "\n")
            record_trace('assignment', account_id=int(account_id), udp_key=udp_key, match_code=str(match_code), remote=list(remote))
            original_send, original_recv = loop.sock_sendto, loop.sock_recvfrom
            async def traced_send(s, data, addr):
                result = await original_send(s, data, addr)
                if s is sock: record_trace('send', data=bytes(data).hex())
                return result
            async def traced_recv(s, n):
                data, addr = await original_recv(s, n)
                if s is sock and addr == remote: record_trace('recv', data=data.hex())
                return data, addr
            loop.sock_sendto, loop.sock_recvfrom = traced_send, traced_recv
        if cs_session is None:
            raise ValueError("CS gameplay session required")
        # The Anugl lifecycle owns this socket; cs.zip provides the state,
        # planner, movement packet builder and Homer skill sender.
        cs_session.sock = sock
        cs_session.addr = remote
        udp_key_b = bytes.fromhex(udp_key)
        _, nr = await layouts_from_mask(match_code)
        await asyncio.sleep(random.uniform(0.05, 0.45))
        hello = await nggl_build_hello_packet(f"{account_id}_2585", udp_key_b, match_code)
        await loop.sock_sendto(sock, bytes.fromhex(hello), remote)
        ping_task = asyncio.create_task(nggl_keepalive_ping(sock, remote, udp_key_b, match_code, stop_event))
        ack_state = "waiting_for_hello_reply"
        startup_sent = False
        join_match_received = False
        last_activity = time.time()
        handshake_started = time.time()
        session_started = handshake_started
        local_closed = False
        recv_orders = set()
        ack_next = 0

        def _note_order(oid):
            nonlocal ack_next
            if oid is None:
                return False
            recv_orders.add(oid)
            advanced = False
            while ack_next in recv_orders:
                recv_orders.remove(ack_next)
                ack_next = (ack_next + 1) & 0xFFFF
                advanced = True
            return advanced

        async def _send_seq_ack(addr, seq_id):
            pkt = await build_packet(0x68, nr, 0, 2, None, 1,
                                     struct.pack("<H", seq_id & 0xFFFF), udp_key_b)
            try:
                await loop.sock_sendto(sock, pkt, addr)
            except OSError:
                pass

        async def move_loop():
            import cs_gameplay
            from cs_gameplay import CSGameplay
            gameplay = CSGameplay(cs_session, sock, remote)
            # Wake at the CS-rank send cadence (BR pacing: 1.5 s/packet) so
            # movement emits on schedule instead of being capped by the loop.
            tick_dt = getattr(cs_gameplay, "MOVE_INTERVAL_SECONDS", 1.5)
            next_diagnostic = time.monotonic() + 30.0
            while not stop_event.is_set():
                try:
                    previous = gameplay.movement_count
                    gameplay.tick(time.time())
                    if time.monotonic() >= next_diagnostic:
                        snap = cs_session.state.snapshot()
                        entered = getattr(snap, "phase_set_at", 0.0) or 0.0
                        phase_age = (time.time() - entered) if entered else -1.0
                        print(f"  [TEST] {tag} state: identity={snap.my_id is not None} position={snap.my_pos is not None} joined={snap.joined_at is not None} phase={snap.phase} phase_age={phase_age:.1f}s alive={snap.alive} blocked={snap.blocked_ticks} sends={gameplay.movement_count} target={snap.target_short}", flush=True)
                        if homer_life is not None:
                            print('  ' + homer_life.status_line(), flush=True)
                        next_diagnostic += 30.0
                    if previous == 0 and gameplay.movement_count:
                        if trace_file: record_trace('first_movement_attempt')
                        print(f"  [CS] {tag} first position send attempted; acceptance unconfirmed", flush=True)
                    await asyncio.sleep(tick_dt)
                except Exception as exc:
                    print(f"  [CS] {tag} gameplay error: {type(exc).__name__}", flush=True)
                    await asyncio.sleep(1.0)

        async def send_startup():
            nonlocal ack_state, startup_sent, move_task, startup_mono
            if startup_sent:
                return
            # CS RANK join is a two-part handshake: cmd 447 carries token[:1060] and
            # cmd 448 carries token[1060:]. The live JWT (~3.3 KB) is split across the
            # two, so the server needs BOTH halves to authenticate the join.
            if prepare_packets:
                for pp in prepare_packets:
                    await loop.sock_sendto(sock, bytes.fromhex(pp), remote)
                    await asyncio.sleep(max(0.05, 0.2 + random.uniform(-0.05, 0.05)))
            ack = await build_packet(0x68, nr, 0, 2, None, 1, b"\x01\x00", udp_key_b)
            await loop.sock_sendto(sock, ack, remote)
            await asyncio.sleep(max(0.05, 0.2 + random.uniform(-0.05, 0.05)))
            await loop.sock_sendto(sock, bytes.fromhex(post_packet), remote)
            try:
                cs_session.c2s_order_id = len(prepare_packets or []) + 1
            except Exception as _exc:
                logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
            startup_sent = True
            startup_mono = time.monotonic()
            ack_state = "thunder_sharma_sent"
            move_task = asyncio.create_task(move_loop())
            print(f"  [CS] {tag} match startup delivered (cmd 447 prepare + 448); identity capture armed (cmd 101)")
            if homer_life is not None:
                print('  ' + homer_life.status_line(), flush=True)

        while not local_closed:
            if time.time() - session_started > 3000.0:
                end_reason = "maximum_duration_unconfirmed"
                break
            if not startup_sent and time.time() - handshake_started > 45.0:
                end_reason = "handshake_timeout"
                break
            try:
                resp, saddr = await asyncio.wait_for(loop.sock_recvfrom(sock, 65535), timeout=1.5)
            except asyncio.TimeoutError:
                if ack_state == "ready_to_send_thunder" and not startup_sent:
                    await send_startup()
                elif ack_state == "waiting_for_hello_reply" and time.time() - last_activity > 7.0:
                    await loop.sock_sendto(sock, bytes.fromhex(hello), remote)
                    last_activity = time.time()
                elif startup_sent and time.time() - last_activity > 150.0:
                    end_reason = "udp_inactive"
                    break
                continue
            if not resp:
                continue
            last_activity = time.time()
            frame = await decode_packet(resp, udp_key_b, match_code)
            if not frame:
                continue
            cmd = frame.get("cmd")
            content = frame.get("content")
            # Dispatch validated Anugl-decoded payloads into cs.zip's state
            # handlers. Anugl alone handles disconnect and end-of-match.
            # css3 - the user-attested working reference - feeds EVERY decoded
            # server frame to its state handlers (move_state.on_server_frame(frame))
            # with no CRC gate; crcOk is informational there, and it is here too.
            # Requiring crcOk starved the live CS path: when the checksum did not
            # validate, cmd 2001 (own pos/slot), 2012 (enemies), 1901 (round
            # phase) and 250 (Homer ack) were all dropped, so the planner never
            # got a position, a phase or a target and nothing moved. decode_packet
            # already length-validates and each handler shape-validates its body.
            if saddr == remote and cmd not in (4, 101, 103, 107):
                cs_session.router.dispatch(cmd, content, time.time())
            # Feature-only observations run before the following ACK await.
            # They do not alter CS movement, router CRC behavior or end decisions.
            if homer_life is not None and startup_sent and saddr == remote and frame.get("crcOk"):
                try:
                    homer_life.observe_frame(cmd, content, time.time())
                except Exception:
                    homer_life.close()
                    cs_session.log_error("cs_homer: disabled after local observation error")
            if startup_sent and saddr == remote and (frame.get("flags", 0) & 1) and cmd != 2 and frame.get("orderId") is not None:
                _note_order(frame.get("orderId"))
                try:
                    cs_session.ack_next = ack_next
                    cs_session.ack_pending = True
                except Exception as _exc:
                    logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
                await _send_seq_ack(saddr, ack_next)
            if cmd in (4, 103):
                # End markers must come from the assigned endpoint and have a
                # valid CRC. A disconnect is evidence, not confirmed match end.
                if saddr != remote or not frame.get("crcOk") or not startup_sent:
                    continue
                if cmd == 4:
                    disconnect_mono = time.monotonic()
                    end_reason = "udp_disconnect"
                else:
                    end_reason = "match_end_103"
                break
            if cmd == 107:
                # Death subject is not decoded here (identity is captured
                # separately via cmd 101). Preserve the session until end/disconnect.
                if saddr == remote and frame.get("crcOk") and startup_sent:
                    if trace_file: record_trace('death_event_unclassified')
                continue
            if cmd == 101:
                if startup_sent and saddr == remote:
                    if _cs_capture_identity(cs_session, content, account_id) and trace_file:
                        record_trace('identity_captured')
                continue
            if cmd == 2001:
                # Own-state echo: plaintext, shape-validated, adopted with NO crc
                # gate exactly like css3's _on_own_state. This is where our
                # in-match identity ((1 << 24) | slot) and authoritative position
                # come from - NOT the encrypted cmd-101 join, which never yields a
                # usable id and is why CSGameplay.tick() used to bail forever
                # (no movement, no Homer). _cs_adopt_own_state is the real branch
                # the regression tests drive.
                if startup_sent and saddr == remote:
                    seen_match_state = True
                    mp, own_fields = _cs_adopt_own_state(cs_session, content, brain)
                    if own_fields is not None:
                        captured_own_fields = own_fields
                else:
                    mp = _decode_my_state(content)
                    if mp is not None:
                        brain.my_pos = mp
                    # Routine position updates are intentionally quiet.
            elif cmd == 2012:
                # The router already checks the assigned source, but this
                # separate target bridge formerly did not. Do not let an
                # unrelated/pre-start datagram supply a damage target or move
                # the gameplay planner. Preserve the host's existing CRC
                # policy for assigned-server state frames.
                if not startup_sent or saddr != remote:
                    continue
                players = _decode_other_states(content)
                if players:
                    brain.update_positions(players, roster)
                    if brain.target_short is None:
                        target = brain.nearest_enemy()
                        if target is not None:
                            brain.set_target(target)
                    if brain.target_short is not None:
                        if brain.target_short in players:
                            brain.update_target_pos(players[brain.target_short], time.time())
                        else:
                            brain.clear_target()
                    # Bridge the live enemy into the CS gameplay planner state so
                    # CSGameplay/MovementPlanner actually chases it (the legacy
                    # `brain` above is a dead end for movement).
                    _cs_feed_target(cs_session, players, time.time())
            elif cmd == 551:
                chat = _decode_quick_chat(content)
                if chat and chat[0] in CHAT_FOLLOW_TRIGGERS:
                    brain.set_target(chat[1])
            elif cmd == 130:
                if startup_sent and saddr == remote and frame.get("crcOk"):
                    seen_match_state = True
                print(f"  Bot In Match => {tag}")
            pt = await nggl_classify(frame)
            if pt == "HELLO" and ack_state == "waiting_for_hello_reply":
                _, response = await nggl_reply_for(frame, udp_key_b, match_code, ack_style="short")
                if response:
                    await loop.sock_sendto(sock, response, saddr)
                ack_state = "ack_sent_waiting"
            elif pt == "ACK":
                if ack_state == "waiting_for_hello_reply":
                    _, response = await nggl_reply_for(frame, udp_key_b, match_code)
                    if response:
                        await loop.sock_sendto(sock, response, saddr)
                    ack_state = "ready_to_send_thunder"
                elif ack_state == "ack_sent_waiting":
                    ack_state = "ready_to_send_thunder"
                else:
                    _, response = await nggl_reply_for(frame, udp_key_b, match_code)
                    if response:
                        await loop.sock_sendto(sock, response, saddr)
            elif pt == "PING":
                _, response = await nggl_reply_for(frame, udp_key_b, match_code)
                if response:
                    await loop.sock_sendto(sock, response, saddr)
            elif pt == "JOIN_MATCH" and not join_match_received:
                if not (startup_sent and saddr == remote and frame.get("orderId") is not None):
                    _, response = await nggl_reply_for(frame, udp_key_b, match_code)
                    if response:
                        await loop.sock_sendto(sock, response, saddr)
                join_match_received = True
            if ack_state == "ready_to_send_thunder" and not startup_sent:
                await send_startup()
    except asyncio.CancelledError:
        end_reason = "cancelled"
        raise
    except Exception as exc:
        print(f"  {tag} UDP session error: {type(exc).__name__}: {exc}")
    finally:
        if homer_life is not None:
            homer_life.close()
            print('  ' + homer_life.status_line(), flush=True)
        print(f"  {tag} UDP session ended: {end_reason}")
        if trace_file:
            record_trace('end', reason=end_reason)
            trace_file.close()
        if squad_done is not None:
            squad_done.setdefault("reasons", {})[tag] = end_reason
            squad_done.setdefault("end_evidence", {})[tag] = {
                "startup_mono": startup_mono, "seen_match_state": seen_match_state,
                "disconnect_mono": disconnect_mono,
            }
        stop_event.set()
        tasks = [t for t in (ping_task, move_task) if t]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if sock:
            sock.close()
        if squad_done is not None:
            squad_done["count"] = squad_done.get("count", 0) + 1
            if squad_done["count"] >= squad_done["total"]:
                squad_done["event"].set()

async def _try_login_with_region(rec, account_region, tag):
    uid = rec.get("uid")
    password = rec.get("pass") or rec.get("password")
    open_id = rec.get("open_id")
    access_token = rec.get("access_token")
    platform = rec.get("platform")

    if not open_id or not access_token:
        open_id, access_token, platform = await get_guest_token(uid, password)
        rec["open_id"] = open_id
        rec["access_token"] = access_token
        rec["platform"] = platform
    platform = int(platform or 4)

    cfg_local = build_region_cfg(account_region)

    login = None
    last_err = None
    for attempt in range(1, 5):
        try:
            login = await asyncio.to_thread(major_login, tag, open_id,
                                            access_token, cfg_local, platform, account_region)
            break
        except Exception as e:
            last_err = e
            await asyncio.sleep(min(2.0 * attempt, 10.0))
    if login is None:
        raise RuntimeError(f"{tag} major_login gave up: {last_err}")

    payload = decode_jwt_payload(login["jwt"]) if login.get("jwt") else {}
    lock_reg = (payload.get("lock_region") or "").upper()

    if lock_reg and lock_reg != account_region:
        account_region = lock_reg
        cfg_local = build_region_cfg(lock_reg)
        login = await asyncio.to_thread(major_login, tag, open_id,
                                        access_token, cfg_local, platform, lock_reg)

    ld = await asyncio.to_thread(get_login_data, tag, open_id, access_token,
                                 cfg_local, platform, login["jwt"])
    return {
        "tag": tag, "uid": uid, "ingame_id": login["account_id"],
        "open_id": open_id, "access_token": access_token, "jwt": login["jwt"],
        "key": _to_bytes(login.get("aes_key") or b""),
        "iv": _to_bytes(login.get("aes_iv") or b""),
        "ts": login.get("server_time", 0),
        "game_server": ld["game_server"], "chat_server": ld["chat_server"],
        "server_url": login.get("game_url"), "name": rec.get("name", "?"),
        "cfg": cfg_local,
        "region": account_region,
    }

async def login_account(rec, cfg, tag):
    account_region = (rec.get("region") or REGION).upper()
    attempts = [account_region]
    for fallback in ("IND", "BD", "ME", "SG", "ID", "TH", "VN", "PK"):
        if fallback not in attempts:
            attempts.append(fallback)
    last_err = None
    for reg in attempts:
        try:
            acct = await _try_login_with_region(rec, reg, tag)
            if reg != account_region:
                rec["region"] = reg
            return acct
        except Exception as e:
            last_err = e
            if "implausible result" in str(e) or "HTTP" in str(e):
                rec["open_id"] = None
                rec["access_token"] = None
                rec["platform"] = None
                continue
            raise
    raise RuntimeError(f"{tag} login failed for all regions: {last_err}")

async def get_guest_token(uid, password, max_retries=6):
    url = _endpoints.GARENA_OAUTH_BASE + "/oauth/guest/token/grant"
    versions = ['4.0.18P6', '4.0.19P7', '4.0.20P1', '4.1.0P3', '4.1.5P2', '4.2.1P8',
                '4.2.3P1', '5.0.1B2', '5.0.2P4', '5.1.0P1', '5.2.0B1', '5.2.5P3',
                '5.3.0B1', '5.3.2P2', '5.4.0P1', '5.4.3B2', '5.5.0P1', '5.5.2P3']
    models = ['SM-A125F', 'SM-A225F', 'SM-A325M', 'SM-A515F', 'SM-A725F', 'SM-M215F', 'SM-M325FV',
              'Redmi 9A', 'Redmi 9C', 'POCO M3', 'POCO M4 Pro', 'RMX2185', 'RMX3085',
              'moto g(9) play', 'CPH2239', 'V2027', 'OnePlus Nord', 'ASUS_Z01QD']
    android_versions = ['9', '10', '11', '12', '13', '14']
    languages = ['en-US', 'es-MX', 'pt-BR', 'id-ID', 'ru-RU', 'hi-IN']
    countries = ['USA', 'MEX', 'BRA', 'IDN', 'RUS', 'IND']
    ua = (f"GarenaMSDK/{random.choice(versions)}({random.choice(models)};"
          f"Android {random.choice(android_versions)};"
          f"{random.choice(languages)};{random.choice(countries)};)")
    headers = {
        "Host": _endpoints.GARENA_OAUTH_HOST,
        "User-Agent": ua,
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "close",
    }
    data = {
        "uid": _normalize_uid(uid), "password": password,
        "response_type": "token", "client_type": "2",
        "client_secret": SECRET, "client_id": "100067",
    }
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, headers=headers, data=data) as r:
                    if r.status != 200:
                        last_err = f"HTTP {r.status}"
                        await asyncio.sleep(min(2.0 * attempt, 10.0))
                        continue
                    j = await r.json()
                    oid = j.get("open_id")
                    tok = j.get("access_token")
                    plat = j.get("platform", 4)
                    if oid and tok:
                        return oid, tok, int(plat or 4)
                    last_err = f"missing fields: {j}"
        except Exception as e:
            last_err = str(e)
        await asyncio.sleep(min(2.0 * attempt, 10.0))
    raise RuntimeError(f"guest token grant failed: {last_err}")

# User-approved policy: all local UDP sessions must end, but disconnect or
# inactivity is NOT proof that the match has ended on the server. Requeue may
# overlap a server-side match; retries wait to avoid a tight loop.
MATCH_RETRY_DELAY = 30.0

def squad_completion_result(expected_tags, reasons, evidence):
    expected = set(expected_tags)
    if not expected or set(reasons) != expected:
        return "unconfirmed"
    if all(reasons[t] == "match_end_103" for t in expected):
        return "confirmed_103"
    allowed = {"match_end_103", "udp_disconnect", "udp_inactive"}
    if any(reasons[t] not in allowed for t in expected):
        return "unconfirmed"
    # Distinguish a locally observed match from a failed startup. Either way
    # a failed attempt may be retried, but it must not count as a played round.
    if not all(evidence.get(t, {}).get("seen_match_state") for t in expected
               if reasons[t] != "match_end_103"):
        return "unconfirmed"
    return "local_sessions_ended_unconfirmed"


async def run_one_squad(batch, region_hint=None):
    if not batch:
        return
    if region_hint:
        cfg = build_region_cfg(region_hint)
    else:
        cfg = build_region_cfg(batch[0].get("region", REGION))

    logged_in = []
    for i, rec in enumerate(batch):
        tag = "[M]" if i == 0 else f"[S{i}]"
        try:
            acct = await login_account(rec, cfg, tag)
            acct["tag"] = tag
            logged_in.append(acct)
        except Exception as exc:
            print(f"  {tag} login failed: {type(exc).__name__}")
        await asyncio.sleep(1.5)

    if len(logged_in) != len(batch) or len(logged_in) < 2:
        print("  Not all squad accounts logged in; stopping.")
        return False

    master = logged_in[0]
    slaves = logged_in[1:]
    slave_ids = [int(s["ingame_id"]) for s in slaves]
    squad_ids = [int(a["ingame_id"]) for a in logged_in]
    print(f"  Team Leader => {master.get('name', '?')}")
    holder = {
        "group_id": None,
        "team_code": None,
        "team_code_ready": asyncio.Event(),
        "slave_joined": set(),
        "master_id": None,
        "tcp_barrier": TcpSquadBarrier(squad_ids),
    }
    match_infos = {}
    slave_stop = asyncio.Event()
    slave_tasks = [asyncio.create_task(slave_loop(s, holder, match_infos, slave_stop)) for s in slaves]
    master_task = asyncio.create_task(master_loop(master, slave_ids, holder, match_infos))
    expected_tags = [a["tag"] for a in logged_in]
    deadline = time.time() + 180
    try:
        while time.time() < deadline:
            if all(t in match_infos for t in expected_tags):
                break
            if master_task.done():
                try:
                    master_task.result()
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    print(f"  Leader connection/team error: {type(exc).__name__}: {exc}")
                break
            await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        slave_stop.set()
        for task in slave_tasks + [master_task]:
            task.cancel()
        await asyncio.gather(*(slave_tasks + [master_task]), return_exceptions=True)
        raise
    missing = [t for t in expected_tags if t not in match_infos]
    if missing:
        slave_stop.set()
        for t in slave_tasks + [master_task]:
            t.cancel()
        await asyncio.gather(*(slave_tasks + [master_task]), return_exceptions=True)
        print(f"  Missing match assignments for: {', '.join(missing)}; stopping.")
        return False
    squad_done = {
        "event": asyncio.Event(),
        "count": 0,
        "total": len(logged_in),
        "started_at": time.time(),
    }
    udp_tasks = []
    tcp_tasks = slave_tasks + [master_task]
    result = False
    try:
        # Refuse to start UDP sessions if assignment endpoints or known match IDs differ.
        def _u(v):
            return v.get("data") if isinstance(v, dict) else v
        assignments = [match_infos[a["tag"]] for a in logged_in]
        endpoints = {_u(r["2"]) for r in assignments}
        ids = {str(_u(r.get("1"))) for r in assignments if _u(r.get("1")) not in (None, "", 0)}
        if len(endpoints) != 1 or len(ids) > 1:
            print("  Squad assignments disagree; stopping without joining.")
            return False
        for a, r5 in zip(logged_in, assignments):
            server_ip_port = _u(r5["2"])
            udp_key = _u(r5["3"])
            join_token = _u(r5["4"])
            match_code = str(_u(r5["42"]))
            real_match_id = _u(r5.get("1")) or 0
            real_map_id = _u(r5.get("6")) or 1
            real_game_mode = _u(r5.get("7")) or 15
            real_match_mode = _u(r5.get("8")) or 1
            real_sleep_ms = _u(r5.get("5")) or 0
            print(f"  {a['tag']} assignment: mode={real_game_mode} match_mode={real_match_mode} map={real_map_id}")
            thunder, post_packet = await nggl_build_match_startup_packets(
                join_token, udp_key, match_code, int(a["ingame_id"]), real_match_id,
                server_ip=server_ip_port, region=a["region"],
                client_version=_PLAY_VERSION,
                client_version_code="2019118527", access_token=a["access_token"],
                mode_id=real_game_mode, map_id=real_map_id,
            )
            prepare_packets = [thunder]
            udp_tasks.append(asyncio.create_task(play_game_idle(
                server_ip_port, prepare_packets, post_packet, udp_key, match_code,
                int(a["ingame_id"]), a["region"],
                _PLAY_VERSION, tag=a["tag"],
                account_jwt=join_token, sleep_ms=real_sleep_ms,
                squad_done=squad_done, name=a.get("name", "?"), squad_ids=squad_ids,
            )))
        print("  Match Post")
        # Do not cancel other sessions when one fails: wait for all local UDP
        # sessions to finish before deciding whether to run or retry.
        session_results = await asyncio.gather(*udp_tasks, return_exceptions=True)
        reasons = squad_done.get("reasons", {})
        if any(isinstance(x, BaseException) for x in session_results):
            print(f"  One or more UDP sessions failed; retry required: {reasons}")
            return False
        outcome = squad_completion_result(expected_tags, reasons,
                                           squad_done.get("end_evidence", {}))
        result = outcome != "unconfirmed"
        if outcome == "local_sessions_ended_unconfirmed":
            print("  All local sessions ended. Server match end is NOT confirmed; "
                  "next round is allowed by the selected retry policy.")
        elif not result:
            print(f"  Match start/end unconfirmed: {reasons}; attempt will not count as a completed round.")
        else:
            print("  Match end indicated by cmd 103 for every account.")
        return result
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"  Squad run error: {type(exc).__name__}: {exc}")
        return False
    finally:
        for task in udp_tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*udp_tasks, return_exceptions=True)
        slave_stop.set()
        for task in tcp_tasks:
            task.cancel()
        await asyncio.gather(*tcp_tasks, return_exceptions=True)

async def run_squad_game(accounts, region_hint=None, retry_failures=False):
    try:
        with open(UDP_LOG_FILE, "w", encoding="utf-8") as f:
            f.write(f"# {datetime.now().isoformat()}\n")
    except Exception as _exc:
        logger.debug("Suppressed error in anugl_match_engine.py: %s", _exc)
    if not accounts:
        return False
    batches = [accounts[i:i + SQUAD_PLAYERS] for i in range(0, len(accounts), SQUAD_PLAYERS)]
    if any(len(batch) < 2 for batch in batches):
        print("  Each squad needs at least two accounts; cannot start a one-account batch.")
        return False
    # Batches and retries are serialized. Retry only the failed batch, not
    # earlier successful squads, and never start while prior local tasks run.
    for batch in batches:
        attempt = 0
        while True:
            attempt += 1
            try:
                if await run_one_squad(batch, region_hint=region_hint):
                    break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"  Squad attempt failed: {type(exc).__name__}")
            if not retry_failures:
                return False
            print(f"  Match attempt {attempt} failed or was unconfirmed; "
                  f"retrying the same squad in {MATCH_RETRY_DELAY:g} seconds. "
                  "Server-side match state may be unknown.")
            await asyncio.sleep(MATCH_RETRY_DELAY)
    return True

async def start_match_interactive():
    accounts = load_accounts()
    if len(accounts) < 2:
        print(f"  X Need at least 2 accounts (found {len(accounts)})")
        return
    while True:
        try:
            raw = input("  How many matches to run? (1-10000): ").strip()
            match_limit = int(raw)
            if 1 <= match_limit <= 10000:
                break
            print("  ! Enter a number between 1 and 10000")
        except ValueError:
            print("  ! Enter a valid whole number")
        except (EOFError, KeyboardInterrupt):
            print("  Match automation cancelled")
            return
    print(f"  Auto Match enabled: {match_limit} rounds. Press Ctrl+C to stop.")
    print("  WARNING: disconnects/retries do not prove server match completion; IDs may overlap or go offline.")
    for round_no in range(1, match_limit + 1):
        print(f"\n  ===== Match {round_no}/{match_limit} =====")
        try:
            completed = await run_squad_game(accounts, retry_failures=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"  ! Match {round_no} error: {exc}")
            completed = False
        if not completed:
            print("  Automatic matches stopped: the squad could not be run.")
            return
        if round_no < match_limit:
            print("  Next match starting automatically in 5 seconds...")
            await asyncio.sleep(5)
    print(f"  Auto Match finished: {match_limit} rounds attempted.")

def main_menu():
    while True:
        print()
        print("                Anurag Glory")
        print()
        print("  1. Gen Accounts")
        print("  2. Join Guild")
        print("  3. Start Match")
        print()
        try:
            choice = input("  > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if choice == "1":
            try:
                generate_accounts_interactive()
            except Exception as e:
                print(f"  X {e}")
        elif choice == "2":
            try:
                asyncio.run(join_clan_interactive())
            except Exception as e:
                print(f"  X {e}")
        elif choice == "3":
            try:
                asyncio.run(start_match_interactive())
            except Exception as e:
                print(f"  X {e}")
        else:
            print(f"  ! Invalid choice")
        print()
        try:
            input("  Press Enter to continue...")
        except (EOFError, KeyboardInterrupt):
            break

if __name__ == "__main__":
    try:
        main_menu()
    except KeyboardInterrupt:
        print("\n  interrupted")
