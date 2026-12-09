"""Reported match-login profiles based on lobe's declared profiles.

NOT SENT in MajorLogin payloads anymore (2026-12-09,
BR_AUTH_ABNORMAL_GAME_CLIENT): the squad login used to override the
payload's device fields (8/12/13/14/15/17/18/25) with one of these
profiles, but 3 of the 5 paired a model with a GPU that phone never
had — Xiaomi 2201122G with Mali-G710 (real: Adreno 730), Samsung
SM-A525F with Adreno 642L (real: Adreno 618), vivo V2312 with
Mali-G57 (real: Adreno 642L) — mixed with the HONOR capture's
remaining fields, a fingerprint no real client sends. Garena
answered every squad login with HTTP 400
BR_AUTH_ABNORMAL_GAME_CLIENT while the like path, which sends the
same payload WITHOUT the override, logged the same accounts in
fine. The login now sends the proven captured defaults instead
(see app.login); this table is retained only as rotation-store
schema. The GPU values below were corrected to the evidence
(in-code device tables in nggl_core/ariyan_br_engine/guest_generator
+ public specs); OS build strings and renderer strings remain
unverified and must be checked before any future use of this table
in a payload.
"""
# This is a reported protocol field, not the machine's network address.
DEFAULT_REPORTED_IP = '27.61.46.111'

# Plausible Bangladesh ISP ranges already used elsewhere in the
# codebase for reported client IPs (ariyan_br_engine client_ip).
# A reported IP is per-account identity, not the real network address:
# every account must report a DIFFERENT one, or four logins from one
# phone look like four logins from one device.
_BD_IP_FAMILIES = (
    (27, 123, 147),    # 27.123-147.x.x
    (103, 4, 15),      # 103.4-15.x.x
    (202, 134, 140),   # 202.134-140.x.x
    (110, 232, 235),   # 110.232-235.x.x
)


def reported_ip_for_key(key, salt=0):
    """Deterministic plausible BD reported IP for one account key.

    Same key (+salt) always gives the same IP, so an account keeps its
    reported IP across runs; different keys give (almost always)
    different IPs. Octets are derived from a hash, never random per
    call, so the value is stable without storing it.
    """
    import hashlib
    digest = hashlib.sha256(f"{key}:{salt}".encode()).digest()
    first, lo, hi = _BD_IP_FAMILIES[digest[0] % len(_BD_IP_FAMILIES)]
    second = lo + (digest[1] % (hi - lo + 1))
    third = 1 + (digest[2] % 253)
    fourth = 1 + (digest[3] % 253)
    return f"{first}.{second}.{third}.{fourth}"

PROFILES = {
    'rbc-xiaomi-2201122g': {
        'os': 'Android OS 16 / API-36 (BP4A.251205.006/QKISTDC4)',
        'model': 'Xiaomi 2201122G',
        # Was Mali-G710: wrong — 2201122G is a Xiaomi 12 Pro,
        # Snapdragon 8 Gen 1, Adreno 730 (ariyan_br_engine +
        # nggl_core device tables, public specs). Resolution and
        # CPU likewise corrected to ariyan_br_engine's table
        # (2400x1080, 3000 MHz, 8 cores — the old "2177 | 11"
        # claimed 11 cores, impossible on this SoC).
        'gpu': 'Adreno (TM) 730',
        'resolution': (2400, 1080),
        'dpi': '400',
        'cpu': 'ARM64 FP ASIMD AES | 3000 | 8',
        'renderer': 'OpenGL ES 3.2 v1.r38p1-01eac0',
    },
    'lobe-realme-rmx2189': {
        'os': 'Android OS 10 / API-29 (QP1A.190711.020/1617006012)',
        'model': 'realme RMX2189', 'gpu': 'PowerVR Rogue GE8320',
        'resolution': (1600, 720), 'dpi': '320',
        'cpu': 'ARM64 FP ASIMD AES | 2301 | 8',
        'renderer': 'OpenGL ES 3.2 build 1.11@5425693',
    },
    'lobe-redmi-note10': {
        'os': 'Android OS 11 / API-30', 'model': 'Redmi Note 10',
        'gpu': 'Adreno (TM) 612', 'resolution': (2400, 1080), 'dpi': '440',
        'cpu': 'ARM64 FP ASIMD AES | 2200 | 8', 'renderer': 'OpenGL ES 3.2',
    },
    'lobe-samsung-a525f': {
        'os': 'Android OS 12 / API-31', 'model': 'Samsung SM-A525F',
        # Was Adreno 642L: wrong — SM-A525F is a Galaxy A52,
        # Snapdragon 720G, Adreno 618 (guest_generator.py +
        # public specs). 642L belongs to the Snapdragon 778G
        # (Galaxy A52s), not this model.
        'gpu': 'Adreno (TM) 618', 'resolution': (2400, 1080), 'dpi': '420',
        'cpu': 'ARM64 FP ASIMD AES | 2300 | 8', 'renderer': 'OpenGL ES 3.2',
    },
    'lobe-v2312': {
        'os': 'Android OS 13 / API-33', 'model': 'V2312',
        # Was Mali-G57: wrong — V2312 is a vivo V29 5G,
        # Snapdragon 778G, Adreno 642L (public specs). Resolution
        # corrected to the real 1260x2800, long side first per
        # the payload convention (field 12 > field 13).
        'gpu': 'Adreno (TM) 642L',
        'resolution': (2800, 1260), 'dpi': '440',
        'cpu': 'ARM64 FP ASIMD AES | 2400 | 8', 'renderer': 'OpenGL ES 3.2',
    },
}
