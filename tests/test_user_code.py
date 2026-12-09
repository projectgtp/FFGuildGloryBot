"""Tests for Step 7 — the user's own code (2026-12-09), integrated.

Sources: user_code_2026-12-09.py (verbatim save of the chat message),
integrated as player_join.py, emote.py, mark_buff.py. Pure Python,
no protobuf, no live server, no real accounts, no engine imported.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_player_join_user_hex():
    """The user's supplied hex body decodes to the values he showed:
    NickName RedZedKing!!, Version 1.132.11 — and the same
    UserID/PlayerID as the project's own game.parse_player_join."""
    import player_join
    from game import parse_player_join

    body = bytes.fromhex(player_join.PLAYER_JOIN_HEX)
    got = player_join.decode_player_join(body)
    assert got["NickName"] == "RedZedKing!!"
    assert got["Version"] == "1.132.11"
    assert got["UserID"] == 12947882969
    assert got["PlayerID"] == 67108868
    # The project's existing decoder agrees on the three engine fields.
    assert parse_player_join(body) == (12947882969, 67108868, "RedZedKing!!")
    assert player_join.decode_player_join_tuple(body) == parse_player_join(body)
    assert player_join.decode_player_join(b"") == {}
    assert player_join.decode_player_join(b"\x01\x02") == {}


def test_emote_roundtrip_default():
    import emote

    data = emote.build_emote()
    assert len(data) == 19
    back = emote.decode_emote(data)
    assert back["EmotionID"] == 909000001
    assert back["LeadEmotionFollowPlayerId"] == 4294967295
    assert back["NickName"] == ""
    assert back["NeedCheck"] is False
    assert back["Loop"] is False
    assert back["_trailing_pad"] == 0
    assert "_leftover_hex" not in back


def test_emote_roundtrip_custom():
    import emote

    data = emote.build_emote(
        EmotionID=909000002, NickName="Goodx", NeedCheck=True,
        Loop=True, CurrentSimServerTick=12345)
    back = emote.decode_emote(data)
    assert back["EmotionID"] == 909000002
    assert back["NickName"] == "Goodx"
    assert back["NeedCheck"] is True
    assert back["Loop"] is True
    assert back["CurrentSimServerTick"] == 12345
    assert emote.decode_emote(b"") == {}


def test_mark_info_body():
    import mark_buff

    assert mark_buff.CMD_MOCO_MARK == 970
    body = mark_buff.build_mark_info(123, [
        {"TarPlayID": 456, "MarkerType": 1, "MarkFlag": 2,
         "ScannerMarkFlag": 0},
    ])
    assert body.hex() == "7b02c803010200"
    assert mark_buff.build_mark_info(1, []) == bytes([1, 0])


def test_buffbehavior_body():
    import mark_buff

    assert mark_buff.CMD_BUFF_BEHAVIOR == 170
    body = mark_buff.build_buffbehavior(
        UID=4, PlayerID=99, BuffBehaviorID=333,
        Life=3000.0, BuffData=[988])
    assert body.hex() == "046300cd02008080eea90402dc07"
    # BuffData None encodes a zigzag -1 length.
    none_body = mark_buff.build_buffbehavior(
        UID=1, PlayerID=2, BuffData=None)
    assert none_body == bytes([1, 2, 0, 0, 0, 0, 1])
