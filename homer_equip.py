"""homersource.md role setup plus a non-mutating profile read.

Only GiveAccountNewbieRoles(group 1) and preset 1 are written. HTTP status,
profile observations and activation remain separate; no bodies/tokens logged.
"""
from gojo_secrets import AES_KEY, AES_IV
import asyncio
from urllib.parse import urlsplit

import httpx
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

try:
    import equip
except ImportError:
    equip = None

from homer_source import HOMER_CHARACTER, SKILL_HOMER, homer_preset_fields

# Retained from the supplied build's game API encoder, not a match UDP key.
HOMER_ID = HOMER_CHARACTER
HOMER_SKILL = SKILL_HOMER


def _vi(n):
    n = int(n)
    if n < 0:
        raise ValueError('negative varint')
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _v(field, value):
    return _vi(field << 3) + _vi(value)


def _l(field, value):
    if isinstance(value, str):
        value = value.encode()
    return _vi((field << 3) | 2) + _vi(len(value)) + value


def _create_proto(fields):
    out = bytearray()
    for field, value in fields.items():
        field = int(field)
        if isinstance(value, dict):
            out += _l(field, _create_proto(value))
        elif isinstance(value, int):
            out += _v(field, value)
        elif isinstance(value, (str, bytes)):
            out += _l(field, value)
        else:
            raise TypeError('unsupported role protobuf field')
    return bytes(out)


def build_wire(create_proto_fn=None):
    return (create_proto_fn or _create_proto)(homer_preset_fields())


def _decode(data, depth=0):
    if depth > 6:
        return {}
    out = {}
    i = 0

    def read():
        nonlocal i
        v = 0
        shift = 0
        while i < len(data) and shift < 70:
            b = data[i]
            i += 1
            v |= (b & 127) << shift
            if not b & 128:
                return v
            shift += 7
        raise ValueError('truncated varint')

    try:
        while i < len(data):
            tag = read()
            field, wt = tag >> 3, tag & 7
            if not field:
                break
            if wt == 0:
                val = read()
            elif wt == 2:
                ln = read()
                if i + ln > len(data):
                    break
                chunk = data[i:i + ln]
                i += ln
                try:
                    text = chunk.decode('utf-8')
                    if not text or not all(c.isprintable() or c in '\n\r\t' for c in text):
                        raise ValueError()
                    val = text
                except (ValueError, UnicodeDecodeError):
                    val = _decode(chunk, depth + 1) or chunk.hex()
            else:
                break
            k = str(field)
            if k in out:
                if not isinstance(out[k], list):
                    out[k] = [out[k]]
                out[k].append(val)
            else:
                out[k] = val
    except ValueError:
        pass
    return out


async def equip_homer(ad, server_url, client_factory=httpx.AsyncClient, *,
                      encrypt_aes_fn=None, create_proto_fn=None):
    """Apply the supplied two-call sequence, then inspect the existing profile.

    Callbacks let app.py use its own NGGL AES/protobuf helpers, exactly as the
    source interface requests. TLS verification stays enabled. No redirects.
    """
    parsed = urlsplit(server_url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('Homer equip requires an HTTPS game API URL')
    server_url = server_url.rstrip('/')
    token = ad['token']
    uid = int(ad['account_id'])
    release = str(ad.get('release_version') or 'OB55')
    headers = {
        'authorization': f'Bearer {token}',
        'host': parsed.netloc,
        'x-ga': 'v1 1',
        'content-type': 'application/x-www-form-urlencoded',
        'accept-encoding': 'deflate, gzip',
        'releaseversion': release,
        'user-agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)',
        'accept': '*/*',
        'x-unity-version': '2022.3.47f1',
    }
    result = {'presets': {}, 'unlock': {}, 'errors': {}, 'requests_ok': False,
              'profile_http': 0, 'profile_verified': False,
              'homer_character': False, 'homer_skill': False}
    create_proto_fn = create_proto_fn or _create_proto

    def encrypt(wire):
        if encrypt_aes_fn is not None:
            return bytes.fromhex(encrypt_aes_fn(wire.hex()))
        return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(wire, 16))

    if equip is not None:
        try:
            await equip.run_equip_workflow(token, server_url=server_url)
            result['requests_ok'] = True
        except Exception as e:
            result['errors']['equip_workflow'] = str(e)

    async with client_factory(verify=True, timeout=6.0, follow_redirects=False,
                               trust_env=False) as client:
        async def post(path, wire):
            body = encrypt(wire)
            try:
                response = await client.post(server_url + '/' + path,
                                             headers=headers, content=body)
                return response.status_code, response.content
            except (httpx.HTTPError, OSError) as exc:
                # 0 means no HTTP response, not HTTP success or account denial.
                result['errors'][path] = type(exc).__name__
                return 0, b''

        result['unlock'][1] = (await post(
            'GiveAccountNewbieRoles', create_proto_fn({'1': 1})))[0]
        await asyncio.sleep(0.4)
        result['presets'][1] = (await post(
            'SelectPresetLoadout', build_wire(create_proto_fn)))[0]
        code, content = await post('GetPlayerPersonalShow', create_proto_fn({'1': uid}))
        result['profile_http'] = code
    result['requests_ok'] = result['unlock'][1] == 200 and result['presets'][1] == 200
    if code == 200 and content:
        raw = content
        if len(content) % 16 == 0:
            try:
                raw = unpad(AES.new(AES_KEY, AES.MODE_CBC, AES_IV).decrypt(content), 16)
            except ValueError:
                pass
        parsed_profile = _decode(raw)
        role = parsed_profile.get('2', {})
        if isinstance(role, dict) and role:
            items = role.get('5', [])
            items = items if isinstance(items, list) else [items]
            result['profile_verified'] = True
            result['homer_character'] = role.get('1') == HOMER_ID
            result['homer_skill'] = any(isinstance(x, dict) and x.get('2') == HOMER_SKILL
                                        for x in items)
    return result
