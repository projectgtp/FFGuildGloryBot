"""Packet builders and parsers for this bot.

Everything comes from files in this folder: ffcore for crypto and the two
start packets. Nothing is loaded from the parent directory, so the folder can be copied anywhere and
still run.
"""

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import config
import ffcore

create_protobuf_packet = ffcore.create_protobuf_packet
decrypt_api = ffcore.decrypt_api
decrypt_packet = ffcore.decrypt_packet
encrypt_api = ffcore.encrypt_api
encrypt_packet = ffcore.encrypt_packet
get_available_room = ffcore.get_available_room
live_client_version = ffcore.live_client_version
live_release_version = ffcore.live_release_version
GenSoloStartPacket = ffcore.GenSoloStartPacket
GenSoloCS43Packet = ffcore.GenSoloCS43Packet
GenSoloStopPacket = ffcore.GenSoloStopPacket
_with_header = ffcore._with_header
_to_room_shape = ffcore._to_room_shape


def put_varint(value):
    out = bytearray()
    value = int(value)
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value & 0x7F)
    return bytes(out)


def read_varint(data, pos):
    value = 0
    shift = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7
        if shift > 63:
            break
    return value, pos


def build_purchase(item_id, quantity=1):
    out = bytearray()
    out += put_varint(0)
    out += put_varint(2)
    out += put_varint(item_id)
    out += put_varint(quantity)
    return bytes(out)


def build_switch_weapon(player_id, unique_id):
    out = bytearray()
    out += put_varint(player_id)
    out += put_varint(unique_id)
    return bytes(out)


def build_start_fire(player_id, weapon_unique, tick, state=1):
    out = bytearray()
    out += put_varint(player_id)
    out += put_varint(weapon_unique)
    out += put_varint(tick)
    out += put_varint(state)
    out += bytes(4)
    return bytes(out)


def build_stop_fire(player_id, weapon_unique, ammo, tick):
    out = bytearray()
    out += put_varint(player_id)
    out += put_varint(weapon_unique)
    out += put_varint(ammo)
    out += put_varint(tick)
    out += bytes(4)
    return bytes(out)


def parse_pickup(body):
    player_id, pos = read_varint(body, 0)
    unique_id, pos = read_varint(body, pos)
    item_id, pos = read_varint(body, pos)
    return player_id, unique_id, item_id


def build_use_skill(player_id, skill_id, tick=0):
    out = bytearray()
    out += put_varint(player_id)
    out += put_varint(skill_id)
    out += put_varint(tick)
    out += bytes(6)
    return bytes(out)


def parse_skill_state(body):
    player_id, pos = read_varint(body, 0)
    skill_id, pos = read_varint(body, pos)
    if pos >= len(body):
        return player_id, skill_id, 0, 0.0
    state = body[pos]
    pos += 1
    ready = 0.0
    while pos < len(body):
        try:
            raw, pos = read_varint(body, pos)
        except Exception:
            break
        if raw == 0:
            continue
        value = struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]
        if 0.0 < value < 100000.0:
            ready = value
        break
    return player_id, skill_id, state, ready


def _text_of(entry):
    """Read a length-delimited field as text.

    The decoder tries to parse every length-delimited chunk as a nested
    message *first* and only falls back to a string when that raises, so a
    ProtoMessage here is not proof the field really was a message. A short
    nickname can parse as one by accident: "Hi" is 0x48 0x69, which reads
    perfectly well as field 9, varint 105. Recovering the payload from the raw
    bytes is the only reading that is right in both cases.

    raw_bytes carries the tag and the length in front of the payload, so both
    varints have to be stepped over rather than decoded as text.
    """
    value = getattr(entry, "value", None)
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")

    raw = getattr(entry, "raw_bytes", None)
    if not isinstance(raw, (bytes, bytearray)):
        return None
    data = bytes(raw)
    pos = 0
    try:
        _, pos = read_varint(data, pos)      # tag
        size, pos = read_varint(data, pos)   # payload length
    except Exception:
        return None
    chunk = data[pos:pos + size]
    if not chunk:
        return None
    return chunk.decode("utf-8", "replace")


def region_idc(region=None):
    """Matchmaking IDC from live GetLoginData. BD listed IDC3/IDC1/IDC2."""
    if region is None:
        region = config.LIVE.get_region()
    table = {"BD": "IDC3", "ME": "IDC2", "SG": "IDC1",
             "IND": "IDC2", "EUROPE": "IDC1", "US": "IDC1"}
    return table.get(str(region).upper(), "IDC3")


def clash_start_packet(key, iv, region=None, idc=None, version=None):
    if region is None:
        region = config.LIVE.get_region()
    if idc is None:
        idc = region_idc(region)
    if version is None:
        version = config.LIVE.client_version
    return GenSoloStartPacket(key, iv,
                              int(getattr(config, "Clash_Mode", 15)),
                              region,
                              version=version,
                              idc=idc)


def lone_wolf_packet(key, iv, region=None, idc=None, version=None):
    if region is None:
        region = config.LIVE.get_region()
    if idc is None:
        idc = region_idc(region)
    if version is None:
        version = config.LIVE.client_version
    return GenSoloCS43Packet(key, iv,
                             int(getattr(config, "LoneWolf_Mode", 43)),
                             region,
                             idc=idc,
                             version=version)


def _shape_text(entry) -> str:
    """Read a length-delimited field as text even when it nested-parsed.

    The decoder tries nested messages first, so a JWT or URL can show up as
    a ProtoMessage. Recover the payload from raw_bytes (tag + length + body)
    rather than trusting the nested shape.
    """
    value = getattr(entry, "value", None)
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    raw = getattr(entry, "raw_bytes", None)
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    data = bytes(raw)
    pos = 0
    try:
        _, pos = read_varint(data, pos)
        size, pos = read_varint(data, pos)
    except Exception:
        return ""
    chunk = data[pos:pos + size]
    if not chunk:
        return ""
    return chunk.decode("utf-8", "replace")


