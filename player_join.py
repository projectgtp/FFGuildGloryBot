#!/usr/bin/env python3
"""Player-join decoding, from user-supplied code (2026-12-09, Step 7).

Source: the user's own code, saved verbatim in
``user_code_2026-12-09.py`` (``decode_player_join`` + ``Reader``).
Integrated here using the project's own varint helpers where they fit.

What the user's code adds over ``game.parse_player_join``:
``game.parse_player_join`` returns ``(user_id, player_id, name)`` — the
three values the engine uses. The user's decoder reads the same three
fields (verified: on the supplied hex body both return
UserID 12947882969, PlayerID 67108868, NickName "RedZedKing!!") and
additionally scans the rest of the body for printable runs and takes
the last one as ``Version`` — on the supplied body that is "1.132.11".
That version scan is a heuristic (the last printable run), not a
field read, so it is documented as such and returned separately.

UNVERIFIED: server acceptance / exact wire meaning of the trailing
fields is not proven — only a live match can prove it. Nothing here
is wired into a live match loop; it is a decoder only.
"""

import re

from game import _rd_varint, _zag

# The exact hex body the user supplied with his decoder, kept as the
# test fixture (see tests/test_user_code.py). Nick "RedZedKing!!",
# version "1.132.11".
PLAYER_JOIN_HEX = (
    "d987849e300084808020185265645a65644b696e672121baa208f8b801be870200000000000100020401000000010000000000000000000000000100000084808020000000000000044d45040000d987849e300000000000000000000000000000000000de8305c6c694303200000008c625aa26c205ca13000000000000b1028e0b0ebe0100a1fd89af03000000000000000000000000000000000000000000000000000000000000000000000000000000000086a9c5b0030000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000021a599a8dd0300010286a9c5b0030000000286a9c5b00302c1fab8b103000000860100000020000000005900000000000000b10200006900000000000000020000c99ee5dd030000000000000400000000d987849e3000000000000000000000000000000000a09c01000100030010312e3133322e313100000100"
)


class Reader:
    """Minimal LEB128 reader, verbatim from the user's code.

    ``var()`` = unsigned varint, ``zz()`` = zigzag-decoded varint,
    ``raw(n)`` = n raw bytes, ``string()`` = zigzag length + UTF-8.
    """

    def __init__(self, b):
        self.b, self.p = b, 0

    def var(self):
        r = sh = 0
        while True:
            c = self.b[self.p]
            self.p += 1
            r |= (c & 0x7F) << sh
            sh += 7
            if not c & 0x80:
                return r

    def zz(self):
        v = self.var()
        return (v >> 1) ^ -(v & 1)

    def raw(self, n):
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def string(self):
        n = self.zz()
        return self.raw(n).decode("utf-8", "replace") if n > 0 else ""


def decode_player_join(body: bytes) -> dict:
    """Decode a Cmd 101 (S2C PlayerJoin) body -> dict.

    Same field order as ``game.parse_player_join`` (varint user_id,
    varint unused, varint player_id, zigzag name-length + UTF-8 name),
    plus the user's ``Version`` heuristic: the last printable run
    (2+ chars, 0x20-0x7e) in the body that is not the nickname.
    Returns {} on a body too short to read.
    """
    if body is None or len(body) < 4:
        return {}
    try:
        r = Reader(body)
        uid = r.var()
        r.var()
        pid = r.var()
        nick = r.string()
    except (IndexError, ValueError):
        return {}
    runs = [m.group().decode("utf-8", "replace")
            for m in re.finditer(rb"[\x20-\x7e]{2,}", body)]
    tail = [s for s in runs if s != nick]
    ver = tail[-1] if tail else ""
    return {"NickName": nick, "PlayerID": pid, "UserID": uid, "Version": ver}


def decode_player_join_tuple(body: bytes):
    """Same body, project shape: (user_id, player_id, name).

    Delegates to ``game.parse_player_join`` so the two decoders can
    never drift apart on the three fields the engine uses.
    """
    from game import parse_player_join

    return parse_player_join(body)
