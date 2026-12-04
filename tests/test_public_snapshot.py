"""Public (logged-out) market snapshot used by the marketing homepage: no auth, no user data, degrades instead of failing."""
import pytest

from app.routers import public
from app.services.market_data import registry
from tests.fakes import FakeProvider


@pytest.fixture(autouse=True)
def clear_snapshot_cache():
    public._cache.clear()
    yield
    public._cache.clear()


class IndexProvider(FakeProvider):
    """FakeProvider whose indices() accepts the optional region argument the real providers take."""

    def indices(self, region=None):
        return [{"symbol": "^NSEI", "name": "Nifty 50", "region": "IN", "currency": "INR", "price": "24000.5", "change": "10", "changePercent": "0.04",
                 "asOf": None, "isDelayed": True, "spark": [1, 2, 3], "error": None, "internalNote": "must not leak"}] if region == "IN" else [
                {"symbol": "^GSPC", "name": "S&P 500", "region": "US", "currency": "USD", "price": "5000", "change": "-5", "changePercent": "-0.1",
                 "asOf": None, "isDelayed": False, "spark": [3, 2, 1], "error": None}]

    def tickers_24h(self):
        return [{"symbol": "BTCUSDT", "display": "BTC/USDT", "price": "60000", "changePercent": "1.5"},
                {"symbol": "XRPUSDT", "display": "XRP/USDT", "price": "0.5", "changePercent": "0.1"}]


def test_snapshot_needs_no_login_and_only_whitelisted_fields(client, providers):
    registry.set_providers(IndexProvider("STOCK", "INR"), IndexProvider("CRYPTO", "USDT"), IndexProvider("US", "USD"))
    r = client.get("/api/public/market-snapshot")
    assert r.status_code == 200
    d = r.json()
    assert {i["symbol"] for i in d["indices"]} == {"^NSEI", "^GSPC"}
    assert all("internalNote" not in i for i in d["indices"])           # explicit field whitelist
    assert [c["symbol"] for c in d["crypto"]] == ["BTCUSDT"]              # only the configured majors that exist
    assert d["indices"][0]["isDelayed"] is True                           # delay flag is passed through, never dropped
    assert d["errors"] == {} and d["ttlSeconds"] == 60 and "Yahoo" in d["sources"]["indices"]


def test_snapshot_degrades_to_empty_lists_when_providers_fail(client, providers):
    providers["stock"].fail = True   # provider outage
    r = client.get("/api/public/market-snapshot")
    assert r.status_code == 200
    d = r.json()
    assert d["indices"] == [] and d["errors"]["indices"] == "unavailable"


def test_snapshot_is_cached_between_requests(client, providers):
    calls = []
    class Counting(IndexProvider):
        def tickers_24h(self):
            calls.append(1)
            return super().tickers_24h()
    registry.set_providers(Counting("STOCK", "INR"), Counting("CRYPTO", "USDT"), Counting("US", "USD"))
    client.get("/api/public/market-snapshot"); client.get("/api/public/market-snapshot")
    assert len(calls) == 1


def test_index_page_serves_homepage_assets_and_metadata(client):
    html = client.get("/").text
    assert "Intelligent Market Analysis, Research &amp; Paper Trading" in html or "Intelligent Market Analysis, Research & Paper Trading" in html
    assert "/static/css/home.css" in html and 'property="og:image"' in html
    for asset in ("css/home.css", "js/home.js", "assets/home/bull-run.webp", "assets/home/bear-run.webp", "assets/home/og-image.jpg"):
        assert client.get("/static/" + asset).status_code == 200, asset
