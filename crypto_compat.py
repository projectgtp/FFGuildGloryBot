"""Compatibility fallback for PyCryptodome when native _cpuid_c.pyd is blocked by App Control."""

import sys
import types


def ensure_crypto():
    try:
        from Crypto.Cipher import AES  # noqa: F401
        from Crypto.Util.Padding import pad, unpad  # noqa: F401
        return
    except (OSError, ImportError):
        pass

    try:
        from cryptography.hazmat.primitives import padding as sym_padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        return

    class _CompatAESCipher:
        def __init__(self, key: bytes, mode: int, iv: bytes | None = None):
            algo = algorithms.AES(bytes(key))
            if mode == 2:  # MODE_CBC
                if iv is None:
                    raise ValueError("IV is required for CBC mode")
                cipher_mode = modes.CBC(bytes(iv))
            elif mode == 1:  # MODE_ECB
                cipher_mode = modes.ECB()
            else:
                raise ValueError(f"Unsupported AES mode: {mode}")
            self._cipher = Cipher(algo, cipher_mode)

        def encrypt(self, plaintext: bytes) -> bytes:
            enc = self._cipher.encryptor()
            return enc.update(bytes(plaintext)) + enc.finalize()

        def decrypt(self, ciphertext: bytes) -> bytes:
            dec = self._cipher.decryptor()
            return dec.update(bytes(ciphertext)) + dec.finalize()

    class _AESModule(types.ModuleType):
        MODE_ECB = 1
        MODE_CBC = 2
        block_size = 16

        @staticmethod
        def new(key, mode, iv=None, **kwargs):
            if iv is None and "IV" in kwargs:
                iv = kwargs["IV"]
            return _CompatAESCipher(key, mode, iv)

    def _pad(data_to_pad: bytes, block_size: int, style: str = "pkcs7") -> bytes:
        if style != "pkcs7":
            raise ValueError(f"Unsupported padding style: {style}")
        padder = sym_padding.PKCS7(block_size * 8).padder()
        return padder.update(bytes(data_to_pad)) + padder.finalize()

    def _unpad(padded_data: bytes, block_size: int, style: str = "pkcs7") -> bytes:
        if style != "pkcs7":
            raise ValueError(f"Unsupported padding style: {style}")
        unpadder = sym_padding.PKCS7(block_size * 8).unpadder()
        return unpadder.update(bytes(padded_data)) + unpadder.finalize()

    crypto_pkg = types.ModuleType("Crypto")
    cipher_pkg = types.ModuleType("Crypto.Cipher")
    aes_mod = _AESModule("Crypto.Cipher.AES")
    util_pkg = types.ModuleType("Crypto.Util")
    padding_mod = types.ModuleType("Crypto.Util.Padding")

    padding_mod.pad = _pad
    padding_mod.unpad = _unpad
    cipher_pkg.AES = aes_mod
    util_pkg.Padding = padding_mod
    crypto_pkg.Cipher = cipher_pkg
    crypto_pkg.Util = util_pkg

    sys.modules["Crypto"] = crypto_pkg
    sys.modules["Crypto.Cipher"] = cipher_pkg
    sys.modules["Crypto.Cipher.AES"] = aes_mod
    sys.modules["Crypto.Util"] = util_pkg
    sys.modules["Crypto.Util.Padding"] = padding_mod
