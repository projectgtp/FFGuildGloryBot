"""Step 8 — Fire command: checked, NOT wired, and why.

The task was to wire the fire packet into the command channel.
The check found there is nothing honest to wire:

  (a) The live BR squad worker (br_engine.play_game_idle, run by
      br_worker.py / squad_runner.py) has NO weapon, inventory,
      ammo or fire send anywhere in it. A "fire" command there
      would have to invent a weapon, a tick and a send.
  (b) A fire packet DOES exist, twice, but neither is
      command-driven: homer_player/toolsudp.py
      ActiveSession.fire_burst (CMD_START_FIRE 104 /
      CMD_STOP_FIRE 105) fires automatically from act() when the
      CS solo session is in PHASE_FIGHT and an enemy is in reach;
      ariyan_br_engine.py combat_revive_worker auto-fires every
      3 s in parallel mode (switch weapon from state.inventory,
      then game.build_start_fire / build_stop_fire, cmd 104/105).
      Neither has a command entry point.
  (c) So "fire" / "shoot" stay OUT of gojo_commands.COMMANDS,
      the Hub has no Fire button, and the command endpoint
      refuses them with 400 (unknown command). The new feature
      entry is "Auto-fire (parallel mode + CS solo)" — In code,
      automatic, not a button.

Checks, all without running a match, a live server, or a login.
"""
import os
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

import gojo_commands  # noqa: E402
import goodx_features  # noqa: E402
import web_flask  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_fire_not_a_command(tmp_path):
    # Neither "fire" nor "shoot" is accepted by the channel.
    assert "fire" not in gojo_commands.COMMANDS
    assert "shoot" not in gojo_commands.COMMANDS
    for bad in ("fire", "shoot", "FIRE"):
        with pytest.raises(ValueError):
            gojo_commands.write_command(7, bad, root=tmp_path)
    # A hand-written fire file is dropped by the drain, never delivered.
    (tmp_path / "commands_squad_7.json").write_text('{"command": "fire"}')
    assert gojo_commands.drain_commands(7, root=tmp_path) == []
    assert not (tmp_path / "commands_squad_7.json").exists()
    # The four real commands are unchanged.
    assert set(gojo_commands.COMMANDS) == {
        "pause", "resume", "cast_homer_now", "follow_leader"}


def test_br_worker_has_no_fire_path():
    # The live squad worker: no fire send, no weapon/inventory/ammo
    # state at all. ("free fire" strings are the game name, not a
    # fire command — check the identifiers, not the word "fire".)
    src = (ROOT / "br_engine.py").read_text()
    assert "CMD_START_FIRE" not in src
    assert "CMD_STOP_FIRE" not in src
    assert "build_start_fire" not in src
    assert "build_stop_fire" not in src
    assert "fire_burst" not in src
    assert "state.weapon" not in src
    assert "state.inventory" not in src


def test_real_fire_paths_exist_where_claimed():
    # CS solo session: auto-fire, cmd 104/105.
    toolsudp = (ROOT / "homer_player" / "toolsudp.py").read_text()
    assert "CMD_START_FIRE = 104" in toolsudp
    assert "CMD_STOP_FIRE = 105" in toolsudp
    assert "def fire_burst" in toolsudp
    assert "enemy_in_reach" in toolsudp
    # Parallel engine: auto-fire every 3 s, proven builders.
    ariyan = (ROOT / "ariyan_br_engine.py").read_text()
    assert "async def combat_revive_worker" in ariyan
    assert "game.CMD_START_FIRE" in ariyan
    assert "game.build_start_fire" in ariyan
    assert "game.CMD_STOP_FIRE" in ariyan
    assert "game.build_stop_fire" in ariyan
    game = (ROOT / "game.py").read_text()
    assert "CMD_START_FIRE = 104" in game
    assert "def build_start_fire" in game
    assert "def build_stop_fire" in game


def test_features_list_fire_honestly():
    by_name = {name: (status, proof)
               for _title, items in goodx_features.SECTIONS
               for name, status, proof in items}
    shoot_status, shoot_proof = by_name["Kill enemy with a gun (shoot command)"]
    assert shoot_status == "To build"
    assert "play_game_idle" in shoot_proof
    assert "no weapon" in shoot_proof
    auto_status, auto_proof = by_name["Auto-fire (parallel mode + CS solo)"]
    assert auto_status == "In code"
    assert "combat_revive_worker" in auto_proof
    assert "fire_burst" in auto_proof
    takeover = {n: s for n, s, _p in goodx_features.TAKEOVER_ACTIONS}
    assert takeover["Kill enemy with a gun (shoot)"] == "to_build"
    assert len([n for n, s, _p in goodx_features.TAKEOVER_ACTIONS
                if s == "works"]) == 4


def test_features_page_has_no_fire_button():
    client = web_flask.app.test_client()
    r = client.get("/features")
    assert r.status_code == 200
    html = r.data.decode()
    assert "Take over" in html
    assert "Fire</button>" not in html
    assert "no Fire button" in html
    r = client.get("/api/features")
    assert r.status_code == 200
    data = r.get_json()
    status = {f["name"]: f["status"]
              for sec in data["sections"] for f in sec["features"]}
    assert status["Auto-fire (parallel mode + CS solo)"] == "In code"
    assert status["Kill enemy with a gun (shoot command)"] == "To build"
