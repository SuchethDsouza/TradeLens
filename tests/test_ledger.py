from decimal import Decimal as D

import pytest

from app.services import ledger
from app.services.errors import ValidationFailed

R = D("0.001")


def test_buy_then_sell_math_and_fees():
    b = ledger.apply_buy(cash=D(10000), pos_qty=D(0), pos_avg=D(0), qty=D(2), price=D(100), fee_rate=R)
    assert (b.value, b.fee, b.cash, b.quantity, b.avg_entry_price, b.realized_pnl) == (D(200), D("0.2"), D("9799.8"), D(2), D(100), D("-0.2"))
    s = ledger.apply_sell(cash=b.cash, pos_qty=b.quantity, pos_avg=b.avg_entry_price, qty=D(2), price=D(110), fee_rate=R)
    assert s.realized_pnl == D("19.78")  # 20 gross - 0.22 fee
    assert s.quantity == 0 and s.cash == D("10019.58")


def test_average_price_on_second_buy():
    r = ledger.apply_buy(cash=D(10000), pos_qty=D(1), pos_avg=D(100), qty=D(3), price=D(200), fee_rate=D(0))
    assert r.avg_entry_price == D(175)


def test_equity_identity_holds():
    cash, init = D(10000), D(10000)
    b = ledger.apply_buy(cash=cash, pos_qty=D(0), pos_avg=D(0), qty=D(5), price=D(100), fee_rate=R)
    price_now = D(120)
    equity = b.cash + b.quantity * price_now
    assert equity - init == b.realized_pnl + ledger.unrealized_pnl(b.quantity, b.avg_entry_price, price_now)


def test_insufficient_cash_and_oversize_flip():
    with pytest.raises(ValidationFailed, match="Insufficient virtual cash"):
        ledger.apply_buy(cash=D(10), pos_qty=D(0), pos_avg=D(0), qty=D(1), price=D(100), fee_rate=R)
    with pytest.raises(ValidationFailed, match="Insufficient virtual cash"):  # opening a short is fully collateralised too
        ledger.apply_sell(cash=D(10), pos_qty=D(0), pos_avg=D(0), qty=D(1), price=D(100), fee_rate=R)
    with pytest.raises(ValidationFailed, match="reverse the position"):  # sells 2 against a long of 1: the extra 1 would open a short
        ledger.apply_sell(cash=D(0), pos_qty=D(1), pos_avg=D(1), qty=D(2), price=D(1), fee_rate=R)


def test_short_round_trip_and_equity_invariant():
    init = D(10000)
    o = ledger.apply_sell(cash=init, pos_qty=D(0), pos_avg=D(0), qty=D(2), price=D(100), fee_rate=R)
    assert o.quantity == D(-2) and o.avg_entry_price == D(100) and o.cash < init - D(200)  # margin + fee leave the cash
    for price_now in (D(80), D(100), D(130)):
        equity = o.cash + ledger.position_value(o.quantity, o.avg_entry_price, price_now)
        assert equity - init == o.realized_pnl + ledger.unrealized_pnl(o.quantity, o.avg_entry_price, price_now)
    c = ledger.apply_buy(cash=o.cash, pos_qty=o.quantity, pos_avg=o.avg_entry_price, qty=D(2), price=D(90), fee_rate=R)
    assert c.quantity == 0 and c.closed_qty == D(2) and c.entry_price_at_close == D(100)
    assert c.realized_pnl == D(20) - c.fee  # (100 - 90) * 2 minus the fee on the cover
    assert c.cash - init == o.realized_pnl + c.realized_pnl


def test_order_larger_than_position_flips_direction():
    b = ledger.apply_buy(cash=D(10000), pos_qty=D(0), pos_avg=D(0), qty=D(1), price=D(100), fee_rate=R)
    f = ledger.apply_sell(cash=b.cash, pos_qty=b.quantity, pos_avg=b.avg_entry_price, qty=D(3), price=D(110), fee_rate=R)
    assert f.quantity == D(-2) and f.avg_entry_price == D(110) and f.closed_qty == D(1)
    assert f.realized_pnl == D(10) - f.fee  # only the closed long part is realized


def test_quantity_rules():
    assert ledger.normalize_quantity("STOCK", "10") == D(10)
    with pytest.raises(ValidationFailed):
        ledger.normalize_quantity("STOCK", "1.5")
    assert ledger.normalize_quantity("CRYPTO", "0.0123456789") == D("0.01234568")
    for bad in ("0", "-1", "abc", "NaN", "Infinity", "0.000000001"):
        with pytest.raises(ValidationFailed):
            ledger.normalize_quantity("CRYPTO", bad)


def test_trigger_semantics():
    assert ledger.trigger_hit("LIMIT", "BUY", D(100), D(99)) and not ledger.trigger_hit("LIMIT", "BUY", D(100), D(101))
    assert ledger.trigger_hit("LIMIT", "SELL", D(100), D(101)) and not ledger.trigger_hit("LIMIT", "SELL", D(100), D(99))
    assert ledger.trigger_hit("STOP", "SELL", D(100), D(99)) and not ledger.trigger_hit("STOP", "SELL", D(100), D(101))
    assert ledger.trigger_hit("STOP", "BUY", D(100), D(101))
