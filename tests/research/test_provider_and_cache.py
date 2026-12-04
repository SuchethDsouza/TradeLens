import asyncio

import pytest

from app.services.research import store as database
from app.config import settings
from app.services.research.errors import ProviderUnavailableError, SymbolNotFoundError
from app.services.research.fixture_provider import FixtureProvider
from app.services.research.market_data import MarketDataService


class CountingProvider(FixtureProvider):
    def __init__(self):
        self.calls = 0

    def fetch_info(self, symbol):
        self.calls += 1
        return super().fetch_info(symbol)


def run(coro):
    return asyncio.run(coro)


def test_cache_hit_then_marked_cached():
    p = CountingProvider()
    svc = MarketDataService(p)
    first = run(svc.get_info("TESTCO.NS"))
    second = run(svc.get_info("TESTCO.NS"))
    assert p.calls == 1
    assert first["meta"]["cache_status"] == "fresh"
    assert second["meta"]["cache_status"] == "cached"  # never presented as live


def test_cache_expiry_refetches(monkeypatch):
    monkeypatch.setattr(settings, "RESEARCH_CACHE_TTL_INFO_SECONDS", 0)
    p = CountingProvider()
    svc = MarketDataService(p)
    run(svc.get_info("TESTCO.NS"))
    run(svc.get_info("TESTCO.NS"))
    assert p.calls == 2


def test_provider_failure_without_cache_raises_503_error():
    p = FixtureProvider()
    p.fail_all = True
    with pytest.raises(ProviderUnavailableError):
        run(MarketDataService(p).get_info("TESTCO.NS"))


def test_stale_cache_served_when_provider_fails(monkeypatch):
    p = FixtureProvider()
    svc = MarketDataService(p)
    run(svc.get_info("TESTCO.NS"))
    monkeypatch.setattr(settings, "RESEARCH_CACHE_TTL_INFO_SECONDS", 0)
    p.fail_all = True
    r = run(svc.get_info("TESTCO.NS"))
    assert r["meta"]["cache_status"] == "stale_cache"
    assert "older cached data" in r["meta"]["notice"]


def test_not_found_is_not_masked_by_stale_cache():
    with pytest.raises(SymbolNotFoundError):
        run(MarketDataService(FixtureProvider()).get_info("NOPE.NS"))


def test_rate_limit_message(monkeypatch):
    class Limited(FixtureProvider):
        def fetch_info(self, symbol):
            raise RuntimeError("429 Too Many Requests")

    with pytest.raises(ProviderUnavailableError) as e:
        run(MarketDataService(Limited()).get_info("TESTCO.NS"))
    assert "rate-limiting" in e.value.message


def test_timeout(monkeypatch):
    import time

    class Slow(FixtureProvider):
        def fetch_info(self, symbol):
            time.sleep(1.5)
            return {}

    monkeypatch.setattr(settings, "RESEARCH_PROVIDER_TIMEOUT_SECONDS", 0.1)
    with pytest.raises(ProviderUnavailableError) as e:
        run(MarketDataService(Slow()).get_info("TESTCO.NS"))
    assert "timed out" in e.value.message


def test_cache_roundtrip_preserves_none():
    database.cache_set("k", {"a": None, "b": [1, None]})
    assert database.cache_get("k", 100)["payload"] == {"a": None, "b": [1, None]}


def test_api_provider_outage_returns_clean_error(rclient, provider):
    provider.fail_all = True
    r = rclient.get("/api/research/TESTCO.NS/overview")
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "provider_unavailable" and "Traceback" not in str(body)


def test_partial_data_company(rclient):
    fin = rclient.get("/api/research/NODATA.NS/financials").json()
    assert fin["availability"] == "unavailable" and fin["income"]["rows"] == []
    ov = rclient.get("/api/research/NODATA.NS/overview").json()
    assert "sector" in ov["missing_fields"] and ov["sector"] is None
    hist = rclient.get("/api/research/NODATA.NS/history?range=5y").json()
    assert hist["available_ranges"]["5y"] is False and hist["notes"]


def test_history_ranges_real_slices(rclient):
    h = rclient.get("/api/research/TESTCO.NS/history?range=1m").json()
    assert h["available_ranges"]["5y"] is True
    assert 15 <= len(h["bars"]) <= 25
    assert all(b["close"] > 0 for b in h["bars"])
    assert rclient.get("/api/research/TESTCO.NS/history?range=9y").status_code == 422


def test_price_label_never_claims_live(rclient):
    ov = rclient.get("/api/research/TESTCO.NS/overview").json()
    assert "not a live quote" in ov["price_label"]
