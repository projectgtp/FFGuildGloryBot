"""Import check for the new shared modules, with dummy env vars only.

Sets dummy GOJO_* values (not real secrets) so gojo_secrets imports,
then imports the new helpers. Never imports protect.py, never runs a
match, never touches the network or real accounts.

Note: the six dummy GOJO_*_HEX vars are also set at collection time by
tests/conftest.py, so this file no longer depends on running first
(audit L5 order-fragility). The DUMMY dict below is kept so this test
still pins the exact dummy values gojo_secrets must see.
"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DUMMY = {
    "GOJO_SECRET_HEX": "00" * 32,
    "GOJO_AES_KEY_HEX": "00" * 16,
    "GOJO_AES_IV_HEX": "00" * 16,
    "GOJO_AUTH_AES_KEY_HEX": "00" * 16,
    "GOJO_AUTH_AES_IV_HEX": "00" * 16,
    "GOJO_KEYSTREAM_HEX": "00" * 32,
    "GOJO_STORAGE_KEY": "11" * 32,
}


def test_new_modules_import_with_dummy_env(monkeypatch):
    for key, value in DUMMY.items():
        monkeypatch.setenv(key, value)
    import gojo_endpoints  # noqa: F401
    import gojo_env  # noqa: F401
    import gojo_logging  # noqa: F401
    import gojo_secrets  # noqa: F401
    import gojo_storage  # noqa: F401
    assert gojo_secrets.SECRET_HEX == "00" * 32
    assert hasattr(gojo_env, "load_dotenv")
    assert hasattr(gojo_logging, "get_logger")
    assert gojo_endpoints.LOGINBP_BASE.startswith("https://")
    assert gojo_storage.storage_key() == bytes.fromhex("11" * 32)


def test_storage_roundtrip_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("GOJO_STORAGE_KEY", "22" * 32)
    import gojo_storage
    path = tmp_path / "cache.json"
    assert gojo_storage.save_json_file(path, {"a": 1}) is True
    assert gojo_storage.is_encrypted(path)
    assert gojo_storage.load_json_file(path) == {"a": 1}


def test_storage_plaintext_migration_tmp(tmp_path, monkeypatch):
    monkeypatch.delenv("GOJO_STORAGE_KEY", raising=False)
    import gojo_storage
    path = tmp_path / "cache.json"
    path.write_text('{"a": 2}', encoding="utf-8")
    # Legacy plaintext still loads (one-time migration path).
    assert gojo_storage.load_json_file(path) == {"a": 2}
    # But saving without a key must now FAIL CLOSED (H1, 2026-12-08):
    # no new plaintext credential/cache file may be created.
    with pytest.raises(RuntimeError):
        gojo_storage.save_json_file(path, {"a": 2})
    # And with a key, the same file round-trips encrypted.
    monkeypatch.setenv("GOJO_STORAGE_KEY", "33" * 32)
    assert gojo_storage.save_json_file(path, {"a": 2}) is True
    assert gojo_storage.is_encrypted(path)
    assert gojo_storage.load_json_file(path) == {"a": 2}


def test_env_loader_tmp(tmp_path, monkeypatch):
    monkeypatch.delenv("GOJO_TEST_LOAD_ME", raising=False)
    import gojo_env  # noqa: F401
    env_file = tmp_path / ".env"
    env_file.write_text("GOJO_TEST_LOAD_ME=yes\n# comment\n", encoding="utf-8")
    # gojo_env.load_dotenv writes straight into the real os.environ, so
    # monkeypatch cannot undo it (audit L5 env leak). Save and restore
    # the pre-test value ourselves so this test leaves no trace.
    had_before = "GOJO_TEST_LOAD_ME" in os.environ
    old_value = os.environ.get("GOJO_TEST_LOAD_ME")
    try:
        assert gojo_env.load_dotenv(env_file) == ["GOJO_TEST_LOAD_ME"]
        assert os.environ["GOJO_TEST_LOAD_ME"] == "yes"
    finally:
        if had_before:
            os.environ["GOJO_TEST_LOAD_ME"] = old_value
        else:
            os.environ.pop("GOJO_TEST_LOAD_ME", None)
    assert "GOJO_TEST_LOAD_ME" not in os.environ
