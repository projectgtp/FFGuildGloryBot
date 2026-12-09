"""Coordinator merge fixes — full-project sweep 2026-12-09.

Covers only the fixes the coordinator applied while merging the four
sweep teams (security / correctness / reliability / UI). The teams'
own fixes keep their own tests in test_sweep_security.py,
test_sweep_correctness.py, test_sweep_reliability.py and
test_sweep_ui.py. Dummy env only. No network, no real accounts,
no live server.

  M1  gojo_like AES key/IV moved from hardcoded constants to env vars
      GOJO_LIKE_AES_KEY_HEX / GOJO_LIKE_AES_IV_HEX (lazy load, fail
      fast naming the var); _encrypt round-trips with dummy vars
  M2  db.refund_squad_token_once pays at most once (token_refunded
      marker, one transaction); second call pays nothing
  M3  db.claim_squad_task claims once per process; a second claim is
      refused; a stale claim (old heartbeat + dead pid) can be taken
  M4  squad_runner both refund sites use refund_squad_token_once;
      pipeline entry claims the task via db.claim_squad_task
  M5  probe_clan_glory reads glory from type-1 activity events only
      (no totalActivity / weeklyActivity placeholder reads)
  M6  ariyan_parallel_app stats report the finished-matches counter
      honestly (total_matches_finished) and total_glory is None
  M7  .gitignore covers *.pem / *.key / *.p12 / .accs-* / *.lock /
      atomic-write tmp files
"""
import binascii
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
os.environ.setdefault("GOJO_STORAGE_KEY", "11" * 32)  # dummy 64-hex key


def _use_tmp_db(tmp_path, monkeypatch, name="merge.db"):
    import db
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / name))
    monkeypatch.delenv("GOJO_ADMIN_USER", raising=False)
    monkeypatch.delenv("GOJO_ADMIN_PASSWORD", raising=False)
    db.init_db()
    return db


def _make_task(db, user_id):
    return db.create_squad_task_and_deduct(user_id, "BD", "3092262952",
                                           "ANIMEHUN")


# ---------------------------------------------------------------- M1
def test_like_key_missing_env_fails_fast(monkeypatch):
    import gojo_like
    monkeypatch.delenv("GOJO_LIKE_AES_KEY_HEX", raising=False)
    monkeypatch.delenv("GOJO_LIKE_AES_IV_HEX", raising=False)
    gojo_like._LIKE_KEY_CACHE = None
    with pytest.raises(RuntimeError, match="GOJO_LIKE_AES_KEY_HEX"):
        gojo_like._encrypt(b"hello world 1234")


def test_like_key_dummy_env_round_trips(monkeypatch):
    import gojo_like
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    monkeypatch.setenv("GOJO_LIKE_AES_KEY_HEX", "aa" * 16)
    monkeypatch.setenv("GOJO_LIKE_AES_IV_HEX", "bb" * 16)
    gojo_like._LIKE_KEY_CACHE = None
    ct = gojo_like._encrypt(b"hello world 1234")
    raw = binascii.unhexlify(ct)
    pt = unpad(AES.new(bytes.fromhex("aa" * 16), AES.MODE_CBC,
                       bytes.fromhex("bb" * 16)).decrypt(raw), AES.block_size)
    assert pt == b"hello world 1234"


def test_like_hardcoded_key_gone_from_source():
    src = (ROOT / "gojo_like.py").read_text()
    assert "_LIKE_AES_KEY = b" not in src
    assert "_LIKE_AES_IV = b" not in src
    assert "GOJO_LIKE_AES_KEY_HEX" in src


# ---------------------------------------------------------------- M2
def test_refund_token_once_pays_once(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("m2user", "password123", initial_tokens=10)
    task = _make_task(db, user["id"])
    assert db.get_user_by_id(user["id"])["tokens"] == 9
    assert db.refund_squad_token_once(task["id"], user["id"]) is True
    assert db.get_user_by_id(user["id"])["tokens"] == 10
    assert db.refund_squad_token_once(task["id"], user["id"]) is False
    assert db.get_user_by_id(user["id"])["tokens"] == 10
    assert db.refund_squad_token_once(task["id"], user["id"]) is False
    assert db.get_user_by_id(user["id"])["tokens"] == 10


def test_token_refunded_column_exists_after_init(tmp_path, monkeypatch):
    import sqlite3
    db = _use_tmp_db(tmp_path, monkeypatch)
    conn = sqlite3.connect(str(tmp_path / "merge.db"))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(squad_tasks)")]
    conn.close()
    assert "token_refunded" in cols


# ---------------------------------------------------------------- M3
def test_claim_task_once_then_refused(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("m3user", "password123", initial_tokens=10)
    task = _make_task(db, user["id"])
    assert db.claim_squad_task(task["id"], os.getpid()) is True
    assert db.claim_squad_task(task["id"], os.getpid()) is False
    # Another live pid is refused too while the claim is fresh.
    assert db.claim_squad_task(task["id"], os.getpid() + 1) is False


def test_claim_stale_takeover(tmp_path, monkeypatch):
    import sqlite3
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("m3buser", "password123", initial_tokens=10)
    task = _make_task(db, user["id"])
    assert db.claim_squad_task(task["id"], os.getpid()) is True
    # Age the heartbeat past the 10-min window and point the pid at
    # a pid that cannot exist, so the claim is stale, not owned.
    conn = sqlite3.connect(str(tmp_path / "merge.db"))
    conn.execute(
        "UPDATE squad_tasks SET last_heartbeat = ?, worker_pid = ? "
        "WHERE id = ?", (time.time() - 3600, 99999999, task["id"]))
    conn.commit()
    conn.close()
    assert db.claim_squad_task(task["id"], os.getpid()) is True


def test_claim_refuses_finished_task(tmp_path, monkeypatch):
    db = _use_tmp_db(tmp_path, monkeypatch)
    user = db.create_user("m3cuser", "password123", initial_tokens=10)
    task = _make_task(db, user["id"])
    db.update_squad_task(task["id"], status="completed")
    assert db.claim_squad_task(task["id"], os.getpid()) is False


# ---------------------------------------------------------------- M4
def test_squad_runner_refund_sites_use_marker():
    src = (ROOT / "squad_runner.py").read_text()
    assert src.count("refund_squad_token_once(task_id, user_id)") == 2
    assert "db.update_user_tokens(user_id, 1)" not in src
    assert "db.claim_squad_task(task_id, os.getpid())" in src


# ---------------------------------------------------------------- M5
def test_probe_reads_events_not_placeholders():
    import infoClan_pb2
    import probe_clan_glory
    pb = infoClan_pb2.GuildInfoResponse()
    pb.guildInfo.clanId = 3092262952
    pb.guildInfo.clanName = "ANIMEHUN"
    pb.guildInfo.clanLevel = 2
    pb.guildInfo.capacity = 35
    pb.guildInfo.memberNum = 22
    ev = pb.events.add()
    ev.uid = 8543680430
    ev.amount = 306
    ev.type = 1
    ev.timestamp = 1700000000
    ev2 = pb.events.add()
    ev2.uid = 8543680585
    ev2.amount = 214
    ev2.type = 1
    ev2.timestamp = 1700000000
    ev3 = pb.events.add()
    ev3.uid = 8543680430
    ev3.amount = 5
    ev3.type = 2  # not glory
    ev3.timestamp = 1700000000
    parsed, how = probe_clan_glory.try_parse(pb.SerializeToString())
    assert how == "plain"
    assert parsed.guildInfo.clanLevel == 2
    assert parsed.guildInfo.capacity == 35
    assert parsed.guildInfo.memberNum == 22
    glory = sum(int(e.amount) for e in parsed.events if int(e.type) == 1)
    assert glory == 520
    # Strip comments: the explanatory comment names the old fields
    # as history; what must be gone is reading them as live data.
    import io
    import tokenize
    src = "".join(
        t.string for t in tokenize.generate_tokens(
            io.StringIO((ROOT / "probe_clan_glory.py").read_text()).readline)
        if t.type != tokenize.COMMENT)
    assert 'print(f"Total glory (totalActivity)' not in src
    assert 'print(f"Weekly glory (weeklyActivity)' not in src
    assert "gi.totalActivity" not in src
    assert "gi.weeklyActivity" not in src
    assert "GetClanMembers layout is unproven" in src


# ---------------------------------------------------------------- M6
def test_parallel_stats_glory_honest():
    src = (ROOT / "ariyan_parallel_app.py").read_text()
    assert '"total_matches_finished": _load_glory()' in src
    assert '"total_glory": _load_glory()' not in src
    eng = (ROOT / "ariyan_br_engine.py").read_text()
    assert "MATCH FINISHED" in eng
    assert 'print_success(f"GLORY +{n} => TOTAL: {total}")' not in eng


# ---------------------------------------------------------------- M7
def test_gitignore_covers_key_material():
    gi = (ROOT / ".gitignore").read_text()
    for pat in ("*.pem", "*.key", "*.p12", ".accs-*", "*.lock",
                ".commands_squad_*.tmp", ".token_cache.json.tmp"):
        assert pat in gi, pat
