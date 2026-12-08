"""Shared Homer switches for app.py and br_engine.py."""

# Equipping switches: equip Homer character (102000037) & skill (5506) in Preset 1 on login
EQUIP_ENABLED = True
USE_SKILL = True

# Match-position freshness gate
MAX_POSITION_AGE_SECONDS = 5.0

# In-match Homer Skill Cadence
BURST_FIRST_OFFSET_SECONDS = 5.0     # Delay after startup before first skill cast
BURST_DURATION_SECONDS = 4.0         # How long each burst lasts
BURST_INTERVAL_SECONDS = 0.5         # Spacing between attempts inside a burst
BURST_PERIOD_SECONDS = 25.0          # Cooldown between bursts (repeats every 25s)
BURST_MAX_ATTEMPTS = 8               # Max attempts per burst

# Homer Character and Skill IDs
HOMER_CHARACTER = 102000037
SKILL_HOMER = 5506
SKILL_ID_CANDIDATES = [5506, 706, 5505, 5507, 1250]
