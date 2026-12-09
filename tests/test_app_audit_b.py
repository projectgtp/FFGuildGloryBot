"""Audit B — app.py: stable device identity + preflight optionality.

1. login() never used match_device()/match_profile()/
   match_reported_ip(), so every login presented a fresh random
   device id. login() now resolves the stable values itself.
2. ensure_requirements() treated fastapi/uvicorn as required, so
   `main.py --cli` hard-exited on Termux where they cannot be
   installed — even though the CLI never imports them.
"""
import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app


@pytest.fixture()
def rotation_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DEVICE_ROTATION_FILE", tmp_path / "device_rotation.json")
    return tmp_path / "device_rotation.json"


def _fake_login(monkeypatch):
    captured = []

    async def fake(uid, password, region, **kwargs):
        captured.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(app.nggl, "process_account_uid_pass", fake)
    return captured


def test_login_uses_stable_device_across_logins(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    rec = {"uid": "8543412653", "pass": "pw", "region": "BD"}
    asyncio.run(app.login(rec))
    asyncio.run(app.login(rec))
    assert len(captured) == 2
    first, second = captured
    assert first["device_id"] and first["device_id"] == second["device_id"]
    # One account, ONE device, permanent: the stored profile is sent
    # on every login (random once, then fixed), never None, never
    # re-picked per login.
    assert first["device_profile"] is not None
    assert first["device_profile"] == second["device_profile"]
    assert first["device_profile"] == app.match_profile(rec)
    assert second["device_profile"] == app.match_profile(rec)
    assert first["reported_ip"] and first["reported_ip"] == second["reported_ip"]
    # The rotation store is created, private, and holds the stable id.
    assert rotation_file.exists()
    assert oct(rotation_file.stat().st_mode & 0o777) == "0o600"


def test_login_falls_back_when_rotation_store_breaks(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    monkeypatch.setattr(app, "match_device", lambda rec: (_ for _ in ()).throw(ValueError("bad stored profile")))
    rec = {"uid": "8543412653", "pass": "pw", "region": "BD"}
    assert asyncio.run(app.login(rec)) == {"ok": True}
    # Fallback: the old fresh-device call shape (no device kwargs).
    assert captured[0] == {}


def test_login_explicit_device_args_win(rotation_file, monkeypatch):
    captured = _fake_login(monkeypatch)
    rec = {"uid": "8543412653", "pass": "pw", "region": "BD"}
    asyncio.run(app.login(rec, device_id="Google|explicit",
                          device_profile={"resolution": (1280, 720)},
                          reported_ip="1.2.3.4"))
    assert captured[0]["device_id"] == "Google|explicit"
    assert captured[0]["reported_ip"] == "1.2.3.4"
    # No rotation file created: explicit args never touch the store.
    assert not rotation_file.exists()


def test_preflight_web_only_packages_are_optional(monkeypatch):
    monkeypatch.setattr(app, "_missing_requirements",
                        lambda path: ["fastapi", "uvicorn"])
    app.ensure_requirements()  # must not raise SystemExit


def test_preflight_still_exits_when_required_missing(monkeypatch):
    monkeypatch.setattr(app, "_missing_requirements",
                        lambda path: ["httpx"])
    with pytest.raises(SystemExit):
        app.ensure_requirements()
