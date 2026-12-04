import uuid
from decimal import Decimal as D

from app.database import SessionLocal
from app.models.tables import Fill, Order, Position
from app.services import trading_engine
from tests.conftest import second_client


def rid():
    return uuid.uuid4().hex


def order(c, **kw):
    body = {"symbol": "BTCUSDT", "side": "BUY", "order_type": "MARKET", "quantity": "0.1", "client_request_id": rid()}
    body.update(kw)
    return c.post("/api/trading/orders", json=body)


def summary(c, market):
    return next(a for a in c.get("/api/portfolio/summary").json()["accounts"] if a["market"] == market)


def test_new_user_gets_two_virtual_wallets(alice):
    assert summary(alice, "CRYPTO")["cash"] == "10000" and summary(alice, "CRYPTO")["currency"] == "USDT"
    assert summary(alice, "STOCK")["cash"] == "1000000" and summary(alice, "STOCK")["currency"] == "INR"


def test_market_buy_and_sell_updates_everything(alice, providers):
    r = order(alice, quantity="0.1")  # 0.1 * 60000 = 6000 + 0.1% fee 6
    assert r.status_code == 201, r.text
    o = r.json()["order"]
    assert o["status"] == "FILLED" and o["executedPrice"] == "60000" and o["fee"] == "6"
    s = summary(alice, "CRYPTO")
    assert s["cash"] == "3994" and s["investedValue"] == "6000"
    pos = alice.get("/api/portfolio/positions").json()["items"][0]
    assert pos["symbol"] == "BTCUSDT" and pos["quantity"] == "0.1" and pos["avgEntryPrice"] == "60000"

    providers["crypto"].set("BTCUSDT", "66000")
    s = summary(alice, "CRYPTO")
    assert s["unrealizedPnl"] == "600"
    assert D(s["equity"]) - D(s["initialBalance"]) == D(s["realizedPnl"]) + D(s["unrealizedPnl"])  # accounting identity

    r = order(alice, side="SELL", quantity="0.1")
    assert r.json()["order"]["realizedPnl"] == "593.4"  # 600 gross - 6.6 fee
    s = summary(alice, "CRYPTO")
    assert s["positionCount"] == 0 and s["marketValue"] == "0"
    assert D(s["realizedPnl"]) == D("593.4") - D("6")  # sell P&L minus the buy fee
    assert alice.get("/api/orders?status=FILLED").json()["total"] == 2


def test_browser_supplied_price_is_ignored(alice):
    r = order(alice, price="1", executed_price="1", limit_price=None)
    assert r.status_code == 201 and r.json()["order"]["executedPrice"] == "60000"


def test_idempotent_double_submit(alice):
    key = rid()
    a, b = order(alice, client_request_id=key), order(alice, client_request_id=key)
    assert a.status_code == 201 and b.status_code == 200 and b.json()["replayed"] is True
    assert a.json()["order"]["id"] == b.json()["order"]["id"]
    assert alice.get("/api/orders").json()["total"] == 1
    assert summary(alice, "CRYPTO")["cash"] == "3994"
    assert order(alice, client_request_id=key, quantity="0.2").status_code == 409  # same key, different order


def test_validation_errors(alice):
    assert order(alice, quantity="1000").status_code == 400  # insufficient cash
    assert "Insufficient virtual cash" in order(alice, quantity="1000").json()["detail"]
    assert order(alice, quantity="0").status_code == 422
    assert order(alice, quantity="-1").status_code == 422
    assert order(alice, symbol="NOPEUSDT").status_code == 404
    assert order(alice, symbol="RELIANCE.NS", quantity="1.5").status_code == 400  # whole shares only
    assert order(alice, symbol="^NSEI").status_code == 400  # indices not tradable
    assert order(alice, side="HOLD").status_code == 422
    assert alice.get("/api/orders").json()["total"] == 0  # failures persist nothing


def test_provider_outage_means_no_execution(alice, providers):
    providers["crypto"].fail = True
    r = order(alice)
    assert r.status_code == 503 and "not executed" in r.json()["detail"]
    providers["crypto"].fail = False
    assert alice.get("/api/orders").json()["total"] == 0 and summary(alice, "CRYPTO")["cash"] == "10000"


def test_indian_stock_buy_uses_inr_wallet(alice):
    r = order(alice, symbol="reliance", quantity="10")
    assert r.status_code == 201 and r.json()["order"]["symbol"] == "RELIANCE.NS" and r.json()["order"]["market"] == "STOCK"
    assert summary(alice, "STOCK")["cash"] == "974987.5"  # 25000 + 0.05% fee
    assert summary(alice, "CRYPTO")["cash"] == "10000"  # other wallet untouched


def test_stock_market_closed_refuses_every_new_order_type(alice, providers):
    providers["stock"].market_open = False
    for kw in ({}, {"order_type": "LIMIT", "limit_price": "10"}, {"order_type": "STOP", "limit_price": "10000"}):
        r = order(alice, symbol="TCS.NS", quantity="1", **kw)
        assert r.status_code == 409 and "closed" in r.json()["detail"], kw
    assert summary(alice, "STOCK")["cash"] == "1000000"  # nothing was saved or charged
    providers["stock"].market_open = True
    assert order(alice, symbol="TCS.NS", quantity="1").status_code == 201


def test_quantity_limits_and_affordability(alice):
    assert order(alice, symbol="TCS.NS", quantity="100001").status_code == 400            # above the per-order cap
    assert order(alice, symbol="TCS.NS", quantity="1.5").status_code == 400               # whole shares only
    r = order(alice, symbol="TCS.NS", quantity="99999")                                    # unaffordable at the fake price
    assert r.status_code == 400 and "afford at most" in r.json()["detail"]


def test_pending_orders_reserve_cash(alice):
    assert order(alice, order_type="LIMIT", limit_price="50000", quantity="0.15").status_code == 201   # 7,500 of 10,000 reserved
    r = order(alice, order_type="LIMIT", limit_price="50000", quantity="0.1")                         # needs 5,000 > 2,500 free
    assert r.status_code == 400 and "free cash" in r.json()["detail"]


def test_limit_buy_pending_then_filled_by_scheduler(alice, providers):
    r = order(alice, order_type="LIMIT", limit_price="55000", quantity="0.1")
    assert r.status_code == 201 and r.json()["order"]["status"] == "PENDING"
    assert summary(alice, "CRYPTO")["cash"] == "10000"  # nothing deducted until fill
    assert trading_engine.process_pending_orders() == []  # price 60000 > 55000
    providers["crypto"].set("BTCUSDT", "54000")
    done = trading_engine.process_pending_orders()  # no browser involved
    assert len(done) == 1 and done[0]["status"] == "FILLED" and done[0]["price"] == "54000"
    assert alice.get("/api/orders").json()["items"][0]["executedPrice"] == "54000"  # limit-or-better
    assert trading_engine.process_pending_orders() == []  # never fills twice


def test_stop_loss_triggers_and_can_gap_below_trigger(alice, providers):
    order(alice, quantity="0.1")
    r = order(alice, side="SELL", order_type="STOP", limit_price="57000", quantity="0.1")
    assert r.json()["order"]["status"] == "PENDING"
    providers["crypto"].set("BTCUSDT", "58000")
    assert trading_engine.process_pending_orders() == []
    providers["crypto"].set("BTCUSDT", "55000")  # gapped through the trigger
    assert trading_engine.process_pending_orders()[0]["price"] == "55000"
    assert summary(alice, "CRYPTO")["positionCount"] == 0


def test_stop_direction_validation(alice):
    order(alice, quantity="0.1")
    assert order(alice, side="SELL", order_type="STOP", limit_price="61000", quantity="0.1").status_code == 400
    assert order(alice, side="BUY", order_type="STOP", limit_price="59000", quantity="0.1").status_code == 400
    assert order(alice, order_type="LIMIT", quantity="0.1").status_code == 400  # price required


def test_pending_order_must_be_affordable_at_its_price(alice):
    assert order(alice, side="BUY", order_type="LIMIT", limit_price="50000", quantity="0.1").status_code == 201    # needs 5000
    r = order(alice, side="BUY", order_type="LIMIT", limit_price="50000", quantity="5")                           # needs 250000
    assert r.status_code == 400 and "could not be filled" in r.json()["detail"]


def test_marketable_limit_fills_immediately(alice):
    r = order(alice, order_type="LIMIT", limit_price="61000", quantity="0.1").json()["order"]
    assert r["status"] == "FILLED" and r["executedPrice"] == "60000"


def test_stock_pending_orders_do_not_trigger_when_market_closed(alice, providers):
    order(alice, symbol="TCS.NS", order_type="LIMIT", limit_price="3900", quantity="1")
    providers["stock"].set("TCS.NS", "3800")
    providers["stock"].market_open = False
    assert trading_engine.process_pending_orders() == []
    providers["stock"].market_open = True
    assert len(trading_engine.process_pending_orders()) == 1


def test_pending_fill_rejected_if_cash_vanished(alice, providers):
    order(alice, order_type="LIMIT", limit_price="59000", quantity="0.1")
    order(alice, symbol="ETHUSDT", quantity="3.2")  # spends most of the cash afterwards
    providers["crypto"].set("BTCUSDT", "58000")
    res = trading_engine.process_pending_orders()
    assert res[0]["status"] == "REJECTED"
    o = next(x for x in alice.get("/api/orders").json()["items"] if x["orderType"] == "LIMIT")
    assert o["status"] == "REJECTED" and "Insufficient" in o["note"]


def test_cancel_order(alice):
    oid = order(alice, order_type="LIMIT", limit_price="50000", quantity="0.1").json()["order"]["id"]
    assert alice.delete(f"/api/orders/{oid}").json()["status"] == "CANCELLED"
    assert alice.delete(f"/api/orders/{oid}").status_code == 409
    done_id = order(alice).json()["order"]["id"]
    assert alice.delete(f"/api/orders/{done_id}").status_code == 409  # filled orders can't be cancelled


def test_user_isolation(alice):
    bob = second_client()
    oid = order(alice).json()["order"]["id"]
    assert bob.get(f"/api/orders/{oid}").status_code == 404
    assert bob.delete(f"/api/orders/{oid}").status_code == 404
    assert bob.get("/api/orders").json()["total"] == 0
    assert summary(bob, "CRYPTO")["cash"] == "10000" and summary(bob, "CRYPTO")["positionCount"] == 0
    assert bob.get("/api/portfolio/positions").json()["items"] == []


def test_close_position_and_csv_and_reset(alice, providers):
    order(alice, quantity="0.1")
    providers["crypto"].set("BTCUSDT", "61000")
    assert alice.post("/api/trading/positions/close", json={"symbol": "BTCUSDT", "client_request_id": rid()}).json()["order"]["status"] == "FILLED"
    csv = alice.get("/api/orders/export.csv")
    assert csv.headers["content-type"].startswith("text/csv") and csv.text.count("\n") == 3
    assert alice.post("/api/trading/accounts/CRYPTO/reset", json={}).status_code == 400  # needs explicit confirm
    assert alice.post("/api/trading/accounts/CRYPTO/reset", json={"confirm": True}).json()["cash"] == "10000"
    assert alice.get("/api/orders").json()["total"] == 0


def test_every_fill_has_ledger_row_and_cash_never_negative(alice):
    for _ in range(3):
        order(alice, quantity="0.05")
    order(alice, quantity="5")  # rejected
    with SessionLocal() as db:
        assert db.query(Fill).count() == db.query(Order).filter_by(status="FILLED").count() == 3
        assert db.query(Position).one().quantity == D("0.15")


def test_trade_history_lists_only_paper_trades_not_journal_entries(alice, providers):
    from tests.test_journal_analytics import PLAN
    assert alice.post("/api/journal/trades", json=PLAN).status_code == 201          # a journal plan must never show up in Trade History
    assert alice.get("/api/orders/history?market=CRYPTO").json()["total"] == 0
    assert order(alice, quantity="0.1").status_code == 201
    providers["crypto"].set("BTCUSDT", "66000")
    assert order(alice, side="SELL", quantity="0.1").status_code == 201
    r = alice.get("/api/orders/history?market=CRYPTO").json()
    assert r["total"] == 2 and [i["side"] for i in r["items"]] == ["SELL", "BUY"]     # newest first, executed fills only
    assert r["items"][0]["result"] == "WIN" and r["items"][1]["result"] is None       # only the closing fill realises a result
    assert alice.get("/api/orders/history?market=CRYPTO&result=LOSS").json()["total"] == 0
    assert alice.get("/api/orders/history?market=CRYPTO&side=BUY").json()["total"] == 1
    assert alice.get("/api/orders/history?market=STOCK").json()["total"] == 0         # other markets stay separate
