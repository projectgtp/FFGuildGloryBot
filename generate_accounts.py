"""Run the interactive MIDx guest generator and auto-equip Homer on generated IDs."""
import os, sys
from pathlib import Path
os.environ.setdefault('PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION', 'python')
if __name__ == '__main__':
    try:
        import crypto_compat
        crypto_compat.ensure_crypto()
    except Exception:
        pass
    try:
        from google_dns import install as _install_google_dns
        _install_google_dns()
    except Exception:
        # DNS override is best-effort: generation must still run
        # without it (reliability sweep 2026-12-09).
        pass
import br_engine
from br_engine import generate_accounts_interactive
import homer_auto_equip

if __name__ == '__main__':
    # Reliability sweep 2026-12-09: a closed stdin (piped run) or a
    # failure inside generation/equip used to crash with a bare
    # traceback. End cleanly with a message instead, and never let a
    # failed auto-equip lose the accounts that were generated.
    try:
        made = generate_accounts_interactive()
    except (EOFError, KeyboardInterrupt):
        print('\n  Input closed; account generation stopped.')
        raise SystemExit(0)
    except Exception as exc:
        print(f'\n  Account generation failed ({type(exc).__name__}); no accounts were saved by this run.')
        raise SystemExit(1)
    made = made or []
    print(f'\n  Generated {len(made)} account(s). Guilds are not joined automatically.')
    if made:
        region = getattr(br_engine, 'REGION', 'IND')
        try:
            homer_auto_equip.equip_generated_accounts(made, region=region)
        except Exception as exc:
            print(f'  Homer auto-equip failed ({type(exc).__name__}); '
                  f'the {len(made)} generated account(s) are still saved.')
