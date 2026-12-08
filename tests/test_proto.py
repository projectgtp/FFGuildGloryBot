"""Round-trip tests for the reconstructed protobuf modules.

Covers proto/my_message.proto -> my_message_pb2.py and
proto/FYTFF.proto -> FYTFF_pb2.py, both generated with protoc 25.1.

These tests need `protobuf` installed (requirements.txt). They do NOT
run in the audit VM (protobuf is not installed there and pip is not
run) — CI installs requirements and runs them. They use dummy values
only: no live server, no real accounts, no project engine code is
imported (BR_HEX is read by parsing ariyan_br_engine.py as text with
ast, never by importing it).
"""
import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

protobuf = pytest.importorskip("google.protobuf")


def _br_hex_bytes():
    """Captured StartMatch packet from ariyan_br_engine.py, read as text."""
    tree = ast.parse((ROOT / "ariyan_br_engine.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "BR_HEX"
            and isinstance(node.value, ast.Constant)
        ):
            return bytes.fromhex(node.value.value)
    raise AssertionError("BR_HEX not found in ariyan_br_engine.py")


def test_my_message_roundtrip_dummy():
    import my_message_pb2

    msg = my_message_pb2.MyMessage()
    msg.field22 = b"\x00" * 16
    msg.field23 = b"\x01" * 16
    data = msg.SerializeToString()
    back = my_message_pb2.MyMessage()
    back.ParseFromString(data)
    assert back.field22 == b"\x00" * 16
    assert back.field23 == b"\x01" * 16


def test_fytff_startmatch_dummy():
    import FYTFF_pb2

    proto = FYTFF_pb2.StartMatch()
    proto.field1 = 1
    r1 = proto.main.region_list.add()
    r1.region = "BD"
    r2 = proto.main.region_list.add()
    r2.region = "BD"
    proto.main.client_version.remote_version = "1.130.22"
    data = proto.SerializeToString()
    back = FYTFF_pb2.StartMatch()
    back.ParseFromString(data)
    assert [r.region for r in back.main.region_list] == ["BD", "BD"]
    assert back.main.client_version.remote_version == "1.130.22"


def test_fytff_br_hex_roundtrip_byte_identical():
    """The strong evidence test: the reconstructed schema must
    reproduce the captured BR_HEX packet byte-for-byte, and expose
    the fields the engine touches with the expected values."""
    import FYTFF_pb2

    raw = _br_hex_bytes()
    assert len(raw) == 1285
    proto = FYTFF_pb2.StartMatch()
    proto.ParseFromString(raw)
    assert [r.region for r in proto.main.region_list] == ["IDC1", "IDC2"]
    assert proto.main.client_version.remote_version == "1.130.22"
    assert len(proto.main.field20) == 7
    # Byte-identical round-trip: proves the schema's field numbers and
    # wire types match the captured packet. It does NOT prove the
    # server accepts the packet — only a live test can do that.
    assert proto.SerializeToString() == raw
