"""Audit B — nggl_core must set the protobuf pure-Python flag itself.

MajorloginResp_pb2 is old-style generated code: under protobuf 4.x's
default implementation its import raises "Descriptors cannot be created
directly". nggl_core's _decode_major_login_pb2 caught that ImportError
and returned (None, 0), so MajorLogin decoding was silently dead
whenever nggl_core was imported without an entry point that set
PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION first. The module now sets it
at its own top, like br_engine.py / app.py already do.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _clean_env():
    env = dict(os.environ)
    env.pop("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", None)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
              "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        env.pop(k, None)
    return env


def test_nggl_core_import_sets_protobuf_flag_and_pb2_imports():
    code = (
        "import nggl_core\n"
        "import os\n"
        "assert os.environ.get('PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION') == 'python'\n"
        "import MajorloginResp_pb2\n"
        "assert MajorloginResp_pb2.MajorLoginRes is not None\n"
        "print('ok')\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=120, cwd=str(ROOT), env=_clean_env())
    assert r.returncode == 0, r.stderr[-2000:]
    assert "ok" in r.stdout
