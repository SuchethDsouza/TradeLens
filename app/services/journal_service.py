"""Trading journal: PLANNED -> ACTIVE -> COMPLETED.

The journal is a *record of intent and outcome*. It never touches virtual cash and
never creates paper orders. The only bridge is the explicit `add_order_to_journal`
action, which copies a FILLED SELL order into a COMPLETED journal entry.

NOTE (port): the original React/Postgres app declared an ACTIVE status but never set
it; trades jumped PLANNED -> COMPLETED. Here ACTIVE is a real step (`activate`), and
completion is allowed from PLANNED or ACTIVE so the original quick-log flow still works.
"""
from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import lock_for_write, utcnow
from ..models.tables import JournalTrade, Order, Strategy
from ..schemas.journal import ActivateRequest, CompleteRequest, PlanCreate, PlanUpdate, check_price_relationships
from .errors import Conflict, NotFound, ValidationFailed
from .market_data import registry
from .serializers import d, t

Q = Decimal("0.00000001")
BUILTIN_STRATEGIES = ["Breakout", "Pullback / Retest", "Trend Following", "Support & Resistance Bounce", "Range Trading", "Reversal", "News / Event"]


def _q(v: Decimal) -> Decimal:
    return v.quantize(Q, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------- calculations
def calculate_risk_reward(direction: str, entry: Decimal, qty: Decimal, stop: Decimal, target: Decimal):
    """Returns (risk_amount, potential_reward, ratio). Ratio is None when risk is 0 (undefined, not infinite)."""
    if direction == "BUY":
        risk, reward = (entry - stop) * qty, (target - entry) * qty
    else:
        risk, reward = (stop - entry) * qty, (entry - target) * qty
    risk, reward = _q(risk), _q(reward)
    return risk, reward, (_q(reward / risk) if risk != 0 else None)


def calculate_pnl(direction: str, entry: Decimal, exit_: Decimal, qty: Decimal, fees: Decimal, other: Decimal):
    gross = _q(((exit_ - entry) if direction == "BUY" else (entry - exit_)) * qty)
    net = _q(gross - fees - other)
    return gross, net, ("WIN" if net > 0 else "LOSS" if net < 0 else "BREAKEVEN")


# ------------------------------------------------------------------ strategies
def seed_strategies(db: Session) -> None:
    have = {n for (n,) in db.execute(select(Strategy.name).where(Strategy.user_id.is_(None)))}
    for n in BUILTIN_STRATEGIES:
        if n not in have:
            db.add(Strategy(user_id=None, name=n))
    db.commit()


def list_strategies(db: Session, user_id: int) -> list[dict]:
    rows = db.scalars(select(Strategy).where(or_(Strategy.user_id.is_(None), Strategy.user_id == user_id)).order_by(Strategy.user_id.is_(None).desc(), Strategy.name))
    return [{"id": s.id, "name": s.name, "description": s.description, "builtIn": s.user_id is None} for s in rows]


def create_strategy(db: Session, user_id: int, name: str, description: str | None) -> Strategy:
    name = name.strip()
    exists = db.scalar(select(Strategy).where(Strategy.name == name, or_(Strategy.user_id.is_(None), Strategy.user_id == user_id)))
    if exists:
        raise Conflict("A strategy with that name already exists.")
    s = Strategy(user_id=user_id, name=name, description=description)
    db.add(s)
    db.commit()
    return s


def _check_strategy(db: Session, user_id: int, strategy_id: int | None) -> None:
    if strategy_id is None:
        return
    s = db.get(Strategy, strategy_id)
    if not s or s.user_id not in (None, user_id):
        raise ValidationFailed("The selected strategy does not exist.")


# ------------------------------------------------------------------- lifecycle
def get_trade(db: Session, user_id: int, trade_id: int) -> JournalTrade:
    tr = db.scalar(select(JournalTrade).where(JournalTrade.id == trade_id, JournalTrade.user_id == user_id))
    if not tr:
        raise NotFound("Trade not found.")  # also returned for other users' trades: no existence leak
    return tr


def create_plan(db: Session, user_id: int, p: PlanCreate) -> JournalTrade:
    try:
        sym, mkt = registry.canonical_symbol(p.symbol, p.market)
    except Exception as e:
        raise ValidationFailed(getattr(e, "message", "Invalid symbol.")) from e
    _check_strategy(db, user_id, p.strategy_id)
    risk, reward, rr = calculate_risk_reward(p.direction.value, p.entry_price, p.quantity, p.stop_loss, p.target_price)
    tr = JournalTrade(
        user_id=user_id, strategy_id=p.strategy_id, status="PLANNED", market=mkt, symbol=sym, direction=p.direction.value,
        market_condition=p.market_condition.value if p.market_condition else None,
        confirmations=json.dumps(p.confirmations) if p.confirmations else None, motivation=p.motivation,
        rationale=p.rationale, entry_price=p.entry_price, quantity=p.quantity, stop_loss=p.stop_loss, target_price=p.target_price,
        risk_amount=risk, potential_reward=reward, risk_reward_ratio=rr,
        checklist_setup_confirmed=p.checklist_setup_confirmed, checklist_risk_acceptable=p.checklist_risk_acceptable,
        checklist_stop_loss_defined=p.checklist_stop_loss_defined, checklist_target_defined=p.checklist_target_defined,
    )
    db.add(tr)
    db.commit()
    return tr


def update_plan(db: Session, user_id: int, trade_id: int, p: PlanUpdate) -> JournalTrade:
    tr = get_trade(db, user_id, trade_id)
    if tr.status != "PLANNED":
        raise Conflict("Only trades still in PLANNED status can be edited.")
    data = p.model_dump(exclude_unset=True)
    _check_strategy(db, user_id, data.get("strategy_id"))
    if data.get("market_condition") is not None:
        data["market_condition"] = data["market_condition"].value
    if "confirmations" in data:
        data["confirmations"] = json.dumps(data["confirmations"]) if data["confirmations"] else None
    for k, v in data.items():
        setattr(tr, k, v)
    try:
        check_price_relationships(tr.direction, tr.entry_price, tr.stop_loss, tr.target_price)
    except ValueError as e:
        db.rollback()
        raise ValidationFailed(str(e)) from e
    tr.risk_amount, tr.potential_reward, tr.risk_reward_ratio = calculate_risk_reward(tr.direction, tr.entry_price, tr.quantity, tr.stop_loss, tr.target_price)
    db.commit()
    return tr


def activate(db: Session, user_id: int, trade_id: int, req: ActivateRequest) -> JournalTrade:
    lock_for_write(db)
    tr = get_trade(db, user_id, trade_id)
    if tr.status != "PLANNED":
        raise Conflict(f"Only PLANNED trades can be activated (this one is {tr.status}).")
    tr.status, tr.activated_at = "ACTIVE", utcnow()
    tr.actual_entry_price = req.actual_entry_price or tr.entry_price
    db.commit()
    return tr


def complete(db: Session, user_id: int, trade_id: int, req: CompleteRequest) -> JournalTrade:
    lock_for_write(db)  # serialises double-clicks: the second request sees COMPLETED
    tr = get_trade(db, user_id, trade_id)
    if tr.status == "COMPLETED":
        raise Conflict("This trade has already been completed.")
    entry = tr.actual_entry_price or tr.entry_price
    gross, net, result = calculate_pnl(tr.direction, entry, req.exit_price, tr.quantity, req.fees, req.other_costs)
    tr.actual_entry_price = entry
    tr.exit_price, tr.exit_reason, tr.fees, tr.other_costs = req.exit_price, req.exit_reason.value, req.fees, req.other_costs
    tr.gross_pnl, tr.net_pnl, tr.result = gross, net, result
    tr.plan_adherence = req.plan_adherence.value if req.plan_adherence else None
    if req.reflection is not None:
        tr.reflection = req.reflection
    tr.status, tr.completed_at = "COMPLETED", utcnow()
    db.commit()
    return tr


def set_notes(db: Session, user_id: int, trade_id: int, reflection: str) -> JournalTrade:
    tr = get_trade(db, user_id, trade_id)
    tr.reflection = reflection
    db.commit()
    return tr


def delete_trade(db: Session, user_id: int, trade_id: int) -> None:
    tr = get_trade(db, user_id, trade_id)
    db.delete(tr)  # orders.journal_trade_id is ON DELETE SET NULL; AI insights cascade
    db.commit()


def list_trades(db: Session, user_id: int, *, status: str | None = None, market: str | None = None, q: str | None = None,
                result: str | None = None, strategy_id: int | None = None, sort: str = "newest", page: int = 1, page_size: int = 20):
    stmt = select(JournalTrade).where(JournalTrade.user_id == user_id)
    if status:
        stmt = stmt.where(JournalTrade.status == status.upper())
    if market:
        stmt = stmt.where(JournalTrade.market == market.upper())
    if result:
        stmt = stmt.where(JournalTrade.result == result.upper())
    if strategy_id:
        stmt = stmt.where(JournalTrade.strategy_id == strategy_id)
    if q:
        stmt = stmt.where(JournalTrade.symbol.like(f"%{q.strip().upper()}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = {"newest": JournalTrade.id.desc(), "oldest": JournalTrade.id.asc()}.get(sort, JournalTrade.id.desc())
    rows = db.scalars(stmt.order_by(order).offset((page - 1) * page_size).limit(page_size)).all()
    return list(rows), total


# ------------------------------------------------------- explicit paper -> journal
def add_order_to_journal(db: Session, user_id: int, order_id: int) -> JournalTrade:
    """User-initiated only. Copies a paper order that closed a long or short position into the journal."""
    lock_for_write(db)
    o = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    if not o:
        raise NotFound("Order not found.")
    if o.status != "FILLED" or o.entry_price_at_close is None:
        raise ValidationFailed("Only a filled order that closed a position can be added to the journal.")
    if o.journal_trade_id is not None:
        raise Conflict("This order is already in your trading journal.")
    direction = "BUY" if o.side == "SELL" else "SELL"  # a SELL closes a long, a BUY covers a short
    qty = o.closed_qty or o.quantity
    fee = o.fee if qty == o.quantity else (o.fee * qty / o.quantity)
    gross, net, result = calculate_pnl(direction, o.entry_price_at_close, o.executed_price, qty, fee, Decimal("0"))
    tr = JournalTrade(
        user_id=user_id, status="COMPLETED", market=o.market, symbol=o.symbol, direction=direction, entry_price=o.entry_price_at_close,
        actual_entry_price=o.entry_price_at_close, quantity=qty, exit_price=o.executed_price, exit_reason={"STOP_LOSS": "STOP_LOSS", "TAKE_PROFIT": "TARGET_HIT"}.get(o.trigger, "MANUAL_EXIT"), fees=fee,
        gross_pnl=gross, net_pnl=net, result=result, is_demo=True, completed_at=o.executed_at or utcnow(), activated_at=o.executed_at,
        rationale="Imported from a paper-trading order.",
    )
    db.add(tr)
    db.flush()
    o.journal_trade_id = tr.id
    db.commit()
    return tr


# ----------------------------------------------------------------- serializer
def trade_dict(tr: JournalTrade) -> dict:
    r_multiple = None
    if tr.net_pnl is not None and tr.risk_amount and tr.risk_amount > 0:
        r_multiple = _q(tr.net_pnl / tr.risk_amount)
    actual_entry = tr.actual_entry_price
    slippage = None
    if actual_entry is not None and tr.entry_price is not None:
        slippage = actual_entry - tr.entry_price
    return {
        "id": tr.id, "status": tr.status, "market": tr.market, "symbol": tr.symbol, "direction": tr.direction,
        "strategyId": tr.strategy_id, "strategyName": tr.strategy.name if tr.strategy else None,
        "marketCondition": tr.market_condition, "confirmations": json.loads(tr.confirmations) if tr.confirmations else [],
        "motivation": tr.motivation, "rationale": tr.rationale,
        "plan": {"entryPrice": d(tr.entry_price), "stopLoss": d(tr.stop_loss), "targetPrice": d(tr.target_price), "quantity": d(tr.quantity),
                 "riskAmount": d(tr.risk_amount), "potentialReward": d(tr.potential_reward), "riskReward": d(tr.risk_reward_ratio)},
        "actual": {"entryPrice": d(actual_entry), "exitPrice": d(tr.exit_price), "exitReason": tr.exit_reason, "fees": d(tr.fees),
                   "otherCosts": d(tr.other_costs), "grossPnl": d(tr.gross_pnl), "netPnl": d(tr.net_pnl), "result": tr.result,
                   "rMultiple": d(r_multiple), "entrySlippage": d(slippage)},
        "checklist": {"setupConfirmed": tr.checklist_setup_confirmed, "riskAcceptable": tr.checklist_risk_acceptable,
                      "stopLossDefined": tr.checklist_stop_loss_defined, "targetDefined": tr.checklist_target_defined},
        "planAdherence": tr.plan_adherence, "reflection": tr.reflection, "isDemo": tr.is_demo,
        "createdAt": t(tr.created_at), "activatedAt": t(tr.activated_at), "completedAt": t(tr.completed_at),
    }
