from gojo_secrets import xK, xV
import gojo_endpoints as _endpoints
import os, time, requests, urllib3, threading
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ================== AES Keys & Config ==================

ACCOUNTS_FILE = "accounts.txt"
WORKERS = 5
LOGIN_HOST = os.environ.get("FF_LOGINBP_HOST", "loginbp.ppmainecoonghj.com")
CLIENT_HOST = os.environ.get("FF_CLIENTBP_HOST", "clientbp.ppmainecoonghj.com")
RELEASE_VERSION = "OB55"
SKILL_HOMOR = 5506

REGION_CLIENT_MAP = {
    "BD":  f"https://{CLIENT_HOST}",
    "IND": _endpoints.CLIENT_IND_BASE,
    "ME":  f"https://{CLIENT_HOST}",
}

# ================== Endpoint Data ==================
CLAIM_AVATAR_DATA = bytes.fromhex("27 D2 78 C5 57 91 4A 29 99 12 90 FC 2D C8 F6 D2")
CHOOSE_HEADPIC_DATA = bytes.fromhex("9B B7 A3 17 CD 23 52 54 FE D7 1E C2 EB A1 E7 18")

print_lock = threading.Lock()


def safe_print(*args, **kwargs):
    with print_lock:
        print(*args, **kwargs)


# ================== Protobuf Helpers ==================
def vr(n):
    d = []
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            b |= 0x80
        d.append(b)
        if not n:
            break
    return bytes(d)


def pb(F):
    p = bytearray()
    for f, v in F.items():
        if isinstance(v, bool):
            p.extend(vr((f << 3) | 0)); p.extend(vr(1 if v else 0))
        elif isinstance(v, int):
            p.extend(vr((f << 3) | 0)); p.extend(vr(v))
        elif isinstance(v, str):
            d = v.encode(); p.extend(vr((f << 3) | 2)); p.extend(vr(len(d))); p.extend(d)
        elif isinstance(v, (bytes, bytearray)):
            d = bytes(v); p.extend(vr((f << 3) | 2)); p.extend(vr(len(d))); p.extend(d)
        elif isinstance(v, dict):
            nested = pb(v)
            p.extend(vr((f << 3) | 2)); p.extend(vr(len(nested))); p.extend(nested)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    nested = pb(item)
                    p.extend(vr((f << 3) | 2)); p.extend(vr(len(nested))); p.extend(nested)
    return bytes(p)


def rv(data, pos):
    r = 0; s = 0
    while pos < len(data):
        b = data[pos]; pos += 1
        r |= (b & 0x7F) << s
        if not (b & 0x80):
            break
        s += 7
    return r, pos


def parse(data):
    f = {}; pos = 0; n = len(data)
    while pos < n:
        try:
            k, pos = rv(data, pos)
        except:
            break
        fn = k >> 3; wt = k & 7
        try:
            if wt == 0:
                v, pos = rv(data, pos)
            elif wt == 2:
                ln, pos = rv(data, pos); v = data[pos:pos + ln]; pos += ln
            elif wt == 5:
                v = data[pos:pos + 4]; pos += 4
            elif wt == 1:
                v = data[pos:pos + 8]; pos += 8
            else:
                break
        except:
            break
        f.setdefault(fn, []).append(v)
    return f


def enc(k, i, p):
    return AES.new(k, AES.MODE_CBC, i).encrypt(pad(p, 16))


def dec(k, i, c):
    try:
        return unpad(AES.new(k, AES.MODE_CBC, i).decrypt(c), 16)
    except:
        return AES.new(k, AES.MODE_CBC, i).decrypt(c)


# ================== Server time / Public IP ==================
def get_server_time():
    try:
        r = requests.head("https://www.google.com", timeout=3)
        sd = r.headers.get("Date")
        if sd:
            dt = datetime.strptime(sd, "%a, %d %b %Y %H:%M:%S GMT")
            return dt.replace(tzinfo=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except:
        pass
    return time.strftime("%Y-%m-%d %H:%M:%S")


def get_public_ip():
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://ipinfo.io/ip"):
        try:
            r = requests.get(url, timeout=3)
            ip = r.text.strip()
            if ip and ip.count(".") == 3:
                return ip
        except:
            continue
    return "59.152.5.188"


# ================== OAuth ==================
def oauth(uid, pwd):
    H = {
        "User-Agent": "GarenaMSDK/4.0.19P4(G011A ;Android 9;en;US;)",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    try:
        R = requests.post(
            _endpoints.GARENA_OAUTH_BASE + "/oauth/guest/token/grant",
            headers=H,
            data={
                "uid": uid, "password": pwd, "response_type": "token",
                "client_type": "2", "client_id": "100067",
            }, timeout=15,
        )
    except Exception as e:
        safe_print(f"[{uid}] [oauth] err={e}")
        return None
    if R.status_code != 200:
        safe_print(f"[{uid}] [oauth] status={R.status_code} body={R.text[:150]}")
        return None
    J = R.json()
    if "access_token" not in J or "open_id" not in J:
        safe_print(f"[{uid}] [oauth] bad json={J}")
        return None
    return {"access_token": J["access_token"], "open_id": J["open_id"]}


# ================== MajorLogin Payload ==================
def build_login_payload(access_token, open_id, region="BD", server_time_str=None):
    if server_time_str is None:
        server_time_str = get_server_time()

    P = {}

    if region == "IND":
        P[3]  = server_time_str
        P[4]  = "free fire"
        P[5]  = 1
        P[7]  = "1.134.14"
        P[8]  = "Android OS 14 / API-34 (UP1A.231005.007/E156BXXS6AYD4)"
        P[9]  = "Handheld"
        P[10] = "airtel"
        P[11] = "CarrierDataNetwork"
        P[12] = 2340
        P[13] = 1080
        P[14] = "295"
        P[15] = "ARM64 FP ASIMD AES | 2200 | 8"
        P[16] = 5586
        P[17] = "Mali-G57 MC2"
        P[18] = "OpenGL ES 3.2 v1.r38p1"
        P[19] = "Google|f4d8aefb-7549-4778-a92b-2ed885bf9ec4"
        P[20] = get_public_ip()
        P[21] = "en"
        P[22] = open_id
        P[23] = "4"
        P[24] = "Handheld"
        P[25] = "samsung SM-A155F"
        P[26] = "IND"
        P[29] = access_token
        P[30] = 1
        P[41] = "airtel"
        P[42] = "4G"
        P[57] = "7428b253defc164018c604a1ebbfebdf"
        P[60] = 108009; P[61] = 3859; P[62] = 5023
        P[64] = 3987; P[65] = 108009; P[66] = 3987; P[67] = 108009
        P[70] = 4; P[73] = 3
        P[74] = "/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/lib/arm64"
        P[76] = 3
        P[77] = "dd9d4c174e0472d34b7fd34bd5924bc9|/data/app/~~OlJmIW-Yzl-44x2WnJP4Nw==/com.garena.game.ffi-_eDk_pQQMiFk1YUeqwJBvQ==/base.apk"
        P[78] = 3; P[79] = 2; P[81] = "64"; P[83] = "2019121269"
        P[85] = 3; P[86] = "OpenGLES2"; P[87] = 8191; P[88] = 4
        P[90] = "Coimbatore"; P[91] = "TN"; P[92] = 9570; P[93] = "android"
        P[94] = "KqsHT54jON6bxITmlrRyOrXWBqKqZ4BoqPzT/mhtriAfRt2dt7gC8pnAJfj11alcEUA5sD8BshSYQhxXT9RFmU6YzcI1FKK4MwxJcF4+kvelPD1H"
        P[95] = 111207
        P[96] = '{"cur_rate":null,"support_etc2":false}'
        P[97] = 1; P[99] = "4"; P[100] = "4"
        P[104] = 11921; P[105] = 1
        P[106] = "https://dl-tata.freefireind.in/live/ABHotUpdates/|https://core-tata.freefireind.in/live/ABHotUpdates/|dff941d41e6e3a9e76f05ed71fdc8d87"
        P[107] = "1.6168622e0868ddbd"

    elif region == "ME":
        P[3]  = server_time_str
        P[4]  = "free fire"
        P[5]  = 1
        P[7]  = "1.134.14"
        P[8]  = "Android OS 15 / API-35 (AP3A.240905.015.A2/185014)"
        P[9]  = "Handheld"
        P[10] = "TUNTEL"
        P[11] = "WIFI"
        P[12] = 1600
        P[13] = 719
        P[14] = "234"
        P[15] = "ARM64 FP ASIMD AES | 1820 | 8"
        P[16] = 2798
        P[17] = "Mali-G57"
        P[18] = "OpenGL ES 3.2 v1.r49p1-04eac0.2848c17a2fd4e9340e06555168eaa3c9"
        P[19] = "Google|f744e396-5694-4e65-995d-97a958f2bd1f"
        P[20] = get_public_ip()
        P[21] = "en"
        P[22] = open_id
        P[23] = "4"
        P[24] = "Handheld"
        P[25] = "INFINIX Infinix X6725"
        P[26] = "ME"
        P[29] = access_token
        P[30] = 1
        P[41] = "TUNTEL"
        P[42] = "WIFI"
        P[57] = "7428b253defc164018c604a1ebbfebdf"
        P[60] = 49973; P[61] = 11338; P[62] = 854
        P[64] = 11466; P[65] = 49973; P[66] = 11466; P[67] = 49973
        P[73] = 2
        P[74] = "/data/app/~~lHFxTCCbupG2QVJmsURtZw==/com.dts.freefireth-N3aCHpHNXpdxjD80uIIbww==/lib/arm64"
        P[76] = 1
        P[77] = "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~lHFxTCCbupG2QVJmsURtZw==/com.dts.freefireth-N3aCHpHNXpdxjD80uIIbww==/base.apk"
        P[78] = 3; P[79] = 2; P[81] = "64"; P[83] = "2019121229"
        P[85] = 3; P[86] = "OpenGLES2"; P[87] = 8191; P[88] = 4
        P[92] = 15078; P[93] = "android"
        P[94] = "KqsHTx3+QOmBRR1WKvaWewlcpqJBfjki+PPHQoQG8+0yV+Uos7gUFFjHMQ/e7u6han6Fl77r7c3vMN3p8UbKgN+nfycQCgwBmWgBzomx2gj84c+p"
        P[95] = 111207
        P[96] = '{"cur_rate":[90,60,120],"support_etc2":false}'
        P[97] = 1; P[99] = "4"; P[100] = "4"
        P[102] = "\x17]ENWU\x0eR5"
        P[104] = 52882; P[105] = 1
        P[106] = "https://dl.ak.freefiremobile.com/live/ABHotUpdates/|https://core-ak.freefiremobile.com/live/ABHotUpdates/|6b2078db9d22dd98f8e9386a39af8462"
        P[107] = "c8e41b7a93f02d56e1a94c7b8203f5d1"

    else:
        # ===== BD (default) =====
        P[3]  = server_time_str
        P[4]  = "free fire"
        P[5]  = 1
        P[7]  = "1.134.14"
        P[8]  = "Android OS 14 / API-34 (UP1A.231005.007/V816.0.15.0.UNQMIXM)"
        P[9]  = "Handheld"
        P[10] = "Grameenphone"
        P[11] = "CarrierDataNetwork"
        P[12] = 1666
        P[13] = 750
        P[14] = "352"
        P[15] = "ARM64 FP ASIMD AES | 2400 | 8"
        P[16] = 5563
        P[17] = "Mali-G57 MC2"
        P[18] = "OpenGL ES 3.2 v1.r32p1-01eac0.0a0b917d9265b4c01be9925306306139"
        P[19] = "Google|9cc73f7a-91f6-40f6-87ec-5b67e597eb8c"
        P[20] = get_public_ip()
        P[21] = "en"
        P[22] = open_id
        P[23] = "8"
        P[24] = "Handheld"
        P[25] = "Xiaomi 2312DRAABI"
        P[26] = "BD"
        P[29] = access_token
        P[30] = 1
        P[41] = "Grameenphone"
        P[42] = "Cellular"
        P[57] = "7428b253defc164018c604a1ebbfebdf"
        P[60] = 109685; P[61] = 58294; P[62] = 797; P[63] = 18000
        P[64] = 58818;  P[65] = 109685; P[66] = 58818; P[67] = 109685
        P[73] = 2
        P[74] = "/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/lib/arm64"
        P[76] = 1
        P[77] = "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/base.apk"
        P[78] = 3; P[79] = 2; P[81] = "64"; P[83] = "2019121229"
        P[85] = 3; P[86] = "OpenGLES2"; P[87] = 4095; P[88] = 8
        P[89] = b"FwQVTgUPX1UaUllDDwcWCRBpWAUOUgsvA1snWlBaO1kFYg=="
        P[90] = "Dhaka"; P[91] = "C"; P[92] = 8043; P[93] = "android"
        P[94] = "KqsHT4XbSZhqerDNUhjbS3DxG/4+I62zQU2tZFJN91kBUICAlZ5yujshLKvjlk/KiShfKfis8EeB1PMhFHIodWPncZC4fCHYF3TcTwNj95aWY/S3"
        P[95] = 111207
        P[96] = '{"cur_rate":[60,90,120],"support_etc2":false}'
        P[97] = 1; P[98] = 1; P[99] = "4"; P[100] = "4"
        P[102] = "GQ]        e"; P[103] = 1
        P[104] = 45174; P[105] = 1
        P[106] = "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|a4332cb1c1a84e51dd77441e4856ed5a"
        P[107] = "1.9393e7b8e53e8aeb"

    raw = pb(P)
    return enc(xK, xV, raw)


# ================== MajorLogin ==================
def _extract_jwt_and_url(f_dict):
    j = f_dict.get(8, [None])[0]
    u = f_dict.get(10, [None])[0]
    if isinstance(j, bytes):
        try:
            jwt_str = j.decode()
            if jwt_str.startswith("eyJ"):
                url_str = u.decode() if isinstance(u, bytes) else None
                return jwt_str, url_str
        except:
            pass
    return None, None


def _homer_choose_region(jwt_token, region="BD"):
    try:
        payload = enc(xK, xV, pb({1: str(region).upper()}))
        H = {
            "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "X-GA-SV": str(int(time.time())),
            "Authorization": f"Bearer {jwt_token}",
            "X-GA": "v1 1",
            "ReleaseVersion": RELEASE_VERSION,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": "2018.4.12f1",
        }
        r = requests.post(f"https://{LOGIN_HOST}/ChooseRegion", headers=H, data=payload, timeout=15)
        return r.status_code == 200
    except Exception:
        return False


def major_login(access_token, open_id, region="BD"):
    reg_up = str(region or "BD").upper()
    url = f"https://{LOGIN_HOST}/MajorLogin"
    H = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "X-GA-SV": str(int(time.time())),
        "Authorization": "Bearer ",
        "X-GA": "v1 1",
        "ReleaseVersion": RELEASE_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    payload = None
    if reg_up == "IND":
        try:
            import uuid
            import major_login_profile as _mlp
            fields = _mlp.build_fields(
                open_id, access_token, device_id=f"Google|{uuid.uuid4()}",
                reported_ip=get_public_ip(), platform="4")
            payload = enc(xK, xV, _mlp.serialize(fields))
            url = _mlp.MAJOR_LOGIN_URL
            H = _mlp.major_login_headers()
        except Exception:
            payload = None
    if payload is None:
        payload = build_login_payload(access_token, open_id, reg_up)

    def _post_once():
        try:
            R = requests.post(url, headers=H, data=payload, timeout=20)
        except Exception:
            return None, None
        if R.status_code not in (200, 201) or not R.content:
            return None, None
        body = R.content
        jwt_str, url_str = _extract_jwt_and_url(parse(body))
        if jwt_str:
            return jwt_str, url_str
        if len(body) > 64:
            jwt_str, url_str = _extract_jwt_and_url(parse(body[64:]))
            if jwt_str:
                return jwt_str, url_str
        try:
            d = dec(xK, xV, body)
            jwt_str, url_str = _extract_jwt_and_url(parse(d))
            if jwt_str:
                return jwt_str, url_str
        except Exception:
            pass
        return None, None

    jwt_str, url_str = _post_once()
    if jwt_str and not url_str:
        if _homer_choose_region(jwt_str, reg_up):
            jwt2, url2 = _post_once()
            if jwt2:
                return jwt2, url2
    return jwt_str, url_str


# ================== Full login ==================
def full_login(uid, pwd, region="BD"):
    acc = oauth(uid, pwd)
    if not acc:
        return None

    jwt, client_url = major_login(acc["access_token"], acc["open_id"], region)
    if not jwt:
        return None

    if not client_url:
        client_url = REGION_CLIENT_MAP.get(region, f"https://{CLIENT_HOST}")

    return {"uid": uid, "jwt": jwt, "url": client_url, **acc}


# ================== Client Request Helpers ==================
def _client_headers(jwt, url=None):
    host = ""
    if url:
        host = url.replace("https://", "").replace("http://", "").split("/")[0]
    hdrs = {
        "authorization":   f"Bearer {jwt}",
        "x-ga":            "v1 1",
        "content-type":    "application/x-www-form-urlencoded",
        "accept-encoding": "deflate, gzip",
        "releaseversion":  RELEASE_VERSION,
        "user-agent":      "UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "accept":          "*/*",
        "x-unity-version": "2022.3.47f1",
    }
    if host:
        hdrs["host"] = host
    return hdrs


def _post_client(jwt, url, endpoint, data, timeout=15):
    if not url:
        url = f"https://{CLIENT_HOST}"
    elif not url.startswith(("http://", "https://")):
        url = "https://" + url
    full = f"{url.rstrip('/')}/{endpoint.lstrip('/')}"
    try:
        R = requests.post(full, headers=_client_headers(jwt, url), data=data, timeout=timeout)
        return R.status_code == 200, R.status_code
    except Exception as e:
        return False, str(e)


# ================== Homer Equip (Newbie Roles + Preset) ==================
def give_newbie_roles(jwt, url=None):
    payload = enc(xK, xV, pb({1: 1}))
    return _post_client(jwt, url, "GiveAccountNewbieRoles", payload)


def select_preset_homer(jwt, url=None):
    fields = {
        1: {1: 102000037},
        2: {1: 102000037, 2: 50462976, 3: 414929892933512066, 4: 0},
        6: {1: {1: 1, 2: 102000037, 3: {1: 3, 2: SKILL_HOMOR}, 6: "PRESET 1", 7: 1}},
        11: 1,
    }
    payload = enc(xK, xV, pb(fields))
    return _post_client(jwt, url, "SelectPresetLoadout", payload)


# ================== ClaimAvatarProficiencyAward ==================
def claim_avatar_proficiency(jwt, url=None):
    return _post_client(jwt, url, "ClaimAvatarProficiencyAward", CLAIM_AVATAR_DATA)


# ================== ChooseHeadPic ==================
def choose_headpic(jwt, url=None):
    return _post_client(jwt, url, "ChooseHeadPic", CHOOSE_HEADPIC_DATA)


# ================== Load Accounts ==================
def load_accounts(filepath=ACCOUNTS_FILE):
    accs = []
    seen = set()
    candidates = [filepath, "accs.txt", "acc.txt"]
    for fp in candidates:
        if not os.path.exists(fp):
            continue
        with open(fp, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                u = p = ""
                if line.startswith("{"):
                    try:
                        obj = __import__("json").loads(line)
                        u = str(obj.get("uid") or "").strip()
                        p = str(obj.get("pass") or obj.get("password") or "").strip()
                    except Exception:
                        pass
                elif "|" in line:
                    parts = line.split("|")
                    if len(parts) >= 2:
                        u, p = parts[0].strip(), parts[1].strip()
                elif ":" in line:
                    parts = line.split(":", 1)
                    u, p = parts[0].strip(), parts[1].strip()
                if u and p and u not in seen:
                    seen.add(u)
                    accs.append((u, p))
        if accs:
            return accs
    for jp in ("accounts.json", "account_ind.json"):
        if os.path.exists(jp):
            try:
                # Audit C10 (2026-12-08): these files are now written
                # encrypted via gojo_storage; load through it (legacy
                # plaintext files still read).
                import gojo_storage
                data = gojo_storage.load_json_file(jp, default=None)
                if isinstance(data, list):
                    for obj in data:
                        if isinstance(obj, dict):
                            u = str(obj.get("uid") or "").strip()
                            p = str(obj.get("pass") or obj.get("password") or "").strip()
                            if u and p and u not in seen:
                                seen.add(u)
                                accs.append((u, p))
                if accs:
                    return accs
            except Exception:
                pass
    return accs


# ================== Worker ==================
def process_account(idx, total, uid, pwd, region):
    sess = full_login(uid, pwd, region=region)
    if not sess:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ❌ Login Failed")
        return False

    jwt, url = sess["jwt"], sess["url"]

    # Step 1: GiveAccountNewbieRoles + SelectPresetLoadout (Homer)
    ok_h1, st_h1 = give_newbie_roles(jwt, url)
    time.sleep(0.4)
    ok_h2, st_h2 = select_preset_homer(jwt, url)
    if ok_h1 and ok_h2:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ✅ Homer Equip OK ({st_h1}/{st_h2})")
    else:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ❌ Homer Equip Failed ({st_h1}/{st_h2})")

    # Step 2: ClaimAvatarProficiencyAward
    ok1, st1 = claim_avatar_proficiency(jwt, url)
    if ok1:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ✅ ClaimAvatarProficiencyAward OK ({st1})")
    else:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ❌ ClaimAvatarProficiencyAward Failed ({st1})")

    # Step 3: ChooseHeadPic
    ok2, st2 = choose_headpic(jwt, url)
    if ok2:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ✅ ChooseHeadPic OK ({st2})")
    else:
        safe_print(f"[{idx}/{total}] {uid} ({region}) ❌ ChooseHeadPic Failed ({st2})")

    return ok_h1 and ok_h2 and ok1 and ok2


# ================== Main ==================
def main():
    print("=" * 55)
    print("  🚀 Homer + Auto Claim + HeadPic Tool (5 Threads)")
    print("=" * 55)
    print("কোন দেশের/সার্ভারের অ্যাকাউন্ট চালাবেন সিলেক্ট করুন:")
    print("  [1] BD  (Bangladesh)")
    print("  [2] IND (India)")
    print("  [3] ME  (Middle East)")

    choice = input("\nSelect Country (1/2/3 বা BD/IND/ME) => ").strip().upper()
    region_map = {"1": "BD", "BD": "BD", "2": "IND", "IND": "IND", "3": "ME", "ME": "ME"}
    region = region_map.get(choice)

    if not region:
        print("❌ ভুল সিলেকশন! 1 (BD), 2 (IND) অথবা 3 (ME) দিন।")
        return

    accs = load_accounts(ACCOUNTS_FILE)
    if not accs:
        print(f"❌ '{ACCOUNTS_FILE}' ফাইল পাওয়া যায়নি বা খালি! (uid:password ফরম্যাটে দিন)")
        return

    total = len(accs)
    print(f"\n🌍 Selected Region : {region}")
    print(f"📂 Accounts Loaded : {total}")
    print(f"⚡ Threads         : {WORKERS}")
    print("-" * 55)

    success = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = [
            executor.submit(process_account, idx, total, uid, pwd, region)
            for idx, (uid, pwd) in enumerate(accs, 1)
        ]
        for fut in as_completed(futures):
            try:
                if fut.result():
                    success += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                safe_print(f"❌ Worker error: {e}")

    print("-" * 55)
    print(f"✅ Completed! Total: {total} | Success: {success} | Failed: {failed}")




# ================== Auto-Equip Helper (After ID Generation) ==================
def equip_generated_accounts(accounts, region="IND", workers=WORKERS):
    """Equip Homer + Claim Avatar + HeadPic for newly generated accounts."""
    if not accounts:
        return 0, 0

    norm_region = str(region or "IND").upper()
    if norm_region not in REGION_CLIENT_MAP:
        norm_region = "IND" if norm_region == "IN" else "BD"

    pairs = []
    for acc in accounts:
        if isinstance(acc, dict):
            uid = str(acc.get("uid") or "").strip()
            pwd = str(acc.get("pass") or acc.get("password") or "").strip()
            if uid and pwd:
                pairs.append((uid, pwd))
        elif isinstance(acc, (tuple, list)) and len(acc) >= 2:
            uid, pwd = str(acc[0]).strip(), str(acc[1]).strip()
            if uid and pwd:
                pairs.append((uid, pwd))

    if not pairs:
        return 0, 0

    total = len(pairs)
    print("\n" + "=" * 55)
    print(f"  🚀 Auto Homer Equip + Claim + HeadPic ({total} accounts | {norm_region})")
    print("=" * 55)

    success = 0
    failed = 0
    with ThreadPoolExecutor(max_workers=min(workers, total)) as executor:
        futures = [
            executor.submit(process_account, idx, total, uid, pwd, norm_region)
            for idx, (uid, pwd) in enumerate(pairs, 1)
        ]
        for fut in as_completed(futures):
            try:
                if fut.result():
                    success += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                safe_print(f"❌ Homer equip worker error: {e}")

    print("-" * 55)
    print(f"✅ Homer Equip Done! Total: {total} | Success: {success} | Failed: {failed}")
    return success, failed


if __name__ == "__main__":
    main()
