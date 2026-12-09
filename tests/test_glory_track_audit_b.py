"""Audit B — glory_track.parse_log must read the log formats the runners
actually write (2026-12-09).

Before this fix the patterns matched NO current log line ("Match #N
Done (exit code C)", "Round #N:", "Bot In Match => NAME"), so
parse_log() on the real Dec 8 run log returned 0 matches / 0 rounds /
no bots while the log held 27 match lines — and the daily report
printed "0 played". These tests pin the current formats plus the
legacy one, and the real log file.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import glory_track


def _parse(text, tmp_path, name="run.log"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return glory_track.parse_log(str(p))


def test_new_done_exit_0_is_finished(tmp_path):
    s = _parse(
        "[22:35:45] [24/7 Fast] Match #1 Done (exit code 0). Live glory refresh triggered.\n",
        tmp_path)
    assert s["matches"] == 1 and s["done"] == 1 and s["failed_total"] == 0
    assert s["unconfirmed_total"] == 0


def test_new_done_exit_1_is_failed_not_finished(tmp_path):
    # The old runner printed "Done" for every exit; the CODE is the truth.
    s = _parse(
        "[22:35:45] [24/7 Fast] Match #1 Done (exit code 1). Glory not measured.\n",
        tmp_path)
    assert s["matches"] == 1 and s["done"] == 0 and s["failed_total"] == 1


def test_new_unconfirmed_and_worker_failed(tmp_path):
    s = _parse(
        "[24/7] Match #2 ended WITHOUT server confirmation (exit code 76: local sessions ended, cmd103 not seen for every member) — NOT counted as a finished match.\n"
        "[24/7] Match #3 worker failed (exit code 1) — NOT counted as a finished match.\n",
        tmp_path)
    assert s["matches"] == 2
    assert s["done"] == 0
    assert s["unconfirmed_total"] == 1
    assert s["failed_total"] == 1


def test_legacy_done_format_still_parses(tmp_path):
    s = _parse("Match #4 done, exit code 0\nMatch #5 done, exit code 1\n", tmp_path)
    assert s["matches"] == 2 and s["done"] == 1 and s["failed_total"] == 1


def test_rounds_and_bot_discovery(tmp_path):
    s = _parse(
        "[Guild Join] [1/4] Sending request for UID 8543412653 (GOJO_BGN40Q) to Guild 3092262952...\n"
        "WARNING db: GOJO_ADMIN_USER / GOJO_ADMIN_PASSWORD not set - no default admin created.\n"
        "[24/7 Fast-Queue] Round #1: Parallel session auth for all 4 IDs...\n"
        "[+] [OK] 19372013359 | GOJO_BGN40Q | Lvl2\n"
        "[24/7 Live] Round #1: Rapid matchmaker active. Homer skill enabled. Match starting...\n"
        "[24/7 Fast] Match #1 Done (exit code 0). Live glory refresh triggered.\n",
        tmp_path)
    assert s["rounds"] == 1
    assert s["bots"] == ["GOJO_BGN40Q"]  # GOJO_ADMIN is not a bot
    assert s["in_match"]["GOJO_BGN40Q"] == 1
    assert s["finished"]["GOJO_BGN40Q"] == 1


def test_real_dec8_log_parses(tmp_path):
    # The real run log the old parser reported as empty: 27 "Match #N
    # Done (exit code 1)" lines, 28 rounds, 4 bots.
    s = glory_track.parse_log(str(ROOT / "live-run-2026-12-08.log"))
    assert s["matches"] == 27
    assert s["done"] == 0
    assert s["failed_total"] == 27
    assert s["rounds"] == 28
    assert s["bots"] == ["GOJO_BGN40Q", "GOJO_QPPXPU", "GOJO_W7BE7X", "GOJO_HOFPT5"]
