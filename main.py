#!/usr/bin/env python3
"""GOODx v8 - multi-file launcher (thin entry point, no extraction).

Replaces the old single-file wrapper. The embedded files are already
on disk in this folder, so there is no temp-dir extraction and no
60-second sync-back here - account files live next to this launcher.

Usage:
    python main.py                # Menu (default, no args)
    python main.py --menu
    python main.py --termux
    python main.py --web
    python main.py --cli
    python main.py --gen
    python main.py --homer
    python main.py --check          # Validate env vars, imports, missing modules (no launch)
    python main.py --tokens [BD]    # Build/refresh the JWT token pool
                                    # from saved bots (token_pool.py, Step 18)
    python main.py --parallel       # parallel dashboard (ariyan_parallel_app.py)
    python main.py --multi          # Alias for --parallel

    --parallel / --multi were restored 2026-12-08: the parallel
    stack (ariyan_parallel_app.py + ariyan_br_engine.py) was quarantined
    that morning (audit C8) and has since been rebuilt — its gameplay
    modules (game.py, thunderFF_pb2, ARIYANFF_pb2, infoClan_pb2) are
    provided by the rebuild — and its security holes (audit C4/H3/H4,
    H11/H12, M21) fixed in place.

Do NOT run this until you have read README.md - see the audit
warnings (protect.py quarantined, secrets now via env vars in
gojo_secrets.py, missing *_pb2 modules, plaintext account files).
Set the GOJO_* env vars in .env.example before running.
"""
import importlib.util
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gojo_env import load_dotenv

load_dotenv()

TARGETS = {
    "menu": "gojo_menu.py",
    "termux": "termux_runner.py",
    "web": "web_server.py",
    "cli": "app.py",
    "gen": "generate_accounts.py",
    "homer": "homer_auto_equip.py",
    "parallel": "ariyan_parallel_app.py",
}

ALIASES = {
    "--menu": "menu", "menu": "menu",
    "--termux": "termux", "termux": "termux",
    "--direct": "termux", "direct": "termux",
    "--web": "web", "web": "web",
    "--cli": "cli", "cli": "cli", "app": "cli",
    "--gen": "gen", "gen": "gen", "generate": "gen",
    "--homer": "homer", "homer": "homer",
    "--parallel": "parallel", "parallel": "parallel",
    "--multi": "parallel", "multi": "parallel",
}


def main() -> None:
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return
    if any(a in ("--check", "check") for a in args):
        from gojo_check import run_check
        raise SystemExit(run_check())
    if "--tokens" in args:
        from token_pool import run_tokens_cli
        rest_tokens = [a for a in args if a != "--tokens"]
        region = rest_tokens[0] if rest_tokens else "BD"
        raise SystemExit(run_tokens_cli(region))
    mode = "menu"
    rest = []
    for a in args:
        if a in ALIASES:
            mode = ALIASES[a]
        else:
            rest.append(a)
    target = ROOT / TARGETS[mode]
    if mode == "web" and importlib.util.find_spec("fastapi") is None:
        # FastAPI is not installed (e.g. Termux: pydantic-core needs
        # Rust and cannot be built) - use the Flask version instead.
        # Same routes, same JSON shapes.
        print("[GOODx] FastAPI not found - using the Flask dashboard (web_flask.py).")
        target = ROOT / "web_flask.py"
    sys.argv = [str(target)] + rest
    runpy.run_path(str(target), run_name="__main__")


if __name__ == "__main__":
    main()
