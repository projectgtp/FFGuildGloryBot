"""Shared logging for GOJO: one format, values redacted.

Secrets, tokens and passwords must never reach logs. The redacting
formatter masks anything that looks like a Bearer token, a long hex
secret, or a password= / token= / access_token= value, in both the
message and its arguments. Use get_logger(__name__) in each module.
"""
import logging
import re

_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]+", re.I),
    re.compile(r"((?:password|passwd|access_token|session_token|api[_-]?key|secret)\s*[=:]\s*)[^\s,;']+", re.I),
    re.compile(r"\b[0-9a-fA-F]{64}\b"),
    re.compile(r"\b[0-9a-fA-F]{32}\b"),
]
_REDACTED = "[REDACTED]"


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        for pat in _PATTERNS:
            text = pat.sub(lambda m: (m.group(1) if m.lastindex else "") + _REDACTED, text)
        return text


def get_logger(name):
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingFormatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
