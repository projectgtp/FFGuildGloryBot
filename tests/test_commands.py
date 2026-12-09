"""Step 6 — Command channel (gojo_commands.py) + Lone Wolf runner.

Checks, all without running a match, a live server, or a login:
  (a) gojo_commands: write/drain roundtrip, latest wins, invalid
      command and invalid squad number rejected, corrupt file and
      unknown command dropped, drain deletes the file (at-most-once),
      clear_commands removes a pending file. All against a tmp dir,
      never the real project dir.
  (b) TAKEOVER_ACTIONS: Stop squad, Pause run, Cast Homer skill now,
      Follow leader and Kill enemy with a gun are "works" now (Step 10
      added Fire); Play manually stays "to_build" — and no shoot
      command exists in the channel (gojo_commands.COMMANDS has no
      shoot entry; the command is "fire").
  (c) Flask test_client: GET /features 200, contains the Take over
      section and the five working buttons (Step 10 added Fire); unauthenticated POST
      /api/client/task/1/command returns 401; /api/features lists
      the command-channel entry as In code and the Lone Wolf menu
      entry as In code.
  (d) Lone Wolf runner: homer_player/lone_wolf_runner.py parses,
      defines solo_match_info + run_lone_wolf, and reuses only
      existing pieces (skilluse.login_new_account,
      tools.lone_wolf_packet, toolsudp.run_match, game_mode 43).
"""
import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

import gojo_commands  # noqa: E402
import goodx_features  # noqa: E402
import web_flask  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_write_drain_roundtrip(tmp_path):
    gojo_commands.write_command(7, "pause", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["pause"]
    # At-most-once: the file is deleted after reading.
    assert gojo_commands.drain_commands(7, root=tmp_path) == []
    assert not (tmp_path / "commands_squad_7.json").exists()


def test_latest_command_wins(tmp_path):
    gojo_commands.write_command(7, "pause", root=tmp_path)
    gojo_commands.write_command(7, "resume", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["resume"]


def test_invalid_command_and_squad_rejected(tmp_path):
    with pytest.raises(ValueError):
        gojo_commands.write_command(7, "shoot", root=tmp_path)
    with pytest.raises(ValueError):
        gojo_commands.write_command(7, "pause; rm -rf /", root=tmp_path)
    for bad in (0, -1, 1_000_001, "x", None):
        with pytest.raises(ValueError):
            gojo_commands.write_command(bad, "pause", root=tmp_path)
    # No shoot command exists in the channel, by design.
    assert "shoot" not in gojo_commands.COMMANDS
    assert set(gojo_commands.COMMANDS) == {
        "pause", "resume", "cast_homer_now", "follow_leader", "fire"}


def test_corrupt_and_unknown_dropped(tmp_path):
    (tmp_path / "commands_squad_9.json").write_text("not json{")
    assert gojo_commands.drain_commands(9, root=tmp_path) == []
    (tmp_path / "commands_squad_9.json").write_text('{"command": "shoot"}')
    assert gojo_commands.drain_commands(9, root=tmp_path) == []
    assert not (tmp_path / "commands_squad_9.json").exists()


def test_clear_commands(tmp_path):
    gojo_commands.write_command(3, "pause", root=tmp_path)
    assert gojo_commands.clear_commands(3, root=tmp_path) is True
    assert gojo_commands.clear_commands(3, root=tmp_path) is False
    assert gojo_commands.drain_commands(3, root=tmp_path) == []


def test_four_takeover_actions_work():
    works = [n for n, s, _p in goodx_features.TAKEOVER_ACTIONS if s == "works"]
    assert works == ["Stop squad", "Pause run", "Cast Homer skill now",
                     "Follow leader", "Kill enemy with a gun (shoot)"]
    by_name = {n: s for n, s, _p in goodx_features.TAKEOVER_ACTIONS}
    assert by_name["Play manually (move / shoot)"] == "to_build"


def test_features_page_has_command_buttons():
    client = web_flask.app.test_client()
    r = client.get("/features")
    assert r.status_code == 200
    html = r.data.decode()
    assert "Take over" in html
    assert "Pause" in html
    assert "Cast Homer now" in html
    assert "Follow leader" in html
    assert "command file" in html


def test_command_endpoint_requires_login():
    client = web_flask.app.test_client()
    r = client.post("/api/client/task/1/command", json={"command": "pause"})
    assert r.status_code == 401
    r = client.delete("/api/client/task/1")
    assert r.status_code == 401


def test_features_api_lists_step6_entries():
    client = web_flask.app.test_client()
    r = client.get("/api/features")
    assert r.status_code == 200
    data = r.get_json()
    status = {f["name"]: f["status"]
              for sec in data["sections"] for f in sec["features"]}
    assert status["Command channel into a running match"] == "In code"
    assert status["Lone Wolf launch from menu"] == "In code"
    assert status["Lone Wolf start"] == "In code"
    assert data["total"] == sum(
        len(items) for _t, items in goodx_features.SECTIONS)


def test_lone_wolf_runner_reuses_existing_pieces():
    path = ROOT / "homer_player" / "lone_wolf_runner.py"
    tree = ast.parse(path.read_text())
    src = path.read_text()
    assert "def solo_match_info" in src
    assert "def run_lone_wolf" in src
    assert "skilluse.login_new_account" in src
    assert "tools.lone_wolf_packet" in src
    assert "toolsudp.run_match" in src
    assert "game_mode=43" in src
    # No invented packets, no shoot command in the runner.
    assert "shoot" not in src.lower()
    names = {n.name for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert {"solo_match_info", "run_lone_wolf", "main"} <= names
