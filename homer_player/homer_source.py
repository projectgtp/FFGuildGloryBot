"""Deduped shim - canonical implementation is homer_source.py at the project root.

Kept as a file so both `import homer_source` and `homer_player.homer_source` keep working.
Do not edit logic here; edit the root copy.
Loads the root file by explicit path when needed, reusing an already-loaded
root module so both names share one module object and one set of functions.
"""
import importlib.util as _ilu
import pathlib as _pl
import sys as _sys
_root = _pl.Path(__file__).resolve().parent.parent / "homer_source.py"
_existing = _sys.modules.get("homer_source")
if _existing is not None and "homer_player" not in str(getattr(_existing, "__file__", "")):
    _canonical = _existing
else:
    _spec = _ilu.spec_from_file_location("homer_source", str(_root))
    _canonical = _ilu.module_from_spec(_spec)
    _sys.modules["homer_source"] = _canonical
    _spec.loader.exec_module(_canonical)
globals().update({k: v for k, v in vars(_canonical).items() if not k.startswith("__")})
