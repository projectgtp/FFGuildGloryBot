"""Shared pytest setup for the GOJO v8 test suite.

Why this exists (audit L5): `gojo_secrets` raises RuntimeError at import
time unless six GOJO_*_HEX env vars are set. The import tests used to set
those vars inside a single test, so the whole suite only passed if that
test ran before any other module imported `gojo_secrets` in the same
pytest process — order-fragile by design. Adding any engine import to
the suite would have broken it.

Setting the six dummy values here, at collection time, makes every test
file independent of run order. Values are dummy hex only (never real
secrets); `setdefault` is used so a real environment (e.g. CI with real
vars, or a developer's shell) always wins over the dummies.
"""
import os

_DUMMY_HEX_VARS = {
    "GOJO_SECRET_HEX": "00" * 32,        # 64 hex chars
    "GOJO_AES_KEY_HEX": "00" * 16,        # 32 hex chars
    "GOJO_AES_IV_HEX": "00" * 16,
    "GOJO_AUTH_AES_KEY_HEX": "00" * 16,
    "GOJO_AUTH_AES_IV_HEX": "00" * 16,
    "GOJO_KEYSTREAM_HEX": "00" * 32,      # 64 hex chars
}

for _name, _value in _DUMMY_HEX_VARS.items():
    os.environ.setdefault(_name, _value)
