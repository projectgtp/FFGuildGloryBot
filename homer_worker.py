"""Deduped shim - canonical implementation is homer_player/homer_worker.py.

The homer_player copy is canonical because its __file__-relative path logic
(points at the project root) is correct there; the same code at the project
root computed the wrong parent. Do not edit logic here; edit homer_player/homer_worker.py.
"""
import sys as _sys
from pathlib import Path as _Path
if __name__ == "__main__":
    import runpy as _runpy
    _target = _Path(__file__).resolve().parent / "homer_player" / "homer_worker.py"
    raise SystemExit(_runpy.run_path(str(_target), run_name="__main__"))
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import homer_player.homer_worker as _canonical
globals().update({k: v for k, v in vars(_canonical).items() if not k.startswith("__")})
from homer_player.homer_worker import *  # noqa: F401,F403
