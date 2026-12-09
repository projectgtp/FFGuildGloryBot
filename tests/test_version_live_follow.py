"""MajorLogin version pin: follow the live version-config value.

2026-12-09: every bot login 400s, old and new, while the like path
(1.132.21, a different version scheme) still logs in. The old
nggl_core.version_config fetched the live remote_version and then
threw it away (`FORCED_CLIENT_VERSION or j.get("remote_version")`),
so the 2.133.21 pin always won — even after the server moved on
(homer_player/autoupdate already proved in-code that sending a
version "the server had already moved past" breaks login).

These tests pin the fix, all without a live server or real accounts:
version_config returns the live remote_version, falls back to the
pin when the live value is missing / malformed / echoes the Play
Store app version, memoises a live read, never memoises a fallback,
and the IND MajorLogin payload (major_login_profile.build_fields)
actually carries the live version in field 7. The cache-compat
check is made against the live version too, so a session minted
under a newer live version is not rejected the next run.
"""
import asyncio
import base64
import json
import os
import time

import pytest

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import major_login_profile
import nggl_core


class _FakeResp:
    def __init__(self, payload=None, boom=False):
        self._payload = payload
        self._boom = boom

    def raise_for_status(self):
        if self._boom:
            raise RuntimeError("network down")

    def json(self):
        return dict(self._payload or {})


class _FakeClient:
    def __init__(self, payload=None, boom=False):
        self.payload = payload
        self.boom = boom
        self.calls = 0

    async def get(self, url):
        self.calls += 1
        return _FakeResp(self.payload, boom=self.boom)


@pytest.fixture(autouse=True)
def _reset_memo():
    nggl_core._VERSION_CONFIG_CACHE.clear()
    yield
    nggl_core._VERSION_CONFIG_CACHE.clear()


def _stub_client(monkeypatch, payload=None, boom=False):
    fake = _FakeClient(payload, boom=boom)
    monkeypatch.setattr(nggl_core, "client", fake)
    monkeypatch.setattr(
        nggl_core, "get_playstore_version",
        lambda region="IND": asyncio.sleep(0, result="1.134.14"))
    return fake


def _run(coro):
    return asyncio.run(coro)


def test_live_remote_version_wins_over_pin(monkeypatch):
    fake = _stub_client(monkeypatch, {
        "server_url": "https://loginbp.example/",
        "latest_release_version": "OB55",
        "remote_version": "2.134.5",
        "gop_url": "https://gop.example/;https://gop2.example/",
    })
    release, remote, server_url, gop, app = _run(
        nggl_core.version_config("BD"))
    assert remote == "2.134.5"
    assert release == "OB55"
    assert server_url == "https://loginbp.example/"
    assert gop == "https://gop.example/"
    assert app == "1.134.14"
    assert fake.calls == 1


def test_live_version_equal_to_pin_is_quiet_and_used(monkeypatch):
    _stub_client(monkeypatch, {"remote_version": "2.133.21"})
    _release, remote, _su, _gop, _app = _run(nggl_core.version_config("BD"))
    assert remote == "2.133.21"


def test_missing_live_remote_falls_back_to_pin(monkeypatch):
    fake = _stub_client(monkeypatch, {"server_url": "https://x.example/"})
    _release, remote, _su, _gop, _app = _run(nggl_core.version_config("BD"))
    assert remote == nggl_core.FORCED_CLIENT_VERSION
    assert fake.calls == 1


def test_malformed_live_remote_falls_back_to_pin(monkeypatch):
    for bad in ("abc", "", "2.133", "v2.134.5", None, 21335):
        _stub_client(monkeypatch, {"remote_version": bad})
        nggl_core._VERSION_CONFIG_CACHE.clear()
        _release, remote, _su, _gop, _app = _run(
            nggl_core.version_config("BD"))
        assert remote == nggl_core.FORCED_CLIENT_VERSION, bad


def test_live_remote_echoing_app_version_falls_back(monkeypatch):
    # remote_version == the queried Play Store app version (1.134.14)
    # is not a real Max remote value — it is the wrong scheme.
    _stub_client(monkeypatch, {"remote_version": "1.134.14"})
    _release, remote, _su, _gop, _app = _run(nggl_core.version_config("BD"))
    assert remote == nggl_core.FORCED_CLIENT_VERSION


def test_endpoint_failure_falls_back_and_is_not_memoised(monkeypatch):
    fake = _stub_client(monkeypatch, boom=True)
    first = _run(nggl_core.version_config("BD"))
    assert first[1] == nggl_core.FORCED_CLIENT_VERSION
    assert nggl_core._VERSION_CONFIG_CACHE == {}
    second = _run(nggl_core.version_config("BD"))
    assert second == first
    assert fake.calls == 2  # not memoised: retried, not served stale


def test_live_read_is_memoised_then_refetched(monkeypatch):
    fake = _stub_client(monkeypatch, {"remote_version": "2.134.5"})
    _run(nggl_core.version_config("BD"))
    _run(nggl_core.version_config("BD"))
    assert fake.calls == 1
    # Expire the memo: the next call fetches again.
    nggl_core._VERSION_CONFIG_CACHE["BD"]["at"] = (
        time.time() - nggl_core._VERSION_CONFIG_TTL - 1)
    _run(nggl_core.version_config("BD"))
    assert fake.calls == 2
    # A different region is a different memo entry.
    _run(nggl_core.version_config("IND"))
    assert fake.calls == 3


def test_build_fields_default_is_reference_pin():
    fields = major_login_profile.build_fields(
        "oid", "tok", device_id="d1", reported_ip="1.2.3.4")
    assert fields[7] == major_login_profile.CLIENT_VERSION == "2.133.21"


def test_build_fields_live_override_reaches_field_7():
    fields = major_login_profile.build_fields(
        "oid", "tok", device_id="d1", reported_ip="1.2.3.4",
        client_version="2.134.5")
    assert fields[7] == "2.134.5"


def test_build_fields_malformed_override_raises():
    for bad in ("abc", "1.134.14x", "", "2.134.5.6.7"):
        with pytest.raises(ValueError):
            major_login_profile.build_fields(
                "oid", "tok", device_id="d1", reported_ip="1.2.3.4",
                client_version=bad)


def test_get_payload_ind_carries_live_version(monkeypatch):
    """get_payload(region=IND) must pass its version into the
    MajorLogin profile — previously field 7 was hardcoded inside
    build_fields and the version argument never reached the packet.
    """
    seen = {}
    real = major_login_profile.build_fields

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    monkeypatch.setattr(major_login_profile, "build_fields", spy)
    payload, _login = _run(nggl_core.get_payload(
        "tok", "oid", 4, "2.134.5", "hi", region="IND"))
    assert seen.get("client_version") == "2.134.5"
    assert isinstance(payload, bytes) and payload


def _fake_jwt(account_id):
    def _b64(obj):
        raw = json.dumps(obj, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    now = int(time.time())
    return ".".join([_b64({"alg": "none", "typ": "JWT"}),
                     _b64({"exp": now + 3600, "account_id": account_id,
                           "lock_region": "BD"}),
                     "sig"])


def _fake_entry(*, client_version, **over):
    entry = {
        "account_id": 19372611869, "nickname": "GOJO_S2QH92",
        "region": "BD", "level": 2, "exp": 0, "likes": 0,
        "token": _fake_jwt(19372611869),
        "server_url": "https://example.invalid", "server_time": 123456,
        "aes_ak": b"0" * 16, "iv_i": b"1" * 16,
        "functional_addrs": "x", "informational_addrs": "y",
        "client_version": client_version, "release_version": "OB55",
        "login_payload_data": b"payload", "auth_type": "guest",
        "major_login_profile": "legacy", "cached_at": time.time(),
        "auth_uid": "19372611869", "auth_password": "pw",
    }
    entry.update(over)
    return entry


def test_cache_compat_uses_live_version_not_just_pin():
    # A session minted under the live version must stay usable when
    # the caller passes that live version — the old pin-only check
    # would have rejected it and killed the cache on every run after
    # the server moved on.
    entry = _fake_entry(client_version="2.134.5")
    assert nggl_core._cached_login_compatible(
        entry, "BD", uid="19372611869", password="pw",
        client_version="2.134.5") is True
    # ...and a session minted under a different version is rejected.
    assert nggl_core._cached_login_compatible(
        entry, "BD", uid="19372611869", password="pw",
        client_version="2.133.21") is False
    # Default (no live value known) still compares against the pin.
    pin_entry = _fake_entry(client_version=nggl_core.FORCED_CLIENT_VERSION)
    assert nggl_core._cached_login_compatible(
        pin_entry, "BD", uid="19372611869", password="pw") is True
