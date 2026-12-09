"""Audit B — the daily report must surface unconfirmed matches.

glory_track.parse_log() counts exit-76 matches (ended WITHOUT server
confirmation) in a separate `unconfirmed_total` bucket — neither
finished nor failed. _matches_part() used to drop that bucket, so the
report's "X played, Y finished, Z failed" did not add up and the
unconfirmed matches silently vanished.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import daily_report
import glory_track


def _fake_stats(monkeypatch, stats):
    monkeypatch.setattr(glory_track, "find_log", lambda: "/tmp/fake.log")
    monkeypatch.setattr(glory_track, "parse_log", lambda log: stats)
    monkeypatch.setattr(Path, "exists", lambda self: True)


def test_unconfirmed_matches_surface_in_report(monkeypatch):
    _fake_stats(monkeypatch, {"matches": 3, "done": 1, "failed_total": 1,
                              "unconfirmed_total": 1, "rounds": 4,
                              "bots": ["GOJO_X"], "in_match": {},
                              "finished": {}, "failed": {}})
    part = daily_report._matches_part()
    assert part["unconfirmed"] == 1
    assert part["finished"] + part["failed"] + part["unconfirmed"] == 3
    text = daily_report.render_markdown(
        {"date": "2026-12-09", "guild": "ANIMEHUN",
         "glory": {"total": None}, "matches": part,
         "generated_at": "2026-12-09T00:00:00+00:00"})
    assert "ended without server confirmation (exit 76)" in text


def test_no_unconfirmed_line_when_none(monkeypatch):
    _fake_stats(monkeypatch, {"matches": 2, "done": 2, "failed_total": 0,
                              "unconfirmed_total": 0, "rounds": 2,
                              "bots": [], "in_match": {},
                              "finished": {}, "failed": {}})
    part = daily_report._matches_part()
    assert part["unconfirmed"] == 0
    text = daily_report.render_markdown(
        {"date": "2026-12-09", "guild": "ANIMEHUN",
         "glory": {"total": None}, "matches": part,
         "generated_at": "2026-12-09T00:00:00+00:00"})
    assert "exit 76" not in text
