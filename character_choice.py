#!/usr/bin/env python3
"""Character / pet choice — Step 9 (2026-12-09).

FF has 67 characters (65 with a skill: 1 active + up to 3 passive)
and 27 pets. This project only plays ONE of them, and this module
says so honestly instead of offering a choice that does not work.

What is proven, checked statically:
- Homer ONLY. Character 102000037, skill 5506. Proven by capture
  decode (use_homer.py: "FIXED: was 706, now 5506 (from capture
  decode)") and used everywhere: homer_config.HOMER_CHARACTER /
  SKILL_HOMER, homer_equip.py preset 1, app.py Homer preset 1,
  br_engine.KNOWN_ACTIVE_SKILLS = (5506,), homer_player/skilluse.py
  HomorSkill() defaults to SKILL_ID_CANDIDATES[0] = 5506.
- The other SKILL_ID_CANDIDATES entries are NOT skills and are
  never offered as choices:
  - 706  = RUDP_TELEPORTDOOR_USE (message_ids.py) — a message id,
    not a skill. It was the old wrong value, fixed to 5506.
  - 1250 = RUDP_S2C_CabinWaitingPassTime (message_ids.py) — also
    a message id, not a skill.
  - 5505, 5507 = no evidence anywhere in the project that they
    are skills (no character id, no equip packet, no capture).
    Unverified, so not offered.
- Pets: NO pet code anywhere in the project (no pet id, no equip
  packet, no select call). "Pet choice" stays To build.
- Other 64 characters: no character ids, no equip packets, no
  skill ids in the project. To build, never a working choice.

The choice file (character_choice.json) is only a record of the
pick the user made in the menu. It does NOT change how a run
picks its skill: HomorSkill() and the Homer preset already
hard-code 5506 / 102000037, so Homer is the default everywhere
with or without this file. Nothing here rewrites a runner.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHOICE_FILE = ROOT / "character_choice.json"

HOMER_CHARACTER_ID = 102000037
HOMER_SKILL_ID = 5506

# The only working choice. One entry, on purpose.
CHOICES = [
    {
        "id": "homer",
        "name": "Homer",
        "character_id": HOMER_CHARACTER_ID,
        "skill_id": HOMER_SKILL_ID,
        "status": "works",
        "proof": "Character 102000037, skill 5506 — capture-decoded, "
                 "Homer preset 1 everywhere (homer_config, homer_equip, "
                 "app.py, br_engine KNOWN_ACTIVE_SKILLS). Default.",
    },
]

# Candidate ids that appear in code but are NOT skills / NOT proven.
# Kept visible so nobody re-offers them as a choice by mistake.
REJECTED_CANDIDATES = [
    (706, "RUDP_TELEPORTDOOR_USE in message_ids.py — a message id, "
          "not a skill. The old wrong value, fixed to 5506."),
    (1250, "RUDP_S2C_CabinWaitingPassTime in message_ids.py — a "
           "message id, not a skill."),
    (5505, "No evidence anywhere in the project — no character id, "
           "no equip packet, no capture. Unverified."),
    (5507, "No evidence anywhere in the project — no character id, "
           "no equip packet, no capture. Unverified."),
]

PETS = []  # No pet code anywhere in the project.


def get_choice():
    """The saved pick, or the Homer default if none was ever saved."""
    try:
        data = json.loads(CHOICE_FILE.read_text())
        if isinstance(data, dict) and data.get("id") == "homer":
            return dict(CHOICES[0], set_at=data.get("set_at"))
    except Exception:
        pass
    return dict(CHOICES[0], set_at=None)


def save_choice(choice_id):
    """Save a pick. Only 'homer' is a real choice — anything else
    raises ValueError instead of writing a fake choice to disk."""
    if choice_id != "homer":
        raise ValueError(
            f"No such working character choice: {choice_id!r}. "
            "Only 'homer' (character 102000037, skill 5506) has "
            "code behind it. Other characters and pets are To build.")
    data = {
        "id": "homer",
        "name": "Homer",
        "character_id": HOMER_CHARACTER_ID,
        "skill_id": HOMER_SKILL_ID,
        "set_at": datetime.now(timezone.utc).isoformat(),
    }
    tmp = CHOICE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CHOICE_FILE)
    return data
