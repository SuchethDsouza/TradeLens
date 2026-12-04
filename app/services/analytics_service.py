"""Performance analytics.

Two deliberately separate views:
  * JOURNAL analytics  — from COMPLETED journal trades (what the user logged).
  * ACCOUNT analytics  — from paper-trading SELL fills of one wallet (what the engine did).
They are never merged, because a journal entry is not an order.

Every metric is computed in Python/Decimal from stored rows. With no data the metrics are
None/0 — never invented — and `sampleWarning` flags small samples.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models.tables import Fill, JournalTrade, TradingAccount
from .serializers import d

TWO = Decimal("0.01")
ZERO = Decimal("0")
MIN_TRADES_FOR_BEHAVIORAL = 10
MIN_TRADES_FOR_RELIABLE_STATS = 20


def r2(v: Decimal) -> Decimal:
    return v.quantize(TWO, rounding=ROUND_HALF_UP)


def compute_stats(pnls: list[Decimal], rrs: list[Decimal] | None = None) -> dict:
    """`pnls` must be ordered by completion time (needed for drawdown).

    win_rate / loss_rate  : share of trades with net P&L > 0 / < 0 (breakeven counts in neither)
    profit_factor         : gross profit / |gross loss|; None when there are no losing trades
    max_drawdown          : largest peak-to-trough fall of cumulative P&L (positive number, starts from 0)
    average_risk_reward   : mean PLANNED reward:risk of trades that had a defined stop/target
    """
    n = len(pnls)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    cum = peak = dd = ZERO
    for p in pnls:
        cum += p
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    gross_win, gross_loss = sum(wins, ZERO), sum(losses, ZERO)
    rrs = rrs or []
    return {
        "totalTrades": n, "winningTrades": len(wins), "losingTrades": len(losses), "breakevenTrades": n - len(wins) - len(losses),
        "winRate": d(r2(Decimal(len(wins)) / n * 100)) if n else None, "lossRate": d(r2(Decimal(len(losses)) / n * 100)) if n else None,
        "netPnl": d(r2(sum(pnls, ZERO))), "averageWin": d(r2(gross_win / len(wins))) if wins else None,
        "averageLoss": d(r2(gross_loss / len(losses))) if losses else None, "largestWin": d(r2(max(wins))) if wins else None,
        "largestLoss": d(r2(min(losses))) if losses else None, "profitFactor": d(r2(gross_win / abs(gross_loss))) if losses else None,
        "profitFactorNote": None if losses or not wins else "No losing trades yet, so profit factor is undefined.",
        "averageRiskReward": d(r2(sum(rrs, ZERO) / len(rrs))) if rrs else None, "maxDrawdown": d(r2(dd)),
        "sampleWarning": None if n >= MIN_TRADES_FOR_RELIABLE_STATS else (
            "No completed trades yet." if n == 0 else f"Only {n} trade{'s' if n != 1 else ''} — percentages are not statistically meaningful until ~{MIN_TRADES_FOR_RELIABLE_STATS}."),
    }


def _group(trades: list[JournalTrade], key_fn, label_fn) -> list[dict]:
    groups: dict = defaultdict(list)
    for tr in trades:
        groups[key_fn(tr)].append(tr)
    rows = []
    for key, ts in groups.items():
        s = compute_stats([x.net_pnl for x in ts], [x.risk_reward_ratio for x in ts if x.risk_reward_ratio is not None])
        rows.append({"label": label_fn(key, ts[0]), "tradeCount": s["totalTrades"], "winRate": s["winRate"], "netPnl": s["netPnl"], "averageRiskReward": s["averageRiskReward"]})
    return sorted(rows, key=lambda r: r["tradeCount"], reverse=True)


def journal_analytics(db: Session, user_id: int, market: str | None = None) -> dict:
    q = select(JournalTrade).where(JournalTrade.user_id == user_id, JournalTrade.status == "COMPLETED")
    if market:
        q = q.where(JournalTrade.market == market)
    trades = list(db.scalars(q.order_by(JournalTrade.completed_at.asc(), JournalTrade.id.asc())))
    overview = compute_stats([t.net_pnl for t in trades], [t.risk_reward_ratio for t in trades if t.risk_reward_ratio is not None])

    cum, curve, by_day = ZERO, [], defaultdict(lambda: {"pnl": ZERO, "n": 0})
    for tr in trades:
        cum += tr.net_pnl
        day = tr.completed_at.date().isoformat()
        curve.append({"date": day, "cumulativePnl": d(r2(cum))})
        by_day[day]["pnl"] += tr.net_pnl
        by_day[day]["n"] += 1
    calendar = [{"date": k, "netPnl": d(r2(v["pnl"])), "tradeCount": v["n"]} for k, v in sorted(by_day.items())]

    adherence_done = [t for t in trades if t.plan_adherence]
    checklist_full = [t for t in trades if all((t.checklist_setup_confirmed, t.checklist_risk_acceptable, t.checklist_stop_loss_defined, t.checklist_target_defined))]
    return {
        "market": market, "overview": overview, "equityCurve": curve, "calendar": calendar,
        "byStrategy": _group(trades, lambda t: t.strategy_id, lambda k, t: t.strategy.name if t.strategy else "No strategy"),
        "byMarketCondition": _group(trades, lambda t: t.market_condition, lambda k, t: k or "Not specified"),
        "behavioral": {
            "hasSufficientData": len(trades) >= MIN_TRADES_FOR_BEHAVIORAL, "minTradesRequired": MIN_TRADES_FOR_BEHAVIORAL, "totalCompletedTrades": len(trades),
            "byMotivation": _group(trades, lambda t: t.motivation, lambda k, t: k or "Not specified"),
            "byPlanAdherence": _group(trades, lambda t: t.plan_adherence, lambda k, t: k or "Not specified"),
            "planAdherenceRate": d(r2(Decimal(sum(1 for t in adherence_done if t.plan_adherence == "YES")) / len(adherence_done) * 100)) if adherence_done else None,
            "fullChecklistShare": d(r2(Decimal(len(checklist_full)) / len(trades) * 100)) if trades else None,
        },
        "recent": [{"id": t.id, "symbol": t.symbol, "direction": t.direction, "netPnl": d(t.net_pnl), "result": t.result, "completedAt": t.completed_at.isoformat()} for t in reversed(trades[-5:])],
    }


def account_analytics(db: Session, user_id: int, market: str) -> dict:
    """Paper-account performance from closing fills (a SELL closing a long or a BUY covering a short realizes P&L net of its fee).
    Opening fees are included in the wallet's `realizedPnl` but are not attributed to a closed trade."""
    acct = db.scalar(select(TradingAccount).where(TradingAccount.user_id == user_id, TradingAccount.market == market))
    if not acct:
        return {"market": market, "overview": compute_stats([]), "equityCurve": [], "calendar": []}
    fills = list(db.scalars(select(Fill).where(Fill.account_id == acct.id).order_by(Fill.id)))
    sells = [f for f in fills if (f.closed_qty is not None and f.closed_qty > 0) or (f.closed_qty is None and f.side == "SELL")]  # fills that closed (part of) a long or short
    cum, curve, by_day = ZERO, [], defaultdict(lambda: {"pnl": ZERO, "n": 0})
    for f in fills:
        cum += f.realized_pnl
        curve.append({"date": f.executed_at.isoformat(), "realizedPnl": d(r2(cum))})
    for f in sells:
        day = f.executed_at.date().isoformat()
        by_day[day]["pnl"] += f.realized_pnl
        by_day[day]["n"] += 1
    return {
        "market": market, "currency": acct.currency, "overview": compute_stats([f.realized_pnl for f in sells]), "equityCurve": curve,
        "calendar": [{"date": k, "netPnl": d(r2(v["pnl"])), "tradeCount": v["n"]} for k, v in sorted(by_day.items())],
        "totalFees": d(acct.total_fees), "note": "Closed trades = fills that closed a long or short position. Kept separate from journal analytics.",
    }
