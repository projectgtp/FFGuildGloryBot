"""Shared logging for GOJO: one format, values redacted.

Secrets, tokens and passwords must never reach logs. The redacting
formatter masks anything that looks like a Bearer token, a JWT (three
dot-separated segments, including eyJ... tokens), a long base64 token,
a long hex secret, or a password= / token= / access_token= value, in
both the message and its arguments. Use get_logger(__name__) in each
module.

Known limitation (audit M5): only modules using get_logger() get
redaction — most engines log with bare print(), which bypasses this
formatter entirely. Fixing every print() call is out of scope here.
"""
import logging
import re

_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]+", re.I),
    re.compile(r"((?:password|passwd|access_token|session_token|api[_-]?key|secret)\s*[=:]\s*)[^\s,;']+", re.I),
    # JWTs: eyJ... three-segment tokens, and any three-segment token
    # whose segments are each >= 10 chars (short dotted versions such
    # as "2.133.21" must NOT match, hence the length floor).
    re.compile(r"\beyJ[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b"),
    re.compile(r"\b[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    # Long base64 tokens: >= 32 base64 chars containing at least one
    # '+'/'/' or '=' so plain words and hex strings do not match.
    re.compile(r"\b(?=[A-Za-z0-9+/]*[+/=])[A-Za-z0-9+/]{32,}={0,2}\b"),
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
