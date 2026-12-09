"""Admin telemetry must not 500 when psutil cannot read /proc/stat.

User report 2026-12-09: GET /api/admin/telemetry returned 500 on his
phone. Traceback: web_flask.py admin_telemetry -> psutil.cpu_percent()
-> cpu_times() -> open("/proc/stat") -> PermissionError [Errno 13].
Termux on Android cannot read /proc/stat, even though psutil IS
installed there. The endpoint must return 200 with the system fields
at 0 and a plain note, never a 500. No root required.
"""
import pytest

import web_flask


class _RaisingPsutil:
    """psutil as it behaves on Termux: present, but every read raises."""

    def virtual_memory(self):
        raise PermissionError("[Errno 13] Permission denied: '/proc/stat'")

    def cpu_percent(self, interval=None):
        raise PermissionError("[Errno 13] Permission denied: '/proc/stat'")


class _CpuOnlyRaisingPsutil:
    """virtual_memory works, cpu_percent raises - each read must be safe."""

    class _Mem:
        used = 512 * 1024 * 1024
        total = 1024 * 1024 * 1024
        percent = 50.0

    def virtual_memory(self):
        return self._Mem()

    def cpu_percent(self, interval=None):
        raise PermissionError("[Errno 13] Permission denied: '/proc/stat'")


def test_system_stats_degrades_on_permission_error(monkeypatch):
    monkeypatch.setattr(web_flask, "psutil", _RaisingPsutil())
    used, total, pct, cpu, note = web_flask._system_stats()
    assert (used, total, pct, cpu) == (0.0, 0.0, 0.0, 0.0)
    assert note and "/proc/stat" in note


def test_system_stats_degrades_when_only_cpu_raises(monkeypatch):
    monkeypatch.setattr(web_flask, "psutil", _CpuOnlyRaisingPsutil())
    used, total, pct, cpu, note = web_flask._system_stats()
    assert (used, total, pct, cpu) == (0.0, 0.0, 0.0, 0.0)
    assert note and "/proc/stat" in note


def _admin_client(monkeypatch, psutil_stub):
    monkeypatch.setattr(web_flask, "psutil", psutil_stub)
    monkeypatch.setattr(
        web_flask, "require_admin",
        lambda: {"id": 1, "username": "admin", "role": "admin"},
    )
    return web_flask.app.test_client()


def test_telemetry_endpoint_200_when_psutil_raises(monkeypatch):
    c = _admin_client(monkeypatch, _RaisingPsutil())
    r = c.get("/api/admin/telemetry")
    assert r.status_code == 200
    data = r.get_json()
    assert data["status"] == "ok"
    assert data["system_cpu_percent"] == 0.0
    assert data["system_ram_mb"] == {"used": 0.0, "total": 0.0, "percent": 0.0}
    assert data["system_stats_note"] and "/proc/stat" in data["system_stats_note"]


def test_telemetry_endpoint_still_requires_admin():
    c = web_flask.app.test_client()
    r = c.get("/api/admin/telemetry")
    assert r.status_code == 401


def test_fastapi_system_stats_degrades(monkeypatch):
    ws = pytest.importorskip("web_server")
    monkeypatch.setattr(ws, "psutil", _RaisingPsutil())
    used, total, pct, cpu, note = ws._system_stats()
    assert (used, total, pct, cpu) == (0.0, 0.0, 0.0, 0.0)
    assert note and "/proc/stat" in note
