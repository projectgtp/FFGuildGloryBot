"""Audit B — version-config cache must prefer last live values over guesses.

_get_version_config_cached() used to return hardcoded ("OB55",
"1.132.21", LOGINBP_BASE_SLASH) on any fetch failure, even when a
previous live read sat in _VER_CACHE (just expired). A stale real
server answer beats a hardcoded guess.
"""
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ariyan_parallel_app as apa


class _BoomClient:
    def __init__(self, *a, **k):
        raise RuntimeError("network down")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _seed_cache(monkeypatch, values, age_seconds):
    monkeypatch.setattr(apa, "_VER_CACHE", values)
    monkeypatch.setattr(apa, "_VER_CACHE_TIME", time.time() - age_seconds)


def test_failed_fetch_reuses_last_live_values(monkeypatch):
    monkeypatch.setattr(apa.httpx, "AsyncClient", _BoomClient)
    _seed_cache(monkeypatch, ("OB54", "1.132.20", "https://live.example/"), 99999)
    assert asyncio.run(apa._get_version_config_cached()) == (
        "OB54", "1.132.20", "https://live.example/")


def test_failed_fetch_without_cache_returns_defaults(monkeypatch):
    monkeypatch.setattr(apa.httpx, "AsyncClient", _BoomClient)
    _seed_cache(monkeypatch, None, 0)
    assert asyncio.run(apa._get_version_config_cached()) == (
        "OB55", "1.132.21", apa._endpoints.LOGINBP_BASE_SLASH)


def test_fresh_cache_returned_without_fetch(monkeypatch):
    def _no_client(*a, **k):
        raise AssertionError("must not fetch when cache is fresh")

    monkeypatch.setattr(apa.httpx, "AsyncClient", _no_client)
    _seed_cache(monkeypatch, ("OB54", "1.132.20", "https://live.example/"), 60)
    assert asyncio.run(apa._get_version_config_cached()) == (
        "OB54", "1.132.20", "https://live.example/")
