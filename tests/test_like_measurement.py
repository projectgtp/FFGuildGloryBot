"""Like step honesty: names + source, and a measured count delta.

Phone proof 2026-12-09: the log said "[Like] 4/4 bots liked
profile 5722654114" with all OK, but the profile count stayed 8121
(8122 at most) — a LikeProfile 200 does not prove the count moved.
like_squad now reads the count before and after (the same
GetPlayerPersonalShow read the LIKE API zip uses, already in
gojo_like.get_like_count) and reports the real delta; when the
count read itself fails, the delta is "not measured", never 0.

These tests use stubbed logins / count reads / likes — no live
server, no real accounts, no JWT ever leaves the stub.
"""
import asyncio
import os

import pytest

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import gojo_like


def _results(names_sources):
    return [{"uid": str(1000 + i), "name": n, "source": s,
             "ok": True, "status": 200, "detail": ""}
            for i, (n, s) in enumerate(names_sources)]


def test_summary_measured_delta():
    line = gojo_like.format_like_summary(
        _results([("Goodx_AB12", "fresh"), ("Goodx_CD34", "fresh")]),
        {"before": 8121, "after": 8122, "delta": 1, "sent": 2, "total": 2})
    assert "count before 8121, after 8122, delta +1" in line
    assert "Goodx_AB12 (fresh)=OK" in line
    assert "Goodx_CD34 (fresh)=OK" in line


def test_summary_measured_zero_delta_is_reported_not_hidden():
    # A measured 0 is a real finding (the 200s did not move the
    # count) — it must be printed as +0, never as "not measured".
    line = gojo_like.format_like_summary(
        _results([("Goodx_AB12", "fresh")]),
        {"before": 8121, "after": 8121, "delta": 0, "sent": 1, "total": 1})
    assert "delta +0" in line
    assert "NOT measured" not in line


def test_summary_unmeasured_never_claims_a_delta():
    line = gojo_like.format_like_summary(
        _results([("Goodx_AB12", "fresh")]),
        {"before": None, "after": None, "delta": None,
         "sent": 1, "total": 1})
    assert "count NOT measured" in line
    assert "delta" in line and "delta +" not in line
    assert "does not prove a like landed" in line


def test_summary_after_only_reports_now_not_delta():
    line = gojo_like.format_like_summary(
        _results([("Goodx_AB12", "saved")]),
        {"before": None, "after": 8122, "delta": None,
         "sent": 1, "total": 1})
    assert "count now 8122" in line
    assert "delta unknown" in line


def test_summary_names_source_and_failures():
    results = [{"uid": "1", "name": "Goodx_AA", "source": "saved",
                "ok": True, "status": 200, "detail": ""},
               {"uid": "2", "name": "Goodx_BB", "source": "unknown",
                "ok": False, "status": 0, "detail": "Login failed"}]
    line = gojo_like.format_like_summary(
        results,
        {"before": 8121, "after": 8121, "delta": 0, "sent": 1, "total": 2})
    assert "Goodx_AA (saved)=OK" in line
    # Unknown provenance is labelled, never guessed as fresh/saved.
    assert "Goodx_BB (fresh/saved not recorded)=FAIL" in line


def test_resolve_source_never_guesses():
    assert gojo_like._resolve_source({"name": "X"}, "fresh") == "fresh"
    assert gojo_like._resolve_source({"name": "X", "source": "saved"}) == "saved"
    # Per-account source wins over the caller parameter.
    assert gojo_like._resolve_source(
        {"name": "X", "source": "fresh"}, "saved") == "fresh"
    assert gojo_like._resolve_source({"name": "X"}) == "unknown"
    assert gojo_like._resolve_source({"name": "X"}, "bogus") == "unknown"


async def _fake_sleep(delay):
    return None


@pytest.fixture
def _no_sleep(monkeypatch):
    # like_squad waits 20 s for the slow server count; tests skip it.
    monkeypatch.setattr(gojo_like.asyncio, "sleep", _fake_sleep)
    monkeypatch.setattr(gojo_like, "LIKE_COUNT_SETTLE_SECONDS", 0.0)


def _stub_like_run(monkeypatch, counts):
    """Stub the login / count-read / like calls. counts is the list
    of values get_like_count returns, in order (before, then after).
    """
    logins = {"n": 0}

    async def fake_login(account):
        logins["n"] += 1
        return (account.get("name", "?"), str(account.get("uid")),
                f"jwt-for-{account.get('uid')}", "https://game.example", None)

    count_iter = iter(counts)

    async def fake_count(jwt, target_uid, target_region, base_url=None):
        try:
            likes = next(count_iter)
        except StopIteration:
            return None
        if likes is None:
            return None
        return ("Only Goku!!", likes, int(target_uid))

    async def fake_send(jwt, target_uid, target_region, base_url=None):
        return 200, ""

    monkeypatch.setattr(gojo_like, "_login_bot", fake_login)
    monkeypatch.setattr(gojo_like, "get_like_count", fake_count)
    monkeypatch.setattr(gojo_like, "send_like", fake_send)
    recorded = {}

    def fake_record(uid, sent, total, before=None, after=None, region="BD"):
        recorded["args"] = (uid, sent, total, before, after, region)

    import like_targets
    monkeypatch.setattr(like_targets, "record_like", fake_record)
    return logins, recorded


def test_like_squad_measures_delta_and_names_bots(
        monkeypatch, _no_sleep, capsys):
    accounts = [{"uid": "1", "pass": "x", "name": "Goodx_AA"},
                {"uid": "2", "pass": "x", "name": "Goodx_BB"}]
    logins, recorded = _stub_like_run(monkeypatch, [8121, 8122])
    results = asyncio.run(gojo_like.like_squad(
        accounts, account_source="fresh"))
    assert [r["name"] for r in results] == ["Goodx_AA", "Goodx_BB"]
    assert all(r["source"] == "fresh" for r in results)
    assert all(r["ok"] for r in results)
    # No JWT in any result dict: a log line can never leak one.
    assert all("jwt" not in r and "token" not in r for r in results)
    assert gojo_like.LAST_LIKE_SUMMARY == {
        "before": 8121, "after": 8122, "delta": 1, "sent": 2, "total": 2}
    out = capsys.readouterr().out
    assert "count before 8121, after 8122, delta +1" in out
    assert "Goodx_AA (fresh)=OK" in out
    # The first bot's login is reused for its like (no double login).
    assert logins["n"] == 2
    assert recorded["args"][1:3] == (2, 2)


def test_like_squad_unmeasured_when_count_read_fails(
        monkeypatch, _no_sleep, capsys):
    accounts = [{"uid": "1", "pass": "x", "name": "Goodx_AA"}]
    _stub_like_run(monkeypatch, [None, None])
    results = asyncio.run(gojo_like.like_squad(accounts))
    assert results[0]["ok"] is True  # the like itself still 200s
    assert results[0]["source"] == "unknown"
    assert gojo_like.LAST_LIKE_SUMMARY["delta"] is None
    out = capsys.readouterr().out
    assert "count NOT measured" in out
    assert "does not prove a like landed" in out


def test_like_from_account_missing_credentials():
    result = asyncio.run(gojo_like.like_from_account({"name": "Goodx_AA"}))
    assert result["ok"] is False
    assert result["source"] == "unknown"
    assert "jwt" not in result
