#!/usr/bin/env python3
"""Test web_flask.py with FastAPI BLOCKED (proves the Termux fallback).

Checks:
  (a) web_flask imports and boots with fastapi/pydantic/uvicorn blocked
  (b) GET / returns the dashboard page
  (c) GET /api/client/status without a token -> 401
  (d) GET /api/client/glory without a token -> 401
  (e) main.py --web picks web_flask.py when FastAPI is missing
Does NOT start a squad, create accounts, or resume tasks.
"""
import importlib.abc
import os
import sys

# Audit D (2026-12-09): this script runs standalone, outside pytest, so
# tests/conftest.py never applies — but web_flask imports squad_runner
# -> gojox_gen -> gojo_secrets, which raises unless the six GOJO_*_HEX
# vars exist. Set the same dummy hex values conftest uses (never real
# secrets); setdefault so a real environment always wins.
for _name, _value in {
    "GOJO_SECRET_HEX": "00" * 32,
    "GOJO_AES_KEY_HEX": "00" * 16,
    "GOJO_AES_IV_HEX": "00" * 16,
    "GOJO_AUTH_AES_KEY_HEX": "00" * 16,
    "GOJO_AUTH_AES_IV_HEX": "00" * 16,
    "GOJO_KEYSTREAM_HEX": "00" * 32,
}.items():
    os.environ.setdefault(_name, _value)

BLOCKED = {"fastapi", "pydantic", "uvicorn", "starlette"}


class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        top = name.split(".")[0]
        if top in BLOCKED:
            raise ImportError(f"blocked for test: {name}")
        return None


sys.meta_path.insert(0, Blocker())
for mod in list(sys.modules):
    if mod.split(".")[0] in BLOCKED:
        del sys.modules[mod]

import web_flask  # noqa: E402

print("(a) web_flask imported with FastAPI blocked: OK")
print("    routes:", len(list(web_flask.app.url_map.iter_rules())))

client = web_flask.app.test_client()

r = client.get("/")
print(f"(b) GET / -> {r.status_code}, {len(r.data)} bytes, "
      f"content-type={r.content_type}")
print(f"    starts with: {r.data[:80]!r}")

r = client.get("/api/client/status")
print(f"(c) GET /api/client/status (no token) -> {r.status_code}, {r.get_json()}")

r = client.get("/api/client/glory")
print(f"(d) GET /api/client/glory (no token) -> {r.status_code}, {r.get_json()}")

r = client.get("/api/client/stats")
print(f"    GET /api/client/stats (no token) -> {r.status_code}, {r.get_json()}")

r = client.get("/sw.js")
print(f"    GET /sw.js -> {r.status_code}, content-type={r.content_type}")

r = client.get("/favicon.ico")
print(f"    GET /favicon.ico -> {r.status_code}")

# (e) main.py --web selection, without actually starting a server.
# find_spec must return None for a missing module (not raise), so patch
# it to pretend FastAPI is absent while the Blocker stops real imports.
import importlib.util  # noqa: E402
import runpy  # noqa: E402

_real_find_spec = importlib.util.find_spec


def _fake_find_spec(name, *a, **k):
    if name.split(".")[0] in BLOCKED:
        return None
    return _real_find_spec(name, *a, **k)


importlib.util.find_spec = _fake_find_spec

picked = {}


def fake_run_path(path, run_name=None):
    picked["target"] = path
    raise SystemExit(0)


real_run_path = runpy.run_path
runpy.run_path = fake_run_path
sys.argv = ["main.py", "--web"]
try:
    import main as main_mod  # noqa: E402
    main_mod.main()
except SystemExit:
    pass
finally:
    runpy.run_path = real_run_path
print(f"(e) main.py --web with FastAPI blocked picks: {picked.get('target')}")

print("ALL CHECKS DONE")
