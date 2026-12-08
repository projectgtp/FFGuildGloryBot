"""Shared Homer switches for app.py, BR and CS. No credentials belong here."""

# Equipping changes saved preset 1, as specified by homersource.md.
# Disable this to leave the account's saved loadout alone.
EQUIP_ENABLED = True
USE_SKILL = True

# --- CS burst schedule (local sending policy, not a server cooldown claim) --
# First burst starts this many seconds after the match is joined.
BURST_FIRST_OFFSET_SECONDS = 30.0
# A burst lasts this long: attempts at t, t+0.5, ... while offset <= duration.
BURST_DURATION_SECONDS = 4.0
# Spacing of local attempts inside a burst.
BURST_INTERVAL_SECONDS = 0.5
# A new burst is due this many seconds after the previous burst started.
BURST_PERIOD_SECONDS = 30.0
# Maximum local attempts per burst: 30.0, 30.5, 31.0, ..., 33.5 = eight.
BURST_MAX_ATTEMPTS = 8

# Match-position freshness gate for the body's coordinates.
MAX_POSITION_AGE_SECONDS = 5.0  # Matches the supplied BR stale-state guard.
