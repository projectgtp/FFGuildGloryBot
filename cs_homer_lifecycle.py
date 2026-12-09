"""Feature-only CS Homer lifecycle observations, not match-end decisions.

The real receiver supplies only post-startup, assigned-endpoint, CRC-valid
frames. Command/subject meanings are inherited from existing handlers and are
not independently established by the new dump. No network or raw data is kept.
"""
import math
import os
import sys

# Flat imports below (config, ff_match, ff_udp, homer_config, cs_entity)
# live in homer_player/ and resolve only if it is on sys.path. Insert that
# folder (plus the project root, for gojo_secrets / gojo_endpoints) so this
# module also imports standalone — same pattern as homer_player/tools.py
# (audit H13).
_HERE = os.path.dirname(os.path.abspath(__file__))
_HOMER_PLAYER = os.path.join(_HERE, "homer_player")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if _HOMER_PLAYER not in sys.path:
    sys.path.insert(0, _HOMER_PLAYER)

import config
import ff_match
import ff_udp
import homer_config
from cs_entity import subject as _subject


class CSHomerLife:
    def __init__(self, session):
        self.session = session
        self.closed = False
        self.close_reason = 'open'
        self.self_down = False
        self.fresh_after = None
        self.phase_marker = None
        self.gate = 'awaiting_live_state'
        self.local_sends = 0

    def observe_frame(self, command, body, now):
        if self.closed or type(command) is not int:
            return
        if command in (4, 103):
            self.close('server_disconnect4' if command == 4 else 'server_end103')
            return
        if isinstance(now, bool) or not isinstance(now, (int, float)):
            return
        try:
            if not math.isfinite(now):
                return
        except OverflowError:
            return
        if command == 1901:
            if not isinstance(body, (bytes, bytearray)):
                return
            try:
                phase = ff_udp.get_match_phase(body)
            except Exception:
                # A malformed phase frame must not kill the worker
                # loop that observes it (reliability sweep 2026-12-09).
                return
            if phase is None:
                return
            marker = (phase[0], phase[1])
            previous = self.phase_marker
            self.phase_marker = marker
            # Do not treat a phase transition within the same round as proof
            # of revival. A new numbered round or explicit 393 can reopen the
            # skill, and only after a new self-position observation.
            if (previous is not None and marker[1] is not None and previous[1] is not None
                    and marker[1] != previous[1]
                    and marker[0] in (ff_match.PHASE_PREPARE, ff_match.PHASE_FIGHT)):
                self.self_down = False
                self.fresh_after = float(now)
            return
        if command not in (107, 139, 256, 393):
            return
        subject = _subject(body)
        if subject is None:
            return
        # Reliability sweep 2026-12-09: the session snapshot/echo
        # read used to run unguarded — a half-torn session object
        # raised here and killed the worker loop. A frame we cannot
        # place against our own state is ignored, never fatal.
        try:
            snap = self.session.state.snapshot()
            echo = getattr(self.session.state, 'echo_id', None)
        except Exception:
            return
        if subject not in (snap.my_id, echo):
            return
        if command == 393:
            self.self_down = False
            self.fresh_after = float(now)
        else:
            self.self_down = True
            self.fresh_after = None

    def allows(self, snap, now):
        if self.closed:
            self.gate = 'closed'
            return False
        if self.self_down:
            self.gate = 'self_down'
            return False
        # Reliability sweep 2026-12-09: snapshot attribute reads used
        # to run unguarded — a partial snapshot raised AttributeError
        # into the worker loop. Unreadable state means "not ready",
        # never a crash.
        try:
            fields = getattr(self.session, 'own_fields', None)
            if (not isinstance(fields, dict) or type(fields.get('slot')) is not int
                    or snap.my_short is None or fields.get('slot') != snap.my_short):
                self.gate = 'missing_own_slot'
                return False
            if self.fresh_after is not None:
                seen = snap.position_seen_at
                if (isinstance(seen, bool) or not isinstance(seen, (int, float))
                        or seen < self.fresh_after):
                    self.gate = 'awaiting_fresh_self_state'
                    return False
        except Exception:
            self.gate = 'error'
            return False
        self.gate = 'ready'
        return True

    def record(self, sent):
        if sent:
            self.local_sends += 1
            self.gate = 'sent_locally_unverified'
        elif self.gate == 'ready':
            self.gate = 'parent_gate_or_send_failed'

    def close(self, reason='local_cleanup'):
        if self.closed:
            return
        self.closed = True
        self.close_reason = (reason if reason in ('server_disconnect4', 'server_end103',
                                                   'local_cleanup') else 'local_cleanup')

    def status_line(self):
        enabled = int(homer_config.USE_SKILL is True and getattr(config, 'Use_Skill', True) is True)
        plan = None
        burst = getattr(self.session, '_burst', None)
        if burst is not None and hasattr(burst, 'status'):
            plan = burst.status()
        extra = (f' bursts={plan["bursts_started"]} burst_attempts={plan["attempt"]} '
                 f'attempts_total={plan["attempts_total"]}' if plan else '')
        return (f'[CS-HOMER] enabled={enabled} state={self.gate} local_sends={self.local_sends} '
                f'close_reason={self.close_reason}{extra} cadence=30s+4s@500ms '
                f'activation=unverified')
