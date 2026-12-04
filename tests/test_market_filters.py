"""Optional `market` filters added for the Indian / Crypto environments. All are additive: without the parameter nothing changes."""
from tests.conftest import second_client


def test_watchlist_market_filter(alice, providers):
    alice.post("/api/watchlist", json={"symbol": "RELIANCE.NS"})
    alice.post("/api/watchlist", json={"symbol": "BTCUSDT"})
    assert {i["symbol"] for i in alice.get("/api/watchlist").json()["items"]} == {"RELIANCE.NS", "BTCUSDT"}   # unchanged default
    assert [i["symbol"] for i in alice.get("/api/watchlist?market=CRYPTO").json()["items"]] == ["BTCUSDT"]
    assert [i["symbol"] for i in alice.get("/api/watchlist?market=STOCK").json()["items"]] == ["RELIANCE.NS"]
    assert alice.get("/api/watchlist?market=GOLD").status_code == 422
    assert second_client().get("/api/watchlist?market=CRYPTO").json()["items"] == []


def test_alerts_market_filter(alice, providers):
    alice.post("/api/alerts", json={"symbol": "BTCUSDT", "direction": "ABOVE", "target_price": "65000"})
    alice.post("/api/alerts", json={"symbol": "TCS.NS", "direction": "ABOVE", "target_price": "5000"})
    assert len(alice.get("/api/alerts").json()["items"]) == 2
    assert [a["symbol"] for a in alice.get("/api/alerts?market=CRYPTO").json()["items"]] == ["BTCUSDT"]
    assert [a["symbol"] for a in alice.get("/api/alerts?market=STOCK").json()["items"]] == ["TCS.NS"]


def test_orders_csv_market_filter(alice, providers):
    alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "BUY", "order_type": "MARKET", "quantity": "0.1", "client_request_id": "c1"})
    alice.post("/api/trading/orders", json={"symbol": "RELIANCE.NS", "side": "BUY", "order_type": "MARKET", "quantity": "1", "client_request_id": "s1"})
    full = alice.get("/api/orders/export.csv").text
    crypto = alice.get("/api/orders/export.csv?market=CRYPTO").text
    assert "BTCUSDT" in full and "RELIANCE.NS" in full
    assert "BTCUSDT" in crypto and "RELIANCE.NS" not in crypto


def test_announcements_limit_param(alice):
    assert alice.get("/api/announcements?limit=20").status_code == 200
    assert alice.get("/api/announcements?limit=0").status_code == 422


def test_ai_market_validation_and_insight_filter(alice):
    assert alice.post("/api/ai/chart-analysis", json={"symbol": "BTCUSDT", "timeframe": "1D", "market": "BOGUS"}).status_code == 422
    assert alice.get("/api/ai/insights?market=CRYPTO").json()["items"] == []
    assert alice.post("/api/ai/review/weekly?market=BOGUS").status_code == 422
