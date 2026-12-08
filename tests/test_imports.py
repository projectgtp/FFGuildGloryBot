"""Import check for the new shared modules, with dummy env vars only.

Sets dummy GOJO_* values (not real secrets) so gojo_secrets imports,
then imports the new helpers. Never imports protect.py, never runs a
match, never touches the network or real accounts.
"""
import os
import sys
from pathlib import Path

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
    assert gojo_storage.load_json_file(path) == {"a": 2}
    assert gojo_storage.save_json_file(path, {"a": 2}) is False


def test_env_loader_tmp(tmp_path, monkeypatch):
    monkeypatch.delenv("GOJO_TEST_LOAD_ME", raising=False)
    import gojo_env
    env_file = tmp_path / ".env"
    env_file.write_text("GOJO_TEST_LOAD_ME=yes\n# comment\n", encoding="utf-8")
    assert gojo_env.load_dotenv(env_file) == ["GOJO_TEST_LOAD_ME"]
    assert os.environ["GOJO_TEST_LOAD_ME"] == "yes"
