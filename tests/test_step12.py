"""Step 12 tests: guild members cache reader + like targets/history.

No live server, no accounts: guild_members reads a clan_history.json
cache file, like_targets reads/writes its own two JSON files. Tests
point the modules at tmp dirs so no real file is ever touched.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import guild_members
import like_targets


def test_guild_members_empty_without_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(guild_members, "CLAN_HISTORY_FILE",
                        tmp_path / "clan_history.json")
    got = guild_members.load_members("3092262952")
    assert got["members"] == [] and got["member_count"] == 0
    assert guild_members.members_summary()["read"] == 0


def test_guild_members_reads_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(guild_members, "CLAN_HISTORY_FILE",
                        tmp_path / "clan_history.json")
    cache = {"3092262952": {
        "last_info": {"member_count": 22, "captain_uid": 5722654114},
        "member_glory": {"8543680430": 306, "8543680585": 214},
        "updated_at": 1700000000}}
    (tmp_path / "clan_history.json").write_text(json.dumps(cache))
    got = guild_members.load_members()
    assert got["member_count"] == 22
    assert got["captain_uid"] == 5722654114
    assert [m["uid"] for m in got["members"]] == ["8543680430", "8543680585"]
    assert got["members"][0]["weekly_glory"] == 306


def test_guild_members_corrupt_cache_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(guild_members, "CLAN_HISTORY_FILE",
                        tmp_path / "clan_history.json")
    (tmp_path / "clan_history.json").write_text("not json {")
    assert guild_members.load_members()["members"] == []


def test_like_targets_add_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(like_targets, "TARGETS_FILE",
                        tmp_path / "like_targets.json")
    assert like_targets.load_targets() == []
    assert like_targets.add_target("5722654114")["uid"] == "5722654114"
    assert like_targets.add_target("5722654114", "IND")["region"] == "IND"
    assert len(like_targets.load_targets()) == 1  # no duplicate
    assert like_targets.add_target("abc") is None
    assert like_targets.add_target("123") is None  # too short
    assert like_targets.remove_target("5722654114") is True
    assert like_targets.remove_target("5722654114") is False
    assert like_targets.load_targets() == []


def test_like_history_records_delta_and_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(like_targets, "HISTORY_FILE",
                        tmp_path / "like_history.json")
    e = like_targets.record_like("5722654114", 4, 4,
                                 before=("Only Goku!!", 8121, 5722654114),
                                 after=("Only Goku!!", 8121, 5722654114))
    assert e["sent"] == 4 and e["delta"] == 0
    assert e["before_likes"] == 8121 and e["after_likes"] == 8121
    e2 = like_targets.record_like("5722654114", 0, 4)  # count read failed
    assert e2["before_likes"] is None and e2["delta"] is None
    s = like_targets.history_summary()
    assert s["runs"] == 2 and s["sent"] == 4
    assert s["per_uid"] == {"5722654114": 4}
