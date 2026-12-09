"""Run BR squad matches in a separate interpreter to isolate protobuf descriptors.

The only input is a single JSON line containing already-authenticated NGGL
account data, transferred through a private stdin pipe, never via arguments.
"""
import asyncio
import json
import os
import signal
import sys
from pathlib import Path

os.environ.setdefault('PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION', 'python')
if __name__ == '__main__':
    try:
        import crypto_compat
        crypto_compat.ensure_crypto()
    except Exception:
        pass
    from google_dns import install as _install_google_dns
    _install_google_dns()
import br_engine as br
from br_match_deadline import (
    BR_MATCH_FALLBACK_EXIT_CODE, BR_MATCH_UNCONFIRMED_EXIT_CODE,
    BrMatchDeadlineExpired)
from rank_config import require_mode


def convert(ad):
    key=bytes.fromhex(ad['aes_key_hex']); iv=bytes.fromhex(ad['aes_iv_hex'])
    if len(key)!=16 or len(iv)!=16:
        raise ValueError('NGGL login did not return a valid AES key and IV')
    if not ad.get('functional_addrs') or not ad.get('token'):
        raise ValueError('NGGL login did not return the functional TCP address or token')
    reg=(ad.get('region') or 'IND').upper()
    account = {'uid':ad.get('uid',''), 'ingame_id':int(ad['account_id']),
            'open_id':ad.get('open_id',''), 'access_token':ad.get('access_token',''),
            'jwt':ad['token'], 'key':key, 'iv':iv, 'ts':int(ad['server_time']),
            'game_server':ad['functional_addrs'], 'chat_server':ad.get('informational_addrs',''),
            'server_url':ad.get('server_url',''), 'release_version':ad.get('release_version',''),
            'name':ad.get('nickname','?'),
            'cfg':{'remote_version':ad.get('client_version') or br._PLAY_VERSION}, 'region':reg}
    if ad.get('br_rank_loading') is not None:
        account['br_rank_loading'] = ad['br_rank_loading']
    return account

async def run(payload):
    mode= require_mode(payload.get('match_mode'))
    batch=[convert(ad) for ad in payload['accounts']]
    if not 2 <= len(batch) <= 4:
        raise ValueError('A squad needs 2–4 accounts')
    if len({x['ingame_id'] for x in batch})!=len(batch):
        raise ValueError('Duplicate in-game accounts')
    squad_no = payload.get('squad_no')
    if squad_no is not None:
        # The frontend sends only a positive integer, never a path. Distinct
        # worker processes must not race on the same movement/watch log.
        if type(squad_no) is not int or not 1 <= squad_no <= 1000000:
            raise ValueError('Invalid squad number')
        br.UDP_LOG_FILE = str(Path(__file__).resolve().parent / f'udp_logs_squad_{squad_no}.txt')
        # Step 6 command channel: the dashboard writes command files
        # named by this squad number; the engine polls them from its
        # homer loop. Without a squad number there is no channel.
        br.COMMAND_SQUAD_NO = squad_no
    async def nggl_login(rec, cfg, tag):
        return dict(rec, tag=tag)
    br.login_account=nggl_login
    # Step 21: stacked mode (payload 'stacked': True, only spawned
    # when GOODX_ZX_STACK=1 + ZX MAX) keeps this worker alive across
    # matches and reports each match on stdout as [STACK-...] lines,
    # so the runner can record a glory delta per match. SIGTERM /
    # SIGINT (the runner's stop) sets the engine's stop event instead
    # of killing the process outright, so live matches are aborted
    # cleanly and reported before exit. Pace flags are NOT passed
    # here: play_game_idle resolves None from the env the runner
    # built (br_worker_env), exactly as the sequential path does.
    if payload.get('stacked'):
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except (NotImplementedError, ValueError, RuntimeError):
                pass
        return await br.run_stacked_squad(
            batch, match_mode=mode, preauthenticated=True,
            stop_event=stop_event)
    # The frontend already performed real login/cache validation. Avoid sleeping
    # 1.5 seconds after each local dict-copy adapter call; all team and UDP
    # cleanup/requeue guards remain in run_one_squad.
    return await br.run_one_squad(batch, match_mode=mode, preauthenticated=True)

if __name__ == '__main__':
    try:
        payload=json.loads(sys.stdin.readline())
        success=asyncio.run(run(payload))
        # Reliability audit 2026-12-09: a worker whose local sessions
        # all ended but which never saw a server-confirmed match end
        # (cmd103 for every member) exits 76, not 0 — the runner must
        # not count it as a finished match or log "Match Done".
        if success and getattr(br, 'LAST_SQUAD_OUTCOME', None) == 'local_sessions_ended_unconfirmed':
            sys.exit(BR_MATCH_UNCONFIRMED_EXIT_CODE)
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        sys.exit(130)
    except BrMatchDeadlineExpired:
        sys.exit(BR_MATCH_FALLBACK_EXIT_CODE)
    except Exception as exc:
        print(f'Match worker error: {type(exc).__name__}: {exc}',flush=True)
        sys.exit(1)
