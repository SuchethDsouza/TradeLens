"""Selling rules. US and Crypto: Invest only — a SELL must be covered by a holding (no naked selling, no intraday).
Short selling exists only as Indian intraday (MIS): opening, SL/TP direction, pending entries, journal import."""
import uuid
from datetime import datetime
from decimal import Decimal as D

import pytest

from app.services import trading_engine
from app.services.trading_engine import IST


def rid():
    return uuid.uuid4().hex


@pytest.fixture(autouse=True)
def _market_hours(monkeypatch):
    """Intraday opening orders are refused after 15:20 IST; freeze the clock to a Wednesday morning so the tests do not depend on when they run."""
    monkeypatch.setattr(trading_engine, "ist_now", lambda: datetime(2026, 12, 2, 11, 0, tzinfo=IST))


def place(c, side, qty="0.1", symbol="BTCUSDT", **kw):
    body = {"symbol": symbol, "side": side, "order_type": "MARKET", "quantity": qty, "client_request_id": rid()}
    body.update(kw)
    return c.post("/api/trading/orders", json=body)


def mis(c, side, qty="10", **kw):  # Indian intraday on TCS.NS (price 4000 in the test fixtures)
    return place(c, side, qty, "TCS.NS", product="MIS", **kw)


def pos(c, sym="BTCUSDT"):
    return next((p for p in c.get("/api/portfolio/positions").json()["items"] if p["symbol"] == sym), None)


def protect(c, sl=None, tp=None, sym="TCS.NS"):
    return c.put(f"/api/trading/positions/{sym}/protection", json={"stop_loss": sl, "take_profit": tp})


# ------------------------------------------------------------- US & Crypto: no naked selling
@pytest.mark.parametrize("symbol,qty", [("BTCUSDT", "0.1"), ("ETHUSDT", "1"), ("AAPL.US", "5")])
def test_sell_without_holding_is_rejected_in_us_and_crypto(alice, providers, symbol, qty):
    r = place(alice, "SELL", qty, symbol)
    assert r.status_code == 400 and "already hold" in r.json()["detail"] and "Short selling is not available" in r.json()["detail"]
    assert pos(alice, symbol) is None


@pytest.mark.parametrize("symbol,qty,price,kind", [("BTCUSDT", "0.1", "62000", "LIMIT"), ("BTCUSDT", "0.1", "58000", "STOP"),
                                                   ("AAPL.US", "5", "210", "LIMIT"), ("AAPL.US", "5", "190", "STOP")])
def test_pending_naked_sells_are_rejected_in_us_and_crypto(alice, providers, symbol, qty, price, kind):
    assert place(alice, "SELL", qty, symbol, order_type=kind, limit_price=price).status_code == 400


@pytest.mark.parametrize("symbol,qty,over", [("BTCUSDT", "0.1", "0.2"), ("AAPL.US", "5", "6")])
def test_sell_cannot_exceed_holding(alice, providers, symbol, qty, over):
    assert place(alice, "BUY", qty, symbol).status_code == 201
    r = place(alice, "SELL", over, symbol)                      # would flip the long into a short
    assert r.status_code == 400 and pos(alice, symbol)["side"] == "LONG" and pos(alice, symbol)["quantity"] == qty


def test_pending_sells_count_against_the_holding(alice, providers):
    place(alice, "BUY", "0.1")
    assert place(alice, "SELL", "0.06", order_type="LIMIT", limit_price="62000").status_code == 201
    assert place(alice, "SELL", "0.06", order_type="LIMIT", limit_price="63000").status_code == 400   # only 0.04 left uncommitted
    assert place(alice, "SELL", "0.04").status_code == 201


def test_selling_a_holding_is_allowed_and_can_be_closed_fully(alice, providers):
    place(alice, "BUY", "0.1")
    assert place(alice, "SELL", "0.04").status_code == 201 and pos(alice)["quantity"] == "0.06"
    r = alice.post("/api/trading/positions/close", json={"symbol": "BTCUSDT", "client_request_id": rid()})
    assert r.status_code in (200, 201) and pos(alice) is None


def test_intraday_is_not_available_for_us_and_crypto(alice, providers):
    assert place(alice, "BUY", "0.01", "BTCUSDT", product="MIS").status_code == 400
    assert place(alice, "SELL", "0.01", "BTCUSDT", product="MIS").status_code == 400
    assert place(alice, "SELL", "1", "AAPL.US", product="MIS").status_code == 400


def test_sell_levels_cannot_open_a_naked_short_via_protection_orders(alice, providers):
    assert place(alice, "SELL", "0.1", stop_loss="62000", take_profit="57000").status_code == 400
    assert pos(alice) is None


# -------------------------------------------------- Indian intraday: the only place a short can be opened
def test_intraday_sell_opens_a_short_and_buy_back_closes_it(alice, providers):
    assert mis(alice, "SELL").status_code == 201
    assert pos(alice, "TCS.NS")["side"] == "SHORT"
    providers["stock"].set("TCS.NS", "3800")
    r = mis(alice, "BUY")
    assert r.status_code == 201 and D(r.json()["order"]["realizedPnl"]) > 0 and pos(alice, "TCS.NS") is None


def test_short_levels_have_the_opposite_direction(alice, providers):
    assert mis(alice, "SELL", stop_loss="3900").status_code == 400      # stop must be ABOVE the price for a short
    assert mis(alice, "SELL", take_profit="4100").status_code == 400    # target must be BELOW
    assert mis(alice, "SELL", stop_loss="4200", take_profit="3700").status_code == 201
    p = pos(alice, "TCS.NS")
    assert p["stopLoss"] == "4200" and p["takeProfit"] == "3700"
    assert protect(alice, "3900", None).status_code == 400
    assert protect(alice, "4300", "3800").status_code == 200


def test_short_stop_loss_triggers_when_price_rises_and_buys_back(alice, providers):
    mis(alice, "SELL", stop_loss="4200", take_profit="3700")
    providers["stock"].set("TCS.NS", "4100")
    assert trading_engine.process_pending_orders() == []
    providers["stock"].set("TCS.NS", "4250")
    done = [r for r in trading_engine.process_pending_orders() if r.get("trigger") == "STOP_LOSS"]
    assert done and done[0]["side"] == "BUY" and done[0]["ok"] and pos(alice, "TCS.NS") is None


def test_short_take_profit_triggers_when_price_falls(alice, providers):
    mis(alice, "SELL", take_profit="3700")
    providers["stock"].set("TCS.NS", "3650")
    assert [r for r in trading_engine.process_pending_orders() if r.get("trigger") == "TAKE_PROFIT"]
    buy = next(o for o in alice.get("/api/orders?status=FILLED").json()["items"] if o["trigger"] == "TAKE_PROFIT")
    assert D(buy["realizedPnl"]) > 0


def test_a_closing_order_cannot_carry_levels(alice, providers):
    place(alice, "BUY")
    r = place(alice, "SELL", stop_loss="70000")                  # this SELL would close the long
    assert r.status_code == 400 and "closes your open position" in r.json()["detail"]


def test_covered_short_imports_into_the_journal_as_a_short(alice, providers):
    mis(alice, "SELL")
    providers["stock"].set("TCS.NS", "3800")
    oid = mis(alice, "BUY").json()["order"]["id"]
    r = alice.post(f"/api/journal/from-order/{oid}")
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["direction"] == "SELL" and j["actual"]["result"] == "WIN"
