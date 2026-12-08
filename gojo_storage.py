"""Encrypted at-rest storage for GOJO token/account cache files.

AES-256-GCM via pycryptodome (already a dependency). Key comes only
from env var GOJO_STORAGE_KEY as 64 hex chars (32 bytes).

Audit H1: the key is MANDATORY. There is no plaintext mode anymore —
storage_key() raises instead of returning None, and write_text_file() /
save_json_file() always encrypt and raise (fail fast) when the key is
unset or malformed, instead of silently writing plaintext.

File format: b"GOJOENC1\n" + nonce(12) + tag(16) + ciphertext.
Files without the magic header are treated as legacy plaintext and
returned unchanged on READ only, so an existing plaintext token cache
still loads and is re-written encrypted on the next save (one-time
migration). No write path ever produces plaintext.

- require_storage_key(): raises RuntimeError if the key is unset/malformed.
- storage_key(): returns the key bytes; raises RuntimeError when unset.
- load_json_file / save_json_file: JSON dict/list round-trip; always
  encrypted on write. Atomic write via tmp+replace, file mode 0600
  on POSIX.
- encrypt_bytes / decrypt_bytes: strict helpers, fail fast without a key.
Never log or print keys, tokens, passwords, or decrypted values.
"""
import json
import os
from pathlib import Path

MAGIC = b"GOJOENC1\n"
_NONCE_LEN = 12


def require_storage_key():
    raw = os.environ.get("GOJO_STORAGE_KEY", "").strip()
    if not raw:
        raise RuntimeError(
            "gojo_storage: GOJO_STORAGE_KEY is not set. "
            "Set it to 64 hex characters (32 bytes) before using encrypted storage.")
    try:
        key = bytes.fromhex(raw[2:] if raw.lower().startswith("0x") else raw)
    except ValueError:
        raise RuntimeError("gojo_storage: GOJO_STORAGE_KEY is not valid hex.") from None
    if len(key) != 32:
        raise RuntimeError(
            f"gojo_storage: GOJO_STORAGE_KEY has the wrong length "
            f"(got {len(key)} bytes, expected 32).")
    return key


def storage_key():
    """Return the storage key bytes; raise RuntimeError when unset.

    Audit H1: no plaintext fallback — callers must fail fast instead
    of silently writing unencrypted cache files.
    """
    return require_storage_key()


def encrypt_bytes(data: bytes) -> bytes:
    from Crypto.Cipher import AES
    from Crypto.Random import get_random_bytes
    key = require_storage_key()
    nonce = get_random_bytes(_NONCE_LEN)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(data)
    return MAGIC + nonce + tag + ciphertext


def decrypt_bytes(data: bytes) -> bytes:
    if not data.startswith(MAGIC):
        return data  # legacy plaintext: migration path, returned as-is
    from Crypto.Cipher import AES
    key = require_storage_key()
    nonce, tag, ciphertext = data[len(MAGIC):len(MAGIC) + _NONCE_LEN], \
        data[len(MAGIC) + _NONCE_LEN:len(MAGIC) + _NONCE_LEN + 16], \
        data[len(MAGIC) + _NONCE_LEN + 16:]
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(ciphertext, tag)


def is_encrypted(path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def write_file_bytes(path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def read_file_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_text_file(path) -> str:
    """Read a text file, decrypting it when it carries the magic header."""
    raw = read_file_bytes(path)
    return decrypt_bytes(raw).decode("utf-8")


def write_text_file(path, text: str) -> bool:
    """Write text atomically, always encrypted (audit H1).

    Raises RuntimeError when GOJO_STORAGE_KEY is unset/malformed —
    never writes plaintext. Returns True when the file was written.
    """
    data = text.encode("utf-8")
    write_file_bytes(path, encrypt_bytes(data))
    return True


def save_json_file(path, obj, default=None) -> bool:
    """Save JSON, always encrypted (audit H1).

    Raises RuntimeError when GOJO_STORAGE_KEY is unset/malformed —
    never writes plaintext. Returns True when the file was written.
    """
    text = json.dumps(obj, indent=2, default=default).encode("utf-8")
    write_file_bytes(path, encrypt_bytes(text))
    return True


def load_json_file(path, default=None):
    """Load JSON written by save_json_file, or a legacy plaintext file.

    Returns *default* ({} by default) when the file is missing/empty.
    Raises ValueError on corrupt content; callers decide whether to
    delete, quarantine, or keep the file.
    """
    if default is None:
        default = {}
    path = Path(path)
    if not path.exists():
        return default
    raw = read_file_bytes(path)
    if not raw.strip():
        return default
    text = decrypt_bytes(raw)
    data = json.loads(text.decode("utf-8"))
    return data
