# -*- coding: utf-8 -*-
"""Reconstructed ``game`` module for the GOJO v8 Ariyan parallel BR engine.

Rebuilt 2026-12-08. The original ``game.py`` was never shipped; this file
was reconstructed from the ~56 ``game.`` call sites in
``ariyan_br_engine.py`` plus the equivalent helpers that already exist
inside this project (``br_engine.py`` / ``br_shared.py`` and the
``homer_player/`` UDP code — ``ff_udp.py``, ``ff_match.py``, ``tools.py``,
``toolsudp.py``, ``config.py``, ``match_api.py``). No protocol logic was
taken from outside sources and no wire format was invented from scratch:
every function below names its in-project source in its docstring.

Provenance key used throughout this file:

* PROVEN (call site) — the shape is forced by how ``ariyan_br_engine.py``
  uses the value (e.g. unpack arity, dict keys read, comparisons made).
* PROVEN (sibling) — the same-named helper exists in a sibling module in
  this project and this implementation follows it; the sibling documents
  the format as capture-derived. The value is proven *inside this
  codebase*, not against a live server.
* INFERRED — no sibling or call site pins the value down; the choice is
  the most consistent one available and is marked UNVERIFIED.
* UNVERIFIED — anything that only a live match can prove (server
  acceptance of a built packet, exact wire bytes of a guessed layout).
  A live run must still prove every UNVERIFIED item listed in
  ``UNVERIFIED_ITEMS`` at the bottom of this module.

Deliberate defensive deviations from the siblings (the call sites in
``ariyan_br_engine.py`` do not null-check these results, so returning
an empty value is safer than raising):

* ``decode_safezone`` returns ``{}`` on short/malformed input instead of
  raising ``IndexError`` like ``ff_udp.decode_safezone`` does.
  (``ariyan_br_engine.py`` calls ``zone.get(...)`` with no ``None`` check.)
* ``parse_pickup`` / ``parse_skill_state`` return zero tuples on short
  input instead of raising like ``tools.parse_pickup`` does.

Everything in this module is import-safe with no live credentials: the
only network use is ``claim_in_background`` (end-of-match lobby calls),
which is never triggered by importing this module.
"""

import struct
import threading

try:
    import requests
except Exception:  # pragma: no cover - requests is a project requirement
    requests = None

try:
    import gojo_endpoints as _endpoints
    _DEFAULT_BASE_URL = _endpoints.CLIENTBP_BASE
except Exception:  # pragma: no cover - gojo_endpoints is a project module
    _DEFAULT_BASE_URL = "https://clientbp.ppmainecoonghj.com"

__all__ = [
    # Command ids
    "CMD_PLAYER_JOIN", "CMD_MATCH_END", "CMD_DEAD", "CMD_SAFE_ZONE",
    "CMD_KNOCK_DOWN", "CMD_KNOCK_REVIVE", "CMD_START_RESCUE",
    "CMD_STOP_RESCUE", "CMD_PENDING_REVIVE", "CMD_REVIVE",
    "CMD_SHOW_MATCH_RESULT", "CMD_QUICK_CHAT", "CMD_GRI_SYNC",
    "CMD_SERVER_TIME", "CMD_MY_STATE", "CMD_OTHER_STATES",
    "CMD_PICKUP", "CMD_CHANGE_INVENTORY", "CMD_START_FIRE",
    "CMD_STOP_FIRE", "CMD_USE_SKILL", "CMD_SKILL_STATE",
    # Numeric constants
    "CLIP_SIZE", "WEAPON_ITEM_MAX", "ZONE_RADIUS_SCALE",
    "ZONE_DANGER_FRACTION", "REVIVE_RANGE", "REVIVE_TIMEOUT",
    "REVIVE_RETRY", "POSE_KNOCKDOWN", "FOLLOW_TRIGGERS",
    # Parsers / builders
    "parse_udp_mask", "parse_player_join", "parse_gri_block",
    "get_match_phase", "decode_safezone", "decode_players_v2",
    "decode_quick_chat", "parse_pickup", "parse_skill_state",
    "build_start_rescue_body", "build_stop_rescue_body",
    "build_switch_weapon", "build_start_fire", "build_stop_fire",
    "build_use_skill",
    # Live state / config / claim
    "Live", "LIVE", "config", "set_base_url", "claim_in_background",
    "claim_match_rewards", "BASE_URL", "UNVERIFIED_ITEMS",
]

# =======================================================================
# Command ids
# =======================================================================
# PROVEN (sibling + in-project table): every value below appears with the
# same name in homer_player/ff_match.py and/or homer_player/toolsudp.py,
# and (except 142/143) in message_ids.py MESSAGE_ID_TO_NAME, e.g.
# 104 RUDP_START_FIRE, 105 RUDP_STOP_FIRE, 108
# RUDP_CHANGE_INVENTORY_ON_HAND, 111 RUDP_PICKUP_INVENTORY,
# 139 RUDP_KNOCK_DOWN, 140 RUDP_KNOCK_REVIVE, 250
# RUDP_SYNC_ACTIVE_SKILL_STATE, 256
# RUDP_PLAYER_Notify_Enter_PENDING_REVIVE, 393 RUDP_NOTIFYREVIVE,
# 407 RUDP_SHOW_MATCH_RESULT. 248 is RUDP_USE_ACTIVE_SKILL in the same
# table and CMD_USE_ACTIVE_SKILL in br_engine.py / homer_source.py.
# 142/143 (START/STOP_RESCUE) are NOT in message_ids.py; they are taken
# from ff_match.py, which sends build_start_rescue_body under
# CMD_START_RESCUE and routes the S2C reply through on_rescue_started —
# the same bidirectional use ariyan_br_engine.py makes of them.
CMD_PLAYER_JOIN = 101
CMD_MATCH_END = 103
CMD_DEAD = 107
CMD_SAFE_ZONE = 117
CMD_KNOCK_DOWN = 139
CMD_KNOCK_REVIVE = 140
CMD_START_RESCUE = 142
CMD_STOP_RESCUE = 143
CMD_PENDING_REVIVE = 256
CMD_REVIVE = 393
CMD_SHOW_MATCH_RESULT = 407
CMD_QUICK_CHAT = 551
CMD_GRI_SYNC = 1901
CMD_SERVER_TIME = 2000
CMD_MY_STATE = 2001
CMD_OTHER_STATES = 2012
CMD_PICKUP = 111
CMD_CHANGE_INVENTORY = 108
CMD_START_FIRE = 104
CMD_STOP_FIRE = 105
CMD_USE_SKILL = 248
CMD_SKILL_STATE = 250

# =======================================================================
# Numeric constants
# =======================================================================
# PROVEN (sibling): each value is copied from the same-named constant in
# homer_player/toolsudp.py (CLIP_SIZE, WEAPON_ITEM_MAX), homer_player/
# ff_match.py (POSE_KNOCKDOWN, REVIVE_*, ZONE_*, FOLLOW_TRIGGERS) or
# homer_player/skilluse.py (ZONE_RADIUS_SCALE). The call sites constrain
# them only loosely (see comments), so the sibling values are what make
# them concrete; a live match is still the only proof they are right.
CLIP_SIZE = 30            # toolsudp.py; ariyan resets ammo to this on reload
WEAPON_ITEM_MAX = 200     # toolsudp.py; item_id <= this counts as a weapon
ZONE_RADIUS_SCALE = 1000.0  # skilluse.py / ff_match.py; zone radii are in km-ish units
ZONE_DANGER_FRACTION = 0.75  # ff_match.py; outside-zone test uses radius * this
REVIVE_RANGE = 3000.0     # ff_match.py; nearest-downed search starts at this
REVIVE_TIMEOUT = 12.0     # ff_match.py; give up a rescue after this many seconds
REVIVE_RETRY = 1.5        # ff_match.py; re-send START_RESCUE at most this often
POSE_KNOCKDOWN = 8        # ff_match.py; physx_pose value of a downed player
FOLLOW_TRIGGERS = (1, 2)  # ff_match.py / br_shared.CHAT_FOLLOW_TRIGGERS; 1=follow me, 2=help me

# =======================================================================
# Varint helpers (shared by every parser/builder below)
# =======================================================================
# PROVEN (sibling): identical to br_engine._rd_varint / _pzag /
# _pput_varint / _pput_zig and ff_udp._rd_varint / _zag / _put_varint.


def _rd_varint(b, p):
    """Read one unsigned LEB128 varint at offset ``p``; return (value, next_p)."""
    v = i = 0
    while True:
        c = b[p + i]
        v |= (c & 0x7F) << (7 * i)
        i += 1
        if not c & 0x80:
            return v, p + i


def _zag(v):
    """Zigzag-decode an unsigned varint into a signed integer."""
    return (v >> 1) ^ -(v & 1)


def _put_varint(out, v):
    v = int(v)
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v & 0x7F)


def _put_zigvarint(out, v):
    z = (int(v) << 1) ^ (int(v) >> 63)
    _put_varint(out, z & 0xFFFFFFFFFFFFFFFF)


def _read_float_bits(b, p):
    """Read a varint, reinterpret its low 32 bits as a little-endian float."""
    bits, p = _rd_varint(b, p)
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0], p


# =======================================================================
# UDP header-layout mask
# =======================================================================

def parse_udp_mask(mask):
    """Parse a 5-digit UDP header-layout mask into a list of field codes.

    PROVEN (call site): ``ariyan_br_engine.layouts_from_mask`` does
    ``ru = parse_udp_mask(mask)`` then ``nr = [c for c in ru if c != 2]``,
    so the return value must be an iterable of ints containing 0..4.
    PROVEN (sibling): br_engine.layouts_from_mask accepts str/int, falls
    back to ``[0, 1, 2, 3, 4]`` when the digits are not a permutation of
    0..4; ff_udp.parse_udp_mask does the same validation on a 5-char
    string. This implementation accepts str, int, bytes or a list, so a
    mask arriving as an int (as ``match_code`` does in
    ``build_match_startup_packets``) is handled.
    """
    try:
        if isinstance(mask, (bytes, bytearray)):
            s = bytes(mask).decode("ascii", "replace").strip()
        else:
            s = str(mask).strip()
        order = [int(c) for c in s if c.isdigit()]
        # A bare int mask such as 1234 has no leading zero; only accept a
        # full 5-digit permutation, otherwise fall back to the default.
        if len(order) == 5 and sorted(order) == [0, 1, 2, 3, 4]:
            return order
    except (ValueError, TypeError):
        pass
    if isinstance(mask, (list, tuple)):
        try:
            order = [int(c) for c in mask]
            if sorted(order) == [0, 1, 2, 3, 4]:
                return order
        except (ValueError, TypeError):
            pass
    return [0, 1, 2, 3, 4]


# =======================================================================
# S2C parsers
# =======================================================================

def parse_player_join(body):
    """Decode a Cmd 101 (S2C PlayerJoin) body -> (user_id, full_player_id, name).

    PROVEN (call site): ariyan unpacks ``uid, full_id, name = info`` and
    keys the roster by ``full_id & 0xFF``. PROVEN (sibling): identical
    layout to ff_udp.parse_player_join — varint user_id, varint (unused
    samo id), varint player_id, varint zigzag name-length, UTF-8 name.
    Returns None when the body is too short to read.
    """
    if body is None or len(body) < 4:
        return None
    try:
        p = 0
        user_id, p = _rd_varint(body, p)
        _samo_id, p = _rd_varint(body, p)
        player_id, p = _rd_varint(body, p)
        raw_len, p = _rd_varint(body, p)
        n = _zag(raw_len)
        name = body[p:p + n].decode("utf-8", "replace")
    except (IndexError, ValueError):
        return None
    return user_id, player_id, name


def parse_gri_block(body):
    """Parse a GRI data block: u16 little-endian length, then runs of
    ``u8 field_id + varint value``. Returns ``{field_id: value}``.

    PROVEN (sibling): ff_udp.parse_gri_block, documented there as
    "confirmed against a full Clash Squad capture" (the earlier
    type-byte-before-each-field reading produced nonsense field ids).
    """
    if body is None or len(body) < 2:
        return {}
    try:
        block_len = struct.unpack_from("<H", body, 0)[0]
    except struct.error:
        return {}
    p = 2
    end = min(2 + block_len, len(body))
    fields = {}
    while p < end:
        field_id = body[p]
        p += 1
        if p >= end:
            break
        try:
            value, p = _rd_varint(body, p)
        except (IndexError, ValueError):
            break
        fields[field_id] = value
    return fields


# GRI field ids, read off the capture (ff_udp.py).
GRI_FIELD_ROUND = 2   # 1, 2, 3 ... as the rounds go by
GRI_FIELD_PHASE = 3   # start<<32 | phase<<16 | end


def get_match_phase(body):
    """Return ``(phase, round_no, start, end)`` from a Cmd 1901 packet.

    PROVEN (call site): ariyan uses only ``parsed[0]`` as the phase, and
    guards with ``if parsed:``. PROVEN (sibling): ff_udp.get_match_phase —
    field 3 packs start<<32 | phase<<16 | end; values below 0x10000 are
    plain small fields, not a packed phase (the first GRI of a match
    carries field 3 = 11 in a capture), so they return None. Returns None
    when the packet carries no phase; most GRI packets only update a
    counter, which is normal.
    """
    fields = parse_gri_block(body)
    if GRI_FIELD_PHASE not in fields:
        return None
    value = fields[GRI_FIELD_PHASE]
    if value < 0x10000:
        return None
    phase = (value >> 16) & 0xFFFF
    start = (value >> 32) & 0xFFFFFFFF
    end = value & 0xFFFF
    return phase, fields.get(GRI_FIELD_ROUND), start, end


def _read_vec2pos(b, p):
    x, p = _rd_varint(b, p)
    z, p = _rd_varint(b, p)
    return (_zag(x), _zag(z)), p


def decode_safezone(body):
    """Decode a Cmd 117 safe-zone body into a dict.

    PROVEN (call site): ariyan reads ``inner_radius``, ``inner_center``,
    ``outer_center`` and ``outer_radius``; centers are used as
    ``(x, z)`` 2-tuples (``zone_center[0]`` / ``zone_center[-1]``).
    PROVEN (sibling): ff_udp.decode_safezone field order — stage byte,
    outer center (zigzag varint x/z), outer radius varint, inner center,
    inner radius, time-span-type byte, start/end varints, quick-preshrink
    byte, random-inner byte, minimap scale (varint bits as float32).
    Deviates from ff_udp only in returning ``{}`` instead of raising on
    short input (see module docstring).
    """
    if body is None or len(body) < 1:
        return {}
    try:
        p = 0
        stage = body[p]
        p += 1
        outer_center, p = _read_vec2pos(body, p)
        outer_radius, p = _rd_varint(body, p)
        inner_center, p = _read_vec2pos(body, p)
        inner_radius, p = _rd_varint(body, p)
        time_span_type = body[p]
        p += 1
        start_time, p = _rd_varint(body, p)
        end_time, p = _rd_varint(body, p)
        quick_preshrink = body[p]
        p += 1
        random_inner = body[p]
        p += 1
        minimap_scale, p = _read_float_bits(body, p)
    except (IndexError, ValueError, struct.error):
        return {}
    return {
        "stage": stage,
        "outer_center": outer_center, "outer_radius": outer_radius,
        "inner_center": inner_center, "inner_radius": inner_radius,
        "time_span_type": time_span_type,
        "start_time": start_time, "end_time": end_time,
        "quick_preshrink": quick_preshrink, "random_inner": random_inner,
        "minimap_scale": minimap_scale,
    }


def decode_players_v2(body):
    """Decode a Cmd 2012 body -> ``{short_id: {...}}``.

    PROVEN (call site): ariyan reads ``info["pos"]`` and
    ``info.get("physx_pose")`` per player. PROVEN (sibling):
    ff_udp.decode_players_v2, documented there as confirmed by decoding
    real captures: after a 2-byte header the body is a run of
    variable-length records — short id byte, 3 zigzag-varint position,
    3 zigzag-varint velocity, y-rot / aim-y / aim-xz / physx-state /
    physx-pose bytes, platform varint, custom byte. A record decoding to
    a short id outside 1..64 or a position beyond +/-4,000,000 means
    alignment was lost, so decoding stops instead of poisoning the
    roster. Note br_engine._decode_other_states reads the same 2-byte
    header as a big-endian player count and then walks exactly that many
    records — the two readings agree on the header size and the record
    layout; this one follows ff_udp because it is the capture-validated
    variant and the one ff_match.py (ariyan's structural twin) uses.
    """
    players = {}
    if body is None or len(body) < 4:
        return players
    p = 2  # skip 2-byte header
    while p < len(body) - 1:
        try:
            short_id = body[p]
            p += 1
            x, p = _rd_varint(body, p)
            y, p = _rd_varint(body, p)
            z, p = _rd_varint(body, p)
            vx, p = _rd_varint(body, p)
            vy, p = _rd_varint(body, p)
            vz, p = _rd_varint(body, p)
            yrot = body[p]
            p += 1
            aim_y = body[p]
            p += 1
            aim_xz = body[p]
            p += 1
            physx_state = body[p]
            p += 1
            physx_pose = body[p]
            p += 1
            platform, p = _rd_varint(body, p)
            custom = body[p]
            p += 1
        except (IndexError, ValueError):
            break
        pos = (_zag(x), _zag(y), _zag(z))
        if not (1 <= short_id <= 64) or any(abs(v) > 4000000 for v in pos):
            break
        players[short_id] = {
            "pos": pos,
            "vel": (_zag(vx), _zag(vy), _zag(vz)),
            "yrot": yrot, "aim_y": aim_y, "aim_xz": aim_xz,
            "physx_state": physx_state, "physx_pose": physx_pose,
            "platform": platform, "custom": custom,
        }
    return players


def decode_quick_chat(body):
    """Decode a Cmd 551 body -> ``(chat_id, short_id, sender_raw, team_id)``.

    PROVEN (call site): ariyan unpacks exactly four values —
    ``chat_id, short_id, _raw, _team = parsed`` — and tests
    ``chat_id in FOLLOW_TRIGGERS``. PROVEN (sibling):
    ff_udp.decode_quick_chat: varint chat id, varint item id, varint
    sender. SenderID is a packed PlayerID; the low byte is the short id
    and the high byte is the team (confirmed in ff_udp on a real capture
    where SenderID 0x02000007 resolved to short id 7, present in the
    matching Cmd 2012 list). Returns None when the body is too short.
    """
    if body is None or len(body) < 3:
        return None
    try:
        p = 0
        chat_id, p = _rd_varint(body, p)
        _item_id, p = _rd_varint(body, p)
        sender, p = _rd_varint(body, p)
    except (IndexError, ValueError):
        return None
    return chat_id, sender & 0xFF, sender, (sender >> 24) & 0xFF


def parse_pickup(body):
    """Decode a Cmd 111 body -> ``(player_id, unique_id, item_id)``.

    PROVEN (call site): ariyan unpacks three values and tests
    ``item_id <= WEAPON_ITEM_MAX``. PROVEN (sibling): tools.parse_pickup
    reads three varints in that order. Deviates from tools.py only in
    returning ``(0, 0, 0)`` instead of raising on short input (see
    module docstring).
    """
    try:
        player_id, pos = _rd_varint(body, 0)
        unique_id, pos = _rd_varint(body, pos)
        item_id, pos = _rd_varint(body, pos)
    except (IndexError, ValueError, TypeError):
        return 0, 0, 0
    return player_id, unique_id, item_id


def parse_skill_state(body):
    """Decode a Cmd 250 body -> ``(player_id, skill_id, state, ready)``.

    PROVEN (call site): ariyan unpacks four values, stores ``skill_id``
    via ``LIVE.set_skill`` when truthy, and stores ``ready`` as
    ``skill_ready`` when ``ready > 0.0`` (it is later compared against
    ``server_time_ms() / 1000.0``, i.e. seconds). PROVEN (sibling):
    tools.parse_skill_state — varint player id, varint skill id, one
    state byte, then trailing varints scanned for the first value whose
    low 32 bits reinterpret as a float32 in (0, 100000); that is the
    ready time. Deviates from tools.py only in returning
    ``(0, 0, 0, 0.0)`` instead of raising on short input.
    UNVERIFIED: whether ``ready`` is an absolute server-time-in-seconds
    or a countdown is not pinned by any call site; tools.py's reading
    (absolute float seconds) is what ariyan's comparison assumes.
    """
    try:
        player_id, pos = _rd_varint(body, 0)
        skill_id, pos = _rd_varint(body, pos)
        if pos >= len(body):
            return player_id, skill_id, 0, 0.0
        state = body[pos]
        pos += 1
        ready = 0.0
        while pos < len(body):
            try:
                raw, pos = _rd_varint(body, pos)
            except (IndexError, ValueError):
                break
            if raw == 0:
                continue
            value = struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]
            if 0.0 < value < 100000.0:
                ready = value
            break
        return player_id, skill_id, state, ready
    except (IndexError, ValueError, TypeError, struct.error):
        return 0, 0, 0, 0.0


# =======================================================================
# C2S builders
# =======================================================================

def build_start_rescue_body(target_player_id, server_time):
    """Build a C2S StartRescue body: varint target, varint server time.

    PROVEN (call site): ariyan sends it under CMD_START_RESCUE with
    ``(full_id, state.server_time_ms())``. PROVEN (sibling):
    ff_udp.build_start_rescue_body — ``C2S_RUDP_StartRescure_Req
    { UInt32 TargetPlayerID, UInt64 StartRescureTime }``; the target is
    the FULL PlayerID (0x0100000N form), not the short id.
    """
    body = bytearray()
    _put_varint(body, int(target_player_id))
    _put_varint(body, int(server_time))
    return bytes(body)


def build_stop_rescue_body(target_player_id):
    """Build a C2S StopRescue body: varint target.

    PROVEN (sibling): ff_udp.build_stop_rescue_body. Not called by
    ariyan_br_engine.py (it only receives CMD_STOP_RESCUE); included as
    the natural pair of build_start_rescue_body.
    """
    body = bytearray()
    _put_varint(body, int(target_player_id))
    return bytes(body)


def build_switch_weapon(player_id, unique_id):
    """Build a Cmd 108 (change inventory on hand) body: two varints.

    PROVEN (call site): ariyan sends it under CMD_CHANGE_INVENTORY with
    ``(state.my_id, wid)``. PROVEN (sibling): tools.build_switch_weapon.
    """
    out = bytearray()
    _put_varint(out, int(player_id))
    _put_varint(out, int(unique_id))
    return bytes(out)


def build_start_fire(player_id, weapon_unique, tick, state=1):
    """Build a Cmd 104 body: varints pid, weapon, tick, state + 4 zero bytes.

    PROVEN (call site): ariyan sends it under CMD_START_FIRE with
    ``(state.my_id, wid, tick)``. PROVEN (sibling):
    tools.build_start_fire. The trailing 4 zero bytes are part of the
    sibling's layout; their meaning is UNVERIFIED.
    """
    out = bytearray()
    _put_varint(out, int(player_id))
    _put_varint(out, int(weapon_unique))
    _put_varint(out, int(tick))
    _put_varint(out, int(state))
    out += bytes(4)
    return bytes(out)


def build_stop_fire(player_id, weapon_unique, ammo, tick):
    """Build a Cmd 105 body: varints pid, weapon, ammo, tick + 4 zero bytes.

    PROVEN (call site): ariyan sends it under CMD_STOP_FIRE with
    ``(state.my_id, wid, state.ammo, tick + 6)``. PROVEN (sibling):
    tools.build_stop_fire. The trailing 4 zero bytes are part of the
    sibling's layout; their meaning is UNVERIFIED.
    """
    out = bytearray()
    _put_varint(out, int(player_id))
    _put_varint(out, int(weapon_unique))
    _put_varint(out, int(ammo))
    _put_varint(out, int(tick))
    out += bytes(4)
    return bytes(out)


def build_use_skill(player_id, skill_id, tick=0):
    """Build a Cmd 248 body: varints pid, skill, tick + 6 zero bytes.

    PROVEN (call site): ariyan sends it under CMD_USE_SKILL with
    ``(state.my_id, state.skill_id, state.server_time_ms())``.
    INFERRED / UNVERIFIED layout: the only in-project builder with this
    exact name and signature is tools.build_use_skill, and this follows
    it — but ff_udp.build_cs_homer_body warns that "the old
    build_use_skill put one [a player_id] first and the server dropped
    it", and the Homer path that demonstrably works (ff_match.use_skill
    via homer_source.build_homer_content) sends uleb(skill) +
    uleb(target=0) + zigzag(tick, x, y, z) with NO player id. So this
    layout is the faithful reconstruction of the sibling, and a live run
    must prove whether the server accepts it for the account's live
    skill (which comes from Cmd 250, not necessarily Homer). If a live
    cast is dropped, the Homer layout is the first alternative to try.
    """
    out = bytearray()
    _put_varint(out, int(player_id))
    _put_varint(out, int(skill_id))
    _put_varint(out, int(tick))
    out += bytes(6)
    return bytes(out)


# =======================================================================
# Live server-discovered state
# =======================================================================
# PROVEN (sibling): homer_player/config.py class Live + LIVE singleton.
# ariyan calls exactly: get_skill_id(), set_skill(skill_id=...),
# set_login(region=, country=, client_host=), set_versions(client=,
# release=), get_skill_cooldown(). Nothing here starts with a real value:
# a caller that reads before the server has spoken gets the Fallback
# constant, so the guess stays visible in one place.

Fallback_Region = "ME"
Fallback_Skill_Cooldown = 1.0
Fallback_Client_Version = "1.132.21"  # ariyan's own default client version
Fallback_Release_Version = "OB55"


class Live:
    """Everything the server tells us, discovered at runtime.

    The region arrives in MajorLogin, the character skill with its exact
    cooldown in the in-match Cmd 250. Hard-coding any of them was a guess
    that happened to fit one account on one day.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._region = ""
        self._country = ""
        self._anticheat = ()
        self._client_host = ""
        self._client_version = ""
        self._release_version = ""
        self._skill_id = 0
        self._skill_cooldown = 0.0

    def set_login(self, region=None, country=None, anticheat=None,
                  client_host=None):
        with self._lock:
            if region:
                self._region = str(region)
            if country:
                self._country = str(country)
            if anticheat:
                if isinstance(anticheat, str):
                    parts = [h for h in anticheat.split(";") if h]
                else:
                    parts = [h for h in anticheat if h]
                self._anticheat = tuple(parts)
            if client_host:
                self._client_host = str(client_host)

    def set_versions(self, client=None, release=None):
        with self._lock:
            if client:
                self._client_version = str(client)
            if release:
                self._release_version = str(release)

    def set_skill(self, skill_id=None, cooldown=None):
        with self._lock:
            if skill_id:
                self._skill_id = int(skill_id)
            if cooldown and cooldown > 0:
                self._skill_cooldown = float(cooldown)

    def get_region(self):
        with self._lock:
            return self._region or Fallback_Region

    def get_skill_id(self):
        with self._lock:
            return self._skill_id

    def get_skill_cooldown(self):
        with self._lock:
            if self._skill_cooldown > 0:
                return self._skill_cooldown
        return Fallback_Skill_Cooldown

    def anticheat_hosts(self):
        with self._lock:
            return list(self._anticheat)

    @property
    def country(self):
        with self._lock:
            return self._country

    @property
    def client_host(self):
        with self._lock:
            return self._client_host

    @property
    def client_version(self):
        with self._lock:
            return self._client_version or Fallback_Client_Version

    @property
    def release_version(self):
        with self._lock:
            return self._release_version or Fallback_Release_Version


LIVE = Live()


class _GameConfig:
    """Runtime tunables read as ``game.config.<Name>``.

    PROVEN (call site): ariyan reads only ``Boot_orbit_fraction`` and
    ``Boot_orbit_speed`` (safe-zone orbit ring radius as a fraction of
    the zone radius, and the orbit angular step in degrees per tick).
    PROVEN (sibling): values from homer_player/config.py
    (Boot_orbit_fraction = 0.55, Boot_orbit_speed = 6.0); ff_match.py
    uses the same defaults (0.55 / 6.0) when the config lookup misses.
    Only the two observed attributes are defined — nothing else is
    guessed into existence.
    """

    Boot_orbit_fraction = 0.55
    Boot_orbit_speed = 6.0


config = _GameConfig()


# =======================================================================
# End-of-match lobby calls
# =======================================================================
# PROVEN (sibling): homer_player/match_api.py. Watching a real client
# finish a match shows it hitting these HTTP endpoints on the live
# client host the moment the result screen appears. This module makes
# the same calls with the same headers. It is deliberately forgiving —
# a failure here is logged/skipped, never raised, because the match is
# already over and nothing downstream depends on the reply.

BASE_URL = _DEFAULT_BASE_URL

# Endpoint spellings captured from the game itself (match_api.py); the
# casing matters ("Raking" for "Ranking" came back 404 when guessed).
ENDPOINTS = (
    "GetMatchmakingBlacklist",
    "GetPlayerHippoRankingInfo",
    "GetModeStatsConfig",
    "GetBRRankingInfo",
    "InitPlayerCSRankingInfo",
    "GetPlayerRankingInfo",
    "GetBM26SysRedDotInfo",
    "GetOccupationInfo",
)

_dead_endpoints = set()

# Fallback body: what encrypt_api("") produces — an empty plaintext
# padded to one AES block (match_api._payload documents this capture).
_EMPTY_PAYLOAD_HEX = "1a725b2c56ec52ba7d09623454c0a003"


def set_base_url(url):
    """Point the end-of-match calls at the host MajorLogin handed back.

    PROVEN (call site): ariyan calls ``game.set_base_url(server_url)``
    before claiming. PROVEN (sibling): match_api.set_base_url — the
    login response carries the client server and it is not always the
    hardcoded one, so a session pointed at a different host would land
    every call on the wrong server.
    """
    global BASE_URL
    if not url:
        return
    cleaned = str(url).rstrip("/")
    if not cleaned.startswith("http"):
        cleaned = "https://" + cleaned
    BASE_URL = cleaned


def _payload():
    """The 16-byte encrypted-empty body every claim call carries."""
    try:
        from Crypto.Cipher import AES
        from Crypto.Util.Padding import pad
        from gojo_secrets import AES_IV, AES_KEY
        return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(
            pad(b"", AES.block_size))
    except Exception:
        return bytes.fromhex(_EMPTY_PAYLOAD_HEX)


def _headers(jwt_token):
    host = BASE_URL.split("//", 1)[-1].split("/", 1)[0]
    return {
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "Authorization": "Bearer %s" % jwt_token,
        "Content-Type": "application/x-www-form-urlencoded",
        "Host": host,
        "ReleaseVersion": LIVE.release_version,
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "X-GA": "v1 1",
        "X-Unity-Version": "2018.4.12f1",
    }


def call_endpoint(name, jwt_token, timeout=10, verbose=True):
    """POST one end-of-match endpoint. Returns True on a 2xx."""
    if name in _dead_endpoints or requests is None:
        return False
    url = "%s/%s" % (BASE_URL, name)
    try:
        response = requests.post(url, headers=_headers(jwt_token),
                                 data=_payload(), timeout=timeout)
    except Exception as exc:
        if verbose:
            print("[api] %-28s failed: %r" % (name, exc), flush=True)
        return False
    if 200 <= response.status_code < 300:
        if verbose:
            print("[api] %-28s %s (%d bytes)"
                  % (name, response.status_code, len(response.content)),
                  flush=True)
        return True
    if response.status_code == 404:
        _dead_endpoints.add(name)
    if verbose:
        print("[api] %-28s %s" % (name, response.status_code), flush=True)
    return False


def claim_match_rewards(jwt_token, verbose=True):
    """Run the whole end-of-match sequence. Returns how many calls succeeded.

    PROVEN (call site): ariyan fires this in the background after the
    UDP side asks for the result screen. Never raises on a missing
    token or a failed call.
    """
    if not jwt_token:
        if verbose:
            print("[api] no token - skipping end-of-match calls", flush=True)
        return 0
    if verbose:
        print("[api] claiming match rewards (%d endpoints)" % len(ENDPOINTS),
              flush=True)
    done = 0
    for name in ENDPOINTS:
        if call_endpoint(name, jwt_token, verbose=verbose):
            done += 1
    if verbose:
        print("[api] %d/%d succeeded" % (done, len(ENDPOINTS)), flush=True)
    return done


def claim_in_background(jwt_token, verbose=True):
    """Fire the claim sequence off a daemon thread; returns the thread.

    PROVEN (call site): ariyan calls
    ``game.claim_in_background(api_token, verbose=False)``.
    """
    th = threading.Thread(target=claim_match_rewards,
                          args=(jwt_token,), kwargs={"verbose": verbose},
                          daemon=True)
    th.start()
    return th


# =======================================================================
# What a live run must still prove
# =======================================================================
UNVERIFIED_ITEMS = (
    # 1. build_use_skill layout: tools.py's player-id-first body vs the
    #    Homer layout (uleb skill + uleb target + zigzag tick/xyz, no
    #    player id) that ff_udp says the server actually accepts. Only a
    #    live cast with the account's real Cmd-250 skill can decide.
    "build_use_skill body layout (player-id-first vs Homer layout)",
    # 2. Every numeric constant copied from a sibling (CLIP_SIZE,
    #    WEAPON_ITEM_MAX, ZONE_RADIUS_SCALE, ZONE_DANGER_FRACTION,
    #    REVIVE_RANGE/TIMEOUT/RETRY, POSE_KNOCKDOWN, FOLLOW_TRIGGERS,
    #    Boot_orbit_fraction/speed): consistent inside this codebase,
    #    unproven against the live server for this build.
    "numeric constants copied from sibling modules",
    # 3. CMD_START_RESCUE=142 / CMD_STOP_RESCUE=143: present in
    #    ff_match.py but absent from message_ids.py; the numbers are
    #    sibling-consistent, not table-confirmed.
    "CMD_START_RESCUE=142 / CMD_STOP_RESCUE=143 (not in message_ids.py)",
    # 4. parse_skill_state 'ready': assumed to be an absolute
    #    server-time-in-seconds (float32-in-varint); a countdown reading
    #    would make skill_ready wrong by the match clock.
    "parse_skill_state 'ready' semantics (absolute time vs countdown)",
    # 5. decode_players_v2 header: ff_udp skips a 2-byte header and walks
    #    to end-of-body; br_engine reads it as a big-endian count and
    #    walks exactly that many records. Both agree on record layout;
    #    a malformed/truncated 2012 packet is the only case that differs.
    "decode_players_v2 header reading (skip-2-bytes vs BE count)",
    # 6. decode_safezone minimap_scale / quick_preshrink / random_inner
    #    trailing fields: present in ff_udp, unused by ariyan; a short
    #    zone packet returns {} here where ff_udp would raise.
    "decode_safezone trailing fields (unused by ariyan)",
    # 7. claim endpoints: the 8 POSTs + encrypted-empty body are
    #    match_api's capture-derived list; whether this build's server
    #    answers them (and whether the fallback payload bytes match the
    #    live API key) is unproven without a real post-match call.
    "claim_in_background endpoints + encrypted-empty payload",
    # 8. Fallback_Skill_Cooldown=1.0s and Fallback_Client_Version:
    #    only used before the server speaks; harmless if wrong, but
    #    still a guess.
    "LIVE fallback values (cooldown 1.0s, client 1.132.21)",
)
