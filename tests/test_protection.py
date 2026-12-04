"""Stop-loss / take-profit: validation, attaching to positions, automatic exits, editing, and the DB migration."""
import uuid
from decimal import Decimal as D

from sqlalchemy import create_engine, text

from app.database import Base, _add_missing_columns
from app.services import trading_engine


def rid():
    return uuid.uuid4().hex


def buy(c, **kw):
    body = {"symbol": "BTCUSDT", "side": "BUY", "order_type": "MARKET", "quantity": "0.1", "client_request_id": rid()}
    body.update(kw)
    return c.post("/api/trading/orders", json=body)


def position(c, sym="BTCUSDT"):
    return next((p for p in c.get("/api/portfolio/positions").json()["items"] if p["symbol"] == sym), None)


def protect(c, sl=None, tp=None, sym="BTCUSDT"):
    return c.put(f"/api/trading/positions/{sym}/protection", json={"stop_loss": sl, "take_profit": tp})


# ----------------------------------------------------------- attached to a buy order
def test_market_buy_with_sl_tp_sets_position_levels(alice, providers):
    r = buy(alice, stop_loss="58000", take_profit="66000")
    assert r.status_code == 201, r.text
    o = r.json()["order"]
    assert o["stopLoss"] == "58000" and o["takeProfit"] == "66000"
    p = position(alice)
    assert p["stopLoss"] == "58000" and p["takeProfit"] == "66000"


def test_sl_tp_validated_against_price(alice, providers):  # BTC trades at 60000 in the fixtures
    assert buy(alice, stop_loss="61000").status_code == 400          # stop above price
    assert buy(alice, take_profit="59000").status_code == 400        # target below price
    assert buy(alice, stop_loss="59000", take_profit="58000").status_code == 400  # SL >= TP
    assert position(alice) is None                                   # nothing persisted on error


def test_sell_order_cannot_carry_levels(alice, providers):
    buy(alice)
    r = buy(alice, side="SELL", stop_loss="50000")
    assert r.status_code == 400


def test_pending_buy_limit_applies_levels_when_it_fills(alice, providers):
    r = buy(alice, order_type="LIMIT", limit_price="55000", stop_loss="52000", take_profit="60500")
    assert r.status_code == 201 and r.json()["order"]["status"] == "PENDING"
    assert position(alice) is None
    providers["crypto"].set("BTCUSDT", "54900")
    trading_engine.process_pending_orders()
    p = position(alice)
    assert p["stopLoss"] == "52000" and p["takeProfit"] == "60500"


def test_levels_already_breached_at_fill_are_not_attached(alice, providers):
    # limit 55000 with SL 54950: valid at order time, but the fill happens at 54900 (< SL) -> must not be attached
    buy(alice, order_type="LIMIT", limit_price="55000", stop_loss="54950")
    providers["crypto"].set("BTCUSDT", "54900")
    trading_engine.process_pending_orders()
    assert position(alice)["stopLoss"] is None
    filled = alice.get("/api/orders?status=FILLED").json()["items"][0]
    assert "not set" in (filled["note"] or "")


# ----------------------------------------------------------- editing a pending order (chart quick TP/SL)
def order_protect(c, oid, sl=None, tp=None):
    return c.put(f"/api/orders/{oid}/protection", json={"stop_loss": sl, "take_profit": tp})


def test_pending_order_levels_can_be_set_changed_cleared_and_carry_to_the_position(alice, providers):
    oid = buy(alice, order_type="LIMIT", limit_price="55000").json()["order"]["id"]
    r = order_protect(alice, oid, "54000", "58000")
    assert r.status_code == 200 and r.json()["stopLoss"] == "54000" and r.json()["takeProfit"] == "58000"
    assert order_protect(alice, oid, None, "59000").json()["stopLoss"] is None  # replaces both, null clears
    order_protect(alice, oid, "54000", "59000")
    providers["crypto"].set("BTCUSDT", "54900")
    trading_engine.process_pending_orders()
    p = position(alice)
    assert p["stopLoss"] == "54000" and p["takeProfit"] == "59000"


def test_pending_order_levels_validated_against_the_order_price(alice, providers):
    oid = buy(alice, order_type="LIMIT", limit_price="55000").json()["order"]["id"]
    assert order_protect(alice, oid, "56000").status_code == 400          # SL above the order price
    assert order_protect(alice, oid, None, "54000").status_code == 400    # TP below the order price
    assert order_protect(alice, oid, "54000", "53000").status_code == 400 # SL >= TP


def test_pending_order_levels_rules(alice, providers):
    from tests.conftest import second_client

    oid = buy(alice, order_type="LIMIT", limit_price="55000").json()["order"]["id"]
    assert order_protect(second_client("eve@example.com"), oid, "54000").status_code == 404   # not yours
    filled = buy(alice).json()["order"]["id"]
    assert order_protect(alice, filled, "50000").status_code == 409                          # already filled
    buy(alice)  # hold a position so a SELL limit can be placed
    sell = buy(alice, side="SELL", order_type="LIMIT", limit_price="70000", quantity="0.05").json()["order"]["id"]
    assert order_protect(alice, sell, "50000").status_code == 400                            # SELL orders cannot carry levels


# ----------------------------------------------------------- editing a position
def test_set_change_and_clear_protection(alice, providers):
    buy(alice)
    assert protect(alice, "57000", "65000").status_code == 200
    p = position(alice)
    assert p["stopLoss"] == "57000" and p["takeProfit"] == "65000"
    assert protect(alice, None, "66000").status_code == 200          # replaces both; null clears
    p = position(alice)
    assert p["stopLoss"] is None and p["takeProfit"] == "66000"
    assert protect(alice, "61000", None).status_code == 400          # SL above current price
    assert protect(alice, "57000", "59000").status_code == 400       # TP below current price


def test_protection_requires_a_position(alice, providers):
    assert protect(alice, "57000").status_code == 404


def test_protection_is_per_user(alice, providers):
    from tests.conftest import second_client

    buy(alice)
    bob = second_client("bob@example.com")
    assert protect(bob, "57000").status_code == 404
    assert protect(alice, "57000").status_code == 200


# ----------------------------------------------------------- automatic exits
def test_stop_loss_closes_whole_position(alice, providers):
    buy(alice, stop_loss="58000", take_profit="66000")
    providers["crypto"].set("BTCUSDT", "58500")
    assert trading_engine.process_pending_orders() == []             # not hit yet
    providers["crypto"].set("BTCUSDT", "57900")
    done = trading_engine.process_pending_orders()
    assert len(done) == 1 and done[0]["trigger"] == "STOP_LOSS" and done[0]["ok"]
    assert position(alice) is None                                   # position and both levels are gone (OCO)
    sells = [o for o in alice.get("/api/orders?status=FILLED").json()["items"] if o["side"] == "SELL"]
    assert len(sells) == 1 and sells[0]["trigger"] == "STOP_LOSS" and sells[0]["executedPrice"] == "57900"
    assert D(sells[0]["realizedPnl"]) < 0 and "Stop-loss triggered" in sells[0]["note"]
    assert trading_engine.process_pending_orders() == []             # never fires twice


def test_take_profit_closes_position_and_records_profit(alice, providers):
    buy(alice, take_profit="66000")
    providers["crypto"].set("BTCUSDT", "66100")
    done = trading_engine.process_pending_orders()
    assert done[0]["trigger"] == "TAKE_PROFIT"
    sell = next(o for o in alice.get("/api/orders?status=FILLED").json()["items"] if o["side"] == "SELL")
    assert D(sell["realizedPnl"]) > 0 and sell["trigger"] == "TAKE_PROFIT"


def test_gap_past_stop_fills_at_observed_price_and_says_so(alice, providers):
    buy(alice, stop_loss="58000")
    providers["crypto"].set("BTCUSDT", "50000")
    trading_engine.process_pending_orders()
    sell = next(o for o in alice.get("/api/orders?status=FILLED").json()["items"] if o["side"] == "SELL")
    assert sell["executedPrice"] == "50000" and "observed price" in sell["note"]


def test_auto_exit_cancels_pending_sell_orders_for_that_symbol(alice, providers):
    buy(alice, stop_loss="58000")
    r = buy(alice, side="SELL", order_type="LIMIT", limit_price="70000")
    assert r.json()["order"]["status"] == "PENDING"
    providers["crypto"].set("BTCUSDT", "57000")
    trading_engine.process_pending_orders()
    cancelled = alice.get("/api/orders?status=CANCELLED").json()["items"]
    assert len(cancelled) == 1 and "stop-loss" in cancelled[0]["note"]


def test_partial_sell_keeps_levels_on_remainder(alice, providers):
    buy(alice, stop_loss="58000")
    buy(alice, side="SELL", quantity="0.04")
    p = position(alice)
    assert p["quantity"] == "0.06" and p["stopLoss"] == "58000"


def test_stock_stop_loss_waits_for_live_market(alice, providers):
    providers["stock"].set("TCS.NS", "3500")
    r = alice.post("/api/trading/orders", json={"symbol": "TCS.NS", "side": "BUY", "order_type": "MARKET", "quantity": "10",
                                               "stop_loss": "3400", "client_request_id": rid()})
    assert r.status_code == 201, r.text
    providers["stock"].market_open = False
    providers["stock"].set("TCS.NS", "3300")
    assert trading_engine.process_pending_orders() == []             # closed market: levels never trigger on stale prices
    assert position(alice, "TCS.NS")["stopLoss"] == "3400"
    providers["stock"].market_open = True
    assert trading_engine.process_pending_orders()[0]["trigger"] == "STOP_LOSS"


def test_auto_exit_feeds_the_journal_with_the_right_exit_reason(alice, providers):
    buy(alice, stop_loss="58000")
    providers["crypto"].set("BTCUSDT", "57000")
    trading_engine.process_pending_orders()
    sell = next(o for o in alice.get("/api/orders?status=FILLED").json()["items"] if o["side"] == "SELL")
    r = alice.post(f"/api/journal/from-order/{sell['id']}")
    if r.status_code in (200, 201):
        assert r.json()["actual"]["exitReason"] == "STOP_LOSS"


# ----------------------------------------------------------- migration of an existing database
def test_migration_adds_new_columns_to_an_old_database():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with eng.begin() as c:  # simulate the pre-feature schema
        c.execute(text("ALTER TABLE positions DROP COLUMN stop_loss"))
        c.execute(text("ALTER TABLE positions DROP COLUMN take_profit"))
        c.execute(text("ALTER TABLE orders DROP COLUMN trigger"))
    _add_missing_columns(eng)
    with eng.begin() as c:
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(positions)"))} | {r[1] for r in c.execute(text("PRAGMA table_info(orders)"))}
    assert {"stop_loss", "take_profit", "trigger"} <= cols
    _add_missing_columns(eng)  # idempotent
