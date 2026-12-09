"""Load a local .env file into os.environ (no new dependency).

Only sets variables that are not already set in the real environment,
so shell / Render / systemd values always win. Lines starting with '#'
and blank lines are ignored; values may be quoted. Never logs values.
"""
import os
from pathlib import Path


def load_dotenv(path=None):
    """Load .env next to this module (or at *path*). Returns names loaded.

    Warns (does not crash) if the file is world-readable: .env holds
    protocol secrets, so mode 0600 (owner only) is the safe setting.
    """
    p = Path(path) if path else Path(__file__).resolve().parent / ".env"
    try:
        mode = p.stat().st_mode
    except OSError:
        mode = None
    # Sweep S9: the old check warned only when .env was
    # WORLD-readable (0o004) — group-readable (0o040) also leaks
    # the protocol secrets to every other local user, and warned
    # about nothing. Warn on any group/other permission bit.
    if mode is not None and mode & 0o077:
        print(
            f"WARNING: {p} is readable by group/others (mode {oct(mode & 0o777)}). "
            "It holds secrets — run: chmod 600 " + str(p)
        )
    loaded = []
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return loaded
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if name and name not in os.environ:
            os.environ[name] = value
            loaded.append(name)
    return loaded
