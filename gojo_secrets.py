"""GOJO shared protocol secrets — env vars only, no values in code.

All Free Fire protocol keys that used to be hardcoded in a dozen files
now live here, read once at import time from the environment. There are
no defaults and no fallback values: if an env var is missing or malformed
the import fails with a clear RuntimeError naming the env var.

Required env vars (hex, lowercase or uppercase, no 0x prefix):
  GOJO_SECRET_HEX         64 hex chars (32 bytes) — the shared client
                          secret, formerly SECRET / HEX_KEY / HKEY.
  GOJO_AES_KEY_HEX        32 hex chars (16 bytes) — the AES-128 key,
                          formerly AES_KEY / KEY / xK / _AES_KEY.
  GOJO_AES_IV_HEX         32 hex chars (16 bytes) — the AES-128 IV,
                          formerly AES_IV / IV / xV / _AES_IV.
  GOJO_AUTH_AES_KEY_HEX   32 hex chars (16 bytes) — the UDP-auth AES key,
                          formerly AUTH_AES_KEY.
  GOJO_AUTH_AES_IV_HEX    32 hex chars (16 bytes) — the UDP-auth AES IV,
                          formerly AUTH_AES_IV.
  GOJO_KEYSTREAM_HEX      64 hex chars (32 bytes) — the XOR keystream,
                          formerly KEYSTREAM / _KEYSTREAM.

Aliases are provided so existing call sites keep their names:
  SECRET, HEX_KEY, HKEY, API_KEY, SECRET_HEX, HEX_KEY_STR,
  AES_KEY, AES_IV, KEY, IV, _AES_KEY, _AES_IV, _AES_AK, xK, xV,
  AUTH_AES_KEY, AUTH_AES_IV, KEYSTREAM, _KEYSTREAM.

Do NOT add a default value here. Do NOT print these values. Do NOT
commit a .env file containing them.
"""
import os

__all__ = [
    "SECRET_HEX", "SECRET", "HEX_KEY", "HKEY", "API_KEY", "HEX_KEY_STR",
    "AES_KEY", "AES_IV", "KEY", "IV", "_AES_KEY", "_AES_IV", "_AES_AK",
    "xK", "xV", "AUTH_AES_KEY", "AUTH_AES_IV", "KEYSTREAM", "_KEYSTREAM",
]


def _get_hex(name, expected_bytes):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"gojo_secrets: required env var {name} is not set. "
            f"Set it to {expected_bytes * 2} hex characters before running GOJO."
        )
    if value.lower().startswith("0x"):
        value = value[2:]
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        raise RuntimeError(
            f"gojo_secrets: env var {name} is not valid hex. "
            f"Expected {expected_bytes * 2} hex characters."
        ) from None
    if len(raw) != expected_bytes:
        raise RuntimeError(
            f"gojo_secrets: env var {name} has the wrong length "
            f"(got {len(raw)} bytes, expected {expected_bytes})."
        )
    return value.lower(), raw


SECRET_HEX, _SECRET_RAW = _get_hex("GOJO_SECRET_HEX", 32)
AES_KEY_HEX, AES_KEY = _get_hex("GOJO_AES_KEY_HEX", 16)
AES_IV_HEX, AES_IV = _get_hex("GOJO_AES_IV_HEX", 16)
AUTH_AES_KEY_HEX, AUTH_AES_KEY = _get_hex("GOJO_AUTH_AES_KEY_HEX", 16)
AUTH_AES_IV_HEX, AUTH_AES_IV = _get_hex("GOJO_AUTH_AES_IV_HEX", 16)
KEYSTREAM_HEX, KEYSTREAM = _get_hex("GOJO_KEYSTREAM_HEX", 32)

# Aliases — same objects, old names, no new values.
SECRET = SECRET_HEX
HEX_KEY = SECRET_HEX
HKEY = SECRET_HEX
HEX_KEY_STR = SECRET_HEX
API_KEY = SECRET_HEX.encode()
KEY = AES_KEY
IV = AES_IV
_AES_KEY = AES_KEY
_AES_IV = AES_IV
_AES_AK = AES_KEY
xK = AES_KEY
xV = AES_IV
_KEYSTREAM = KEYSTREAM
