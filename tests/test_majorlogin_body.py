"""MajorLogin 400-body preview (2026-12-09 investigation).

Every bot login — saved GOJO bots and brand-new Goodx bots alike —
is rejected with MajorLogin HTTP 400 and a 29-byte text/plain body,
and until now that body was never printed: the log only showed the
metadata line ("type=text/plain, bytes=29, format=non-json, no safe
numeric code"). The preview helper below prints the body only when
it is provably safe (short, printable ASCII, no JWT/credential
marker); these tests pin that rule so a token can never leak into
the log through this path.
"""
import os

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

from nggl_core import major_login_error_body_preview as preview


def test_short_plain_error_returned_verbatim():
    # 29 bytes, the exact size the phone runs report.
    body = b"Client version not supported."
    assert len(body) == 29
    assert preview(body) == "Client version not supported."


def test_jwt_body_never_shown():
    assert preview(b"eyJhbGciOiJIUzI1NiJ9.payload.sig") is None
    assert preview(b"error: eyjXXXX in body") is None


def test_credential_keywords_never_shown():
    assert preview(b"token=abc123") is None
    assert preview(b"password expired") is None
    assert preview(b"Authorization failed") is None


def test_long_body_never_shown():
    assert preview(b"x" * 201) is None
    assert preview(b"x" * 200) == "x" * 200


def test_binary_and_empty_never_shown():
    assert preview(b"") is None
    assert preview(None) is None
    assert preview(b"\x00\x01\x02binary") is None
    assert preview("caf\u00e9".encode("utf-8")) is None


def test_whitespace_only_is_nothing():
    assert preview(b"   ") is None
