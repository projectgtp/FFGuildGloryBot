"""GOJO v8 menu — pick what to do, no flags to remember.

Run it:
    python3 main.py            # menu (default, no args)
    python3 main.py --menu     # menu
    python3 gojo_menu.py       # menu, standalone

Menu:
    1. Guild Glory (create bots or use existing, like profile or
       already liked, join guild, play — live log prints)
    2. Like a profile (sub menu: saved accounts / create accounts)
    3. Check my likes (read a profile's like count)
    4. Make tokens (sub menu: new tokens / refresh from saved)
    5. Other (sub menu: bots & pool, check setup, dashboards)
    0. Exit

The menu loads .env itself, so the tools it starts inherit the keys —
no `set -a; . ./.env` needed before running it. It never prints
tokens or passwords; option 5 shows only uid, name and region.
"""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gojo_env import load_dotenv

load_dotenv()

DEFAULT_UID = "5722654114"
DEFAULT_GUILD = "3092262952"
POOL = "like_pool.json"
TOKENS = "token_bd_new.json"


def _ask(prompt, default=""):
    try:
        v = input(f"{prompt} [{default}]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)
    return v or default


def _run(cmd, extra_env=None):
    env = dict(os.environ)
    env.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
    if extra_env:
        env.update(extra_env)
    try:
        return subprocess.run([sys.executable] + cmd, env=env).returncode
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


def _run_squad():
    print("\n-- Guild Glory --")
    fresh = _ask("Fresh bots? (y = create 4 new, n = use saved accounts)",
                 "y").lower().startswith("y")
    like = _ask("Like the profile? (y = like, n = already liked, skip)",
                "y").lower().startswith("y")
    guild = _ask("Guild ID", DEFAULT_GUILD)
    hours = _ask("Hours to run", "2")
    cmd = ["termux_runner.py", "--region", "BD", "--guild", guild,
           "--name", "ANIMEHUN", "--hours", hours]
    if fresh:
        cmd.append("--fresh")
    if not like:
        cmd.append("--no-like")
    print(f"\nStarting (live log below): {' '.join(cmd)}\n")
    _run(cmd)


def _like_submenu():
    while True:
        print("\n-- Like a profile --")
        print("1. Like with saved accounts")
        print("2. Create accounts (how many) and save to pool")
        print("0. Back")
        try:
            choice = input("\nPick: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBack.")
            return
        if choice == "0":
            return
        if choice == "1":
            uid = _ask("Profile UID to like", DEFAULT_UID)
            count = _ask("How many accounts (0 = all in pool)", "0")
            pool = _ask("Pool file", POOL)
            cmd = ["like_system.py", "like", "--uid", uid, "--pool", pool]
            if count != "0":
                cmd += ["--count", count]
            print(f"\nStarting: {' '.join(cmd)}\n")
            _run(cmd)
        elif choice == "2":
            count = _ask("How many accounts (10-9999)", "10")
            pool = _ask("Pool file", POOL)
            cmd = ["like_system.py", "create", "--count", count,
                   "--pool", pool]
            print(f"\nStarting: {' '.join(cmd)}\n")
            _run(cmd)
        else:
            print("Pick 0-2.")


def _check_likes():
    print("\n-- Check my likes --")
    uid = _ask("Profile UID", DEFAULT_UID)
    pool_path = ROOT / POOL
    if not pool_path.exists():
        print(f"No pool yet ({POOL}). Run option 2 first to make accounts.")
        return
    pool = json.loads(pool_path.read_text())
    if not pool:
        print(f"Pool is empty ({POOL}). Run option 2 first.")
        return
    import aiohttp
    _Orig = aiohttp.ClientSession

    class _P(_Orig):
        def __init__(self, *a, **k):
            k.setdefault("trust_env", True)
            super().__init__(*a, **k)

    aiohttp.ClientSession = _P
    import gojo_like

    async def _read():
        return await gojo_like.get_like_count(
            pool[0]["token"], uid, "BD",
            base_url=pool[0].get("server_url"))

    try:
        got = asyncio.run(_read())
    except Exception as e:
        print(f"Could not read profile: {type(e).__name__}: {e}")
        return
    if got:
        print(f"Profile {got[2]} ({got[0]}): {got[1]} likes")
    else:
        print("Could not read the profile (no answer from server).")


def _tokens_submenu():
    while True:
        print("\n-- Make tokens --")
        print("1. Make new tokens (create accounts)")
        print("2. Refresh tokens from saved accounts")
        print("0. Back")
        try:
            choice = input("\nPick: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBack.")
            return
        if choice == "0":
            return
        if choice == "1":
            count = _ask("How many tokens", "44")
            out = _ask("Save to", TOKENS)
            cmd = ["make_like_tokens.py", count, out]
            print(f"\nStarting: {' '.join(cmd)}\n")
            _run(cmd)
        elif choice == "2":
            pool = _ask("Pool file", POOL)
            cmd = ["like_system.py", "refresh", "--pool", pool]
            print(f"\nStarting: {' '.join(cmd)}\n")
            _run(cmd)
        else:
            print("Pick 0-2.")


def _other_submenu():
    while True:
        print("\n-- Other --")
        print("1. Show my bots & pool")
        print("2. Check setup (READY?)")
        print("3. Web dashboard (runs until Ctrl+C)")
        print("4. Parallel dashboard (runs until Ctrl+C)")
        print("0. Back")
        try:
            choice = input("\nPick: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBack.")
            return
        if choice == "0":
            return
        if choice == "1":
            _show_pool()
        elif choice == "2":
            print()
            _run(["main.py", "--check"])
        elif choice == "3":
            print("\nStarting web dashboard (Ctrl+C to come back)...\n")
            _run(["web_server.py"])
        elif choice == "4":
            print("\nStarting parallel dashboard (Ctrl+C to come back)...\n")
            _run(["ariyan_parallel_app.py"])
        else:
            print("Pick 0-4.")


def _show_pool():
    print("\n-- My bots & pool --")
    try:
        import gojo_storage
        accs = gojo_storage.load_json_file("account_bd.json", default=[])
        if isinstance(accs, dict):
            accs = accs.get("accounts") or []
    except Exception:
        accs = []
    print(f"Squad accounts (account_bd.json): {len(accs)}")
    for a in accs[-10:]:
        print(f"  {a.get('name')}  uid {a.get('uid')}")
    pool_path = ROOT / POOL
    if pool_path.exists():
        pool = json.loads(pool_path.read_text())
        print(f"Like pool ({POOL}): {len(pool)} accounts")
        for a in pool[-10:]:
            print(f"  {a.get('nickname')}  uid {a.get('uid')}  "
                  f"region {a.get('region')}")
    else:
        print(f"Like pool ({POOL}): none yet — run option 2.")
    print("(Tokens and passwords are never shown.)")


MENU = [
    ("1", "Guild Glory (create bots or use existing, like profile or "
          "already liked, join guild, play)",
     _run_squad),
    ("2", "Like a profile (sub menu)", _like_submenu),
    ("3", "Check my likes (read a profile's like count)", _check_likes),
    ("4", "Make tokens (sub menu)", _tokens_submenu),
    ("5", "Other (sub menu)", _other_submenu),
]


def main():
    print("\n===== GOJO v8 =====")
    while True:
        print()
        for key, label, _fn in MENU:
            print(f"{key}. {label}")
        print("0. Exit")
        try:
            choice = input("\nPick: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return
        if choice == "0":
            print("Bye.")
            return
        for key, _label, fn in MENU:
            if choice == key:
                try:
                    fn()
                except SystemExit:
                    pass
                except Exception as e:
                    print(f"Error: {type(e).__name__}: {e}")
                break
        else:
            print("Pick 0-5.")


if __name__ == "__main__":
    main()
