"""Bounded readers for CS match bodies: entity subject and cmd101 identity.

These helpers were extracted from the removed damage experiment so Homer
lifecycle gating keeps its exact behaviour without any damage code.
"""
import math


def read_uint(body, at):
    """Bounded canonical uint64; not the host's permissive truncated reader."""
    value, start = 0, at
    for shift in range(0, 70, 7):
        if at >= len(body):
            raise ValueError('truncated varint')
        byte = body[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            if value >= 1 << 64 or at - start != max(1, (value.bit_length() + 6) // 7):
                raise ValueError('invalid varint')
            return value, at
    raise ValueError('overlong varint')


def subject(body):
    # Same leading entity field used by the existing CS on_down/on_revive. Do
    # NOT match only a low byte or presume unknown trailing status fields.
    if not isinstance(body, (bytes, bytearray)):
        return None
    try:
        value, _ = read_uint(body, 0)
        return value or None
    except ValueError:
        return None


def join_identity(body):
    # Validate the existing cmd101 prefix: uid, samo_id, full entity, zigzag
    # name length, then the complete name. Extra join fields may follow it.
    if not isinstance(body, (bytes, bytearray)):
        return None
    try:
        uid, at = read_uint(body, 0)
        _, at = read_uint(body, at)
        full, at = read_uint(body, at)
        raw_length, at = read_uint(body, at)
        length = (raw_length >> 1) ^ -(raw_length & 1)
        if not 0 <= length <= len(body) - at:
            return None
        return uid, full
    except ValueError:
        return None


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False
