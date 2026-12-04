"""Pure Decimal accounting for the paper account (long and short, fully collateralised, no leverage).

No database, no I/O, no floats. Ported from the TradeLens demo engine and shared by
both wallets (INR stocks / USDT crypto).

Conventions
-----------
* Money and quantities are rounded to 8 dp, ROUND_HALF_UP.
* Fee = fee_rate * order value, charged on BUY and SELL, booked immediately as a
  realized cost, so that at all times
      equity - initial_balance == realized_pnl + unrealized_pnl
  (within sub-micro rounding of the 6 dp average entry price).
* Average entry price excludes fees; fees are tracked in realized P&L.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from .errors import ValidationFailed

Q = Decimal("0.00000001")
ZERO = Decimal("0")


def q6(v: Decimal) -> Decimal:
    return v.quantize(Q, rounding=ROUND_HALF_UP)


def to_decimal(v, field: str = "value") -> Decimal:
    try:
        d = v if isinstance(v, Decimal) else Decimal(str(v))
    except Exception:
        raise ValidationFailed(f"{field} must be a valid number.")
    if not d.is_finite():
        raise ValidationFailed(f"{field} must be a valid number.")
    return d


def normalize_quantity(market: str, raw) -> Decimal:
    qty = to_decimal(raw, "Quantity")
    if qty <= 0:
        raise ValidationFailed("Quantity must be greater than zero.")
    if market in ("STOCK", "US"):
        if qty != qty.to_integral_value():
            raise ValidationFailed(f"{'Indian' if market == 'STOCK' else 'US'} stocks trade in whole shares here — enter a whole-number quantity.")
        return qty.quantize(Decimal("1"))
    qty = q6(qty)
    if qty <= 0:
        raise ValidationFailed("Quantity is smaller than the smallest supported amount (0.00000001).")
    return qty


def normalize_price(raw, field: str = "Price") -> Decimal:
    p = q6(to_decimal(raw, field))
    if p <= 0:
        raise ValidationFailed(f"{field} must be greater than zero.")
    return p


def order_value(quantity: Decimal, price: Decimal) -> Decimal:
    return q6(quantity * price)


def fee_for(value: Decimal, rate: Decimal, cap: Decimal | None = None) -> Decimal:
    """rate * value, optionally capped per order (Zerodha intraday brokerage is 0.03% or Rs 20, whichever is lower)."""
    fee = q6(value * rate)
    return min(fee, q6(cap)) if cap is not None else fee


@dataclass(frozen=True)
class FillResult:
    cash: Decimal
    quantity: Decimal  # SIGNED position quantity after the fill: >0 long, <0 short, 0 closed
    avg_entry_price: Decimal
    value: Decimal
    fee: Decimal
    realized_pnl: Decimal  # opening/adding: -fee ; closing: (price-avg)*closed_qty (sign by direction) - fee
    closed_qty: Decimal = ZERO  # part of this order that reduced an opposite position
    entry_price_at_close: Decimal | None = None  # average entry of the position that was reduced


def max_affordable_qty(cash: Decimal, price: Decimal, fee_rate: Decimal, whole: bool, leverage: Decimal = Decimal(1)) -> Decimal:
    """Largest quantity whose margin (value / leverage) + fee fits in `cash` (whole shares for stocks, 8 dp for crypto)."""
    if cash <= 0 or price <= 0:
        return ZERO
    raw = cash / (price * (1 / leverage + fee_rate))
    return raw.quantize(Decimal("1"), rounding=ROUND_DOWN) if whole else raw.quantize(Q, rounding=ROUND_DOWN)


def margin_for(value: Decimal, leverage: Decimal = Decimal(1)) -> Decimal:
    """Cash blocked to carry `value` of exposure: the full value for delivery (leverage 1), value / leverage for intraday."""
    return q6(value / leverage) if leverage > 1 else value


def apply_trade(*, cash, pos_qty, pos_avg, side, qty, price, fee_rate, whole=False, leverage=Decimal(1), fee_cap=None) -> FillResult:
    """Netting account with fully-collateralised shorts (no leverage).

    * BUY adds to a long or covers a short; SELL reduces a long or opens/adds to a short. An order bigger than the
      opposite position closes it and opens the remainder in the new direction at the same price.
    * Opening or adding costs the order value + fee in cash (for a short this is the margin held against it).
    * Closing releases the margin (closed_qty * avg entry) plus the realised P&L, minus the fee:
          long : P&L = (price - avg) * closed_qty        short: P&L = (avg - price) * closed_qty
    * Position value for equity is  |qty| * avg + unrealised P&L  (== qty * price for a long).
    * INTRADAY (MIS, leverage > 1): only value / leverage is blocked as margin; closing releases closed_qty * avg / leverage
      plus P&L, and the position value is margin + unrealised P&L. If a gap loss exceeds the margin the wallet is floored
      at zero (the broker would square off earlier, see trading_engine.square_off_intraday).
    """
    sign = 1 if side == "BUY" else -1
    value = order_value(qty, price)
    if value <= 0:
        raise ValidationFailed("Order value is too small.")
    fee = fee_for(value, fee_rate, fee_cap)
    lev = leverage if leverage and leverage > 1 else Decimal(1)
    if pos_qty == 0 or (pos_qty > 0) == (sign > 0):  # opening / adding in the same direction
        cost = margin_for(value, lev) + fee
        if cost > cash:
            mx = max_affordable_qty(cash, price, fee_rate, whole, lev)
            what = "margin" if lev > 1 else "cash"
            raise ValidationFailed(f"Insufficient virtual cash: this order needs {cost} {what} (incl. fee) but only {cash} is available. "
                                   f"You can afford at most {mx.normalize():f} at this price.")
        new_qty = pos_qty + sign * qty
        new_avg = q6((abs(pos_qty) * pos_avg + qty * price) / abs(new_qty))
        return FillResult(cash - cost, new_qty, new_avg, value, fee, -fee)
    closing = min(qty, abs(pos_qty))
    remaining = qty - closing
    gross = q6((price - pos_avg) * closing * (1 if pos_qty > 0 else -1))
    new_cash = cash + margin_for(q6(closing * pos_avg), lev) + gross - margin_for(order_value(remaining, price), lev) - fee
    if new_cash < 0 and lev > 1 and remaining == 0:
        new_cash = ZERO  # loss beyond the margin (gap): the wallet cannot go negative
    if remaining > 0 and new_cash < 0:
        raise ValidationFailed(f"Insufficient virtual cash to reverse the position: the new {'long' if sign > 0 else 'short'} part needs more than is available.")
    new_qty = pos_qty + sign * qty
    return FillResult(new_cash, new_qty, price if remaining > 0 else pos_avg, value, fee, gross - fee, closing, pos_avg)


def apply_buy(*, cash, pos_qty, pos_avg, qty, price, fee_rate) -> FillResult:
    return apply_trade(cash=cash, pos_qty=pos_qty, pos_avg=pos_avg, side="BUY", qty=qty, price=price, fee_rate=fee_rate)


def apply_sell(*, cash, pos_qty, pos_avg, qty, price, fee_rate) -> FillResult:
    return apply_trade(cash=cash, pos_qty=pos_qty, pos_avg=pos_avg, side="SELL", qty=qty, price=price, fee_rate=fee_rate)


def position_value(qty: Decimal, avg: Decimal, price: Decimal, leverage: Decimal = Decimal(1)) -> Decimal:
    """Equity contribution of a (signed) position: collateral (margin for intraday) + unrealised P&L."""
    return q6(margin_for(q6(abs(qty) * avg), leverage) + (price - avg) * qty)


def unrealized_pnl(qty: Decimal, avg: Decimal, price: Decimal) -> Decimal:  # qty is SIGNED: negative for a short
    return q6((price - avg) * qty)


def trigger_hit(order_type: str, side: str, trigger: Decimal, price: Decimal) -> bool:
    """LIMIT: buy when price <= limit, sell when price >= limit ("or better").
    STOP : buy when price >= trigger, sell when price <= trigger (then fills at market)."""
    if order_type == "LIMIT":
        return price <= trigger if side == "BUY" else price >= trigger
    if order_type == "STOP":
        return price >= trigger if side == "BUY" else price <= trigger
    if order_type == "MARKET":  # a queued market order (placed while the market was closed) fills at the first live price
        return True
    return False
