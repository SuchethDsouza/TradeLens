"""YFinanceProvider fallbacks, tested with fake Yahoo objects (no network)."""
import httpx
import pytest

from app.services.research.errors import SymbolNotFoundError
from app.services.research import market_data as mds
from app.services.research.market_data import YFinanceProvider


class FakeFast(dict):
    pass


class FakeTicker:
    def __init__(self, info=None, info_exc=None, fast=None, fast_exc=None):
        self._info, self._info_exc, self._fast, self._fast_exc = info, info_exc, fast, fast_exc

    @property
    def info(self):
        if self._info_exc:
            raise self._info_exc
        return self._info

    @property
    def fast_info(self):
        if self._fast_exc:
            raise self._fast_exc
        return self._fast


def patch_ticker(monkeypatch, ticker):
    monkeypatch.setattr(YFinanceProvider, "_ticker", staticmethod(lambda _s: ticker))


def test_info_failure_falls_back_to_fast_info(monkeypatch):
    t = FakeTicker(info_exc=RuntimeError("Too Many Requests"),
                   fast=FakeFast(lastPrice=480.5, previousClose=470.0, marketCap=3.0e11, yearHigh=600.0, yearLow=380.0,
                                 lastVolume=1.5e6, currency="INR", exchange="NSI"))
    patch_ticker(monkeypatch, t)
    info = YFinanceProvider().fetch_info("APOLLOTYRE.NS")
    assert info["price"] == 480.5 and info["previous_close"] == 470.0 and info["currency"] == "INR"
    assert info["name"] is None and info["summary"] is None  # profile fields stay missing, never invented


def test_empty_info_uses_fast_info(monkeypatch):
    patch_ticker(monkeypatch, FakeTicker(info={}, fast=FakeFast(last_price=10.0, currency="INR")))
    assert YFinanceProvider().fetch_info("X.NS")["price"] == 10.0


def test_total_failure_is_provider_error_not_not_found(monkeypatch):
    err = RuntimeError("connection reset")
    patch_ticker(monkeypatch, FakeTicker(info_exc=err, fast_exc=RuntimeError("also down")))
    with pytest.raises(RuntimeError):
        YFinanceProvider().fetch_info("X.NS")
    patch_ticker(monkeypatch, FakeTicker(info_exc=err, fast=FakeFast()))  # fast_info empty but info errored
    with pytest.raises(RuntimeError):
        YFinanceProvider().fetch_info("X.NS")


def test_unknown_symbol_still_not_found(monkeypatch):
    patch_ticker(monkeypatch, FakeTicker(info={}, fast=FakeFast()))
    with pytest.raises(SymbolNotFoundError):
        YFinanceProvider().fetch_info("NOPE.NS")


def test_normal_info_path_unchanged(monkeypatch):
    patch_ticker(monkeypatch, FakeTicker(info={"longName": "Apollo Tyres Limited", "currentPrice": 500.0}))
    assert YFinanceProvider().fetch_info("APOLLOTYRE.NS")["name"] == "Apollo Tyres Limited"


def test_search_falls_back_to_direct_endpoint(monkeypatch):
    import yfinance

    class BrokenSearch:
        def __init__(self, *a, **k):
            raise RuntimeError("blocked")

    monkeypatch.setattr(yfinance, "Search", BrokenSearch)
    payload = {"quotes": [{"symbol": "APOLLOTYRE.NS", "quoteType": "EQUITY", "longname": "Apollo Tyres Limited"},
                          {"symbol": "APOLLO", "quoteType": "EQUITY", "shortname": "US stock"},
                          {"symbol": "APOLLOTYRE.BO", "quoteType": "EQUITY", "shortname": "APOLLO TYRES"}]}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json=payload, request=httpx.Request("GET", "https://x")))
    out = YFinanceProvider().search("apollo tyres")
    assert [r["symbol"] for r in out] == ["APOLLOTYRE.NS", "APOLLOTYRE.BO"]  # non-Indian listings filtered out


def test_provider_errors_are_logged_with_real_cause(rclient, provider, caplog):
    import logging

    provider.fail_all = True
    with caplog.at_level(logging.WARNING, logger="tradelens.research.provider"):
        assert rclient.get("/api/research/TESTCO.NS/overview").status_code == 503
    assert "simulated provider outage" in caplog.text


def test_catalogue_has_apollo_tyres(rclient):
    results = rclient.get("/api/research/search", params={"q": "apollo"}).json()["results"]
    assert {"APOLLOTYRE.NS", "APOLLOHOSP.NS"} <= {r["symbol"] for r in results}


def test_acc_in_catalogue(rclient):
    assert any(r["symbol"] == "ACC.NS" for r in rclient.get("/api/research/search", params={"q": "ACC"}).json()["results"])


def test_specific_reason_reaches_api_response(rclient, provider):
    provider.fail_all = True
    msg = rclient.get("/api/research/TESTCO.NS/overview").json()["detail"]
    assert "technical: RuntimeError" in msg


# ------------------------------------------------------------------ admin-only diagnostics
def test_diagnostics_requires_admin(rclient):
    assert rclient.get("/api/research/diagnostics").status_code == 403


def test_diagnostics_endpoint(research_provider, monkeypatch):
    from app.config import settings
    from tests.conftest import make_admin

    monkeypatch.setattr(settings, "RESEARCH_DIAGNOSTICS_SYMBOL", "TESTCO.NS")
    body = make_admin().get("/api/research/diagnostics").json()
    assert body["all_ok"] is True and len(body["checks"]) == 4
    assert body["checks"][0]["check"].startswith("Python packages")


def test_diagnostics_reports_failure_meaning(research_provider):
    from tests.conftest import make_admin

    research_provider.fail_all = True
    body = make_admin().get("/api/research/diagnostics").json()
    assert body["all_ok"] is False and body["checks"][1]["error_type"] == "RuntimeError" and body["checks"][1]["meaning"]


def test_diagnostics_detects_broken_environment(research_provider, monkeypatch):
    import app.routers.research as r
    from tests.conftest import make_admin

    def broken():
        raise ImportError("No module named 'numpy._core._multiarray_umath'")

    monkeypatch.setattr(r, "_imports", broken)
    body = make_admin().get("/api/research/diagnostics").json()
    assert body["all_ok"] is False and len(body["checks"]) == 1
    assert "not a Yahoo Finance problem" in body["checks"][0]["meaning"]


@pytest.mark.parametrize("exc,expect", [
    (RuntimeError("429 Too Many Requests"), "rate-limiting"),
    (TimeoutError("read timed out"), "timed out"),
    (ConnectionError("Failed to resolve 'query1.finance.yahoo.com'"), "Cannot reach Yahoo"),
    (RuntimeError("HTTP 403 Forbidden"), "refused the request"),
    (ValueError("Expecting value: line 1 column 1"), "could not read"),
    (RuntimeError("weird"), "unexpected error"),
    (ImportError("Importing the numpy C-extensions failed"), "not a Yahoo Finance problem"),
    (AttributeError("module 'yfinance' has no attribute 'Ticker'"), "not a Yahoo Finance problem"),
])
def test_error_classification(exc, expect):
    msg = mds.classify_provider_error(exc)
    assert expect in msg and "technical:" in msg


def test_search_also_tries_exact_ticker_variants(monkeypatch):
    seen = []

    def fake_once(self, q):
        seen.append(q)
        if q == "ACC":  # worldwide results only: nothing Indian survives the NSE/BSE filter
            return []
        if q == "ACC.NS":
            return [{"symbol": "ACC.NS", "name": "ACC Limited", "exchange": "NSE", "sector": None}]
        return []

    monkeypatch.setattr(YFinanceProvider, "_search_once", fake_once)
    out = YFinanceProvider().search("ACC")
    assert seen == ["ACC", "ACC.NS", "ACC.BO"]
    assert [r["symbol"] for r in out] == ["ACC.NS"]


def test_search_multiword_does_not_add_variants_and_orders_exact_first(monkeypatch):
    seen = []

    def fake_once(self, q):
        seen.append(q)
        return [{"symbol": "ZZ.BO", "name": "z", "exchange": "BSE", "sector": None},
                {"symbol": "ABC.NS", "name": "a", "exchange": "NSE", "sector": None}]

    monkeypatch.setattr(YFinanceProvider, "_search_once", fake_once)
    assert YFinanceProvider().search("apollo tyres") and seen == ["apollo tyres"]
    seen.clear()
    out = YFinanceProvider().search("zz")
    assert out[0]["symbol"] == "ZZ.BO"  # exact ticker match is first even though it is BSE


def test_search_raises_only_if_every_variant_fails(monkeypatch):
    monkeypatch.setattr(YFinanceProvider, "_search_once", lambda self, q: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        YFinanceProvider().search("ACC")
