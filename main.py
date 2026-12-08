#!/usr/bin/env python3
"""GOJO v8 - multi-file launcher (thin entry point, no extraction).

Replaces the old single-file wrapper. The embedded files are already
on disk in this folder, so there is no temp-dir extraction and no
60-second sync-back here - account files live next to this launcher.

Usage:
    python main.py                # Termux direct (default)
    python main.py --termux
    python main.py --web
    python main.py --parallel
    python main.py --cli
    python main.py --gen
    python main.py --homer
    python main.py --check          # Validate env vars, imports, missing modules (no launch)

Do NOT run this until you have read README.md - see the audit
warnings (protect.py quarantined, secrets now via env vars in
gojo_secrets.py, missing *_pb2 modules, plaintext account files).
Set the GOJO_* env vars in .env.example before running.
"""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gojo_env import load_dotenv

load_dotenv()

TARGETS = {
    "termux": "termux_runner.py",
    "web": "web_server.py",
    "parallel": "ariyan_parallel_app.py",
    "cli": "app.py",
    "gen": "generate_accounts.py",
    "homer": "homer_auto_equip.py",
}

ALIASES = {
    "--termux": "termux", "termux": "termux",
    "--direct": "termux", "direct": "termux",
    "--web": "web", "web": "web",
    "--parallel": "parallel", "parallel": "parallel",
    "--multi": "parallel", "multi": "parallel",
    "--cli": "cli", "cli": "cli", "app": "cli",
    "--gen": "gen", "gen": "gen", "generate": "gen",
    "--homer": "homer", "homer": "homer",
}


def main() -> None:
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return
    if any(a in ("--check", "check") for a in args):
        from gojo_check import run_check
        raise SystemExit(run_check())
    mode = "termux"
    rest = []
    for a in args:
        if a in ALIASES:
            mode = ALIASES[a]
        else:
            rest.append(a)
    target = ROOT / TARGETS[mode]
    sys.argv = [str(target)] + rest
    runpy.run_path(str(target), run_name="__main__")


if __name__ == "__main__":
    main()
