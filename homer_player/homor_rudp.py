"""Deduped shim - canonical implementation is homor_rudp.py at the project root.

Kept as a file so both `import homor_rudp` and `homer_player.homor_rudp` keep working.
Do not edit logic here; edit the root copy.
Loads the root file by explicit path when needed, reusing an already-loaded
root module so both names share one module object and one set of functions.
"""
import importlib.util as _ilu
import pathlib as _pl
import sys as _sys
_root = _pl.Path(__file__).resolve().parent.parent / "homor_rudp.py"
_existing = _sys.modules.get("homor_rudp")
if _existing is not None and "homer_player" not in str(getattr(_existing, "__file__", "")):
    _canonical = _existing
else:
    _spec = _ilu.spec_from_file_location("homor_rudp", str(_root))
    _canonical = _ilu.module_from_spec(_spec)
    _sys.modules["homor_rudp"] = _canonical
    _spec.loader.exec_module(_canonical)
globals().update({k: v for k, v in vars(_canonical).items() if not k.startswith("__")})
