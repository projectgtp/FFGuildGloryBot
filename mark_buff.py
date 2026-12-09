#!/usr/bin/env python3
"""Moco mark (cmd 970) and buff-behavior (cmd 170) body builders,
from user-supplied code (2026-12-09, Step 7).

Source: the user's own code, saved verbatim in
``user_code_2026-12-09.py`` (``build_mark_info`` + the
``serialize_packet(0, 970, ...)`` call, and ``build_buffbehavior`` +
the ``serialize_packet(0, 170, ...)`` call with BuffBehaviorID 333,
Life 3000.0, BuffData [988]). Integrated here using the project's own
varint helpers (``game._put_varint`` / ``game._put_zigvarint``)
instead of the snippet's duplicated ``var`` / ``zz`` definitions —
the wire bytes are identical (verified in tests/test_user_code.py).

These build BODIES only. They do NOT serialize a packet: the user's
snippets call ``serialize_packet(cmd, ..., self.tea_key,
self.udp_mask)``, which lives in a session object the project does
not have here (the equivalents are ``skilluse.build_packet`` /
``br_engine.build_packet``, both async and needing a live key +
layout). Nothing here is wired into a live match loop.

Command ids (user's code): mark = 970, buff = 170.

UNVERIFIED: server acceptance of either body, and the meaning of
MarkerType / MarkFlag / ScannerMarkFlag / BuffBehaviorID 333 /
BuffData [988] beyond the user's field names — only a live match
can prove them.
"""

import struct

from game import _put_varint, _put_zigvarint

CMD_MOCO_MARK = 970
CMD_BUFF_BEHAVIOR = 170


def build_mark_info(owner_id: int, infos: list) -> bytes:
    """Moco mark body: varint owner_id, zigzag count, then per mark
    varint TarPlayID, u8 MarkerType, varint MarkFlag,
    varint ScannerMarkFlag."""
    out = bytearray()
    _put_varint(out, owner_id)
    _put_zigvarint(out, len(infos))
    for m in infos:
        _put_varint(out, m["TarPlayID"])
        out.append(m["MarkerType"] & 0xFF)
        _put_varint(out, m["MarkFlag"])
        _put_varint(out, m["ScannerMarkFlag"])
    return bytes(out)


def build_buffbehavior(
    UID,
    PlayerID,
    InventoryID=0,
    BuffBehaviorID=0,
    StatusType=0,
    Life=0.0,
    BuffData=(),
    LifeBits=None,
) -> bytes:
    """Buff-behavior body: varint UID, varint PlayerID, varint
    InventoryID, varint BuffBehaviorID, u8 StatusType, varint
    Life-as-float-bits, zigzag BuffData length + varint items
    (zigzag -1 when BuffData is None)."""
    if LifeBits is None:
        LifeBits = struct.unpack("<I", struct.pack("<f", Life))[0]
    out = bytearray()
    _put_varint(out, UID)
    _put_varint(out, PlayerID)
    _put_varint(out, InventoryID)
    _put_varint(out, BuffBehaviorID)
    out.append(StatusType & 0xFF)
    _put_varint(out, LifeBits & 0xFFFFFFFF)
    if BuffData is None:
        _put_zigvarint(out, -1)
    else:
        _put_zigvarint(out, len(BuffData))
        for v in BuffData:
            _put_varint(out, v)
    return bytes(out)
