"""Seed three months of TEST DATA for the Trading Journal and Analytics modules.

    python -m scripts.seed_demo_data --email demo@tradelens.app            # creates the user if missing
    python -m scripts.seed_demo_data --email you@example.com --reset       # wipe that user's journal + paper data first
    python -m scripts.seed_demo_data --days 90 --seed 24 --email ...

What it creates for ONE user (all prices are synthetic random walks, NOT real market data):

* Paper trading (Analytics > account view): orders + fills + positions + wallet balances for all three
  wallets (Indian stocks INR, US stocks USD, crypto USDT). Every fill goes through the app's own ledger
  maths (`ledger.apply_trade`), so cash, fees, realised P&L and positions reconcile exactly. Includes
  stop-loss / take-profit exits, partial exits, a few shorts and some positions still open.
* Trading journal (Journal + journal analytics): ~0.7 completed trades per day across the three markets, plus
  ACTIVE and PLANNED entries, following the journal's own standards -- BUY: stop < entry < target, SELL: the
  reverse; risk / reward / R:R from `journal_service.calculate_risk_reward`; P&L from `calculate_pnl`;
  strategies, market condition, confirmations (indicators), motivation, rationale, the 4-point checklist,
  exit reason, plan adherence and a reflection. Disciplined trades win more often than emotional ones
  (FOMO / revenge / recovering losses), so the behavioural analytics have something to show.
* A few paper orders are added to the journal through `journal_service.add_order_to_journal` (the same
  action as the "Add to journal" button), so those rows are flagged as paper-trade imports.

Safe by default: it refuses to touch a user who already has journal/paper data unless --reset is given.
"""
from __future__ import annotations

import argparse
import getpass
import json
import math
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import delete, func, select

from app.database import SessionLocal, init_db, utcnow
from app.models.tables import AIInsight, Fill, JournalTrade, Order, Position, Strategy, User, UserProfile
from app.security import hash_password
from app.services import analytics_service, journal_service, ledger
from app.services.trading_engine import fee_rate, get_or_create_account

D = Decimal

# --------------------------------------------------------------------------- universe (synthetic base prices)
UNIVERSE = {
    "STOCK": [("RELIANCE.NS", 1400, .013), ("TCS.NS", 3200, .011), ("INFY.NS", 1500, .013), ("HDFCBANK.NS", 1000, .010),
              ("ICICIBANK.NS", 1300, .012), ("SBIN.NS", 850, .014), ("ITC.NS", 420, .010), ("LT.NS", 3500, .012)],
    "US": [("AAPL.US", 230, .014), ("MSFT.US", 450, .013), ("NVDA.US", 140, .027), ("AMZN.US", 210, .017),
           ("GOOGL.US", 180, .015), ("TSLA.US", 300, .030), ("META.US", 600, .018)],
    "CRYPTO": [("BTCUSDT", 62000, .025), ("ETHUSDT", 2400, .030), ("SOLUSDT", 150, .042), ("BNBUSDT", 580, .026), ("XRPUSDT", 0.55, .038)],
}
WINDOW_UTC = {"STOCK": (time(3, 50), time(9, 50)), "US": (time(14, 40), time(20, 50)), "CRYPTO": (time(0, 5), time(23, 50))}
JOURNAL_MIX = {"STOCK": 0.40, "US": 0.25, "CRYPTO": 0.35}
OTHER_COST_RATE = {"STOCK": D("0.0002"), "US": D("0"), "CRYPTO": D("0")}  # e.g. statutory charges on Indian equity turnover

# strategy -> (market conditions, preferred confirmations, rationale templates)
STRATEGIES = {
    "Breakout": (["TRENDING", "VOLATILE"], ["Volume spike", "Support / resistance", "ADX trend strength", "ATR"],
                 ["{s} pushed through a well-tested resistance on above-average volume; entering on the close of the breakout candle.",
                  "Consolidation under resistance for several sessions; volume expanded on the break, stop goes below the base."]),
    "Pullback / Retest": (["TRENDING"], ["EMA 20/50 crossover", "Retest of broken level", "RSI", "VWAP"],
                          ["{s} is in an uptrend and pulled back to the 20 EMA; waiting for a bounce candle to buy the dip.",
                           "Broken resistance is being retested from above; stop sits just under the retest low."]),
    "Trend Following": (["TRENDING"], ["EMA 200 trend", "SMA 50/200 (golden/death cross)", "Supertrend", "ADX trend strength"],
                        ["Higher highs and higher lows on the daily chart; riding the trend with a stop under the last swing low.",
                         "{s} holds above its 200 EMA and Supertrend is green; adding a position with the trend."]),
    "Support & Resistance Bounce": (["RANGING"], ["Support / resistance", "Candlestick pattern", "RSI", "Stochastic"],
                                    ["Price touched the range floor for the third time and printed a rejection wick; buying the bounce.",
                                     "{s} stalled at resistance with an overbought RSI; short back to the middle of the range."]),
    "Range Trading": (["RANGING"], ["Bollinger Bands", "Stochastic", "CCI", "Support / resistance"],
                      ["Sideways channel for two weeks; fading the edges with a tight stop outside the range.",
                       "Bollinger Bands are flat and price is at the lower band; mean-reversion trade back to the midline."]),
    "Reversal": (["VOLATILE", "RANGING"], ["RSI divergence", "MACD crossover", "Candlestick pattern", "Fibonacci retracement"],
                 ["Bullish RSI divergence at a 61.8% retracement with a hammer candle; small size because it is counter-trend.",
                  "Double bottom forming on the 1h with MACD turning up; entering on the neckline break."]),
    "News / Event": (["VOLATILE"], ["News / earnings catalyst", "Volume spike", "ATR", "VWAP"],
                     ["Earnings beat with raised guidance; trading the continuation after the first pullback.",
                      "Macro data came in hot and the market gapped; waiting for the opening range to define risk."]),
    "Opening Range Breakout": (["TRENDING", "VOLATILE"], ["VWAP", "Volume spike", "ATR"],
                               ["First-hour range is tight; entering on a break of the opening range high with volume."]),  # user-defined strategy
}
EMOTIONAL = {"FOMO", "REVENGE_TRADING", "RECOVERING_LOSSES"}
REFLECT_WIN_OK = ["Followed the plan: waited for the setup, sized by risk and let the target do the work.",
                  "Clean execution. Entry was patient and I did not touch the stop.",
                  "Good trade because the process was right, not just the outcome."]
REFLECT_WIN_SLOPPY = ["Won, but I entered late and chased. Do not read this as a good trade.", "Profitable, but I ignored my checklist. Luck is not a strategy."]
REFLECT_LOSS_OK = ["Stop was hit exactly as planned. Loss is within the 1% rule; the setup simply failed.",
                   "Textbook stop-out. Nothing to fix in the process, just the cost of doing business."]
REFLECT_LOSS_BAD = ["Took this right after a loss and sized up. Classic revenge trade; step away after two losses.",
                    "Entered on FOMO without confirmation and moved my stop. Need to respect the checklist.",
                    "Position was too big for the setup. Reduce size when I am not fully confident."]


# --------------------------------------------------------------------------- helpers
def dec(x: float, places: int = 8) -> Decimal:
    return D(str(round(x, places)))


def price_places(market: str, px: float) -> int:
    return 2 if market in ("STOCK", "US") or px >= 100 else (4 if px >= 1 else 5)


def px_dec(market: str, x: float) -> Decimal:
    return D(str(round(x, price_places(market, x))))


def market_dates(market: str, start: date, end: date) -> list[date]:
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return days if market == "CRYPTO" else [d for d in days if d.weekday() < 5]


def at(market: str, day: date, rng: random.Random, after: datetime | None = None) -> datetime:
    lo, hi = WINDOW_UTC[market]
    lo_s, hi_s = lo.hour * 3600 + lo.minute * 60, hi.hour * 3600 + hi.minute * 60
    sec = rng.randint(lo_s, hi_s)
    out = datetime.combine(day, time(0), tzinfo=timezone.utc) + timedelta(seconds=sec)
    if after is not None and out <= after:
        out = after + timedelta(minutes=rng.randint(3, 40))
    return out


def build_series(rng: random.Random, dates: list[date], market: str) -> dict[str, list[dict]]:
    """Daily OHLC random walk per symbol (regime-switching drift so there are trends and chop)."""
    out: dict[str, list[dict]] = {}
    for sym, base, vol in UNIVERSE[market]:
        px, bars, drift, left = base * rng.uniform(0.92, 1.08), [], 0.0, 0
        for d_ in dates:
            if left <= 0:
                drift, left = rng.choice([0.0012, 0.0006, 0.0, -0.0006, -0.0010]) * (1.4 if market == "CRYPTO" else 1), rng.randint(6, 18)
            left -= 1
            o = px
            c = o * math.exp(drift + vol * rng.gauss(0, 1))
            hi = max(o, c) * (1 + vol * 0.5 * rng.random())
            lo = min(o, c) * (1 - vol * 0.5 * rng.random())
            bars.append({"date": d_, "o": o, "h": hi, "l": lo, "c": c})
            px = c
        out[sym] = bars
    return out


# --------------------------------------------------------------------------- user + reset
def get_or_create_user(db, email: str, password: str | None) -> User:
    u = db.scalar(select(User).where(User.email == email))
    if u:
        return u
    pw = password or getpass.getpass(f"Password for the new user {email}: ")
    if len(pw) < 8 or pw.isdigit() or pw.isalpha():
        sys.exit("Password must be at least 8 characters and mix letters with numbers/symbols.")
    u = User(email=email, full_name="Demo Trader", password_hash=hash_password(pw), role="user")
    u.profile = UserProfile(onboarding_completed=True)
    db.add(u)
    db.flush()
    return u


def has_data(db, uid: int) -> bool:
    j = db.scalar(select(func.count()).select_from(JournalTrade).where(JournalTrade.user_id == uid)) or 0
    f = db.scalar(select(func.count()).select_from(Fill).where(Fill.user_id == uid)) or 0
    return bool(j or f)


def wipe(db, uid: int) -> None:
    from app.models.tables import TradingAccount
    acct_ids = [a.id for a in db.scalars(select(TradingAccount).where(TradingAccount.user_id == uid))]
    db.execute(delete(Fill).where(Fill.user_id == uid))
    db.execute(delete(Order).where(Order.user_id == uid))
    if acct_ids:
        db.execute(delete(Position).where(Position.account_id.in_(acct_ids)))
    jids = [j for (j,) in db.execute(select(JournalTrade.id).where(JournalTrade.user_id == uid))]
    if jids:
        db.execute(delete(AIInsight).where(AIInsight.journal_trade_id.in_(jids)))
    db.execute(delete(JournalTrade).where(JournalTrade.user_id == uid))
    for a in db.scalars(select(TradingAccount).where(TradingAccount.user_id == uid)):
        a.cash_balance, a.realized_pnl, a.total_fees = a.initial_balance, ledger.ZERO, ledger.ZERO
    db.flush()


# --------------------------------------------------------------------------- paper trading
class Counter:
    n = 0

    @classmethod
    def next(cls) -> str:
        cls.n += 1
        return f"seed-{cls.n:05d}"


def simulate_paper(db, user: User, market: str, rng: random.Random, start: date, end: date, series=None, dates=None) -> dict:
    acct = get_or_create_account(db, user.id, market)
    rate, initial = fee_rate(market), acct.initial_balance
    cash, realised, fees = acct.cash_balance, ledger.ZERO, ledger.ZERO
    open_pos: dict[str, dict] = {}
    syms = [s for s, _, _ in UNIVERSE[market]]
    closes = 0

    def fill(sym, side, qty, price, when, *, trigger=None, sl=None, tp=None, note=None):
        nonlocal cash, realised, fees, closes
        pos = open_pos.get(sym)
        res = ledger.apply_trade(cash=cash, pos_qty=pos["qty"] if pos else ledger.ZERO, pos_avg=pos["avg"] if pos else ledger.ZERO,
                                 side=side, qty=qty, price=price, fee_rate=rate)
        o = Order(user_id=user.id, account_id=acct.id, market=market, symbol=sym, side=side, order_type="MARKET", quantity=qty, status="FILLED",
                  executed_price=price, value=res.value, fee=res.fee, realized_pnl=res.realized_pnl, stop_loss=sl, take_profit=tp,
                  trigger=trigger, client_request_id=Counter.next(), created_at=when, executed_at=when, note=note)
        if res.closed_qty > 0:
            o.entry_price_at_close, o.closed_qty = res.entry_price_at_close, res.closed_qty
            closes += 1
        db.add(o)
        db.flush()
        db.add(Fill(order_id=o.id, user_id=user.id, account_id=acct.id, symbol=sym, side=side, quantity=qty, price=price, value=res.value,
                    fee=res.fee, realized_pnl=res.realized_pnl, cash_after=res.cash, closed_qty=res.closed_qty, executed_at=when))
        cash, realised, fees = res.cash, realised + res.realized_pnl, fees + res.fee
        if res.quantity == 0:
            open_pos.pop(sym, None)
        else:
            p = open_pos.setdefault(sym, {"opened": when, "rpnl": ledger.ZERO})
            p.update(qty=res.quantity, avg=res.avg_entry_price, rpnl=p["rpnl"] + res.realized_pnl)
            if sl is not None or tp is not None:
                p["sl"], p["tp"] = sl, tp
        return res

    for i, day in enumerate(dates):
        t = at(market, day, rng)
        clock = [t]

        def tick():
            clock[0] = clock[0] + timedelta(minutes=rng.randint(4, 55))
            return clock[0]

        # 1) exits for positions opened on an earlier day
        for sym in list(open_pos):
            p, bar = open_pos[sym], series[sym][i]
            if p["opened"].date() >= day:
                continue
            short, qty = p["qty"] < 0, abs(p["qty"])
            side = "BUY" if short else "SELL"
            sl, tp = float(p["sl"]), float(p["tp"])
            hit = None
            if (not short and bar["l"] <= sl) or (short and bar["h"] >= sl):
                hit = ("STOP_LOSS", (min(sl, bar["o"]) if not short else max(sl, bar["o"])), "Stop-loss triggered")
            elif (not short and bar["h"] >= tp) or (short and bar["l"] <= tp):
                hit = ("TAKE_PROFIT", (max(tp, bar["o"]) if not short else min(tp, bar["o"])), "Take-profit triggered")
            if hit:
                fill(sym, side, qty, px_dec(market, hit[1]), tick(), trigger=hit[0], note=f"{hit[2]} at {px_dec(market, hit[1])}")
                continue
            held = (day - p["opened"].date()).days
            if held >= p.setdefault("hold", rng.randint(2, 9)) or day == dates[-1] and rng.random() < 0.5:
                half = (qty // 2) if market != "CRYPTO" else ledger.q6(qty / 2)
                if not p.get("partial") and half >= 1 and rng.random() < 0.3:
                    fill(sym, side, half, px_dec(market, min(max(bar["c"], bar["l"]), bar["h"])), tick())
                    p["partial"], p["hold"] = True, held + rng.randint(1, 3)
                else:
                    fill(sym, side, qty, px_dec(market, bar["c"]), tick())

        # 2) maybe open a new position
        if len(open_pos) < 4 and rng.random() < (0.50 if market != "CRYPTO" else 0.42):
            sym = rng.choice([s for s in syms if s not in open_pos])
            bar = series[sym][i]
            vol = next(v for s, _, v in UNIVERSE[market] if s == sym)
            short = rng.random() < 0.10
            px = min(max(bar["o"] * (1 + rng.gauss(0, 0.002)), bar["l"]), bar["h"])
            risk_pct = max(0.012, vol * rng.uniform(1.0, 1.9))
            rr = rng.uniform(1.4, 2.3)
            sl = px * (1 + risk_pct) if short else px * (1 - risk_pct)
            tp = px * (1 - risk_pct * rr) if short else px * (1 + risk_pct * rr)
            notional = float(initial) * rng.uniform(0.06, 0.16)
            qty = D(max(1, int(notional / px))) if market != "CRYPTO" else ledger.q6(dec(notional / px, 6))
            px_d = px_dec(market, px)
            try:
                fill(sym, "SELL" if short else "BUY", qty, px_d, tick(), sl=px_dec(market, sl), tp=px_dec(market, tp))
            except Exception:  # insufficient virtual cash: skip this idea
                pass

    # persist wallet + open positions
    acct.cash_balance, acct.realized_pnl, acct.total_fees = cash, realised, fees
    for sym, p in open_pos.items():
        db.add(Position(account_id=acct.id, symbol=sym, quantity=p["qty"], avg_entry_price=p["avg"], realized_pnl=p["rpnl"], opened_at=p["opened"],
                        stop_loss=p.get("sl"), take_profit=p.get("tp")))
    db.flush()
    return {"market": market, "closedFills": closes, "openPositions": len(open_pos), "cash": cash}


# --------------------------------------------------------------------------- journal
def pick_strategy(rng, market: str, cond_pool: dict) -> str:
    names = [n for n in STRATEGIES if n != "Opening Range Breakout" or market in ("STOCK", "US")]
    return rng.choice(names)


def simulate_journal(db, user: User, rng: random.Random, start: date, end: date, per_market_series: dict, per_market_dates: dict, days: int) -> dict:
    journal_service.seed_strategies(db)
    sid = {s.name: s.id for s in db.scalars(select(Strategy).where(Strategy.user_id.is_(None)))}
    custom = db.scalar(select(Strategy).where(Strategy.user_id == user.id, Strategy.name == "Opening Range Breakout"))
    if not custom:
        custom = Strategy(user_id=user.id, name="Opening Range Breakout", description="Trade the break of the first-hour range with volume confirmation.")
        db.add(custom)
        db.flush()
    sid["Opening Range Breakout"] = custom.id

    now = utcnow()
    total = round(days * 0.73)
    markets = rng.choices(list(JOURNAL_MIX), weights=list(JOURNAL_MIX.values()), k=total)
    plan = []
    for m in markets:
        dts = per_market_dates[m][:-1] if len(per_market_dates[m]) > 1 else per_market_dates[m]
        idx = rng.randrange(len(dts))
        plan.append((at(m, dts[idx], rng), m, idx))
    plan.sort(key=lambda x: x[0])

    last_result, streak_losses, made = None, 0, 0
    for created, m, idx in plan:
        sym, base, vol = rng.choice(UNIVERSE[m])
        bar = per_market_series[m][sym][idx]
        strat = pick_strategy(rng, m, {})
        conds, confs_pool, rationales = STRATEGIES[strat]
        # motivation depends on what just happened (behavioural pattern the analytics can reveal)
        if last_result == "LOSS" and rng.random() < (0.28 + 0.12 * min(streak_losses, 3)):
            motivation = rng.choice(["REVENGE_TRADING", "RECOVERING_LOSSES"])
        else:
            motivation = rng.choices(["FOLLOWING_MY_PLAN", "VALID_OPPORTUNITY", "FOMO", "OTHER"], weights=[48, 30, 14, 8])[0]
        emotional = motivation in EMOTIONAL
        short = rng.random() < (0.15 if strat != "Reversal" else 0.30)
        direction = "SELL" if short else "BUY"
        entry = bar["o"] * (1 + rng.gauss(0, 0.002))
        entry = min(max(entry, bar["l"]), bar["h"])
        risk_pct = max(0.012, vol * rng.uniform(0.9, 1.7))
        rr_plan = rng.choice([1.5, 1.5, 2.0, 2.0, 2.0, 2.5, 3.0]) if not emotional else rng.choice([1.0, 1.2, 1.5])
        stop = entry * (1 + risk_pct) if short else entry * (1 - risk_pct)
        target = entry * (1 - risk_pct * rr_plan) if short else entry * (1 + risk_pct * rr_plan)
        e_d, s_d, t_d = px_dec(m, entry), px_dec(m, stop), px_dec(m, target)
        risk_budget = float(get_or_create_account(db, user.id, m).initial_balance) * 0.01 * rng.uniform(0.6, 1.2) * (rng.uniform(1.4, 2.2) if emotional else 1)
        raw_qty = min(risk_budget / abs(entry - stop), float(get_or_create_account(db, user.id, m).initial_balance) * 0.22 / entry)
        qty = D(max(1, int(raw_qty))) if m != "CRYPTO" else dec(raw_qty, 6 if entry > 100 else 3)
        if qty <= 0:
            continue
        risk, reward, ratio = journal_service.calculate_risk_reward(direction, e_d, qty, s_d, t_d)

        win_p = 0.27 if emotional else 0.58
        roll = rng.random()
        outcome = "WIN" if roll < win_p else ("BE" if roll < win_p + 0.04 else "LOSS")
        sign = -1 if short else 1
        rd, wd = abs(entry - stop), abs(target - entry)
        if outcome == "WIN":
            r_ = rng.random()
            reason, ex = (("TARGET_HIT", target) if r_ < 0.62 else ("TRAILING_STOP", entry + sign * wd * rng.uniform(0.5, 0.9)) if r_ < 0.82
                          else ("MANUAL_EXIT", entry + sign * wd * rng.uniform(0.2, 0.7)))
        elif outcome == "BE":
            reason, ex = "MANUAL_EXIT", entry + sign * entry * rng.uniform(-0.0004, 0.0004)
        else:
            r_ = rng.random()
            if r_ < 0.66:
                over = rng.uniform(0.05, 0.35) * rd if emotional and rng.random() < 0.5 else 0  # stop moved / slippage on emotional trades
                reason, ex = "STOP_LOSS", entry - sign * (rd + over)
            elif r_ < 0.95:
                reason, ex = "MANUAL_EXIT", entry - sign * rd * rng.uniform(0.3, 0.9)
            else:
                reason, ex = "OTHER", entry - sign * rd * rng.uniform(0.2, 0.7)
        x_d = px_dec(m, ex)
        if x_d <= 0:
            continue

        hold_h = rng.uniform(1.5, 6) if (m != "CRYPTO" and rng.random() < 0.6) else rng.uniform(8, 96) if m == "CRYPTO" else rng.uniform(24, 24 * 6)
        activated = created + timedelta(minutes=rng.randint(4, 120))
        completed = activated + timedelta(hours=hold_h)
        if completed > now - timedelta(hours=1):
            completed = now - timedelta(hours=rng.uniform(1, 6))
            if completed <= activated:
                continue
        fee_r = fee_rate(m)
        fees_ = ledger.q6(e_d * qty * fee_r + x_d * qty * fee_r)
        other = ledger.q6((e_d + x_d) * qty * OTHER_COST_RATE[m])
        gross, net, result = journal_service.calculate_pnl(direction, e_d, x_d, qty, fees_, other)

        if emotional:
            checklist = (rng.random() < 0.35, rng.random() < 0.40, rng.random() < 0.70, rng.random() < 0.65)
            adherence = rng.choices(["NO", "PARTIALLY"], weights=[60, 40])[0]
        else:
            ok = rng.random() < 0.92
            checklist = (True, True, True, True) if ok else (True, rng.random() < 0.5, True, rng.random() < 0.5)
            adherence = rng.choices(["YES", "PARTIALLY"], weights=[90, 10])[0]
        confs = rng.sample(confs_pool, k=rng.randint(2, min(4, len(confs_pool))))
        rationale = rng.choice(rationales).format(s=sym.split(".")[0].replace("USDT", ""))
        if result == "WIN":
            reflection = rng.choice(REFLECT_WIN_SLOPPY if emotional else REFLECT_WIN_OK)
        elif result == "LOSS":
            reflection = rng.choice(REFLECT_LOSS_BAD if emotional else REFLECT_LOSS_OK)
        else:
            reflection = "Flat exit. Closed near entry once momentum faded."
        db.add(JournalTrade(
            user_id=user.id, strategy_id=sid[strat], status="COMPLETED", market=m, symbol=sym, direction=direction,
            market_condition=rng.choice(conds), confirmations=json.dumps(confs), motivation=motivation, rationale=rationale,
            entry_price=e_d, actual_entry_price=e_d, quantity=qty, stop_loss=s_d, target_price=t_d, risk_amount=risk, potential_reward=reward, risk_reward_ratio=ratio,
            checklist_setup_confirmed=checklist[0], checklist_risk_acceptable=checklist[1], checklist_stop_loss_defined=checklist[2], checklist_target_defined=checklist[3],
            exit_price=x_d, exit_reason=reason, fees=fees_, other_costs=other, gross_pnl=gross, net_pnl=net, result=result, plan_adherence=adherence,
            reflection=reflection, is_demo=False, created_at=created, updated_at=completed, activated_at=activated, completed_at=completed))
        made += 1
        last_result = result
        streak_losses = streak_losses + 1 if result == "LOSS" else 0

    # a few trades still open / waiting, so the Active and Planned lists are not empty
    open_specs = [("STOCK", "ACTIVE"), ("CRYPTO", "ACTIVE"), ("US", "ACTIVE"), ("STOCK", "PLANNED"), ("US", "PLANNED"), ("CRYPTO", "PLANNED"), ("CRYPTO", "PLANNED")]
    for m, status in open_specs:
        sym, base, vol = rng.choice(UNIVERSE[m])
        bar = per_market_series[m][sym][-1]
        strat = pick_strategy(rng, m, {})
        conds, confs_pool, rationales = STRATEGIES[strat]
        entry = bar["c"]
        risk_pct = max(0.012, vol * 1.3)
        stop, target = entry * (1 - risk_pct), entry * (1 + risk_pct * 2)
        e_d, s_d, t_d = px_dec(m, entry), px_dec(m, stop), px_dec(m, target)
        bal = float(get_or_create_account(db, user.id, m).initial_balance)
        raw = min(bal * 0.01 / (entry - stop), bal * 0.2 / entry)
        qty = D(max(1, int(raw))) if m != "CRYPTO" else dec(raw, 6 if entry > 100 else 3)
        risk, reward, ratio = journal_service.calculate_risk_reward("BUY", e_d, qty, s_d, t_d)
        created = now - timedelta(hours=rng.randint(2, 30 if status == "PLANNED" else 60))
        db.add(JournalTrade(
            user_id=user.id, strategy_id=sid[strat], status=status, market=m, symbol=sym, direction="BUY", market_condition=conds[0],
            confirmations=json.dumps(rng.sample(confs_pool, k=3)), motivation="FOLLOWING_MY_PLAN", rationale=rng.choice(rationales).format(s=sym.split(".")[0].replace("USDT", "")),
            entry_price=e_d, actual_entry_price=e_d if status == "ACTIVE" else None, quantity=qty, stop_loss=s_d, target_price=t_d, risk_amount=risk,
            potential_reward=reward, risk_reward_ratio=ratio, checklist_setup_confirmed=True, checklist_risk_acceptable=True, checklist_stop_loss_defined=True,
            checklist_target_defined=True, created_at=created, updated_at=created, activated_at=created + timedelta(minutes=30) if status == "ACTIVE" else None))
    db.flush()
    return {"completed": made, "active": 3, "planned": 4}


def import_some_orders(db, user: User, rng: random.Random, per_market: int = 3) -> int:
    n = 0
    for m in ("STOCK", "US", "CRYPTO"):
        rows = list(db.scalars(select(Order).where(Order.user_id == user.id, Order.market == m, Order.status == "FILLED",
                                                   Order.entry_price_at_close.is_not(None), Order.journal_trade_id.is_(None))))
        for o in rng.sample(rows, k=min(per_market, len(rows))):
            journal_service.add_order_to_journal(db, user.id, o.id)
            n += 1
    return n


def seed_user(db, user: User, days: int = 90, seed: int = 24, end: date | None = None, capture: dict | None = None) -> tuple[list[dict], dict, int]:
    """Generate the paper-trading + journal data for `user` (caller commits). Returns (paper summaries, journal summary, imports).

    `end` (default: today) is the last day that gets trades; pass yesterday to avoid timestamps later than "now".
    `capture`, if given, receives the synthetic price series and dates (`capture["series"][market][symbol]`, `capture["dates"][market]`)
    so that other seeders (price alerts, ...) can stay consistent with the same prices."""
    rng = random.Random(seed)
    Counter.n = db.scalar(select(func.count()).select_from(Order).where(Order.client_request_id.like("seed-%"))) or 0
    end = end or utcnow().date()
    start = end - timedelta(days=days)
    dates = {m: market_dates(m, start, end) for m in UNIVERSE}
    series = {m: build_series(rng, dates[m], m) for m in UNIVERSE}
    if capture is not None:
        capture.update(series=series, dates=dates)
    paper = [simulate_paper(db, user, m, rng, start, end, series[m], dates[m]) for m in ("STOCK", "US", "CRYPTO")]
    jr = simulate_journal(db, user, rng, start, end, series, dates, days)
    return paper, jr, import_some_orders(db, user, rng)


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", default="demo@tradelens.app", help="user to seed (created if missing)")
    ap.add_argument("--password", help="password for a NEW user (otherwise prompted)")
    ap.add_argument("--days", type=int, default=90, help="history length in days (default 90 = three months)")
    ap.add_argument("--seed", type=int, default=24, help="random seed: same seed -> same data")
    ap.add_argument("--reset", action="store_true", help="delete this user's existing journal trades, paper orders/fills/positions and reset wallets first")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation with --reset")
    a = ap.parse_args()

    init_db()
    end = utcnow().date()
    start = end - timedelta(days=a.days)
    with SessionLocal() as db:
        user = get_or_create_user(db, a.email.strip().lower(), a.password)
        if has_data(db, user.id):
            if not a.reset:
                sys.exit(f"{user.email} already has journal/paper-trading data. Re-run with --reset to replace it (this deletes that user's journal trades and paper orders).")
            if not a.yes and input(f"--reset will DELETE all journal trades and paper orders of {user.email}. Type 'yes' to continue: ").strip().lower() != "yes":
                sys.exit("Aborted.")
            wipe(db, user.id)
        paper, jr, imported = seed_user(db, user, a.days, a.seed)
        db.commit()

        print(f"\nSeeded {a.days} days of test data for {user.email}  ({start} -> {end}, seed {a.seed})\n")
        for p in paper:
            ov = analytics_service.account_analytics(db, user.id, p["market"])["overview"]
            print(f"  Paper {p['market']:<6} closed trades {ov['totalTrades']:>3}  win rate {ov['winRate']}%  net P&L {ov['netPnl']}  profit factor {ov['profitFactor']}  "
                  f"max drawdown {ov['maxDrawdown']}  open positions {p['openPositions']}")
        ja = analytics_service.journal_analytics(db, user.id)
        ov = ja["overview"]
        print(f"\n  Journal: {ov['totalTrades']} completed ({imported} imported from paper orders) + {jr['active']} active + {jr['planned']} planned")
        print(f"           win rate {ov['winRate']}%  net P&L {ov['netPnl']}  profit factor {ov['profitFactor']}  avg R:R {ov['averageRiskReward']}  max drawdown {ov['maxDrawdown']}")
        b = ja["behavioral"]
        print(f"           plan adherence {b['planAdherenceRate']}%  full checklist {b['fullChecklistShare']}%")
        print("\nLog in as that user and open Trading Journal / Analytics. Prices are synthetic test data, not real market history.")


if __name__ == "__main__":
    main()
