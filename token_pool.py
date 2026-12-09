"""GOODx JWT token pool (Step 18): our OWN tokens for likes, Garena-direct.

The friend's AYAN like API (~/workspace/likeapi-friend/app.py) showed
the pattern worth copying — one token-pool file per region, tokens
generated in a batch, likes measured before/after — and the flaw to
avoid: it sends every account's UID + password to a third-party
Vercel token service in a URL query. This pool does the opposite:

- Tokens come from logging OUR OWN saved bots in, through the one
  proven login path: gojo_like._login_bot (br_engine.GeNeRaTeAccEss,
  then nggl_core._complete_major_and_getlogin with a major_login
  fallback). Garena-direct only. No third-party token service, ever.
- Tokens are stored encrypted (gojo_storage.save_json_file,
  AES-256-GCM, GOJO_STORAGE_KEY, mode 0600). A missing storage key
  fails fast — no plaintext file is ever written.
- TTL is nggl_core.TOKEN_CACHE_TTL (4500 s = 75 minutes). Expired
  entries are dropped on read and the file is rewritten without them.
- One token likes one target per day, so take_token() hands out each
  token once and rotates; when the pool is empty it returns None —
  the caller must regenerate, never a fabricated token.

A JWT is never printed or logged anywhere in this module. Counts and
UIDs only. The pool is a short-lived cache, not a permanent
stockpile: with 4 bot accounts it holds at most 4 tokens per
75-minute window. More accounts = a bigger pool.

Run on the phone: python main.py --tokens [BD]
"""
import asyncio
import time
from pathlib import Path

import gojo_storage

ROOT = Path(__file__).resolve().parent

# Fallback when nggl_core cannot be imported (tests, minimal envs).
# The real value lives in nggl_core.TOKEN_CACHE_TTL and is identical.
TTL_FALLBACK_SECONDS = 4500


def _ttl_seconds():
    """Token lifetime in seconds, from nggl_core when available."""
    try:
        import nggl_core
        ttl = int(getattr(nggl_core, "TOKEN_CACHE_TTL", TTL_FALLBACK_SECONDS))
        return ttl if ttl > 0 else TTL_FALLBACK_SECONDS
    except Exception:
        return TTL_FALLBACK_SECONDS


def pool_path(region):
    """Encrypted pool file for a region, e.g. token_pool_bd.json."""
    region = (region or "BD").strip().upper() or "BD"
    return ROOT / f"token_pool_{region.lower()}.json"


def _is_valid(entry, now, ttl):
    if not isinstance(entry, dict):
        return False
    token = entry.get("token")
    if not isinstance(token, str) or not token:
        return False
    try:
        fetched_at = float(entry.get("fetched_at", 0))
    except (TypeError, ValueError):
        return False
    return 0 <= now - fetched_at < ttl


def _read_entries(region):
    """Raw entries from the pool file (list of dicts), or [].

    A missing file means an empty pool. A corrupt file also reads as
    empty — the file is left alone so the user can inspect it.
    """
    try:
        data = gojo_storage.load_json_file(pool_path(region), default=[])
    except (ValueError, OSError):
        return []
    if isinstance(data, dict):
        data = data.get("entries") or []
    if not isinstance(data, list):
        return []
    return [e for e in data if isinstance(e, dict)]


def _write_entries(region, entries):
    """Save entries encrypted; fails fast without GOJO_STORAGE_KEY."""
    gojo_storage.save_json_file(pool_path(region), entries)
    return True


def _prune(region, now=None):
    """Split the pool into (valid entries, expired count, total count).

    Expired entries are dropped and the file is rewritten without
    them. No token value is ever returned in a count.
    """
    now = time.time() if now is None else float(now)
    ttl = _ttl_seconds()
    entries = _read_entries(region)
    valid = [e for e in entries if _is_valid(e, now, ttl)]
    dropped = len(entries) - len(valid)
    if dropped:
        _write_entries(region, valid)
    return valid, dropped, len(entries)


def load_pool(region, now=None):
    """Valid pool entries for a region (expired ones dropped + file
    rewritten). Returns a list of dicts {uid, token, server_url,
    fetched_at, used}. Internal use only — callers must never print
    or log the token values."""
    valid, _dropped, _total = _prune(region, now=now)
    return valid


def pool_status(region, now=None):
    """Counts only — safe for menu/Hub display. No token values.

    {"valid": n, "expired_dropped": n, "total": n} where total is the
    entries found in the file before pruning.
    """
    valid, dropped, total = _prune(region, now=now)
    return {"valid": len(valid), "expired_dropped": dropped, "total": total}


def _default_login_fn():
    import gojo_like
    return gojo_like._login_bot


async def generate_pool(accounts, region="BD", *, login_fn=None, now=None):
    """Log in every account that lacks a valid token; store its JWT.

    accounts: saved-bot dicts (uid + pass/password), as read from
    account_bd.json via gojo_storage. login_fn defaults to the proven
    gojo_like._login_bot and must return (name, uid, jwt, server_url,
    error) — never a password. Returns counts only:
    {"generated": n, "reused": n, "failed": n, "failed_uids": [uids]}.
    No token value appears in the result, in a log line, or anywhere
    else. Raises RuntimeError (fail fast, no plaintext) when
    GOJO_STORAGE_KEY is missing.

    Note: the login itself always uses the proven BD path inside
    _login_bot; `region` selects the pool file (and the like-endpoint
    region) only.
    """
    now = time.time() if now is None else float(now)
    if login_fn is None:
        login_fn = _default_login_fn()
    valid, _dropped, _total = _prune(region, now=now)
    by_uid = {}
    for entry in valid:
        uid = str(entry.get("uid") or "").strip()
        if uid and uid not in by_uid:
            by_uid[uid] = entry
    generated = reused = failed = 0
    failed_uids = []
    seen = set()
    for account in accounts or []:
        if not isinstance(account, dict):
            continue
        uid = str(account.get("uid") or "").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        if uid in by_uid:
            reused += 1
            continue
        _name, login_uid, jwt, server_url, error = await login_fn(account)
        if not jwt:
            failed += 1
            failed_uids.append(uid)
            continue
        entry_uid = str(login_uid or uid).strip() or uid
        by_uid[entry_uid] = {
            "uid": entry_uid,
            "token": jwt,
            "server_url": server_url,
            "fetched_at": now,
            "used": False,
        }
        generated += 1
    _write_entries(region, list(by_uid.values()))
    return {"generated": generated, "reused": reused,
            "failed": failed, "failed_uids": failed_uids}


async def refresh_pool(accounts, region="BD", *, login_fn=None, now=None):
    """Regenerate expired/missing entries only; valid ones are reused.

    Same return shape as generate_pool. This is the call the CLI and
    the scheduler use — it never re-logs an account that already has
    a valid token.
    """
    return await generate_pool(accounts, region=region,
                               login_fn=login_fn, now=now)


def take_token(region, now=None):
    """Hand out one valid, unused JWT for the like step.

    Picks the oldest unused entry, marks it used=True, saves the
    pool, and returns the token string. Returns None when no unused
    valid token exists — the caller must regenerate, never a
    fabricated token. A token likes one target per day, so the pool
    rotates instead of reusing the same token for every like.
    """
    now = time.time() if now is None else float(now)
    valid, _dropped, _total = _prune(region, now=now)
    fresh = [e for e in valid if not e.get("used")]
    if not fresh:
        return None
    fresh.sort(key=lambda e: float(e.get("fetched_at", 0)))
    picked = fresh[0]
    picked["used"] = True
    _write_entries(region, valid)
    return picked.get("token")


def _load_saved_accounts():
    """Saved squad bots from account_bd.json (encrypted read).

    Same source the menu and the squad runner use. Returns a list of
    account dicts, or [] when the file is missing/unreadable.
    """
    try:
        accs = gojo_storage.load_json_file(ROOT / "account_bd.json", default=[])
    except Exception:
        return []
    if isinstance(accs, dict):
        accs = accs.get("accounts") or []
    if not isinstance(accs, list):
        return []
    return [a for a in accs if isinstance(a, dict) and a.get("uid")]


def run_tokens_cli(region="BD"):
    """`python main.py --tokens [region]`: build/refresh the pool.

    Returns an exit code (0 ok, 1 error). Prints counts and UIDs
    only — never a token value.
    """
    region = (region or "BD").strip().upper() or "BD"
    accounts = _load_saved_accounts()
    if not accounts:
        print("[TOKENS] No saved bot accounts in account_bd.json — "
              "generate bots first (menu option 1), then run --tokens.")
        return 1
    try:
        result = asyncio.run(refresh_pool(accounts, region=region))
    except RuntimeError as exc:
        print(f"[TOKENS] {exc}")
        return 1
    status = pool_status(region)
    print(f"[TOKENS] Region {region}: generated {result['generated']}, "
          f"reused {result['reused']}, failed {result['failed']} "
          f"(pool now holds {status['valid']} valid tokens).")
    if result["failed_uids"]:
        print("[TOKENS] Failed UIDs: " + ", ".join(result["failed_uids"]))
    return 0 if result["failed"] == 0 else 1
