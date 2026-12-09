#!/usr/bin/env python3
"""Emote build / decode, from user-supplied code (2026-12-09, Step 7).

Source: the user's own code, saved verbatim in
``user_code_2026-12-09.py`` (``build_emote`` + ``decode_emote`` +
``Reader``). Integrated here using the project's own varint helpers
(``game._put_varint`` / ``game._put_zigvarint`` / ``game._rd_varint`` /
``game._zag``) instead of the snippet's duplicated ``var`` / ``zz``
definitions — the wire bytes are identical (verified by the
build -> decode round-trip in tests/test_user_code.py).

Layout (user's code, field order as written):
  varint EmotionID, u8 EmotionEffIdx, u8 Loop, u8 IsLeadEmote,
  varint LeadEmotionFollowPlayerId, varint CurrentSimServerTick,
  varint CreateTime, zigzag-length + UTF-8 NickName, u8 NeedCheck,
  u8 PeakPoints, u8 trailing 0.

``NeedCheck`` is the user's own comment: "NeedCheck to bypass emote
check". It is reproduced as a parameter, default False — the project
does not set it on its own. ``PeakPoints`` is the user's comment:
"useless".

This is a body builder / decoder only. It does NOT send anything:
there is no emote command id / serialize step here, and it is not
wired into a live match loop. The frozen ``ChooseEmote`` step in
``equip.py`` remains the only emote path that ever touches the
server, and it is itself unproven live.

UNVERIFIED: server acceptance of a built emote body — only a live
match can prove it.
"""

from game import _put_varint, _put_zigvarint, _rd_varint, _zag

DEFAULT_EMOTION_ID = 909000001
NO_FOLLOW_PLAYER = 4294967295


def build_emote(
    EmotionID=DEFAULT_EMOTION_ID,
    EmotionEffIdx=0,
    Loop=False,
    IsLeadEmote=False,
    LeadEmotionFollowPlayerId=NO_FOLLOW_PLAYER,
    CurrentSimServerTick=0,
    CreateTime=0,
    NickName="",
    NeedCheck=False,
    PeakPoints=0,
):
    """Build an emote body, byte-identical to the user's builder."""
    b = bytearray()
    _put_varint(b, EmotionID)
    b.append(EmotionEffIdx & 0xFF)
    b.append(1 if Loop else 0)
    b.append(1 if IsLeadEmote else 0)
    _put_varint(b, LeadEmotionFollowPlayerId)
    _put_varint(b, CurrentSimServerTick)
    _put_varint(b, CreateTime)
    raw = NickName.encode("utf-8")
    _put_zigvarint(b, len(raw))
    b += raw
    b.append(1 if NeedCheck else 0)
    b.append(PeakPoints & 0xFF)
    b.append(0)
    return bytes(b)


def decode_emote(body: bytes) -> dict:
    """Decode an emote body -> dict, field order as in ``build_emote``.

    Returns {} on a body too short to read. ``_trailing_pad`` /
    ``_leftover_hex`` / ``_consumed`` are the user's own diagnostics,
    kept so a capture that does not fit the layout is visible instead
    of silently misread.
    """
    if body is None or len(body) < 4:
        return {}
    try:
        p = 0
        out = {}
        out["EmotionID"], p = _rd_varint(body, p)
        out["EmotionEffIdx"] = body[p]
        p += 1
        out["Loop"] = bool(body[p])
        p += 1
        out["IsLeadEmote"] = bool(body[p])
        p += 1
        out["LeadEmotionFollowPlayerId"], p = _rd_varint(body, p)
        out["CurrentSimServerTick"], p = _rd_varint(body, p)
        out["CreateTime"], p = _rd_varint(body, p)
        raw_len, p = _rd_varint(body, p)
        n = _zag(raw_len)
        if n < 0:
            # Correctness sweep 2026-12-09: a negative zigzag length
            # used to slice backwards (body[p:p+n]) and walk p back,
            # mis-decoding the rest instead of failing. A negative
            # length is not a valid emote body.
            return {}
        out["NickName"] = body[p:p + n].decode("utf-8", "replace")
        p += n
        out["NeedCheck"] = bool(body[p])
        p += 1
        out["PeakPoints"] = body[p]
        p += 1
        if p < len(body):
            out["_trailing_pad"] = body[p]
            p += 1
        if p != len(body):
            out["_leftover_hex"] = body[p:].hex()
            out["_consumed"] = f"{p}/{len(body)}"
    except (IndexError, ValueError):
        return {}
    return out
