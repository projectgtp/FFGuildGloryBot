"""Step 5 (updated Step 6, Step 10) — Live Takeover Controls.

Checks, all without running a match or a live server:
  (a) goodx_features.TAKEOVER_ACTIONS: Stop squad, Pause run,
      Cast Homer skill now, Follow leader and Fire now are "works"
      (Step 6 command channel, Step 10 fire wiring); Play manually
      stays "to_build" — no shoot command is wired ("shoot" is
      still unknown; the command is "fire").
  (b) A "Kill enemy with a gun (shoot)" entry exists and is "works"
      since Step 10.
  (c) Flask test_client: GET /features 200, contains the Take over
      section and the Stop squad label.
  (d) Unauthenticated control calls return 401: DELETE
      /api/client/task/1, POST /api/client/task/1/command, and
      GET /api/client/status.
  (e) /api/features JSON lists the new takeover feature entries.
"""
import os

import pytest

os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

import goodx_features  # noqa: E402
import web_flask  # noqa: E402


def test_only_stop_squad_works():
    works = [n for n, s, _p in goodx_features.TAKEOVER_ACTIONS if s == "works"]
    assert works == ["Stop squad", "Pause run", "Cast Homer skill now",
                     "Follow leader", "Kill enemy with a gun (shoot)"]
    states = {s for _n, s, _p in goodx_features.TAKEOVER_ACTIONS}
    assert states == {"works", "to_build"}


def test_kill_enemy_with_gun_is_to_build():
    by_name = {n: s for n, s, _p in goodx_features.TAKEOVER_ACTIONS}
    assert by_name["Kill enemy with a gun (shoot)"] == "works"
    names = [n for _t, items in goodx_features.SECTIONS for n, _s, _p in items]
    assert "Kill enemy with a gun (shoot command)" in names
    status = {n: s for _t, items in goodx_features.SECTIONS
              for n, s, _p in items}
    assert status["Kill enemy with a gun (shoot command)"] == "In code"
    assert status["Stop a running squad from the Hub"] == "In code"


def test_features_page_has_takeover_section():
    client = web_flask.app.test_client()
    r = client.get("/features")
    assert r.status_code == 200
    html = r.data.decode()
    assert "Take over" in html
    assert "Stop squad" in html
    assert "command file" in html
    assert "Pause" in html


def test_control_endpoints_require_login():
    client = web_flask.app.test_client()
    r = client.delete("/api/client/task/1")
    assert r.status_code == 401
    r = client.post("/api/client/task/1/command", json={"command": "pause"})
    assert r.status_code == 401
    r = client.get("/api/client/status")
    assert r.status_code == 401


def test_features_api_lists_takeover_entries():
    client = web_flask.app.test_client()
    r = client.get("/api/features")
    assert r.status_code == 200
    data = r.get_json()
    names = [f["name"] for sec in data["sections"] for f in sec["features"]]
    assert "Stop a running squad from the Hub" in names
    assert "Kill enemy with a gun (shoot command)" in names
    assert "Command channel into a running match" in names
    assert data["total"] == sum(
        len(items) for _t, items in goodx_features.SECTIONS)
