"""Reported match-login profiles based on lobe's declared profiles.

These are unverified reported values, not full fingerprints or real devices.
Memory and other fields not supplied by the source remain at existing defaults.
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
        'gpu': 'Mali-G710',
        'resolution': (1280, 2400),
        'dpi': '420',
        'cpu': 'ARM64 FP ASIMD AES VMH | 2177 | 11',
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
        'gpu': 'Adreno (TM) 642L', 'resolution': (2400, 1080), 'dpi': '420',
        'cpu': 'ARM64 FP ASIMD AES | 2300 | 8', 'renderer': 'OpenGL ES 3.2',
    },
    'lobe-v2312': {
        'os': 'Android OS 13 / API-33', 'model': 'V2312', 'gpu': 'Mali-G57',
        'resolution': (2400, 1080), 'dpi': '440',
        'cpu': 'ARM64 FP ASIMD AES | 2400 | 8', 'renderer': 'OpenGL ES 3.2',
    },
}
