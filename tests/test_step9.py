"""Step 9 — Character / pet choice + glory history.

Checks, all without running a match or a live server:
  (a) Only Homer is a working character choice (102000037 / 5506);
      706 and 1250 are message ids, not skills; 5505/5507 have no
      evidence; no pet exists in the project.
  (b) save_choice() refuses anything but 'homer'; get_choice()
      defaults to Homer.
  (c) glory_history: no live number -> nothing recorded (None, no
      file); a recorded snapshot is one entry per date; corrupt or
      missing file is an empty history; glory.json format is a
      single {"glory": int} counter and is never written here.
  (d) Features list: Glory history is In code, Rank tracking stays
      To build, Character choice is In code, Pet choice is To build.
  (e) Flask test_client: GET /features 200 mentions Character
      choice and Glory history; GET /api/live 200 carries a
      glory_history key.
  (f) Menu option 9 draws, shows Homer, Back + Exit cleanly.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

ROOT = Path(__file__).resolve().parent.parent

import character_choice  # noqa: E402
import glory_history  # noqa: E402
import goodx_features  # noqa: E402
import web_flask  # noqa: E402


def test_only_homer_is_a_working_choice():
    assert character_choice.CHOICES == [{
        "id": "homer", "name": "Homer",
        "character_id": 102000037, "skill_id": 5506,
        "status": "works",
        "proof": character_choice.CHOICES[0]["proof"],
    }]
    assert character_choice.HOMER_CHARACTER_ID == 102000037
    assert character_choice.HOMER_SKILL_ID == 5506
    assert character_choice.PETS == []
    rejected = dict(character_choice.REJECTED_CANDIDATES)
    assert 5506 not in rejected
    assert "message id" in rejected[706]
    assert "message id" in rejected[1250]
    assert "No evidence" in rejected[5505]
    assert "No evidence" in rejected[5507]


def test_save_choice_refuses_anything_but_homer(tmp_path, monkeypatch):
    monkeypatch.setattr(character_choice, "CHOICE_FILE",
                        tmp_path / "character_choice.json")
    with pytest.raises(ValueError):
        character_choice.save_choice("alok")
    with pytest.raises(ValueError):
        character_choice.save_choice("5505")
    saved = character_choice.save_choice("homer")
    assert saved["skill_id"] == 5506
    assert saved["character_id"] == 102000037
    assert character_choice.get_choice()["id"] == "homer"


def test_get_choice_defaults_to_homer(tmp_path, monkeypatch):
    monkeypatch.setattr(character_choice, "CHOICE_FILE",
                        tmp_path / "missing.json")
    assert character_choice.get_choice()["skill_id"] == 5506


def test_no_snapshot_without_a_live_read(tmp_path, monkeypatch):
    monkeypatch.setattr(glory_history, "HISTORY_FILE",
                        tmp_path / "glory_history.json")
    # glory_live cache is empty in this process: no read ever landed.
    assert glory_history.record_snapshot() is None
    assert not (tmp_path / "glory_history.json").exists()
    assert glory_history.history_summary()["days"] == 0
    assert glory_history.history_summary()["change"] is None


def test_history_one_entry_per_date(tmp_path, monkeypatch):
    monkeypatch.setattr(glory_history, "HISTORY_FILE",
                        tmp_path / "glory_history.json")

    class _FakeLive:
        def __init__(self):
            self.total = 700
            self.per_bot = {"5722654114": 300}

        def get_total(self):
            return self.total

        def get_per_bot(self):
            return dict(self.per_bot)

    fake = _FakeLive()
    monkeypatch.setitem(sys.modules, "glory_live", fake)
    first = glory_history.record_snapshot()
    assert first is not None and first["total"] == 700
    fake.total = 704
    fake.per_bot = {"5722654114": 304}
    second = glory_history.record_snapshot()
    assert second["total"] == 704
    data = json.loads((tmp_path / "glory_history.json").read_text())
    assert len(data["snapshots"]) == 1  # same day: updated, not duplicated
    assert data["snapshots"][0]["total"] == 704
    assert data["snapshots"][0]["per_bot"] == {"5722654114": 304}
    summary = glory_history.history_summary()
    assert summary["days"] == 1
    assert summary["change"] == 0  # one day only: first == last
    # Corrupt file -> empty history, never raises.
    (tmp_path / "glory_history.json").write_text("{not json")
    assert glory_history.load_history()["snapshots"] == []


def test_features_entries_step9():
    by_name = {n: s for _t, items in goodx_features.SECTIONS
               for n, s, _p in items}
    assert by_name["Glory history / chart"] == "In code"
    assert by_name["Rank tracking"] == "To build"
    assert by_name["Character choice (Homer, menu option 9)"] == "In code"
    assert by_name["Pet choice"] == "To build"
    assert by_name["Other 64 characters' skills"] == "To build"
    proofs = {n: p for _t, items in goodx_features.SECTIONS
              for n, _s, p in items}
    assert "no rank endpoint" in proofs["Rank tracking"].lower()
    names = [n for _t, items in goodx_features.SECTIONS
             for n, _s, _p in items]
    assert len(names) == len(set(names))  # no duplicate feature names
    snap = goodx_features.build_live_snapshot()
    assert "glory_history" in snap
    assert snap["glory_history"]["days"] >= 0


def test_features_page_and_live_carry_step9():
    client = web_flask.app.test_client()
    r = client.get("/features")
    assert r.status_code == 200
    assert "Character choice" in r.get_data(as_text=True)
    assert "Glory history" in r.get_data(as_text=True)
    live = client.get("/api/live")
    assert live.status_code == 200
    data = live.get_json()
    assert "glory_history" in data
    assert set(data["glory_history"]) >= {"days", "first", "last", "change"}


def test_menu_option_9_draws():
    env = dict(os.environ)
    env["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"
    proc = subprocess.run(
        [sys.executable, "gojo_menu.py"],
        input="9\n0\n0\n", capture_output=True, text=True,
        cwd=str(ROOT), env=env, timeout=30)
    assert proc.returncode == 0
    assert "Homer" in proc.stdout
    assert "Character & Glory" in proc.stdout
