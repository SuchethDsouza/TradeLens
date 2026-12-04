"""Intraday (MIS) for the Indian market: margin, intraday brokerage, 15:20 IST auto square-off, margin call, delivery/intraday separation."""
import uuid
from datetime import datetime
from decimal import Decimal as D

from app.services import trading_engine
from app.services.trading_engine import IST


def rid():
    return uuid.uuid4().hex


def place(c, side, qty="5", symbol="TCS.NS", **kw):
    body = {"symbol": symbol, "side": side, "order_type": "MARKET", "quantity": qty, "client_request_id": rid()}
    body.update(kw)
    return c.post("/api/trading/orders", json=body)


def pos(c, sym="TCS.NS"):
    return next((p for p in c.get("/api/portfolio/positions").json()["items"] if p["symbol"] == sym), None)


def stock(c):
    return next(a for a in c.get("/api/portfolio/summary").json()["accounts"] if a["market"] == "STOCK")


WED = lambda h, m: datetime(2026, 12, 2, h, m, tzinfo=IST)  # a Wednesday


def test_mis_blocks_only_margin_and_charges_intraday_brokerage(alice, providers):
    r = place(alice, "BUY", product="MIS")
    assert r.status_code == 201 and r.json()["order"]["product"] == "MIS"
    p = pos(alice)
    assert p["product"] == "MIS" and p["leverage"] == "5" and D(p["exposure"]) == 20000 and D(p["margin"]) == 4000
    assert D(stock(alice)["cash"]) == D(1_000_000) - 4000 - D("6")  # margin + 0.03% of 20,000


def test_intraday_brokerage_is_capped_at_20(alice, providers):
    providers["stock"].set("TCS.NS", "100000")
    place(alice, "BUY", qty="10", product="MIS")   # value 1,000,000 -> 0.03% = 300, capped at 20
    assert D(stock(alice)["cash"]) == D(1_000_000) - 200_000 - 20


def test_closing_releases_margin_and_realizes_pnl_on_full_exposure(alice, providers):
    place(alice, "BUY", product="MIS")
    providers["stock"].set("TCS.NS", "4100")
    assert D(pos(alice)["unrealizedPnl"]) == 500  # profit on the FULL 5 shares, not just the margin
    r = alice.post("/api/trading/positions/close", json={"symbol": "TCS.NS", "client_request_id": rid()})
    assert r.status_code == 200 and r.json()["order"]["product"] == "MIS"
    assert pos(alice) is None
    assert D(stock(alice)["cash"]) == D(1_000_000) + 500 - D("6") - D("6.15")


def test_equity_invariant_holds_with_margin(alice, providers):
    place(alice, "SELL", product="MIS")  # intraday short
    providers["stock"].set("TCS.NS", "3900")
    s = stock(alice)
    assert D(s["equity"]) - D(s["initialBalance"]) == D(s["realizedPnl"]) + D(s["unrealizedPnl"])


def test_intraday_is_indian_stocks_only(alice, providers):
    assert place(alice, "BUY", qty="1", symbol="AAPL.US", product="MIS").status_code >= 400
    assert place(alice, "BUY", qty="0.01", symbol="BTCUSDT", product="MIS").status_code >= 400


def test_not_enough_margin_is_rejected(alice, providers):
    providers["stock"].set("TCS.NS", "100000")
    assert place(alice, "BUY", qty="100", product="MIS").status_code >= 400  # needs 2,000,000 margin


def test_delivery_and_intraday_cannot_be_mixed(alice, providers):
    assert place(alice, "BUY", qty="2").status_code == 201
    assert place(alice, "BUY", qty="2", product="MIS").status_code >= 400


def test_new_intraday_orders_blocked_after_cutoff_but_closing_allowed(alice, providers, monkeypatch):
    place(alice, "BUY", product="MIS")
    monkeypatch.setattr(trading_engine, "ist_now", lambda: WED(15, 25))
    assert place(alice, "BUY", product="MIS").status_code >= 400
    assert alice.post("/api/trading/positions/close", json={"symbol": "TCS.NS", "client_request_id": rid()}).status_code == 200


def test_auto_square_off_at_cutoff(alice, providers):
    place(alice, "BUY", product="MIS")
    alice.post("/api/trading/orders", json={"symbol": "TCS.NS", "side": "SELL", "order_type": "LIMIT", "limit_price": "4500", "quantity": "5",
                                            "product": "MIS", "client_request_id": rid()})
    assert trading_engine.square_off_intraday(now=WED(11, 0)) == []  # before 15:20 nothing happens
    out = trading_engine.square_off_intraday(now=WED(15, 21))
    assert len(out) == 1 and out[0]["trigger"] == "AUTO_SQOFF" and out[0]["ok"]
    assert pos(alice) is None
    orders = alice.get("/api/orders?market=STOCK&page_size=50").json()["items"]
    assert any(o["trigger"] == "AUTO_SQOFF" and o["status"] == "FILLED" for o in orders)
    assert not any(o["status"] == "PENDING" for o in orders)  # the pending intraday limit was cancelled


def test_delivery_positions_are_not_squared_off(alice, providers):
    place(alice, "BUY", qty="2")
    assert trading_engine.square_off_intraday(now=WED(15, 25)) == []
    assert pos(alice) is not None


def test_margin_call_closes_position_when_loss_reaches_90_percent_of_margin(alice, providers):
    place(alice, "BUY", product="MIS")           # margin 4,000
    providers["stock"].set("TCS.NS", "3500")      # loss 2,500 (62%)
    assert trading_engine.square_off_intraday(now=WED(11, 0)) == []
    providers["stock"].set("TCS.NS", "3250")      # loss 3,750 (>= 90% = 3,600)
    out = trading_engine.square_off_intraday(now=WED(11, 5))
    assert len(out) == 1 and out[0]["trigger"] == "MARGIN_CALL"
    assert pos(alice) is None and D(stock(alice)["cash"]) > 0


def test_account_exposes_intraday_settings_for_indian_wallet_only(alice, providers):
    rows = {a["market"]: a for a in alice.get("/api/trading/accounts").json()}
    assert rows["STOCK"]["intraday"]["leverage"] == "5" and rows["STOCK"]["intraday"]["cutoff"] == "15:20"
    assert "intraday" not in rows["US"] and "intraday" not in rows["CRYPTO"]


# ------------------------------------------------- delivery: no selling of shares you do not own
def test_delivery_sell_without_holding_is_rejected(alice, providers):
    r = place(alice, "SELL", qty="5")
    assert r.status_code == 400 and "already hold" in r.json()["detail"] and pos(alice) is None


def test_delivery_sell_limit_at_any_price_without_holding_is_rejected(alice, providers):
    for price in ("4500", "3500"):  # a limit above the price and a stop below it: neither may queue a naked sell
        kind = "LIMIT" if price == "4500" else "STOP"
        assert place(alice, "SELL", order_type=kind, limit_price=price).status_code == 400


def test_delivery_sell_cannot_exceed_holding_including_pending_sells(alice, providers):
    place(alice, "BUY", qty="5")
    assert place(alice, "SELL", qty="6").status_code == 400
    assert place(alice, "SELL", qty="3", order_type="LIMIT", limit_price="4500").status_code == 201
    assert place(alice, "SELL", qty="3", order_type="LIMIT", limit_price="4600").status_code == 400  # only 2 left uncommitted
    assert place(alice, "SELL", qty="2").status_code == 201
    assert pos(alice)["quantity"] == "3"


def test_intraday_sell_first_is_still_allowed(alice, providers):
    assert place(alice, "SELL", product="MIS").status_code == 201 and pos(alice)["side"] == "SHORT"


def test_us_and_crypto_naked_selling_is_rejected(alice, providers):
    assert place(alice, "SELL", qty="0.01", symbol="BTCUSDT").status_code == 400
    assert place(alice, "SELL", qty="1", symbol="AAPL.US").status_code == 400


# ------------------------------------------------- Invest wording, intraday both sides + square-off
def test_invest_sell_rejection_names_invest_and_points_to_intraday(alice, providers):
    r = place(alice, "SELL", qty="5")
    d = r.json()["detail"]
    assert r.status_code == 400 and "Invest" in d and "Intraday" in d and "delivery" not in d.lower()


def test_invest_cannot_sell_an_intraday_holding(alice, providers):
    place(alice, "BUY", product="MIS")
    assert place(alice, "SELL").status_code == 400  # the symbol is held intraday; selling it "as Invest" is refused
    assert pos(alice)["product"] == "MIS"


def test_intraday_short_is_bought_back_at_cutoff(alice, providers):
    assert place(alice, "SELL", product="MIS").status_code == 201 and pos(alice)["side"] == "SHORT"
    out = trading_engine.square_off_intraday(now=WED(15, 21))
    assert len(out) == 1 and out[0]["side"] == "BUY" and out[0]["trigger"] == "AUTO_SQOFF" and out[0]["ok"]
    assert pos(alice) is None
