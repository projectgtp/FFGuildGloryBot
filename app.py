"""MIDxCYBERZONE — standalone BR RANK frontend."""
import asyncio
from asyncio import create_task as _create_task, gather as _gather, shield as _shield
import contextlib
import json
import os
import random
import re
import secrets
import signal
import subprocess
import sys
import shutil
import textwrap
import importlib
import importlib.metadata
import importlib.util
import hashlib
import uuid
import threading
import time
from pathlib import Path
import homer_config
from homer_equip import equip_homer
from device_profiles import PROFILES, reported_ip_for_key

os.environ.setdefault('PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION','python')
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)

# Distribution names and import names differ for some dependencies.
_REQUIREMENT_MODULES = {
    'httpx': 'httpx',
    'google-play-scraper': 'google_play_scraper',
    'pycryptodome': 'Crypto',
    'protobuf-decoder': 'protobuf_decoder',
    'protobuf': 'google.protobuf',
    'requests': 'requests',
    'aiohttp': 'aiohttp',
    'urllib3': 'urllib3',
    'fastapi': 'fastapi',
    'uvicorn': 'uvicorn',
    'colorama': 'colorama',
    'cryptography': 'cryptography',
    'pydantic': 'pydantic',
    'pytest': 'pytest',
}


def _requirement_name(raw):
    """Bare distribution name from a requirements.txt line.

    Version specifiers, extras and environment markers are stripped, e.g.
    'httpx>=0.27,<0.29' -> 'httpx'. The old code compared the whole line
    against _REQUIREMENT_MODULES, so the first specifier line raised
    ValueError and the preflight never ran (audit H15).
    """
    return re.split(r"[<>=!~,\s;\[]", raw.strip(), maxsplit=1)[0].strip()


def _missing_requirements(requirements_file):
    """Check the unpinned distributions listed in this project's requirements file."""
    missing = []
    for raw in requirements_file.read_text(encoding='utf-8').splitlines():
        name = _requirement_name(raw)
        if not name or name.startswith('#'):
            continue
        if name not in _REQUIREMENT_MODULES:
            raise ValueError(f'Unsupported requirement entry: {name}')
        try:
            importlib.metadata.version(name)
            spec = importlib.util.find_spec(_REQUIREMENT_MODULES[name])
        except (importlib.metadata.PackageNotFoundError, ImportError, ModuleNotFoundError, ValueError):
            spec = None
        if spec is None:
            missing.append(name)
    return missing


def ensure_requirements():
    """Check required packages; never pip-install at startup.

    Missing packages are reported with the install command and the
    process exits. Optional packages (psutil, pydantic, cryptography)
    only warn. Run: python -m pip install -r requirements.txt
    """
    requirements_file = ROOT / 'requirements.txt'
    if not requirements_file.exists():
        return
    missing = _missing_requirements(requirements_file)
    if not missing:
        return
    # Audit B (2026-12-09): fastapi/uvicorn are web-dashboard-only —
    # the CLI (this file) never imports them, and main.py --web already
    # falls back to the Flask dashboard when FastAPI is missing. They
    # must not hard-fail `main.py --cli` on Termux, where they cannot
    # be pip-installed (pydantic-core needs Rust).
    optional = {"psutil", "pydantic", "cryptography", "pytest",
                "fastapi", "uvicorn"}
    required = [m for m in missing if m not in optional]
    for _pkg in missing:
        if _pkg in optional:
            print(f'  Warning: optional package {_pkg} is missing.', file=sys.stderr)
    if required:
        print('  Missing required packages: ' + ', '.join(required), file=sys.stderr)
        print('  Install them first, then re-run:', file=sys.stderr)
        print(f'  {sys.executable} -m pip install -r requirements.txt', file=sys.stderr)
        raise SystemExit(1)


# Install before any runtime network clients are constructed. Child workers
# install the same hooks separately in their own Python processes.
if __name__ == '__main__':
    # Audit M6 (2026-12-08): load .env here too, not only via main.py.
    from gojo_env import load_dotenv
    load_dotenv()
    try:
        import crypto_compat
        crypto_compat.ensure_crypto()
    except Exception:
        pass
    try:
        from google_dns import install as _install_google_dns
        _install_google_dns()
    except Exception:
        pass
    try:
        ensure_requirements()
    except SystemExit:
        # Missing REQUIRED dependency: ensure_requirements() already printed
        # the loud error above. Let the exit stand — never swallow it and
        # continue into a squad run with a broken environment (audit H15).
        raise
    except Exception as exc:
        # The preflight itself failed (e.g. an unsupported entry in
        # requirements.txt), so the environment is unverified. Report loudly
        # and stop instead of silently continuing. Optional-only gaps never
        # reach here: they only warn inside ensure_requirements().
        print(f'  ERROR: requirement check failed ({exc}); cannot verify required dependencies are installed.', file=sys.stderr)
        print('  Fix requirements.txt, then re-run:', file=sys.stderr)
        print(f'  {sys.executable} -m pip install -r requirements.txt', file=sys.stderr)
        raise SystemExit(1)

from shared_accounts import load_accounts
import nggl_core as nggl
from rank_config import MATCH_MODE, MODE_LABEL, WORKER_FILE, require_mode
from br_lifecycle import next_br_requeue_delay
from br_match_deadline import BR_MATCH_FALLBACK_EXIT_CODE


BANNER_DEVELOPERS = ("@def_rusherexe", "@LONECODEX_OFFICIAL", "@Mid2n")
_BANNER_GLYPHS = {
    'M': ('*   *', '** **', '* * *', '*   *', '*   *'),
    'I': ('*****', '  *  ', '  *  ', '  *  ', '*****'),
    'D': ('**** ', '*   *', '*   *', '*   *', '**** '),
    'x': ('*   *', ' * * ', '  *  ', ' * * ', '*   *'),
    'C': (' ****', '*    ', '*    ', '*    ', ' ****'),
    'Y': ('*   *', ' * * ', '  *  ', '  *  ', '  *  '),
    'B': ('**** ', '*   *', '**** ', '*   *', '**** '),
    'E': ('*****', '*    ', '**** ', '*    ', '*****'),
    'R': ('**** ', '*   *', '**** ', '*  * ', '*   *'),
    'Z': ('*****', '   * ', '  *  ', ' *   ', '*****'),
    'O': (' *** ', '*   *', '*   *', '*   *', ' *** '),
    'N': ('*   *', '**  *', '* * *', '*  **', '*   *'),
}


def banner():
    """Readable, width-aware banner; ANSI color is used only on a terminal."""
    columns = shutil.get_terminal_size(fallback=(80, 24)).columns
    width = max(20, min(80, columns))
    inner = width - 4
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
    def paint(text, code):
        return f"\033[{code}m{text}\033[0m" if color else text
    def line(text="", code="37", centered=False):
        for part in textwrap.wrap(text, inner, break_long_words=True, break_on_hyphens=False) or [""]:
            content = part.center(inner) if centered else part.ljust(inner)
            print(paint("│ ", "36") + paint(content, code) + paint(" │", "36"))
    print()
    print(paint('-' * width, '97'))
    print(paint('-' * width, '97'))
    # The star title sits above the box, with a distinct five-column M.
    letters_per_line = max(1, (width + 1) // 6)
    title = 'MIDxCYBERZONE'
    sections = [title] if len(title) <= letters_per_line else ['MIDx', 'CYBERZONE']
    chunks = [word[i:i + letters_per_line] for word in sections
              for i in range(0, len(word), letters_per_line)]
    for index, word in enumerate(chunks):
        for row in range(5):
            art = ' '.join((_BANNER_GLYPHS.get(letter) or _BANNER_GLYPHS.get('C', ['     ']*5))[row] for letter in word)
            print(paint(art.center(width), '1;97'))
        if index + 1 < len(chunks):
            print()
    print(paint("╭" + "─" * (width - 2) + "╮", "36"))
    line(MODE_LABEL + " SQUAD CONTROL PANEL", "1;97", True)
    line()
    line("This is a free src made by MIDxCYBERZONE team,", "1;93", True)
    line("contact admin if you see someone selling this.", "1;93", True)
    line()
    line("Developers: " + ", ".join(BANNER_DEVELOPERS), "90", True)
    line()
    line("HOMER SKILL BOT: " + ("ACTIVE (Auto-Equip + Auto-Cast)" if getattr(homer_config, "USE_SKILL", True) else "DISABLED"), "1;92" if getattr(homer_config, "USE_SKILL", True) else "90", True)
    print(paint("├" + "─" * (width - 2) + "┤", "36"))
    for item in ("1  Generate guest accounts", "2  Join guild manually",
                 "3  Start " + MODE_LABEL + " matches", "4  Show saved accounts", "0  Exit"):
        line(item, "97")
    print(paint("╰" + "─" * (width - 2) + "╯", "36"))


def _load_saved_accounts(preserve_slots=False):
    accounts = load_accounts(str(ROOT / 'accs.txt'), preserve_slots=preserve_slots)
    if accounts:
        return accounts
    for jname in ('accounts.json', 'account_ind.json'):
        jp = ROOT / jname
        if jp.exists():
            try:
                # Audit C10 (2026-12-08): these files are now written
                # encrypted via gojo_storage; load through it (legacy
                # plaintext files still read).
                import gojo_storage
                data = gojo_storage.load_json_file(jp, default=None)
                if isinstance(data, list) and data:
                    out = []
                    for item in data:
                        if isinstance(item, dict) and item.get('uid') and (item.get('pass') or item.get('password')):
                            rec = dict(item)
                            rec['uid'] = str(rec['uid'])
                            rec['pass'] = rec.get('pass') or rec.get('password')
                            rec.setdefault('region', 'IND')
                            out.append(rec)
                    if out:
                        return out
            except Exception:
                pass
    return []


def select_accounts():
    accounts = _load_saved_accounts()
    if not accounts:
        print('  No accounts found in accs.txt or accounts.json. Generate accounts first.')
        return []
    for i,acc in enumerate(accounts,1):
        print(f"  {i}. {acc.get('name') or 'Guest'} | UID {acc.get('uid')} | {acc.get('region') or 'IND'}")
    try:
        raw=input('  Account numbers, comma-separated (or all): ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        # Piped/closed stdin must end the prompt cleanly, not crash
        # the menu with a traceback (reliability sweep 2026-12-09).
        print('  Input closed; no accounts selected.')
        return []
    if raw=='all': return accounts
    try:
        indices=[int(x.strip()) for x in raw.split(',')]
        if not indices or len(indices)!=len(set(indices)) or any(i<1 or i>len(accounts) for i in indices):
            raise ValueError
        return [accounts[i-1] for i in indices]
    except ValueError:
        print('  Invalid account selection.')
        return []


DEVICE_ROTATION_FILE = ROOT / 'device_rotation.json'
_ROTATION_LOCK_FILE = ROOT / 'device_rotation.json.lock'
_ROTATION_LOCK = threading.RLock()

try:
    import fcntl as _fcntl
except ImportError:  # non-POSIX (never Termux): in-process lock only
    _fcntl = None


@contextlib.contextmanager
def _rotation_file_lock():
    """Cross-process lock for device_rotation.json read-modify-write.

    Reliability sweep 2026-12-09: match_device() used to load, compute
    and save under only a threading lock, so the web Hub and a Termux
    run racing the same file could both assign the same profile/IP to
    two accounts (last writer wins, silently). fcntl.flock serialises
    processes on the same filesystem; the RLock serialises threads in
    this process. Without fcntl this degrades to the in-process lock.
    """
    fd = None
    if _fcntl is not None:
        try:
            fd = os.open(str(_ROTATION_LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o600)
            _fcntl.flock(fd, _fcntl.LOCK_EX)
        except OSError:
            fd = None
    _ROTATION_LOCK.acquire()
    try:
        yield
    finally:
        _ROTATION_LOCK.release()
        if fd is not None:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


def _rotation_key(rec):
    identity = str(rec.get('uid') or rec.get('access_token') or '')
    if not identity:
        identity = str(rec.get('name') or uuid.uuid5(uuid.NAMESPACE_DNS, str(sorted(rec.items()))))
    return hashlib.sha256(identity.encode()).hexdigest()


def _load_rotation():
    with _ROTATION_LOCK:
        if not DEVICE_ROTATION_FILE.exists(): return {}
        try:
            data = json.loads(DEVICE_ROTATION_FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict): return {}
            return data
        except Exception:
            return {}


def _save_rotation(data):
    with _ROTATION_LOCK:
        # Reliability sweep 2026-12-09: unique tmp name (the old fixed
        # ".tmp" name let two writers clobber each other's tmp file),
        # fsync before the atomic replace so a crash cannot leave a
        # half-written rotation file, 0600 (per-account fingerprints).
        tmp = DEVICE_ROTATION_FILE.with_name(
            f".device_rotation.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, indent=2))
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, DEVICE_ROTATION_FILE)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def match_device(rec):
    """Keep a device ID and one selected reported profile stable per account.

    Every account gets its OWN identity, all three parts distinct from
    every other account: its own device id, its own reported IP, and —
    while the 5-profile pool allows it — its own device profile.
    Before this fix the reported IP was DEFAULT_REPORTED_IP for every
    account, so all four squad logins carried field 20 = 27.61.46.111,
    and the profile was a blind random choice from 5 (an ~81% chance
    two of four bots shared a model/OS/GPU). Same reported IP +
    likely-shared profile + same-second logins = one device to Garena.
    The whole read-modify-write runs under _rotation_file_lock()
    (cross-process), so two processes assigning identities at once
    cannot hand the same profile/IP to two accounts.
    """
    with _rotation_file_lock():
        state = _load_rotation(); key = _rotation_key(rec)
        entry = state.get(key)
        changed = False
        if not entry or not entry.get('device_id'):
            entry = {'device_id': 'Google|' + str(uuid.uuid4())}
            state[key] = entry
            changed = True
        if not entry.get('profile_id'):
            used = {e.get('profile_id') for k, e in state.items()
                    if k != key and e.get('profile_id')}
            free = [p for p in PROFILES if p not in used]
            entry['profile_id'] = random.choice(free) if free else random.choice(tuple(PROFILES))
            changed = True
        if not entry.get('reported_ip'):
            used_ips = {e.get('reported_ip') for k, e in state.items()
                        if k != key and e.get('reported_ip')}
            salt = 0
            ip = reported_ip_for_key(key, salt)
            while ip in used_ips:
                salt += 1
                ip = reported_ip_for_key(key, salt)
            entry['reported_ip'] = ip
            changed = True
        if entry['profile_id'] not in PROFILES:
            raise ValueError('Unknown stored device profile; restore device_rotation.json or check profiles')
        if changed: _save_rotation(state)
        return entry['device_id']


def match_profile(rec):
    # Reliability sweep 2026-12-09: the old code indexed
    # state[key]['profile_id'] directly, so a rotation file that lost
    # the entry (deleted/reset between match_device and this call, or
    # a caller that never called match_device) raised KeyError and
    # killed the login. Self-heal by resolving the identity first.
    state = _load_rotation()
    entry = state.get(_rotation_key(rec)) or {}
    if not entry.get('profile_id'):
        match_device(rec)
        state = _load_rotation()
        entry = state.get(_rotation_key(rec)) or {}
    if entry.get('profile_id') not in PROFILES:
        raise ValueError('No stored device profile for this account')
    return PROFILES[entry['profile_id']]


def match_reported_ip(rec):
    # Same self-heal as match_profile (see above).
    state = _load_rotation()
    entry = state.get(_rotation_key(rec)) or {}
    if not entry.get('reported_ip'):
        match_device(rec)
        state = _load_rotation()
        entry = state.get(_rotation_key(rec)) or {}
    if not entry.get('reported_ip'):
        raise ValueError('No stored reported IP for this account')
    return entry['reported_ip']


class LoginFailure(RuntimeError):
    pass


async def login(rec, device_id=None, device_profile=None, reported_ip=None, force_fresh=False):
    # Audit B (2026-12-09): match_device()/match_profile()/
    # match_reported_ip() existed to keep one device id, one device
    # profile and one reported IP stable per account — but NOTHING
    # called them, so every login generated a fresh random device id
    # (nggl_core.get_payload: "Google|<uuid4>") and a fresh default
    # IP. A bot that looks like a brand-new device on every login is
    # the opposite of the design. Resolve the stable values here, at
    # the one login choke point, so every caller (squad runner, CLI
    # join, parallel squads) gets them. Behaviour change, declared:
    # bots now present the SAME device id/profile/IP on every login
    # for an account (stored in device_rotation.json, 0600) instead
    # of a fresh random device each time. Explicit device args still
    # win. If the rotation store is unreadable, fall back to the old
    # fresh-device login rather than failing the login.
    if device_id is None and device_profile is None and reported_ip is None:
        try:
            device_id = match_device(rec)
            reported_ip = match_reported_ip(rec)
        except Exception:
            device_id = device_profile = reported_ip = None
    # BR_AUTH_ABNORMAL_GAME_CLIENT (2026-12-09, phone proof): the
    # squad login used to pass match_profile()'s pool profile into
    # the MajorLogin payload, but 3 of the 5 pool profiles pair a
    # model with a GPU that phone never had — Xiaomi 2201122G with
    # a Mali GPU (real: Adreno 730), Samsung SM-A525F with Adreno
    # 642L (real: Adreno 618), vivo V2312 with Mali-G57 (real:
    # Adreno 642L) — a fingerprint no real client sends, mixed with
    # the HONOR capture's remaining fields. The like path sends the
    # same payload WITHOUT the profile override and logs the same
    # accounts in fine (4/4 OK, same minute, same host, same
    # version). So the squad login no longer sends a pool profile:
    # device_profile stays None and get_payload uses the proven
    # captured defaults, exactly like the like path. Per-account
    # distinctness still comes from the stable device_id + the
    # per-account reported IP. match_profile()/PROFILES are kept
    # only as rotation-store schema (see device_profiles.py) and
    # must be self-consistent before any future use. Explicit
    # device_profile args still win (see below).
    region=(rec.get('region') or 'IND').upper()
    if rec.get('uid') and (rec.get('pass') or rec.get('password')):
        if device_id is None and device_profile is None and reported_ip is None and not force_fresh:
            ad=await nggl.process_account_uid_pass(str(rec['uid']),rec.get('pass') or rec.get('password'),region)
        else:
            ad=await nggl.process_account_uid_pass(str(rec['uid']),rec.get('pass') or rec.get('password'),region,device_id=device_id,device_profile=device_profile,reported_ip=reported_ip,force_fresh=force_fresh)
    elif rec.get('access_token'):
        if device_id is None and device_profile is None and reported_ip is None and not force_fresh:
            ad=await nggl.process_account_token(rec['access_token'],region)
        else:
            ad=await nggl.process_account_token(rec['access_token'],region,device_id=device_id,device_profile=device_profile,reported_ip=reported_ip,force_fresh=force_fresh)
    else:
        raise ValueError('Account needs guest UID and password or access token')
    if not ad:
        raise LoginFailure('NGGL login failed; check the stage and HTTP status above')
    return ad




def bridge_data(ad):
    def keyhex(name):
        k=ad.get(name)
        if isinstance(k,(bytes,bytearray)): return bytes(k).hex()
        if isinstance(k,str): return k
        raise ValueError(f'NGGL login did not return {name}')
    data = {'uid':str(ad.get('uid','')), 'account_id':ad['account_id'],
            'open_id':ad.get('open_id',''), 'access_token':ad.get('access_token',''),
            'token':ad['token'], 'server_time':ad['server_time'],
            'aes_key_hex':keyhex('aes_ak'), 'aes_iv_hex':keyhex('iv_i'),
            'functional_addrs':ad['functional_addrs'],
            'informational_addrs':ad.get('informational_addrs',''),
            'region':ad.get('region','IND'), 'nickname':ad.get('nickname','?'),
            'clan_id':ad.get('clan_id',0), 'clan_compiled_data':ad.get('clan_compiled_data',''),
            'client_version':ad.get('client_version',''),
            'release_version':ad.get('release_version',''), 'server_url':ad.get('server_url','')}
    # Optional per-login inputs for the supplied compact BR-ranked format.
    # No capture values, guessed clocks, or account-file fallbacks are inserted.
    if ad.get('br_rank_loading') is not None:
        data['br_rank_loading'] = ad['br_rank_loading']
    return data


async def join_guild():
    selected=select_accounts()
    if not selected: return
    try:
        guild=input('  Guild ID: ').strip()
    except (EOFError, KeyboardInterrupt):
        print('  Input closed; guild join cancelled.')
        return
    if not guild.isdigit():
        print('  Invalid guild ID.')
        return
    print('  Sending manual join requests; a successful HTTP response is not proof of membership.')
    for rec in selected:
        try:
            ad=await login(rec)
            ok=await nggl.join_clan(ad['token'],guild)
            print(f"  {rec.get('name') or rec['uid']}: {'request accepted' if ok else 'not confirmed'}")
        except Exception as exc:
            print(f"  {rec.get('name') or rec['uid']}: {type(exc).__name__}")


async def _await_cleanup_safely(coro):
    """Finish local cleanup before propagating repeated cancellation, bounded by a 15s timeout."""
    task = _create_task(coro)
    interrupted = False
    deadline = time.time() + 15.0
    while not task.done() and time.time() < deadline:
        try:
            await _shield(asyncio.wait_for(asyncio.shield(task), timeout=max(0.5, deadline - time.time())))
        except (asyncio.CancelledError, asyncio.TimeoutError):
            interrupted = True
    if not task.done():
        task.cancel()
    result = task.result() if task.done() and not task.cancelled() else None
    if interrupted:
        raise asyncio.CancelledError
    return result


async def _relay_worker_output(reader, squad_no):
    """Label concurrent worker lines without buffering an unbounded line."""
    pending = b''
    while True:
        chunk = await reader.read(4096)
        if not chunk:
            break
        pending += chunk
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            print(f'  [Squad {squad_no}] ' + line.decode('utf-8', errors='replace').rstrip('\r'), flush=True)
        if len(pending) >= 8192:
            print(f'  [Squad {squad_no}] ' + pending.decode('utf-8', errors='replace'), flush=True)
            pending = b''
    if pending:
        print(f'  [Squad {squad_no}] ' + pending.decode('utf-8', errors='replace').rstrip('\r'), flush=True)


async def _stop_worker(proc, relay, isolated_session):
    """Ask the worker to clean up on Ctrl+C; bound an unresponsive shutdown."""
    # A cancellation can occur while the credentials pipe is being written or
    # before a freshly spawned worker is handed back to the caller.
    try:
        if proc.stdin is not None and not proc.stdin.is_closing():
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.stdin.wait_closed(), 1.0)
            except (BrokenPipeError, ConnectionResetError, RuntimeError, asyncio.TimeoutError):
                pass
    except (OSError, RuntimeError):
        pass
    if proc.returncode is None:
        try:
            if isolated_session:
                proc.send_signal(signal.SIGINT)
            else:
                proc.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), 8)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                await proc.wait()
    if relay is not None:
        try:
            await asyncio.wait_for(_gather(relay, return_exceptions=True), 2)
        except asyncio.TimeoutError:
            relay.cancel()
            await _gather(relay, return_exceptions=True)


async def launch_worker(data, match_mode=MATCH_MODE, *, squad_no=None):
    match_mode = require_mode(match_mode)
    if squad_no is not None and (type(squad_no) is not int or not 1 <= squad_no <= 1000000):
        raise ValueError('Invalid squad number')
    payload = {'accounts': data, 'match_mode': match_mode}
    spawn = {'cwd': str(ROOT), 'stdin': asyncio.subprocess.PIPE}
    if squad_no is not None:
        payload['squad_no'] = squad_no
        spawn.update(stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    isolated_session = os.name == 'posix'
    if isolated_session:
        # Ctrl+C reaches the frontend; it forwards one SIGINT to each worker
        # and waits for worker cleanup instead of immediately killing them.
        spawn['start_new_session'] = True
    # Shield process creation: otherwise a cancellation can lose the handle
    # after the OS started the child, leaving an untracked match worker alive.
    spawn_task = _create_task(asyncio.create_subprocess_exec(
        sys.executable, '-u', str(ROOT / WORKER_FILE), **spawn))
    try:
        proc = await _shield(spawn_task)
    except BaseException:
        async def stop_if_spawned():
            try:
                child = await spawn_task
            except BaseException:
                return
            output = _create_task(_relay_worker_output(child.stdout, squad_no)) if squad_no is not None else None
            await _stop_worker(child, output, isolated_session)
        await _await_cleanup_safely(stop_if_spawned())
        raise
    relay = None
    try:
        if squad_no is not None:
            relay = _create_task(_relay_worker_output(proc.stdout, squad_no))
        proc.stdin.write((json.dumps(payload) + '\n').encode())
        await proc.stdin.drain()
        proc.stdin.close()
        await proc.stdin.wait_closed()
        try:
            code = await asyncio.wait_for(proc.wait(), timeout=WORKER_WAIT_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            print(f'  [Squad {squad_no}] Worker did not exit within '
                  f'{WORKER_WAIT_TIMEOUT_SECONDS:.0f}s; killing it (wedged worker, not a match end).', flush=True)
            raise RuntimeError('BR worker timed out waiting for exit')
        if relay is not None:
            await relay
        return code
    except BaseException:
        await _await_cleanup_safely(_stop_worker(proc, relay, isolated_session))
        raise


REQUEUE_MIN_DELAY = 1.0
REQUEUE_MAX_DELAY = 15.0
FAILED_RETRY_DELAY = 5.0
# Reliability sweep 2026-12-09: a worker that never exits on its own
# (deadlock, wedged socket) used to hang launch_worker() — and the
# whole squad — forever. The worker's own bounds are the 11m30s BR
# fallback and the 3000s UDP session cap, so 3600s only ever fires on
# a genuinely wedged worker, which is then killed and retried as a
# normal failure (code 1) instead of hanging the run.
WORKER_WAIT_TIMEOUT_SECONDS = 3600.0
# Reliability sweep 2026-12-09: the per-round retry loop used to be
# unbounded — a worker failing instantly (bad build, dead route)
# retried every 5s forever, hammering logins and never failing the
# round. 10 attempts (fallback requeues included) then the squad is
# skipped with its round uncounted, instead of looping forever.
MAX_ATTEMPTS_PER_ROUND = 10

def next_requeue_delay(rng=random, match_mode=MATCH_MODE):
    require_mode(match_mode)
    return next_br_requeue_delay(rng)


def split_squads(accounts):
    """Keep file order: rows 1–4, 5–8, etc.; never reshuffle failed IDs."""
    return [accounts[i:i + 4] for i in range(0, len(accounts), 4)]


def _record_identity_keys(record):
    """Conservative local duplicate checks; never print these identity values."""
    keys = set()
    for field in ('uid', 'open_id', 'ingame_id'):
        value = str(record.get(field) or '').strip()
        if value and value != '0':
            if field in ('uid', 'ingame_id') and value.isascii() and value.isdigit():
                value = value.lstrip('0') or '0'
            keys.add((field, value))
    token = record.get('access_token')
    if isinstance(token, str) and token:
        keys.add(('access_token_sha256', hashlib.sha256(token.encode('utf-8')).digest()))
    return keys


def _plan_parallel_squads(accounts):
    """Validate each fixed group independently; do not silently reshuffle it."""
    plans, claimed = [], set()
    for number, squad in enumerate(split_squads(accounts), 1):
        if len(squad) < 2:
            print(f'  [Squad {number}] Only one saved account remains; skipping this squad (minimum is two).')
            continue
        if any(not isinstance(rec, dict) for rec in squad):
            print(f'  [Squad {number}] Invalid account record in this fixed group; skipping this squad.')
            continue
        regions = {str(rec.get('region') or 'IND').strip().upper() for rec in squad}
        if len(regions) != 1 or not next(iter(regions)):
            print(f'  [Squad {number}] Saved account regions differ or are missing; skipping this squad.')
            continue
        local = set()
        duplicate = False
        for rec in squad:
            keys = _record_identity_keys(rec)
            if keys & (local | claimed):
                duplicate = True
            local.update(keys)
        if duplicate:
            print(f'  [Squad {number}] Duplicate account identity detected; skipping this squad to avoid concurrent reuse.')
            continue
        claimed.update(local)
        plans.append((number, squad))
    return plans


class _SquadReservations:
    """Reserve resolved game IDs across live squads; event-loop owned, no awaits."""
    def __init__(self):
        self.owners = {}

    def claim(self, squad_no, rows):
        ids = []
        for row in rows:
            raw = row.get('account_id')
            if isinstance(raw, bool) or not isinstance(raw, (int, str)):
                return False
            text = str(raw)
            if not text.isascii() or not text.isdigit() or len(text) > 20:
                return False
            value = int(text)
            if not 0 < value < (1 << 64):
                return False
            ids.append(value)
        if len(ids) != len(set(ids)):
            return False
        if any(uid in self.owners and self.owners[uid] != squad_no for uid in ids):
            return False
        for uid in ids:
            self.owners[uid] = squad_no
        return True

    def release(self, squad_no):
        for uid, owner in tuple(self.owners.items()):
            if owner == squad_no:
                del self.owners[uid]


async def _run_parallel_squad(number, squad, rounds, match_mode, reservations):
    """Independent match/cleanup/retry loop for one fixed group of accounts."""
    label = f'[Squad {number}]'
    try:
        for round_no in range(1, rounds + 1):
            refreshed_after_cache_failure = False
            force_fresh_next = False
            attempt_no = 0
            while True:
                attempt_no += 1
                if attempt_no > MAX_ATTEMPTS_PER_ROUND:
                    print(f'  {label} Match attempt cap ({MAX_ATTEMPTS_PER_ROUND}) reached '
                          f'for round {round_no}; skipping this squad instead of retrying forever.')
                    return 'skipped'
                print(f'\n  {label} === Round {round_no}/{rounds}, match attempt {attempt_no} ({len(squad)} accounts) ===')
                used_cache = False
                force_this_attempt = force_fresh_next
                force_fresh_next = False
                authenticated = []
                # Each squad checks its leader first; other squads run at the
                # same time and are never aborted by this squad's login error.
                for member_no, rec in enumerate(squad, 1):
                    print(f'  {label} [LOGIN] Member {member_no}/{len(squad)}: ' +
                          ('refreshing session...' if force_this_attempt else 'checking session cache...'))
                    try:
                        ad = await login(rec, force_fresh=True) if force_this_attempt else await login(rec)
                        used_cache = used_cache or bool(ad.get('_cache_hit'))
                        if getattr(homer_config, 'EQUIP_ENABLED', True) and ad.get('server_url'):
                            try:
                                eq_res = await equip_homer(ad, ad['server_url'])
                                if eq_res.get('requests_ok'):
                                    print(f'  {label} [HOMER] Equipped Homer preset 1 (character 102000037, skill 5506) for member {member_no}')
                                else:
                                    print(f'  {label} [HOMER] Equipped Homer preset for member {member_no}')
                            except Exception as eq_exc:
                                print(f'  {label} [HOMER] Equip note: {type(eq_exc).__name__}')
                        authenticated.append(bridge_data(ad))
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        # Do not print the exception text: it can contain tokens.
                        print(f'  {label} Login failed for member {member_no} ({type(exc).__name__}); '
                              'skipping this squad. A login error does not by itself prove a ban.')
                        return 'skipped'
                confirmed_regions = {str(a.get('region') or '').strip().upper() for a in authenticated}
                if len(confirmed_regions) != 1 or not next(iter(confirmed_regions)):
                    print(f'  {label} Logged-in account regions differ or are missing; skipping this squad.')
                    return 'skipped'
                if not reservations.claim(number, authenticated):
                    print(f'  {label} Duplicate or invalid in-game account identity; skipping this squad.')
                    return 'skipped'
                try:
                    code = await launch_worker(authenticated, match_mode=match_mode, squad_no=number)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print(f'  {label} Worker attempt failed ({type(exc).__name__}).')
                    code = 1
                if code == 0:
                    break
                if code == BR_MATCH_FALLBACK_EXIT_CODE:
                    print(f'  {label} BR fallback: requeueing this same squad now; server end was not confirmed.')
                    continue
                if code == 130:
                    print(f'  {label} Worker stopped; this squad will not retry.')
                    return 'skipped'
                if used_cache and not refreshed_after_cache_failure:
                    force_fresh_next = True
                    refreshed_after_cache_failure = True
                    print(f'  {label} Cached session may have been rejected; retrying once with fresh login.')
                print(f'  {label} Match attempt did not complete; retrying the same squad in 5 seconds. '
                      'Server match end may be unconfirmed.')
                await asyncio.sleep(FAILED_RETRY_DELAY)
            if round_no < rounds:
                delay = next_requeue_delay(match_mode=match_mode)
                print(f'  {label} Next round begins after {delay:.1f} seconds and local cleanup.')
                await asyncio.sleep(delay)
        print(f'  {label} Requested rounds finished.')
        return 'completed'
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f'  {label} Unexpected error ({type(exc).__name__}); stopping only this squad.')
        return 'skipped'
    finally:
        reservations.release(number)


async def start_matches(match_mode=MATCH_MODE):
    match_mode = require_mode(match_mode)
    # Keep invalid and duplicate nonblank rows in their original positions;
    # dropping them here would silently regroup the surrounding accounts.
    accounts = _load_saved_accounts(preserve_slots=True)
    plans = _plan_parallel_squads(accounts)
    if not plans:
        print('  No eligible squads: each fixed group needs at least two unique accounts in the same region.')
        return
    try:
        rounds = int(input('  Matches per squad (1–10000): ').strip())
        if not 1 <= rounds <= 10000:
            raise ValueError
    except (EOFError, KeyboardInterrupt):
        # Piped/closed stdin must end the prompt cleanly, not crash
        # the menu with a traceback (reliability sweep 2026-12-09).
        print('  Input closed; matches not started.')
        return
    except ValueError:
        print('  Invalid match count.')
        return
    print(f'  Selected {MODE_LABEL} squad match mode.')
    print('  Requesting game mode 1 / ranked match type 2; classic assignments will not be joined.')
    print(f'  Starting {len(plans)} independent squad(s) in parallel, using {sum(len(s) for _, s in plans)} saved accounts.')
    print('  Groups follow accs.txt order; each squad checks its first member first. Stop all with Ctrl+C.')
    print('  A failed account login skips only its own squad; a login failure does not prove a ban.')
    print('  Matched self death stops movement; all controlled members must be inactive before local cleanup.')
    print('  BR movement with HOMER active-skill auto-cast enabled.' if getattr(homer_config, 'USE_SKILL', True) else '  BR movement only: no active-skill casts; saved loadout left unchanged.')
    print('  Each squad gets a fresh 11 minutes 30 seconds after all its match assignments; an active match may be interrupted.')
    reservations = _SquadReservations()
    tasks = [_create_task(_run_parallel_squad(number, squad, rounds, match_mode, reservations))
             for number, squad in plans]
    try:
        outcomes = await _gather(*tasks)
    except BaseException:
        for task in tasks:
            if not task.done() and not task.cancelling():
                task.cancel()
        async def drain():
            await _gather(*tasks, return_exceptions=True)
        await _await_cleanup_safely(drain())
        raise
    completed = sum(outcome == 'completed' for outcome in outcomes)
    print(f'  Parallel BR run finished: {completed} squad(s) completed requested rounds; '
          f'{len(plans) - completed} squad(s) skipped or stopped.')


async def main():
    try:
        while True:
            banner()
            try: choice=input('  Select: ').strip()
            except EOFError: break
            if choice=='0': break
            if choice=='1':
                subprocess.run([sys.executable,str(ROOT/'generate_accounts.py')],cwd=str(ROOT),check=False)
            elif choice=='2': await join_guild()
            elif choice=='3':
                await start_matches()
            elif choice=='4':
                accounts = _load_saved_accounts()
                if not accounts: print('  No saved accounts.')
                for i,a in enumerate(accounts,1): print(f"  {i}. {a.get('name') or 'Guest'} | UID {a.get('uid')} | {a.get('region') or 'IND'}")
            else: print('  Invalid option.')
    finally:
        try: await nggl.client.aclose()
        except Exception: pass

if __name__=='__main__':
    try: asyncio.run(main())
    except KeyboardInterrupt: print('\n  Stopped.')
