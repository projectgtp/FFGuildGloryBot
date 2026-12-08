"""Unit tests for game.py's S2C decoders and C2S builders.

Packets are built synthetically with the project's OWN encoders
(game._put_varint / game._put_zigvarint) following the layouts each
function documents (sibling-proven against real captures, see
game.py). No live server, no real accounts, no network — these tests
prove the decoders and builders agree with each other and with the
documented wire layouts, not that the server accepts the bytes.

Dummy values only.
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import game  # noqa: E402


def _zig(n):
    out = bytearray()
    game._put_zigvarint(out, n)
    return bytes(out)


def _var(n):
    out = bytearray()
    game._put_varint(out, n)
    return bytes(out)


def _float_bits(f):
    """Encode a float32 as the varint game._read_float_bits expects."""
    bits = struct.unpack("<I", struct.pack("<f", f))[0]
    return _var(bits)


# ----------------------------------------------------------------------
# parse_udp_mask
# ----------------------------------------------------------------------

def test_parse_udp_mask_valid_string():
    assert game.parse_udp_mask("01234") == [0, 1, 2, 3, 4]
    assert game.parse_udp_mask("40213") == [4, 0, 2, 1, 3]


def test_parse_udp_mask_int_and_list():
    assert game.parse_udp_mask(12340) == [1, 2, 3, 4, 0]
    assert game.parse_udp_mask([3, 1, 4, 0, 2]) == [3, 1, 4, 0, 2]


def test_parse_udp_mask_invalid_falls_back():
    # Not a 5-digit permutation of 0..4 -> default layout.
    assert game.parse_udp_mask("0123") == [0, 1, 2, 3, 4]
    assert game.parse_udp_mask("01224") == [0, 1, 2, 3, 4]
    assert game.parse_udp_mask("") == [0, 1, 2, 3, 4]
    assert game.parse_udp_mask(None) == [0, 1, 2, 3, 4]


# ----------------------------------------------------------------------
# parse_player_join (Cmd 101)
# ----------------------------------------------------------------------

def _build_player_join(user_id, samo_id, player_id, name):
    name_b = name.encode("utf-8")
    return (
        _var(user_id) + _var(samo_id) + _var(player_id)
        + _zig(len(name_b)) + name_b
    )


def test_parse_player_join_roundtrip():
    body = _build_player_join(123456789, 7, 0x01000007, "DUMMY")
    assert game.parse_player_join(body) == (123456789, 0x01000007, "DUMMY")


def test_parse_player_join_short_body_is_none():
    assert game.parse_player_join(b"") is None
    assert game.parse_player_join(b"\x01\x02") is None
    assert game.parse_player_join(None) is None


# ----------------------------------------------------------------------
# decode_safezone (Cmd 117)
# ----------------------------------------------------------------------

def _build_safezone(stage=2, outer_center=(100, -200), outer_radius=5000,
                    inner_center=(120, -180), inner_radius=3000,
                    time_span_type=1, start_time=1000, end_time=2000,
                    quick_preshrink=0, random_inner=1, minimap_scale=1.5):
    out = bytearray([stage])
    for v in outer_center:
        out += _zig(v)
    out += _var(outer_radius)
    for v in inner_center:
        out += _zig(v)
    out += _var(inner_radius)
    out.append(time_span_type)
    out += _var(start_time)
    out += _var(end_time)
    out.append(quick_preshrink)
    out.append(random_inner)
    out += _float_bits(minimap_scale)
    return bytes(out)


def test_decode_safezone_roundtrip():
    z = game.decode_safezone(_build_safezone())
    assert z["stage"] == 2
    assert z["outer_center"] == (100, -200)
    assert z["outer_radius"] == 5000
    assert z["inner_center"] == (120, -180)
    assert z["inner_radius"] == 3000
    assert z["time_span_type"] == 1
    assert z["start_time"] == 1000
    assert z["end_time"] == 2000
    assert z["quick_preshrink"] == 0
    assert z["random_inner"] == 1
    assert z["minimap_scale"] == struct.unpack("<f", struct.pack("<f", 1.5))[0]


def test_decode_safezone_short_body_is_empty():
    assert game.decode_safezone(b"") == {}
    assert game.decode_safezone(None) == {}
    assert game.decode_safezone(b"\x02\x01") == {}


# ----------------------------------------------------------------------
# decode_players_v2 (Cmd 2012)
# ----------------------------------------------------------------------

def _build_player_record(short_id, pos, vel, yrot=10, aim_y=20, aim_xz=30,
                         physx_state=1, physx_pose=2, platform=3, custom=4):
    out = bytearray([short_id])
    for v in pos:
        out += _zig(v)
    for v in vel:
        out += _zig(v)
    out += bytes([yrot, aim_y, aim_xz, physx_state, physx_pose])
    out += _var(platform)
    out.append(custom)
    return bytes(out)


def test_decode_players_v2_roundtrip_two_players():
    body = (
        b"\x00\x02"  # 2-byte header (skipped by the decoder)
        + _build_player_record(7, (1000, 50, -2000), (10, 0, -5))
        + _build_player_record(9, (-300, 0, 400), (0, 0, 0),
                               yrot=200, physx_pose=5, platform=1, custom=9)
    )
    players = game.decode_players_v2(body)
    assert set(players) == {7, 9}
    assert players[7]["pos"] == (1000, 50, -2000)
    assert players[7]["vel"] == (10, 0, -5)
    assert players[7]["yrot"] == 10
    assert players[7]["physx_pose"] == 2
    assert players[7]["platform"] == 3
    assert players[9]["pos"] == (-300, 0, 400)
    assert players[9]["yrot"] == 200
    assert players[9]["physx_pose"] == 5
    assert players[9]["custom"] == 9


def test_decode_players_v2_stops_on_bad_short_id():
    # A record with short id 0 (outside 1..64) ends decoding; the
    # valid record before it is kept, anything after it is dropped.
    body = (
        b"\x00\x02"
        + _build_player_record(7, (100, 0, 100), (0, 0, 0))
        + _build_player_record(0, (100, 0, 100), (0, 0, 0))
        + _build_player_record(9, (200, 0, 200), (0, 0, 0))
    )
    players = game.decode_players_v2(body)
    assert set(players) == {7}


def test_decode_players_v2_short_body_is_empty():
    assert game.decode_players_v2(b"") == {}
    assert game.decode_players_v2(b"\x00\x02") == {}
    assert game.decode_players_v2(None) == {}


# ----------------------------------------------------------------------
# decode_quick_chat (Cmd 551)
# ----------------------------------------------------------------------

def test_decode_quick_chat_roundtrip():
    # SenderID 0x02000007: short id 7, team 2 (ff_udp capture case).
    body = _var(42) + _var(3) + _var(0x02000007)
    assert game.decode_quick_chat(body) == (42, 7, 0x02000007, 2)


def test_decode_quick_chat_short_body_is_none():
    assert game.decode_quick_chat(b"") is None
    assert game.decode_quick_chat(b"\x01\x02") is None
    assert game.decode_quick_chat(None) is None


# ----------------------------------------------------------------------
# parse_pickup (Cmd 111) / parse_skill_state (Cmd 250)
# ----------------------------------------------------------------------

def test_parse_pickup_roundtrip():
    body = _var(0x01000007) + _var(999) + _var(12345)
    assert game.parse_pickup(body) == (0x01000007, 999, 12345)


def test_parse_pickup_short_body_is_zeros():
    assert game.parse_pickup(b"") == (0, 0, 0)
    assert game.parse_pickup(b"\x01") == (0, 0, 0)


def test_parse_skill_state_roundtrip():
    # pid, skill, state byte, then one trailing varint whose low 32
    # bits reinterpret as float32 ready-time in (0, 100000).
    ready = 1234.5
    bits = struct.unpack("<I", struct.pack("<f", ready))[0]
    body = _var(0x01000007) + _var(88) + bytes([2]) + _var(bits)
    pid, skill, state, got_ready = game.parse_skill_state(body)
    assert pid == 0x01000007
    assert skill == 88
    assert state == 2
    assert got_ready == ready


def test_parse_skill_state_short_body_is_zeros():
    assert game.parse_skill_state(b"") == (0, 0, 0, 0.0)


# ----------------------------------------------------------------------
# parse_gri_block / get_match_phase (Cmd 1901)
# ----------------------------------------------------------------------

def _build_gri_block(fields):
    payload = bytearray()
    for fid, value in fields:
        payload.append(fid)
        payload += _var(value)
    return struct.pack("<H", len(payload)) + bytes(payload)


def test_parse_gri_block_roundtrip():
    body = _build_gri_block([(2, 3), (3, 0x1234)])
    assert game.parse_gri_block(body) == {2: 3, 3: 0x1234}


def test_get_match_phase_roundtrip():
    # field 3 packs start<<32 | phase<<16 | end; field 2 is the round.
    packed = (1000 << 32) | (5 << 16) | 2000
    body = _build_gri_block([(2, 3), (3, packed)])
    assert game.get_match_phase(body) == (5, 3, 1000, 2000)


def test_get_match_phase_small_value_is_none():
    # Values below 0x10000 are plain small fields, not a packed phase.
    body = _build_gri_block([(3, 11)])
    assert game.get_match_phase(body) is None
    assert game.get_match_phase(_build_gri_block([(2, 1)])) is None


# ----------------------------------------------------------------------
# C2S builders — decode the built body back with the project's own
# varint reader and check every field plus the trailing zero bytes.
# ----------------------------------------------------------------------

def _read_all_varints(body):
    vals, p = [], 0
    while p < len(body) and body[p] != 0:
        v, p = game._rd_varint(body, p)
        vals.append(v)
    return vals, p


def test_build_start_rescue_body_roundtrip():
    body = game.build_start_rescue_body(0x01000007, 1765200000123)
    vals, _ = _read_all_varints(body)
    assert vals == [0x01000007, 1765200000123]


def test_build_stop_rescue_body_roundtrip():
    body = game.build_stop_rescue_body(0x01000007)
    vals, _ = _read_all_varints(body)
    assert vals == [0x01000007]


def test_build_switch_weapon_roundtrip():
    body = game.build_switch_weapon(0x01000007, 4242)
    vals, _ = _read_all_varints(body)
    assert vals == [0x01000007, 4242]


def test_build_start_fire_roundtrip():
    body = game.build_start_fire(0x01000007, 4242, 987654, state=1)
    vals, p = _read_all_varints(body)
    assert vals == [0x01000007, 4242, 987654, 1]
    assert body[p:] == bytes(4)  # trailing 4 zero bytes (sibling layout)


def test_build_stop_fire_roundtrip():
    body = game.build_stop_fire(0x01000007, 4242, 30, 987660)
    vals, p = _read_all_varints(body)
    assert vals == [0x01000007, 4242, 30, 987660]
    assert body[p:] == bytes(4)


def test_build_use_skill_roundtrip():
    body = game.build_use_skill(0x01000007, 88, 1765200000123)
    vals, p = _read_all_varints(body)
    assert vals == [0x01000007, 88, 1765200000123]
    assert body[p:] == bytes(6)  # trailing 6 zero bytes (sibling layout)
