"""Preflight check for GOJO: validates setup and exits before launching.

Run: python main.py --check
Checks, in order: .env loaded, all six GOJO_* env vars present and the
right hex length, GOJO_STORAGE_KEY (optional, but warned about when
unset), required third-party imports, required project modules, and
the known-missing modules (reported, not fatal). Prints a plain report
and returns 0 when ready, 1 when something must be fixed. Never
launches a mode, never touches the network, never logs secret values.
"""
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gojo_env import load_dotenv  # noqa: E402

REQUIRED_ENV = {
    "GOJO_SECRET_HEX": 32,
    "GOJO_AES_KEY_HEX": 16,
    "GOJO_AES_IV_HEX": 16,
    "GOJO_AUTH_AES_KEY_HEX": 16,
    "GOJO_AUTH_AES_IV_HEX": 16,
    "GOJO_KEYSTREAM_HEX": 32,
}
REQUIRED_MODULES = [
    "httpx", "requests", "aiohttp", "urllib3",
    "colorama", "Crypto", "google.protobuf", "protobuf_decoder",
    "google_play_scraper",
]
# Web-dashboard only (web_server.py, --web mode). The Termux run never
# imports them, and on Termux fastapi pulls pydantic, whose pydantic-core
# has no Android wheel and fails to build from source (no Rust target
# for aarch64-linux-android; `pkg install python-pydantic` does not
# exist). So they only warn here instead of failing the check.
OPTIONAL_MODULES = ["fastapi", "uvicorn"]
PROJECT_MODULES = [
    "db", "squad_runner", "termux_runner", "web_server", "app",
    "nggl_core", "br_engine", "br_shared", "gojo_secrets",
    "gojo_endpoints", "gojo_storage", "gojo_logging",
    "FYTFF_pb2", "my_message_pb2",
    # Restored 2026-12-08: the Ariyan parallel stack, re-enabled after
    # its security fixes (audit C4/H3/H4, H11/H12, M21).
    "ariyan_parallel_app", "ariyan_br_engine",
    # Rebuilt 2026-12-08 (parallel workers): the gameplay modules the
    # parallel stack needs. These files must exist for --parallel to
    # run; until the rebuild lands them, --check reports them MISSING.
    "game", "thunderFF_pb2", "ARIYANFF_pb2", "infoClan_pb2",
]
# Modules the original pack never shipped; code paths that need them
# fail fast with a clear error instead of an ImportError at startup.
# FYTFF_pb2 and my_message_pb2 were reconstructed (see proto/) and are
# no longer in this list.
# Restored 2026-12-08: game, thunderFF_pb2, ARIYANFF_pb2 and infoClan_pb2
# left this list — they are now provided by the rebuild (see
# PROJECT_MODULES above) instead of being known-missing.
# udp_message_ids stays: homer_player/ff_udp.py imports it optionally
# (guarded; falls back to CMD_<n> names when it is missing).
KNOWN_MISSING = ["udp_message_ids"]


def run_check():
    load_dotenv()
    lines, ok = [], True
    lines.append("GOJO preflight check")
    lines.append("=" * 40)
    env_file = ROOT / ".env"
    lines.append(f".env file: {'present' if env_file.exists() else 'not present (env vars only)'}")
    for name, nbytes in REQUIRED_ENV.items():
        value = os.environ.get(name, "").strip()
        if not value:
            lines.append(f"[FAIL] {name}: not set")
            ok = False
        else:
            try:
                raw = bytes.fromhex(value[2:] if value.lower().startswith("0x") else value)
                if len(raw) != nbytes:
                    lines.append(f"[FAIL] {name}: wrong length ({len(raw)} bytes, expected {nbytes})")
                    ok = False
                else:
                    lines.append(f"[OK]   {name}: set ({nbytes} bytes)")
            except ValueError:
                lines.append(f"[FAIL] {name}: not valid hex")
                ok = False
    storage = os.environ.get("GOJO_STORAGE_KEY", "").strip()
    if not storage:
        lines.append("[WARN] GOJO_STORAGE_KEY: not set - token cache will be stored in plaintext")
    else:
        try:
            if len(bytes.fromhex(storage)) != 32:
                lines.append("[FAIL] GOJO_STORAGE_KEY: wrong length (expected 32 bytes)")
                ok = False
            else:
                lines.append("[OK]   GOJO_STORAGE_KEY: set (32 bytes)")
        except ValueError:
            lines.append("[FAIL] GOJO_STORAGE_KEY: not valid hex")
            ok = False
    for mod in REQUIRED_MODULES:
        try:
            spec = importlib.util.find_spec(mod)
        except (ImportError, ModuleNotFoundError, ValueError):
            # find_spec raises (instead of returning None) when a parent
            # package such as `google` is not installed at all.
            spec = None
        lines.append(f"[{'OK' if spec else 'FAIL'}]   module {mod}: {'found' if spec else 'MISSING - install requirements.txt'}")
        if not spec:
            ok = False
    for mod in OPTIONAL_MODULES:
        try:
            spec = importlib.util.find_spec(mod)
        except (ImportError, ModuleNotFoundError, ValueError):
            spec = None
        lines.append(f"[{'OK' if spec else 'WARN'}]   module {mod}: {'found' if spec else 'MISSING - web dashboard only, Termux run does not need it'}")
    for mod in PROJECT_MODULES:
        path = ROOT / (mod + ".py")
        lines.append(f"[{'OK' if path.exists() else 'FAIL'}]   project {mod}.py: {'found' if path.exists() else 'MISSING'}")
        if not path.exists():
            ok = False
    for mod in KNOWN_MISSING:
        present = importlib.util.find_spec(mod) is not None
        lines.append(f"[INFO] {mod}: {'present' if present else 'missing (known - paths needing it fail fast, see README)'}")
    lines.append("=" * 40)
    lines.append("READY" if ok else "NOT READY - fix the [FAIL] lines above, then re-run: python main.py --check")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(run_check())
