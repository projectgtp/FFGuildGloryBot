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
    from google_dns import install as _install_google_dns
    _install_google_dns()
import br_engine
from br_engine import generate_accounts_interactive
import homer_auto_equip

if __name__ == '__main__':
    made = generate_accounts_interactive()
    print(f'\n  Generated {len(made)} account(s). Guilds are not joined automatically.')
    if made:
        region = getattr(br_engine, 'REGION', 'IND')
        homer_auto_equip.equip_generated_accounts(made, region=region)
