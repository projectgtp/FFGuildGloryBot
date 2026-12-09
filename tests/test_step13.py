"""Step 13 tests: safe mode limits/gate/guard + single guild setting.

No live server, no accounts: safe_mode reads/writes its own two
JSON files, gojo_guild reads env + guild.json. Tests point the
modules at tmp dirs so no real file is ever touched.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gojo_guild
import safe_mode


def test_guild_default_is_animehun():
    assert gojo_guild.DEFAULT_GUILD == "3092262952"
    assert gojo_guild.get_guild_name() == "ANIMEHUN"
    assert gojo_guild.get_guild_name("123456789") == "Guild #123456789"
    assert gojo_guild.valid_guild_id("3092262952")
    assert not gojo_guild.valid_guild_id("abc")
    assert not gojo_guild.valid_guild_id("12345")


def test_guild_set_and_env(tmp_path, monkeypatch):
    monkeypatch.setattr(gojo_guild, "GUILD_FILE",
                        tmp_path / "guild.json")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    assert gojo_guild.get_guild() == "3092262952"
    got = gojo_guild.set_guild("111222333")
    assert got["guild"] == "111222333"
    assert gojo_guild.get_guild() == "111222333"
    # Env wins over the file while set.
    monkeypatch.setenv("GOODX_GUILD_ID", "999888777")
    assert gojo_guild.get_guild() == "999888777"
    # Bad ids are refused and nothing is saved.
    try:
        gojo_guild.set_guild("not-a-guild")
    except ValueError:
        pass
    else:
        raise AssertionError("bad guild id was accepted")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    assert gojo_guild.get_guild() == "111222333"


def _point_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_mode, "LIMITS_FILE",
                        tmp_path / "safe_mode.json")
    monkeypatch.setattr(safe_mode, "USAGE_FILE",
                        tmp_path / "safe_mode_usage.json")
    monkeypatch.setattr(safe_mode, "ROOT", tmp_path)


def test_safe_limits_defaults_and_validation(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    limits = safe_mode.load_limits()
    assert limits["enabled"] is True
    assert limits["max_matches_per_day"] == 8
    assert limits["max_hours_per_run"] == 2.0
    assert limits["pause_between_matches_sec"] == 300
    assert limits["max_login_failures"] == 3
    saved = safe_mode.set_limits(max_matches_per_day=5,
                                 max_hours_per_run=1.5)
    assert saved["max_matches_per_day"] == 5
    assert saved["max_hours_per_run"] == 1.5
    for bad in ({"max_matches_per_day": -1},
                {"max_hours_per_run": 0},
                {"max_hours_per_run": 25},
                {"max_login_failures": 0},
                {"no_such_limit": 1}):
        try:
            safe_mode.set_limits(**bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"bad limits accepted: {bad}")
    # A rejected save leaves the good values in place.
    assert safe_mode.load_limits()["max_matches_per_day"] == 5


def test_safe_gate_blocks_ban_and_failures(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    ok, _why = safe_mode.can_start()
    assert ok
    # A plain login error is NOT a ban.
    assert safe_mode.parse_ban_message("Login failed (Timeout)") is None
    assert safe_mode.parse_ban_message(
        "MajorLogin rejected: account banned") == "account banned"
    rec = safe_mode.record_login_failure(
        "8543680430", "MajorLogin rejected: account banned")
    assert rec["banned"] is True
    ok, why = safe_mode.can_start()
    assert not ok and "banned" in why
    assert safe_mode.clear_ban("8543680430") is True
    assert safe_mode.clear_ban("8543680430") is False
    ok, _why = safe_mode.can_start()
    assert ok
    # Three plain failures hit the limit; a success clears them.
    for _ in range(3):
        safe_mode.record_login_failure("8543680585", "Timeout")
    ok, why = safe_mode.can_start()
    assert not ok and "8543680585" in why
    safe_mode.record_login_success("8543680585")
    ok, _why = safe_mode.can_start()
    assert ok


def test_safe_gate_blocks_match_limit(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    safe_mode.set_limits(max_matches_per_day=2)
    assert safe_mode.record_match_finished() == 1
    ok, _why = safe_mode.can_start()
    assert ok
    assert safe_mode.record_match_finished() == 2
    ok, why = safe_mode.can_start()
    assert not ok and "limit" in why
    # Disabled safe mode lets the launch through.
    safe_mode.set_limits(enabled=False)
    ok, why = safe_mode.can_start()
    assert ok and "off" in why


def test_safe_hours_cap_only_shortens(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    hours, capped = safe_mode.capped_hours(24)
    assert hours == 2.0 and capped is True
    hours, capped = safe_mode.capped_hours(1)
    assert hours == 1.0 and capped is False
    safe_mode.set_limits(enabled=False)
    hours, capped = safe_mode.capped_hours(24)
    assert hours == 24.0 and capped is False


def test_guard_no_signals_is_ok(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    monkeypatch.setattr(gojo_guild, "GUILD_FILE",
                        tmp_path / "guild.json")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    guard = safe_mode.check_guard(bot_uids=["8543680430"])
    assert guard["status"] == "ok"
    assert guard["guild"] == "3092262952"
    assert any(n == "guild membership" for n, _v in guard["checks"])


def test_guard_missing_bot_is_warn_not_proof(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    monkeypatch.setattr(gojo_guild, "GUILD_FILE",
                        tmp_path / "guild.json")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    import guild_members
    monkeypatch.setattr(guild_members, "CLAN_HISTORY_FILE",
                        tmp_path / "clan_history.json")
    cache = {"3092262952": {
        "last_info": {"member_count": 22, "captain_uid": 5722654114},
        "member_glory": {"8543680585": 214},
        "updated_at": 1700000000}}
    (tmp_path / "clan_history.json").write_text(json.dumps(cache))
    guard = safe_mode.check_guard(
        bot_uids=["8543680430", "8543680585"])
    assert guard["status"] == "warn"
    assert any("8543680430" in r and "missing" in r
               for r in guard["reasons"])
    assert any("parse is wrong" in r for r in guard["reasons"])


def test_guard_banned_is_stop(tmp_path, monkeypatch):
    _point_safe(tmp_path, monkeypatch)
    monkeypatch.setattr(gojo_guild, "GUILD_FILE",
                        tmp_path / "guild.json")
    monkeypatch.delenv("GOODX_GUILD_ID", raising=False)
    safe_mode.record_login_failure("8543680430",
                                   "MajorLogin rejected: banned")
    guard = safe_mode.check_guard(bot_uids=["8543680430"])
    assert guard["status"] == "stop"
    assert any("banned" in r for r in guard["reasons"])
