"""Round-trip tests for the restored parallel-stack protobuf modules.

Covers proto/ARIYANFF.proto -> ARIYANFF_pb2.py,
proto/thunderFF.proto -> thunderFF_pb2.py and
proto/infoClan.proto -> infoClan_pb2.py, all generated with protoc
25.1 (protobuf 4.25.1 gencode). These modules were missing at audit
time (audit C8) and rebuilt 2026-12-08.

These tests REQUIRE `protobuf` (requirements.txt). There is deliberately
no `pytest.importorskip("google.protobuf")` here: if protobuf is missing
or broken, these tests must FAIL (red CI), not silently skip — a skip
previously hid a missing-protobuf regression as a green run (audit M13).

They also need PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python (the same
variable the live entry points set) when the suite imports
br_engine / web_server / squad_runner, which pull in the old-style
Majorlogin*_pb2 gencode. The modules tested here import fine without
it, but the full suite does not — see tests/test_engine_imports.py.

The ARIYANFF tests use the surviving captured packet BR_HEX from
ariyan_parallel_app.py (699 bytes, sha256
9adb00007922125e... per proto/ARIYANFF.proto). The capture is
truncated: its top-level field 2 declares 1708 bytes but only 694 are
present, so parsing the raw packet MUST fail. The length-repaired
packet (declared lengths rewritten to the bytes actually present)
must parse and re-serialize byte-identically — that proves the
reconstructed schema's field numbers and wire types match the
surviving bytes. It does NOT prove the server accepts the packet —
only a full-length capture plus a live matchmaking attempt can do
that (see proto/ARIYANFF.proto LIMIT note).

All values below are dummy/captured-fixture data only: no live
server, no real accounts.
"""
import sys
from pathlib import Path

import pytest
from google.protobuf.message import DecodeError

# Hard requirement: fail, don't skip (see module docstring).
import google.protobuf  # noqa: F401

assert google.protobuf.__name__ == "google.protobuf"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _varint(n):
    """Encode one unsigned LEB128 varint (test-side encoder)."""
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _br_hex_bytes():
    """The surviving captured ARIYANFF packet, from the live code's
    own constant (ariyan_parallel_app.py BR_HEX)."""
    import ariyan_parallel_app

    return bytes.fromhex(ariyan_parallel_app.BR_HEX)


def _length_repaired_br_hex():
    """Repair BR_HEX's three lying length prefixes so they match the
    bytes actually present (offsets from proto/ARIYANFF.proto):

    - top-level field 2 (bytes 2-4): declared 1708, 694 present.
      After the field-11 splice below the packet is 698 bytes, so
      the main content is 693 bytes.
    - Main field 12 (bytes 61-63, main starts at byte 5): declared
      1597, 635 present; after the splice its content is 634 bytes.
    - ClientVersion field 11 (bytes 691-693): declared 689, only
      5 bytes present ("0362625351"). Its 2-byte length varint is
      replaced by the 1-byte varint for 5, which shortens the packet
      by one byte (699 -> 698) — hence the two lengths above are
      repaired AFTER the splice.
    """
    raw = bytearray(_br_hex_bytes())
    assert len(raw) == 699
    assert raw[0:2] == b"\x08\x01"  # field 1 varint = 1
    assert raw[2] == 0x12          # field 2, LEN tag
    assert raw[61] == 0x62         # Main field 12, LEN tag
    assert raw[691] == 0x5A        # ClientVersion field 11, LEN tag
    assert bytes(raw[694:]) == bytes.fromhex("0362625351")
    # 1. Splice field 11's length: 689 (2-byte varint) -> 5 (1 byte).
    repaired = bytes(raw[:692]) + _varint(5) + bytes(raw[694:])
    assert len(repaired) == 698
    # 2. Repair the two outer lengths to the new present sizes.
    repaired = bytearray(repaired)
    repaired[3:5] = _varint(693)   # top field 2: main content
    repaired[62:64] = _varint(634)  # Main field 12: client_version content
    return bytes(repaired)


def test_ariyanff_raw_packet_is_truncated():
    """The raw 699-byte capture cannot parse: its declared lengths
    exceed the bytes present. The use-site try/except in
    start_game_battle_royale() therefore falls back to sending the
    raw packet unchanged — this test pins that behaviour."""
    import ARIYANFF_pb2

    raw = _br_hex_bytes()
    assert len(raw) == 699
    proto = ARIYANFF_pb2.StartMatch()
    with pytest.raises(DecodeError, match="Truncated message"):
        proto.ParseFromString(raw)


def test_ariyanff_length_repaired_roundtrip_byte_identical():
    """The length-repaired packet parses, exposes the fields the use
    site touches with the values proto/ARIYANFF.proto decodes, and
    re-serializes byte-identically — proving the schema's field
    numbers and wire types match the surviving capture."""
    import ARIYANFF_pb2

    repaired = _length_repaired_br_hex()
    assert len(repaired) == 698
    proto = ARIYANFF_pb2.StartMatch()
    proto.ParseFromString(repaired)
    assert proto.field1 == 1
    assert proto.main.field2 == 15
    assert [(r.idc, r.region) for r in proto.main.region_list] == [
        ("IDC1", "BD"), ("IDC2", "BD"), ("IDC3", "BD"),
    ]
    assert proto.main.field8 == 6
    assert proto.main.field9 == bytes.fromhex("01090a0b1219202729")
    assert proto.main.field11 == 1
    assert proto.main.client_version.field2 == 198
    assert proto.main.client_version.remote_version == "1.132.9"
    assert proto.main.client_version.field9 == 6
    assert proto.main.client_version.field10 == 1
    assert proto.main.client_version.field11 == bytes.fromhex("0362625351")
    assert proto.SerializeToString() == repaired


def test_ariyanff_use_site_region_rewrite():
    """The use-site pattern from start_game_battle_royale():
    parse the (length-repaired) packet, rewrite region_list[0] and
    [1].region to the desired region, re-serialize, re-parse. The IDC
    codes must survive the rewrite (field 3 is `region`, field 1 is
    `idc` — see proto/ARIYANFF.proto REGION note)."""
    import ARIYANFF_pb2

    proto = ARIYANFF_pb2.StartMatch()
    proto.ParseFromString(_length_repaired_br_hex())
    proto.main.region_list[0].region = "IND"
    proto.main.region_list[1].region = "IND"
    proto.main.client_version.remote_version = "1.132.21"
    data = proto.SerializeToString()
    back = ARIYANFF_pb2.StartMatch()
    back.ParseFromString(data)
    assert [(r.idc, r.region) for r in back.main.region_list] == [
        ("IDC1", "IND"), ("IDC2", "IND"), ("IDC3", "BD"),
    ]
    assert back.main.client_version.remote_version == "1.132.21"


def test_thunderff_majorlogin_roundtrip_dummy():
    """MajorLoginRes round-trip over every field the use sites touch
    (ariyan_br_engine.py send_majorlogin / process_account_uid_pass):
    account_id, region, token, url, server_time, aes_ak, iv_i."""
    import thunderFF_pb2

    msg = thunderFF_pb2.MajorLoginRes()
    msg.account_id = 123456789012345
    msg.region = "BD"
    msg.token = "dummy-jwt-token"
    msg.url = "https://dummy.example/clientbp"
    msg.server_time = 1765200000
    msg.aes_ak = bytes(range(16))
    msg.iv_i = bytes(range(16, 32))
    data = msg.SerializeToString()
    back = thunderFF_pb2.MajorLoginRes()
    back.ParseFromString(data)
    assert back.account_id == 123456789012345
    assert back.region == "BD"
    assert back.token == "dummy-jwt-token"
    assert back.url == "https://dummy.example/clientbp"
    assert back.server_time == 1765200000
    assert back.aes_ak == bytes(range(16))
    assert back.iv_i == bytes(range(16, 32))


def test_thunderff_getlogindata_roundtrip_dummy():
    """GetLoginDataRes round-trip over nickname / functional_addrs /
    informational_addrs (ariyan_br_engine.py send_getlogin)."""
    import thunderFF_pb2

    msg = thunderFF_pb2.GetLoginDataRes()
    msg.nickname = "DUMMY_PLAYER"
    msg.functional_addrs = "1.2.3.4:1234,5.6.7.8:5678"
    msg.informational_addrs = "9.10.11.12:9012"
    data = msg.SerializeToString()
    back = thunderFF_pb2.GetLoginDataRes()
    back.ParseFromString(data)
    assert back.nickname == "DUMMY_PLAYER"
    assert back.functional_addrs == "1.2.3.4:1234,5.6.7.8:5678"
    assert back.informational_addrs == "9.10.11.12:9012"


def test_infoclan_guildreq_roundtrip_dummy():
    """GuildReq round-trip: guildId + garena (the request body
    fetch_clan_info_live() POSTs to /GetClanMainPageInfo)."""
    import infoClan_pb2

    req = infoClan_pb2.GuildReq()
    req.guildId = 9876543210
    req.garena = 1
    data = req.SerializeToString()
    back = infoClan_pb2.GuildReq()
    back.ParseFromString(data)
    assert back.guildId == 9876543210
    assert back.garena == 1


def test_infoclan_guildinfo_response_roundtrip_dummy():
    """GuildInfoResponse round-trip over every field the use site
    reads: guildInfo (all 12 fields), nextRewardAt, members."""
    import infoClan_pb2

    resp = infoClan_pb2.GuildInfoResponse()
    resp.guildInfo.clanId = 9876543210
    resp.guildInfo.clanName = "DUMMY CLAN"
    resp.guildInfo.captainUid = 123456789
    resp.guildInfo.clanLevel = 7
    resp.guildInfo.capacity = 50
    resp.guildInfo.memberNum = 42
    resp.guildInfo.slogan = "dummy slogan"
    resp.guildInfo.description = "dummy description"
    resp.guildInfo.region = "BD"
    resp.guildInfo.honorPoints = 123456
    resp.guildInfo.totalActivity = 987654
    resp.guildInfo.weeklyActivity = 1111
    resp.nextRewardAt = 1765200000
    m1 = resp.members.add()
    m1.basicInfo.uid = 111111
    m1.weeklyActivity = 500
    m1.contribution = 250
    m2 = resp.members.add()
    m2.basicInfo.uid = 222222
    m2.weeklyActivity = 0  # use site falls back to contribution
    m2.contribution = 750
    data = resp.SerializeToString()
    back = infoClan_pb2.GuildInfoResponse()
    back.ParseFromString(data)
    assert back.guildInfo.clanId == 9876543210
    assert back.guildInfo.clanName == "DUMMY CLAN"
    assert back.guildInfo.captainUid == 123456789
    assert back.guildInfo.clanLevel == 7
    assert back.guildInfo.capacity == 50
    assert back.guildInfo.memberNum == 42
    assert back.guildInfo.slogan == "dummy slogan"
    assert back.guildInfo.description == "dummy description"
    assert back.guildInfo.region == "BD"
    assert back.guildInfo.honorPoints == 123456
    assert back.guildInfo.totalActivity == 987654
    assert back.guildInfo.weeklyActivity == 1111
    assert back.nextRewardAt == 1765200000
    assert len(back.members) == 2
    assert back.members[0].basicInfo.uid == 111111
    assert back.members[0].weeklyActivity == 500
    assert back.members[0].contribution == 250
    assert back.members[1].basicInfo.uid == 222222
    assert back.members[1].weeklyActivity == 0
    assert back.members[1].contribution == 750
