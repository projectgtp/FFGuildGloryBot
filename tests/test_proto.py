"""Round-trip tests for the reconstructed protobuf modules.

Covers proto/my_message.proto -> my_message_pb2.py and
proto/FYTFF.proto -> FYTFF_pb2.py, both generated with protoc 25.1.

These tests REQUIRE `protobuf` (requirements.txt). There is deliberately
no `pytest.importorskip("google.protobuf")` here: if protobuf is missing
or broken, these tests must FAIL (red CI), not silently skip — a skip
previously hid a missing-protobuf regression as a green run (audit M13).

The captured BR packet lives in tests/br_hex.txt (data only, not code),
extracted byte-identical from the BR_HEX constant that used to live in
ariyan_br_engine.py (1285 bytes, sha256
8e6f8e88e1d5ff60db525b256e3fe0b0e89f34a421462bf853a7aa0366b5347f).
Reading it from a fixture keeps this test independent of that engine
file, which is being quarantined by another workstream. These tests use
dummy values only: no live server, no real accounts, no project engine
code is imported.
"""
import sys
from pathlib import Path

# Hard requirement: fail, don't skip (see module docstring).
import google.protobuf  # noqa: F401

assert google.protobuf.__name__ == "google.protobuf"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _br_hex_bytes():
    """Captured StartMatch packet, from the tests/br_hex.txt fixture."""
    text = (ROOT / "tests" / "br_hex.txt").read_text(encoding="utf-8").strip()
    return bytes.fromhex(text)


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
