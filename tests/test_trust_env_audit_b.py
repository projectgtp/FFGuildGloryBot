"""Audit B — game-facing httpx clients must ignore the host proxy env.

A host whose NO_PROXY contains bracketed IPv6 entries makes httpx
raise InvalidURL at AsyncClient construction time. The three
module-level clients already fall back to trust_env=False (reliability
audit); the function-local game clients below did the same crash at
call time. Every AsyncClient that talks to a game server must pass
trust_env=False (game traffic goes direct, never via a proxy).
Public-internet calls (cloudflare-dns, google time) are intentionally
excluded: a proxy is fine there.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GAME_CLIENT_FILES = [
    "equip.py",
    "friend_request_api.py",
    "homer_equip.py",
    "probe_clan_glory.py",
    "glory_read.py",
    "glory_live.py",
]

_HOSTILE_ENV = {
    **os.environ,
    "HTTP_PROXY": "http://hatch-runtime:x@hatch-egress-proxy:3128",
    "HTTPS_PROXY": "http://hatch-runtime:x@hatch-egress-proxy:3128",
    "http_proxy": "http://hatch-runtime:x@hatch-egress-proxy:3128",
    "https_proxy": "http://hatch-runtime:x@hatch-egress-proxy:3128",
    "NO_PROXY": "localhost,127.0.0.1,::1,[::1],[fd8b:4f84:7d32:99::1]",
    "no_proxy": "localhost,127.0.0.1,::1,[::1],[fd8b:4f84:7d32:99::1]",
}


def test_game_clients_pass_trust_env_false():
    missing = []
    for name in GAME_CLIENT_FILES:
        src = (ROOT / name).read_text()
        for m in re.finditer(r"httpx\.AsyncClient\(([^)]*)\)", src, re.S):
            if "trust_env=False" not in m.group(1):
                missing.append(f"{name}: {m.group(0)[:80]}")
        # homer_equip builds the client through an injectable factory.
        for m in re.finditer(r"client_factory\(([^)]*)\)", src, re.S):
            if "trust_env=False" not in m.group(1):
                missing.append(f"{name}: client_factory({m.group(1)[:80]})")
    assert not missing, "game httpx clients without trust_env=False:\n" + "\n".join(missing)


def test_hostile_proxy_env_does_not_break_imports():
    mods = ["equip", "friend_request_api", "homer_equip",
            "probe_clan_glory", "glory_read", "glory_live",
            "nggl_core", "ariyan_br_engine", "homer_player.skilluse"]
    code = "import " + ", ".join(mods)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=120, cwd=str(ROOT), env=_HOSTILE_ENV)
    assert r.returncode == 0, r.stderr[-2000:]
