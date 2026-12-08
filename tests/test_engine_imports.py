"""Engine import checks (audit M13).

These imports must succeed for the live paths to work at all, so they
are real assertions, not skips: if an engine cannot be imported, the
suite must go red. They depend on the imports workstream's fixes
(C1: br_shared NameError, C2: protoc-6 _pb2 vs the protobuf<6 pin,
H8: web_server's hard pydantic import) — until those land, these tests
fail with the exact ImportError/NameError/VersionError from the module
under test, which is the point.

The Ariyan parallel stack (ariyan_parallel_app.py +
ariyan_br_engine.py, plus the rebuilt game.py, thunderFF_pb2,
ARIYANFF_pb2, infoClan_pb2) was quarantined the morning of
2026-12-08 (audit C8) and restored the same day; the conditional
skip that used to guard the ariyan import while the files were
quarantined was removed then — the import is now asserted
unconditionally, like every other engine import.

NOTE: this suite must run with
PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python (the same variable the
live entry points set). Without it, the old-style gencode
MajorloginReqBuild_pb2 / MajorloginResp_pb2 fail at import with
"TypeError: Descriptors cannot be created directly" under protobuf
4.25.1's default implementation, which breaks br_engine, web_server
and squad_runner (they import Majorlogin* transitively). The
parallel-stack modules themselves do not need the variable.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_br_shared_imports():
    import br_shared  # noqa: F401
    assert br_shared.__name__ == "br_shared"


def test_br_engine_imports():
    import br_engine  # noqa: F401
    assert br_engine.__name__ == "br_engine"


def test_web_server_imports():
    import web_server  # noqa: F401
    assert web_server.__name__ == "web_server"


def test_ariyan_parallel_app_imports():
    # Restored 2026-12-08 (was quarantined, audit C8). No skip: if the
    # file is ever removed again, this test must go red, not silent.
    import ariyan_parallel_app  # noqa: F401
    assert ariyan_parallel_app.__name__ == "ariyan_parallel_app"


def test_ariyan_br_engine_imports():
    # Restored 2026-12-08 (was quarantined, audit C8).
    import ariyan_br_engine  # noqa: F401
    assert ariyan_br_engine.__name__ == "ariyan_br_engine"


def test_game_imports():
    # Rebuilt 2026-12-08 (was missing, audit C8).
    import game  # noqa: F401
    assert game.__name__ == "game"


def test_thunderff_pb2_imports():
    # Rebuilt 2026-12-08 (was missing, audit C8).
    import thunderFF_pb2  # noqa: F401
    assert thunderFF_pb2.__name__ == "thunderFF_pb2"


def test_ariyanff_pb2_imports():
    # Rebuilt 2026-12-08 (was missing, audit C8).
    import ARIYANFF_pb2  # noqa: F401
    assert ARIYANFF_pb2.__name__ == "ARIYANFF_pb2"


def test_infoclan_pb2_imports():
    # Rebuilt 2026-12-08 (was missing, audit C8).
    import infoClan_pb2  # noqa: F401
    assert infoClan_pb2.__name__ == "infoClan_pb2"
