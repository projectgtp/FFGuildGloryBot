"""BR_AUTH_ABNORMAL_GAME_CLIENT — squad login sent a fingerprint no real phone has.

Phone proof 2026-12-09 20:39-20:41: every squad login failed with
`MajorLogin server says: BR_AUTH_ABNORMAL_GAME_CLIENT`, HTTP 400,
client_version=1.132.21 (live follow working — version exonerated).
The like path logs the SAME accounts in fine with the same host,
release, version, encryption and headers.

Root cause, proven by building both payloads with the real
get_payload() and decrypting them: 49 fields identical, 11 differ,
and 8 of the 11 are the pool device-profile override (fields
8/12/13/14/15/17/18/25). The pool table paired models with GPUs
those phones never had — Xiaomi 2201122G with Mali-G710 (real:
Adreno 730), Samsung SM-A525F with Adreno 642L (real: Adreno 618),
vivo V2312 with Mali-G57 (real: Adreno 642L) — mixed with the
HONOR capture's remaining fields. Fix (00cd3784): app.login()
stopped sending a profile entirely and used the proven HONOR
defaults for every bot — logins worked, but all four bots looked
like one phone model. Correction (user, 2026-12-09): one account,
ONE device, permanent — random ONCE, then fixed. The pool table
was corrected to the evidence (see test_pool_gpu_values), so
app.login() sends the account's stored profile again. Random PER
LOGIN stays forbidden.
"""
import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app
import nggl_core
from device_profiles import PROFILES
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

# Fields the pool profile used to override in the MajorLogin payload.
DEVICE_FIELD_NUMBERS = (8, 12, 13, 14, 15, 17, 18, 25)


def _decrypt_major_payload(enc: bytes) -> dict:
    # encrypt_aes uses nggl_core's AES_KEY/AES_IV (dummy zeros under
    # tests/conftest.py, real env elsewhere) — read the same values
    # the code used instead of assuming the dummy.
    plain = unpad(
        AES.new(nggl_core.AES_KEY, AES.MODE_CBC, nggl_core.AES_IV).decrypt(enc),
        AES.block_size)
    return nggl_core.decode_protobuf_2(plain)


async def _build_payloads():
    open_id = "123456789"
    access_token = "dummy-access-token"
    rec = {"uid": "8546397206", "pass": "pw", "region": "BD"}
    from device_profiles import reported_ip_for_key
    squad_ip = reported_ip_for_key(app._rotation_key(rec))
    # The squad payload carries the account's stored profile (here
    # a fixed pool entry, so this test needs no rotation file);
    # the like payload carries the proven HONOR defaults.
    squad_profile = PROFILES["lobe-redmi-note10"]
    squad_p1, _ = await nggl_core.get_payload(
        access_token, open_id, "4", "1.132.21", "bn",
        device_id="Google|11111111-2222-3333-4444-555555555555",
        device_profile=squad_profile,
        reported_ip=squad_ip, region="BD")
    like_p1, _ = await nggl_core.get_payload(
        access_token, open_id, "4", "1.132.21", "hi",
        device_id=None, device_profile=None, reported_ip=None, region="BD")
    return _decrypt_major_payload(squad_p1), _decrypt_major_payload(like_p1), squad_profile


def test_squad_payload_carries_stored_profile():
    squad, like, profile = asyncio.run(_build_payloads())
    # The squad payload's device fields are the stored profile's
    # values, not the HONOR defaults: model, GPU, resolution.
    assert squad[25] == profile["model"] == "Redmi Note 10"
    assert squad[17] == profile["gpu"] == "Adreno (TM) 612"
    assert (squad[12], squad[13]) == (2400, 1080)
    # The no-profile payload still carries the proven HONOR defaults.
    assert like[25] == "HONOR LGN-LX2"
    assert like[17] == "Adreno (TM) 610"


def test_squad_and_like_payloads_differ_only_in_device_and_identity_fields():
    squad, like, _profile = asyncio.run(_build_payloads())
    differing = {k for k in set(squad) | set(like)
                 if squad.get(k) != like.get(k)}
    # Device fields (8/12/13/14/15/17/18/25: stored profile vs
    # HONOR defaults), identity fields (19 device_id, 20 reported
    # IP, 21 lang), and field 3 (timestamp across a second
    # boundary). Nothing else may differ — any other field is a
    # payload drift between the two login paths.
    assert differing <= {3, 8, 12, 13, 14, 15, 17, 18, 19, 20, 21, 25}, (
        f"unexpected payload drift: {differing}")
    assert {19, 20, 21} <= differing, f"identity fields unexpectedly equal: {differing}"
    assert {17, 25} <= differing, "stored profile did not change the payload"


def test_pool_gpu_values_match_evidence():
    # In-code tables (nggl_core / ariyan_br_engine / guest_generator)
    # and public specs agree; the pool used to contradict them.
    assert PROFILES["rbc-xiaomi-2201122g"]["gpu"] == "Adreno (TM) 730"
    assert PROFILES["lobe-samsung-a525f"]["gpu"] == "Adreno (TM) 618"
    assert PROFILES["lobe-v2312"]["gpu"] == "Adreno (TM) 642L"
    assert PROFILES["lobe-realme-rmx2189"]["gpu"] == "PowerVR Rogue GE8320"
    assert PROFILES["lobe-redmi-note10"]["gpu"] == "Adreno (TM) 612"
    # The Xiaomi CPU used to claim 11 cores on an 8-core SoC.
    assert PROFILES["rbc-xiaomi-2201122g"]["cpu"] == "ARM64 FP ASIMD AES | 3000 | 8"


@pytest.fixture()
def rotation_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DEVICE_ROTATION_FILE", tmp_path / "device_rotation.json")
    return tmp_path / "device_rotation.json"


def test_app_login_sends_stored_device_profile(rotation_file, monkeypatch):
    captured = []

    async def fake(uid, password, region, **kwargs):
        captured.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(app.nggl, "process_account_uid_pass", fake)
    rec = {"uid": "8546397206", "pass": "pw", "region": "BD"}
    asyncio.run(app.login(rec))
    asyncio.run(app.login(rec))
    assert len(captured) == 2
    for kwargs in captured:
        # The account's stored profile reaches the MajorLogin
        # payload: random once, then permanent — never None, never
        # re-picked per login.
        assert kwargs.get("device_profile") is not None
        assert kwargs["device_profile"] == app.match_profile(rec)
        # Stable per-account identity is untouched by the change.
        assert kwargs.get("device_id", "").startswith("Google|")
        assert kwargs.get("reported_ip")
    assert captured[0]["device_id"] == captured[1]["device_id"]
    assert captured[0]["reported_ip"] == captured[1]["reported_ip"]
    assert captured[0]["device_profile"] == captured[1]["device_profile"]


def test_like_aes_error_points_to_migration(monkeypatch):
    import gojo_like
    monkeypatch.delenv("GOJO_LIKE_AES_KEY_HEX", raising=False)
    monkeypatch.delenv("GOJO_LIKE_AES_IV_HEX", raising=False)
    monkeypatch.setattr(gojo_like, "_LIKE_KEY_CACHE", None)
    with pytest.raises(RuntimeError) as excinfo:
        gojo_like._like_key_iv()
    message = str(excinfo.value)
    assert "GOJO_LIKE_AES_KEY_HEX" in message
    assert "one-paste" in message.lower() or "README" in message
