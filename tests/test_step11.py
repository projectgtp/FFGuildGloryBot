"""Step 11 — scheduler + daily report + auto backup.

Checks, all without running a match or a live server:
  (a) scheduler: bad time / bad days / bad hours raise and save
      nothing; a due schedule (time passed, not run today) is
      due, mark_run() clears it, clear_schedule() disables it,
      next_run() points at the next scheduled day; the launch
      command is the EXISTING entry point (main.py --termux,
      region BD, guild 3092262952); check_and_launch() with
      launch=False never starts anything.
  (b) daily report: with no history and no log, every number is
      'not recorded' — nothing is invented; with a fabricated
      history the change is today minus the previous recorded
      day; save/load round-trips the Markdown file.
  (c) backup: only the listed files are copied, a missing file
      is listed as missing, the manifest carries sha256 per file,
      .env / gojo.db are never copied; restore needs confirm=True
      and refuses a tampered backup.
  (d) Features list: scheduler, daily report and local backup
      are In code; backup upload to GitHub stays To build.
  (e) Flask test_client: GET /features 200 mentions Scheduler,
      Daily report and Backup; GET /api/live 200 carries
      daily_report and schedule keys.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

ROOT = Path(__file__).resolve().parent.parent

import backup as backup_mod  # noqa: E402
import daily_report  # noqa: E402
import goodx_features  # noqa: E402
import scheduler  # noqa: E402
import web_flask  # noqa: E402


def test_scheduler_rejects_bad_input(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    with pytest.raises(ValueError):
        scheduler.set_schedule("25:00")
    with pytest.raises(ValueError):
        scheduler.set_schedule("08:00", days=["Funday"])
    with pytest.raises(ValueError):
        scheduler.set_schedule("08:00", hours=99)
    assert not (tmp_path / "schedule.json").exists()


def test_scheduler_due_then_marked_then_next(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    scheduler.set_schedule("08:00", days="daily", hours=2)
    monday = datetime(2026, 12, 14, 9, 0)  # a Monday, after 08:00
    assert scheduler.is_due(monday) is True
    assert scheduler.next_run(datetime(2026, 12, 14, 7, 0)) == \
        datetime(2026, 12, 14, 8, 0)
    scheduler.mark_run(monday.date())
    assert scheduler.is_due(monday) is False
    nxt = scheduler.next_run(monday)
    assert nxt is not None and nxt.date().isoformat() == "2026-12-15"
    scheduler.clear_schedule()
    assert scheduler.is_due(monday) is False
    assert scheduler.next_run(monday) is None


def test_scheduler_launch_uses_existing_entry(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler, "SCHEDULE_FILE",
                        tmp_path / "schedule.json")
    scheduler.set_schedule("08:00", days="daily", hours=2)
    cmd = scheduler.launch_command()
    assert cmd[1].endswith("main.py")
    assert "--termux" in cmd
    assert "3092262952" in cmd and "BD" in cmd
    # check without launch never starts anything
    res = scheduler.check_and_launch(launch=False)
    assert res["launched"] is False
    assert res["command"] == cmd


def test_daily_report_invents_nothing():
    part = daily_report._glory_part({"snapshots": []})
    assert part["total"] is None and part["change"] is None
    text = daily_report.render_markdown({
        "date": "2026-12-09", "guild": "3092262952",
        "glory": {"total": None, "change": None, "previous": None,
                  "previous_date": None, "days": 0},
        "matches": None, "likes": None,
        "generated_at": "2026-12-09T00:00:00+00:00"})
    assert "not recorded" in text
    assert "Glory: not recorded" in text
    assert "Likes: not recorded" in text


def test_daily_report_change_is_today_minus_previous():
    # Snapshots are dated in UTC (glory_history.record_snapshot
    # uses datetime.now(timezone.utc)); _glory_part matches on the
    # UTC date too. Dating the snapshot with the local date fails
    # near midnight (Dhaka is UTC+6, so local Dec 10 is still UTC
    # Dec 9) — a flake found 2026-12-10 00:01 Dhaka.
    today = datetime.now(timezone.utc).date().isoformat()
    history = {"snapshots": [
        {"date": "2026-12-08", "total": 600, "per_bot": {}},
        {"date": today, "total": 704, "per_bot": {"1": 704}}]}
    part = daily_report._glory_part(history)
    assert part["total"] == 704
    assert part["change"] == 104
    assert part["previous"] == 600
    assert part["is_today"] is True


def test_daily_report_save_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(daily_report, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(daily_report, "ROOT", tmp_path)
    report, path = daily_report.save_daily_report()
    assert path.exists()
    assert daily_report.load_daily_report() is not None
    assert report["date"] in daily_report.load_daily_report()
    assert daily_report.load_daily_report("1999-01-01") is None


def test_backup_copies_listed_files_and_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT",
                        tmp_path / "backups")
    (tmp_path / "account_bd.json").write_text('{"a": 1}')
    (tmp_path / "glory_history.json").write_text('{"snapshots": []}')
    (tmp_path / ".env").write_text("GOJO_SECRET_HEX=deadbeef")
    (tmp_path / "gojo.db").write_bytes(b"sqlite")
    result = backup_mod.backup_now()
    assert "account_bd.json" in result["files"]
    assert "glory_history.json" in result["files"]
    assert "like_pool.json" in result["missing"]
    manifest = json.loads(
        (tmp_path / "backups" / result["dir"] /
         "manifest.json").read_text())
    assert manifest["files"]["account_bd.json"]["sha256"]
    dest = tmp_path / "backups" / result["dir"]
    assert not (dest / ".env").exists()
    assert not (dest / "gojo.db").exists()
    assert backup_mod.list_backups() == [result["dir"]]


def test_backup_restore_needs_confirm_and_refuses_tamper(
        tmp_path, monkeypatch):
    monkeypatch.setattr(backup_mod, "ROOT", tmp_path)
    monkeypatch.setattr(backup_mod, "BACKUP_ROOT",
                        tmp_path / "backups")
    (tmp_path / "account_bd.json").write_text('{"a": 1}')
    result = backup_mod.backup_now()
    with pytest.raises(ValueError):
        backup_mod.restore_backup(result["dir"], confirm=False)
    # Tamper with the backed-up copy: restore must refuse.
    dest = tmp_path / "backups" / result["dir"]
    (dest / "account_bd.json").write_text('{"a": 2}')
    with pytest.raises(ValueError):
        backup_mod.restore_backup(result["dir"], confirm=True)
    # Untampered copy restores fine.
    (dest / "account_bd.json").write_text('{"a": 1}')
    (tmp_path / "account_bd.json").write_text('{"a": 9}')
    out = backup_mod.restore_backup(result["dir"], confirm=True)
    assert "account_bd.json" in out["restored"]
    assert (tmp_path / "account_bd.json").read_text() == '{"a": 1}'


def test_features_list_step11():
    items = {name: (status, proof)
             for _t, entries in goodx_features.SECTIONS
             for name, status, proof in entries}
    assert items["Match scheduler (run at a set time)"][0] == "In code"
    assert items["Daily report"][0] == "In code"
    assert items["Auto backup (local)"][0] == "In code"
    assert items["Backup upload to GitHub"][0] == "To build"
    summary = goodx_features.features_summary()
    assert summary["total"] == 82  # Step 21 (2026-12-10): +1 In code (concurrent match stacking)
    # Audit D (2026-12-09): token shop reclassified In code -> Partial —
    # its endpoints exist but no dashboard UI calls them, so it is not
    # a working dashboard feature. In code 46 -> 45, Partial 2 -> 3.
    assert summary["counts"]["In code"] == 62  # Step 21 (2026-12-10): +1 In code (concurrent match stacking)
    assert summary["counts"]["Partial"] == 2  # Like count read reclassified Partial -> In code (fix-all 2026-12-09)
    assert summary["counts"]["To build"] == 11  # (Hub CS launch left To build)


def test_flask_features_and_live_step11():
    client = web_flask.app.test_client()
    assert client.get("/features").status_code == 200
    page = client.get("/features").get_data(as_text=True)
    for word in ("Match scheduler", "Daily report",
                 "Auto backup (local)"):
        assert word in page
    live = client.get("/api/live").get_json()
    assert "daily_report" in live
    assert "schedule" in live
    assert live["schedule"]["enabled"] in (True, False)
