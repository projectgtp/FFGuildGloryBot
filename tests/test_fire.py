"""Step 10 — Fire command: WIRED for real, on pcap proof.

Step 8 checked and found nothing honest to wire: the BR squad
worker had no weapon, inventory, ammo or fire send. Step 10
supersedes that, because the user's live capture
(pcap-ff-2026-12-09.md) proved the missing pieces on the wire:
188 sent cmd 104 START_FIRE / cmd 105 STOP_FIRE in 11 bursts
(bodies 24/32 B — the size the fire bodies pad to) and 29
received cmd 111 pickup packets.

What Step 10 built, all without running a match, a live server,
or a login:
  (a) br_engine._BotBrain learns its weapon only from real cmd 111
      pickup packets (on_pickup / best_weapon, mirroring
      toolsudp.on_pickup / best_weapon exactly). No weapon id is
      ever invented; with no weapon picked up, best_weapon() is
      None and a fire command sends nothing.
  (b) br_engine._build_start_fire_body / _build_stop_fire_body are
      byte-identical to the proven game.build_start_fire /
      build_stop_fire builders, and _send_fire_burst sends the
      proven ariyan sequence (switch weapon cmd 108, START_FIRE,
      STOP_FIRE tick + 6) through the same build_packet path the
      Homer skill send already uses.
  (c) "fire" is a gojo_commands.COMMANDS entry; the homer loop in
      play_game_idle polls it once per second and consumes it.
      "shoot" is still unknown and refused with 400.
  (d) The Hub has a real Fire button (Live Bot View, "Fire now")
      on the same endpoint/auth as the other commands.

Honest limits, kept in the code and the feature list: the fire
body contents were NOT decrypted (the TEA session key is not in
the capture), and the tick is the worker's local elapsed-ms tick
(brain.server_time_ms is never set from a server packet in this
worker), not a server-anchored tick — a phone test is what proves
the server accepts a burst. No aim or target selection exists.
"""
import os
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import br_engine  # noqa: E402
import game  # noqa: E402
import gojo_commands  # noqa: E402
import goodx_features  # noqa: E402
import web_flask  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_fire_is_a_command_and_shoot_is_not(tmp_path):
    assert "fire" in gojo_commands.COMMANDS
    assert "shoot" not in gojo_commands.COMMANDS
    assert set(gojo_commands.COMMANDS) == {
        "pause", "resume", "cast_homer_now", "follow_leader", "fire"}
    gojo_commands.write_command(7, "fire", root=tmp_path)
    assert gojo_commands.drain_commands(7, root=tmp_path) == ["fire"]
    # At-most-once: the file is deleted after reading.
    assert gojo_commands.drain_commands(7, root=tmp_path) == []
    for bad in ("shoot", "FIRE", "fire!"):
        with pytest.raises(ValueError):
            gojo_commands.write_command(7, bad, root=tmp_path)
    # A hand-written shoot file is still dropped by the drain.
    (tmp_path / "commands_squad_7.json").write_text('{"command": "shoot"}')
    assert gojo_commands.drain_commands(7, root=tmp_path) == []
    assert not (tmp_path / "commands_squad_7.json").exists()


def test_fire_body_builders_match_proven_game_builders():
    # Same inputs -> byte-identical bodies to game.py's builders.
    for pid, wid, tick in ((12947882969, 12345, 987654),
                           (5722654114, 1, 0),
                           (8543680430, 999999, 4294967295)):
        assert (br_engine._build_start_fire_body(pid, wid, tick)
                == game.build_start_fire(pid, wid, tick))
        assert (br_engine._build_stop_fire_body(pid, wid, 30, tick)
                == game.build_stop_fire(pid, wid, 30, tick))
    # Layout spot-check: 4 varints + 4 zero bytes.
    body = br_engine._build_start_fire_body(1, 2, 3)
    assert body == bytes([1, 2, 3, 1, 0, 0, 0, 0])
    assert br_engine.CMD_START_FIRE == 104
    assert br_engine.CMD_STOP_FIRE == 105
    assert br_engine.CMD_CHANGE_INVENTORY == 108
    assert br_engine.CMD_PICKUP == 111


def test_brain_learns_weapon_only_from_own_pickups():
    pid = 12947882969
    brain = br_engine._BotBrain(pid, [pid], 1)
    assert brain.weapon is None
    assert brain.best_weapon() is None
    assert brain.ammo == br_engine.FIRE_CLIP_SIZE == 30
    # Another player's pickup is ignored, exactly like toolsudp.
    assert brain.on_pickup(pid + 1, 777, 50) is False
    assert brain.weapon is None
    assert brain.inventory == {}
    # Own non-weapon pickup (item_id > 200) is recorded, not held.
    assert brain.on_pickup(pid, 778, 500) is True
    assert brain.inventory == {778: 500}
    assert brain.weapon is None
    # Own weapon pickup becomes the held weapon.
    assert brain.on_pickup(pid, 779, 120) is True
    assert brain.weapon == 779
    assert brain.best_weapon() == 779
    # A second weapon does not replace the held one.
    assert brain.on_pickup(pid, 780, 90) is True
    assert brain.weapon == 779
    assert brain.best_weapon() == 779


def test_br_worker_fire_path_wired_in_source():
    src = (ROOT / "br_engine.py").read_text()
    assert "CMD_START_FIRE = 104" in src
    assert "CMD_STOP_FIRE = 105" in src
    assert "CMD_PICKUP = 111" in src
    assert "def _send_fire_burst" in src
    assert "def _build_start_fire_body" in src
    assert "def _build_stop_fire_body" in src
    assert "fire_now" in src
    assert 'elif _cmd == "fire":' in src
    assert "elif cmd == CMD_PICKUP:" in src
    assert "brain.on_pickup" in src
    assert "def on_pickup" in src
    assert "def best_weapon" in src
    # The tick honesty note: server_time_ms is never fed from a packet.
    assert "server_time_ms is never set from a server packet" in src


def test_real_fire_paths_still_exist_where_claimed():
    toolsudp = (ROOT / "homer_player" / "toolsudp.py").read_text()
    assert "CMD_START_FIRE = 104" in toolsudp
    assert "CMD_STOP_FIRE = 105" in toolsudp
    assert "def fire_burst" in toolsudp
    assert "enemy_in_reach" in toolsudp
    ariyan = (ROOT / "ariyan_br_engine.py").read_text()
    assert "async def combat_revive_worker" in ariyan
    assert "game.CMD_START_FIRE" in ariyan
    assert "game.build_start_fire" in ariyan
    assert "game.CMD_STOP_FIRE" in ariyan
    assert "game.build_stop_fire" in ariyan


def test_features_list_fire_as_in_code():
    by_name = {name: (status, proof)
               for _title, items in goodx_features.SECTIONS
               for name, status, proof in items}
    shoot_status, shoot_proof = by_name["Kill enemy with a gun (shoot command)"]
    assert shoot_status == "In code"
    assert "Step 10" in shoot_proof
    assert "cmd 111" in shoot_proof
    assert "188" in shoot_proof
    assert "NOT decrypted" in shoot_proof
    auto_status, auto_proof = by_name["Auto-fire (parallel mode + CS solo)"]
    assert auto_status == "In code"
    assert "combat_revive_worker" in auto_proof
    assert "fire_burst" in auto_proof
    takeover = {n: s for n, s, _p in goodx_features.TAKEOVER_ACTIONS}
    assert takeover["Kill enemy with a gun (shoot)"] == "works"
    assert len([n for n, s, _p in goodx_features.TAKEOVER_ACTIONS
                if s == "works"]) == 5
    from collections import Counter
    counts = Counter(s for _t, items in goodx_features.SECTIONS
                     for _n, s, _p in items)
    assert counts["Done"] == 7
    # Audit D (2026-12-09): token shop reclassified In code -> Partial.
    assert counts["In code"] == 47  # Like count read reclassified Partial -> In code (fix-all 2026-12-09)  # Stale squad cleanup (2026-12-09): +1 In code
    assert counts["Partial"] == 2  # Like count read reclassified Partial -> In code (fix-all 2026-12-09)
    assert counts["To build"] == 11  # Step 15: Hub CS launch left To build


def test_features_page_has_fire_button():
    client = web_flask.app.test_client()
    r = client.get("/features")
    assert r.status_code == 200
    html = r.data.decode()
    assert "Take over" in html
    assert "Fire now" in html
    assert "Fire</button>" in html or "Fire now</button>" in html
    assert "no Fire button" not in html
    r = client.get("/api/features")
    assert r.status_code == 200
    data = r.get_json()
    status = {f["name"]: f["status"]
              for sec in data["sections"] for f in sec["features"]}
    assert status["Auto-fire (parallel mode + CS solo)"] == "In code"
    assert status["Kill enemy with a gun (shoot command)"] == "In code"
    assert data["total"] == 67  # Stale squad cleanup (2026-12-09): +1 In code


def test_command_endpoint_still_requires_login():
    client = web_flask.app.test_client()
    r = client.post("/api/client/task/1/command", json={"command": "fire"})
    assert r.status_code == 401
