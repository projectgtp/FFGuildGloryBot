"""Load a local .env file into os.environ (no new dependency).

Only sets variables that are not already set in the real environment,
so shell / Render / systemd values always win. Lines starting with '#'
and blank lines are ignored; values may be quoted. Never logs values.
"""
import os
from pathlib import Path


def load_dotenv(path=None):
    """Load .env next to this module (or at *path*). Returns names loaded."""
    p = Path(path) if path else Path(__file__).resolve().parent / ".env"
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
