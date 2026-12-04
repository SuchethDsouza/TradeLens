import pytest

from app.services.research.errors import InvalidSymbolError
from app.services.research.utils.symbols import exchange_for, validate_symbol


@pytest.mark.parametrize("raw,expected", [("reliance", "RELIANCE"), (" tcs.ns ", "TCS.NS"), ("500325.BO", "500325.BO"),
                                          ("M&M.NS", "M&M.NS"), ("BAJAJ-AUTO.NS", "BAJAJ-AUTO.NS")])
def test_valid_symbols(raw, expected):
    assert validate_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", None, "AB CD", "X;DROP", "../etc", "TCS.XX", "A" * 40, "<script>"])
def test_invalid_symbols(raw):
    with pytest.raises(InvalidSymbolError):
        validate_symbol(raw)


def test_exchange_for():
    assert exchange_for("TCS.NS") == "NSE"
    assert exchange_for("500325.BO") == "BSE"
    assert exchange_for("TCS") is None


def test_search_catalogue_match(rclient):
    r = rclient.get("/api/research/search", params={"q": "reliance"})
    assert r.status_code == 200
    body = r.json()
    assert body["results"][0]["symbol"] == "RELIANCE.NS"
    assert "catalogue" in body["coverage"].lower()


def test_search_by_ticker_exact_first(rclient):
    results = rclient.get("/api/research/search", params={"q": "tcs"}).json()["results"]
    assert results[0]["code"] == "TCS"


def test_search_no_results_is_empty_not_fake(rclient):
    body = rclient.get("/api/research/search", params={"q": "zzzzqqq"}).json()
    assert body["results"] == []


def test_search_provider_failure_falls_back_to_catalogue(rclient, provider):
    provider.fail_all = True
    body = rclient.get("/api/research/search", params={"q": "infosys"}).json()
    assert body["results"][0]["symbol"] == "INFY.NS"
    assert body["provider_notice"]


def test_search_rejects_empty_and_long(rclient):
    assert rclient.get("/api/research/search", params={"q": ""}).status_code == 422
    assert rclient.get("/api/research/search", params={"q": "x" * 80}).status_code == 422


def test_invalid_symbol_endpoint(rclient):
    r = rclient.get("/api/research/bad%20sym/overview")
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_symbol"


def test_unknown_symbol_404(rclient):
    r = rclient.get("/api/research/NOPE.NS/overview")
    assert r.status_code == 404
    assert r.json()["code"] == "symbol_not_found"
