"""Step 17 — takes from the REAL ZX engine (pulled from the phone).

The user pulled the unlocked ZX engine out of the APK with root
(~/workspace/zx-real/, main.py 5819 lines) and ordered the upgrade.
The deep read found most of ZX's speed is un-takeable: no caps, no
pauses, concurrent match stacking, 5 ms re-search, random devices,
verify=False, fake local glory. What IS taken here is small and
honest:

- 22 s idle marker (BrEndWatch): ZX ends a match after 22.0 s of UDP
  silence. We do NOT copy that — our idle timeout stays 150 s — but
  we record whether a session ever went quiet for 22 s, so the phone
  log proves how often a 22 s cutoff would have fired. Diagnostic
  only; the flag never changes any timeout or end decision.
- Corroborated, already in Step 16 (no new code): C2S 2000 ticks,
  HTTP /Ping keepalive, roster-first team formation, 45 s search
  timeout, 0.8 s team_fresh heartbeat. The audit proved these ARE in
  the real engine; Step 16's 407/3500 + 899 came from the GitHub
  copy only and were relabelled GitHub-only in the README.

Deliberately NOT taken (see README Step 17): fake glory counter,
no caps / stacking, random per-login devices, verify=False, gateway
login, hardcoded secrets, MajorLogin ban-status codes {2,3,8,9,10,
14,15} (unproven), login fields 90/91/103, drop grace 8 s -> 2 s
(phone proof needed), idle timeout 150 s -> 22 s (phone proof
needed), GIN 1079 (absent from the real engine entirely).
"""
from types import SimpleNamespace

import br_end_watch


def _watch():
    return br_end_watch.BrEndWatch(0.0)


def _summary(watch, now=100.0):
    life = SimpleNamespace(join_identity=None, echo_identity=None,
                           inactive_107=False, knocked=False)
    squad = SimpleNamespace(members={1: {"dead": False, "ended": None}})
    return watch.summary(now, tag="[M]", phase="ready_to_send_thunder",
                         startup_sent=True, seen_match_state=True, life=life,
                         squad_lifecycle=squad, udp_counts={"received": 0})


def test_idle_22s_flag_starts_false():
    watch = _watch()
    assert watch.idle_22s_reached is False
    assert "idle22s=0" in _summary(watch)


def test_idle_22s_flag_flips_at_22_seconds():
    watch = _watch()
    # last_valid starts at 0.0; 21.9 s of silence is not enough.
    assert watch.timeout_reason(21.9, startup_sent=True) is None
    assert watch.idle_22s_reached is False
    # At exactly 22.0 s the marker trips (still no timeout: idle is 150 s).
    assert watch.timeout_reason(22.0, startup_sent=True) is None
    assert watch.idle_22s_reached is True
    assert "idle22s=1" in _summary(watch, now=22.0)


def test_idle_22s_flag_needs_startup():
    watch = _watch()
    # Before startup (handshake not accepted) silence is not a match.
    assert watch.timeout_reason(100.0, startup_sent=False) is None
    assert watch.idle_22s_reached is False


def test_idle_22s_flag_sticks_once_set():
    watch = _watch()
    watch.timeout_reason(30.0, startup_sent=True)
    assert watch.idle_22s_reached is True
    # A fresh valid frame resets the idle clock but not the marker:
    # the session DID go quiet for 22 s once, and the log keeps that.
    watch.note_frame(2001, 31.0, crc_ok=True, startup_sent=True)
    assert watch.timeout_reason(32.0, startup_sent=True) is None
    assert watch.idle_22s_reached is True
