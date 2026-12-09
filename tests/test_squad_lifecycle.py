"""Step 14 — squad lifecycle rebuild: lobby hold, team check
(4/3/2/1), invite pick, glory delta. Pure-logic tests only: no
live server, no match run, no accounts."""

import os

import squad_lifecycle as lc
import goodx_features

BOTS = ["8543680430", "8543680585", "8543680733", "8543680849"]


def test_team_status_full_starts():
    st = lc.team_status(BOTS, BOTS)
    assert st["count"] == 4 and st["expected"] == 4
    assert st["missing"] == [] and st["action"] == "start"


def test_team_status_three_invites_one():
    st = lc.team_status(BOTS[:3], BOTS)
    assert st["count"] == 3 and st["action"] == "invite_one"
    assert st["missing"] == ["8543680849"]
    assert "8543680849" in lc.lobby_check_log(st)


def test_team_status_two_or_one_rebuilds():
    assert lc.team_status(BOTS[:2], BOTS)["action"] == "rebuild"
    assert lc.team_status(BOTS[:1], BOTS)["action"] == "rebuild"
    assert lc.team_status([], BOTS)["action"] == "rebuild"
    assert lc.team_status([], BOTS)["missing"] == BOTS


def test_team_status_dedupes_and_ignores_unknown():
    st = lc.team_status(BOTS + [BOTS[0], "9999999999"], BOTS)
    assert st["count"] == 4 and st["action"] == "start"


def test_pick_invite_missing_bot_first():
    uid, src = lc.pick_invite_uid(BOTS[:3], BOTS, ["111", "222"])
    assert (uid, src) == ("8543680849", "missing_bot")


def test_pick_invite_guild_member_fallback():
    uid, src = lc.pick_invite_uid(BOTS, BOTS, ["111", BOTS[0], "222"])
    assert (uid, src) == (None, None)  # team full: nobody to invite
    # Team short but no expected UID is known — a guild member is
    # the only candidate left.
    assert lc.pick_invite_uid([], [], ["111", "222"]) == ("111", "guild_member")


def test_pick_invite_none_when_full():
    assert lc.pick_invite_uid(BOTS, BOTS, ["111"]) == (None, None)
    assert lc.pick_invite_uid(BOTS, BOTS, []) == (None, None)


def test_glory_delta():
    assert lc.glory_delta(428, 1132) == {"moved": True, "delta": 704}
    assert lc.glory_delta(428, 428) == {"moved": False, "delta": 0}
    assert lc.glory_delta(None, 428) == {"moved": None, "delta": None}
    assert lc.glory_delta(428, None) == {"moved": None, "delta": None}
    assert "no new glory" in lc.glory_check_log(428, 428)
    assert "+704" in lc.glory_check_log(428, 1132)


def test_hold_seconds_defaults_and_env(monkeypatch):
    monkeypatch.delenv("GOODX_LOBBY_HOLD_SECONDS", raising=False)
    monkeypatch.delenv("GOODX_POST_MATCH_LOBBY_SECONDS", raising=False)
    assert lc.lobby_hold_seconds() == 5
    assert lc.post_match_lobby_seconds() == 5
    monkeypatch.setenv("GOODX_LOBBY_HOLD_SECONDS", "2")
    assert lc.lobby_hold_seconds() == 2
    monkeypatch.setenv("GOODX_POST_MATCH_LOBBY_SECONDS", "0")
    assert lc.post_match_lobby_seconds() == 0
    monkeypatch.setenv("GOODX_LOBBY_HOLD_SECONDS", "99")
    assert lc.lobby_hold_seconds() == 30  # clamped
    monkeypatch.setenv("GOODX_LOBBY_HOLD_SECONDS", "nope")
    assert lc.lobby_hold_seconds() == 5  # bad value -> default


def test_lobby_hold_log_text():
    line = lc.lobby_hold_log(4, 4, 5)
    assert "Team 4/4" in line and "5s" in line and "Lobby hold" in line


def test_worker_and_runner_wired():
    # The lifecycle is not just a module: the worker holds in the
    # lobby before team create, logs a server-closed lobby TCP,
    # and the runner checks the team + dwells after a match.
    root = os.path.dirname(__file__)
    br = open(os.path.join(root, "..", "br_engine.py"), encoding="utf-8").read()
    assert "Lobby hold — all 4 in lobby" in br
    assert "Team 4/4 — all slaves joined" in br
    assert "Lobby TCP closed by server" in br
    sr = open(os.path.join(root, "..", "squad_runner.py"), encoding="utf-8").read()
    assert "[Lobby check] Team 3/4, missing UID" in sr
    assert "post_match_lobby_seconds" in sr
    assert "glory_check_log" in sr and "lobby_check_log" in sr
    assert "record_match_finished" in sr


def test_features_step14_counts():
    items = {name: (status, proof)
             for _t, entries in goodx_features.SECTIONS
             for name, status, proof in entries}
    assert items["Always-online lobby hold"][0] == "In code"
    assert items["Post-match lobby check (Team 4/3/2/1)"][0] == "In code"
    assert items["Lobby TCP close detection"][0] == "In code"
    assert items["Custom invite to a random guild member"][0] == "To build"
    summary = goodx_features.features_summary()
    assert summary["total"] == 67  # Stale squad cleanup (2026-12-09): +1 In code
    assert summary["counts"]["Done"] == 7
    # Audit D (2026-12-09): token shop reclassified In code -> Partial —
    # endpoints exist, no dashboard UI calls them. In code 46 -> 45.
    assert summary["counts"]["In code"] == 47  # Like count read reclassified Partial -> In code (fix-all 2026-12-09)  # Stale squad cleanup: +1 In code
    assert summary["counts"]["Partial"] == 2  # Like count read reclassified Partial -> In code (fix-all 2026-12-09)
    assert summary["counts"]["To build"] == 11  # Step 15: Hub CS launch left
