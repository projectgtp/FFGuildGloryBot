"""GOJO network endpoints — one place, env-overridable, values unchanged.

Server addresses only (not secrets). Every value below is the exact
value that used to be hardcoded in the engines, kept as the default so
behaviour does not change. Override with env vars, e.g. to point at a
new host after a game update, instead of hunting literals through
5,000-line files. Protocol secrets live in gojo_secrets.py, not here.
"""
import os

LOGINBP_BASE = os.environ.get("FF_LOGINBP_BASE", "https://loginbp.ppmainecoonghj.com")
LOGINBP_BASE_SLASH = LOGINBP_BASE.rstrip("/") + "/"
CLIENTBP_BASE = os.environ.get("FF_CLIENTBP_BASE", "https://clientbp.ppmainecoonghj.com")
FFMCONNECT_BASE = os.environ.get("FF_FFMCONNECT_BASE", "https://ffmconnect.ppmainecoonghj.com")
CLIENT_IND_BASE = os.environ.get("FF_CLIENT_IND_BASE", "https://client.ind.freefiremobile.com")
CLIENT_US_BASE = os.environ.get("FF_CLIENT_US_BASE", "https://client.us.freefiremobile.com")
PING_URL = os.environ.get("FF_PING_URL", "https://loginbp.ppmainecoonghj.com/Ping")
PING_REAL_IP = os.environ.get("FF_PING_REAL_IP", "103.109.214.211")
GEN_LOGINDATA_API = os.environ.get("FF_GEN_LOGINDATA_API", "https://148.113.25.200:2849/getlogindata")
DATADOME_URL = os.environ.get("FF_DATADOME_URL", "https://datadome.garena.com/js/")
# Reported client IP used in MajorLogin payloads (was hardcoded in two places).
REPORTED_CLIENT_IP = os.environ.get("FF_REPORTED_CLIENT_IP", "122.174.21.30")
# Fallback game-server addresses used when GetLoginData returns none.
FUNCTIONAL_ADDRS = os.environ.get("FF_FUNCTIONAL_ADDRS", "202.81.106.94:39699")
INFORMATIONAL_ADDRS = os.environ.get("FF_INFORMATIONAL_ADDRS", "202.81.106.13:39801")
FUNCTIONAL_ADDRS_FALLBACK_IP = os.environ.get("FF_FUNCTIONAL_IP", "202.81.106.94")

# Garena OAuth (guest register / token grant) — used by gojox_gen,
# guest_generator, midx_guest, homer_auto_equip, and the BR engines.
GARENA_OAUTH_BASE = os.environ.get("FF_GARENA_OAUTH_BASE", "https://100067.connect.garena.com")
GARENA_OAUTH_HOST = GARENA_OAUTH_BASE.replace("https://", "").replace("http://", "").rstrip("/")
GARENA_FAST_IPS = tuple(
    ip.strip() for ip in os.environ.get(
        "FF_GARENA_FAST_IPS", "43.205.19.48,34.124.234.158").split(",") if ip.strip())
# Region-variant login/client bases (ME/TH use the ggbluefox host).
LOGINBP_COMMON_BASE = os.environ.get("FF_LOGINBP_COMMON_BASE", "https://loginbp.common.ggbluefox.com")
LOGINBP_POLARBEAR_BASE = os.environ.get("FF_LOGINBP_POLARBEAR_BASE", "https://loginbp.ggpolarbear.com")
CLIENTBP_POLARBEAR_BASE = os.environ.get("FF_CLIENTBP_POLARBEAR_BASE", "https://clientbp.ggpolarbear.com")
# Version-check service.
VERSION_URL = os.environ.get("FF_VERSION_URL", "https://version.ggwhitehawk.com/live/ver.php")
# Third-party services (not Garena): guest activator + guild-join web app.
ACTIVATOR_URL = os.environ.get("FF_ACTIVATOR_URL", "https://divan-activator.vercel.app/bind")
DANGER_JOIN_URL = os.environ.get("FF_DANGER_JOIN_URL", "https://danger-guild-management-web.vercel.app/join")
# UDP match server list (semicolon-joined, as captured).
UDP_CLIENT_URLS = os.environ.get(
    "FF_UDP_CLIENT_URLS",
    "csoversea.stronghold.freefiremobile.com;0.0.0.0;34.126.76.45;34.87.177.14;34.87.170.230;35.185.183.57")


def loginbp_base_for_region(region):
    """loginbp base for a region: ME/TH use the common (ggbluefox) host."""
    return LOGINBP_COMMON_BASE if str(region or "").upper() in ("ME", "TH") else LOGINBP_BASE


def client_base_for_region(region):
    """Client base URL for a region (IND / BR-US-NA / default)."""
    reg = str(region or "").upper()
    if reg == "IND":
        return CLIENT_IND_BASE
    if reg in ("BR", "US", "NA"):
        return CLIENT_US_BASE
    return CLIENTBP_BASE

# Host-only forms (for Host headers), derived from the bases above.
LOGINBP_HOST = LOGINBP_BASE.replace("https://", "").replace("http://", "").rstrip("/")
CLIENTBP_HOST = CLIENTBP_BASE.replace("https://", "").replace("http://", "").rstrip("/")
