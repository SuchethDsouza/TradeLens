"""Seed TEST DATA so the Admin dashboard has something to show.

    python -m scripts.seed_testing_data                                   # 20 users + 4 months for the admin (prompts for passwords if needed)
    python -m scripts.seed_testing_data --admin-password 'Str0ng!Pass' --user-password 'Test@12345'
    python -m scripts.seed_testing_data --reset --yes                     # wipe what this script created, then seed again

Creates
  * 20 ordinary users (@example.com, so no real mailbox is ever contacted) who joined at different times over the last ~4 months:
    15 with trading history of different size, 3 who registered but never traded, 2 deactivated accounts.
  * For the admin (default suchethdza@gmail.com; created if missing, otherwise promoted) a full 4 months (122 days) of data for EVERY feature:
    paper trading in all three wallets (market / limit / stop-exit fills, pending, cancelled and rejected orders, open positions),
    trading journal + custom strategies, watchlist, recently viewed, price alerts (triggered and active), AI chats / chart chats /
    trade, weekly, monthly and chart insights / AI preferences, saved research reports, notifications received, sessions,
    password-reset history, announcements, notifications sent, and the admin activity log.

Paper trading and journal rows come from `scripts/seed_demo_data.py` (the app's own ledger maths, so cash/fees/P&L reconcile).
Prices are SYNTHETIC random walks, AI answers and research reports are TEMPLATED TEXT built from each user's own numbers
-- none of it is real market data or real Gemini output. Secrets (Gemini key, Google secret, SMTP password) are never seeded.
"""
from __future__ import annotations

import argparse
import getpass
import json
import random
import secrets
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select

from app.config import settings
from app.database import SessionLocal, init_db, utcnow
from app.models.tables import (
    AdminAuditEvent, AIConversation, AIInsight, AIMessage, AIPreference, Announcement, Fill, JournalTrade, Order, PasswordResetOtp,
    PasswordResetToken, Position, PriceAlert, RecentInstrument, ResearchReport, Session as DbSession, Strategy, TradingAccount, User,
    UserNotification, UserProfile, WatchlistItem,
)
from app.security import hash_password, token_digest
from app.services import analytics_service, journal_service, ledger
from app.services.ai_service import _make_title, insight_markdown
from app.services.indicators import snapshot as indicator_snapshot
from app.services.research.filings import LIMITATIONS as FILINGS_LIMITATIONS
from app.services.research.report import SECTION_TITLES
from app.services.research.risk_analysis import DISCLAIMER
from app.services.trading_engine import ensure_accounts
from scripts import seed_demo_data as base

D = Decimal
NOW = utcnow()
TODAY = NOW.date()
ADMIN_DAYS = 122          # 4 months
ADMIN_JOINED = 125        # admin account created this many days ago
CUR = {"STOCK": "₹", "US": "$", "CRYPTO": "USDT "}
MARKET_NAME = {"STOCK": "Indian stock", "US": "US stock", "CRYPTO": "crypto"}
NAMES = {"RELIANCE.NS": "Reliance Industries", "TCS.NS": "Tata Consultancy Services", "INFY.NS": "Infosys", "HDFCBANK.NS": "HDFC Bank",
         "ICICIBANK.NS": "ICICI Bank", "SBIN.NS": "State Bank of India", "ITC.NS": "ITC", "LT.NS": "Larsen & Toubro", "WIPRO.NS": "Wipro",
         "BHARTIARTL.NS": "Bharti Airtel", "TATAMOTORS.NS": "Tata Motors", "MARUTI.NS": "Maruti Suzuki", "ADANIENT.NS": "Adani Enterprises",
         "AAPL.US": "Apple", "MSFT.US": "Microsoft", "NVDA.US": "NVIDIA", "AMZN.US": "Amazon", "GOOGL.US": "Alphabet", "TSLA.US": "Tesla",
         "META.US": "Meta Platforms", "AMD.US": "AMD", "NFLX.US": "Netflix", "BTCUSDT": "Bitcoin", "ETHUSDT": "Ethereum", "SOLUSDT": "Solana",
         "BNBUSDT": "BNB", "XRPUSDT": "XRP", "DOGEUSDT": "Dogecoin", "ADAUSDT": "Cardano"}
EXTRA = {"STOCK": ["WIPRO.NS", "BHARTIARTL.NS", "TATAMOTORS.NS", "MARUTI.NS", "ADANIENT.NS"], "US": ["AMD.US", "NFLX.US"], "CRYPTO": ["DOGEUSDT", "ADAUSDT"]}
UAS = ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
       "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Version/18.1 Mobile Safari/604.1",
       "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36",
       "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15",
       "Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0",
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0"]


@dataclass
class Spec:
    name: str
    joined: int                  # days ago
    level: str                   # heavy | medium | light | none
    quiet: int = 0               # days since the user last traded (drifted away)
    exp: str = "INTERMEDIATE"
    market: str = "STOCK"
    admin_created: bool = False
    disabled_ago: int | None = None
    onboarded: bool = True


SPECS = [
    Spec("Aarav Sharma", 118, "heavy", 0, "ADVANCED", "STOCK"), Spec("Priya Nair", 112, "heavy", 1, "INTERMEDIATE", "STOCK"),
    Spec("Rohan Mehta", 105, "medium", 3, "INTERMEDIATE", "CRYPTO", admin_created=True), Spec("Ananya Iyer", 98, "heavy", 0, "ADVANCED", "US"),
    Spec("Karthik Reddy", 91, "medium", 32, "BEGINNER", "STOCK", disabled_ago=30), Spec("Sneha Kulkarni", 86, "medium", 4, "INTERMEDIATE", "STOCK"),
    Spec("Vikram Singh", 79, "heavy", 0, "ADVANCED", "CRYPTO"), Spec("Meera Joshi", 73, "medium", 6, "BEGINNER", "STOCK", admin_created=True),
    Spec("Arjun Patel", 66, "medium", 2, "INTERMEDIATE", "US"), Spec("Divya Menon", 60, "light", 28, "BEGINNER", "STOCK"),
    Spec("Rahul Verma", 54, "medium", 1, "INTERMEDIATE", "CRYPTO", admin_created=True), Spec("Kavya Gowda", 47, "medium", 5, "BEGINNER", "STOCK"),
    Spec("Siddharth Rao", 41, "heavy", 0, "ADVANCED", "STOCK"), Spec("Neha Gupta", 35, "light", 14, "BEGINNER", "US"),
    Spec("Aditya Bhat", 29, "medium", 1, "INTERMEDIATE", "CRYPTO"), Spec("Isha Kapoor", 22, "light", 6, "BEGINNER", "STOCK", admin_created=True),
    Spec("Manoj Pillai", 16, "light", 8, "BEGINNER", "STOCK", disabled_ago=5), Spec("Pooja Shetty", 11, "none", onboarded=False),
    Spec("Harsh Agarwal", 6, "none"), Spec("Tanvi Deshmukh", 3, "none", onboarded=False),
]
SCALE = {"heavy": 1.0, "medium": 0.6, "light": 0.3, "none": 0.0, "admin": 3.0}
ADMIN_SPEC = Spec("Sucheth Dza", ADMIN_JOINED, "admin", 0, "ADVANCED", "STOCK")


def email_of(name: str) -> str:
    return name.lower().replace(" ", ".") + "@example.com"


# ---------------------------------------------------------------------------------------------------- time helpers
def rdt(day: date, rng: random.Random, lo: float = 3.5, hi: float = 17.5) -> datetime:
    """A random moment on `day` (UTC; 3:30-17:30 UTC = 09:00-23:00 IST), never later than 'now'."""
    t = datetime.combine(day, time(0), tzinfo=timezone.utc) + timedelta(seconds=rng.randint(int(lo * 3600), int(hi * 3600)))
    return min(t, NOW - timedelta(minutes=rng.randint(3, 90)))


def ago(n: int, rng: random.Random) -> datetime:
    return rdt(TODAY - timedelta(days=n), rng)


def rand_days(rng: random.Random, a: date, b: date, k: int) -> list[date]:
    span = max(0, (b - a).days)
    return sorted(a + timedelta(days=rng.randint(0, span)) for _ in range(k))


def market_of(sym: str) -> str:
    return "CRYPTO" if sym.endswith("USDT") else "US" if sym.endswith(".US") else "STOCK"


def user_markets(spec: Spec) -> list[str]:
    return [spec.market] + [m for m in ("STOCK", "US", "CRYPTO") if m != spec.market]


# ---------------------------------------------------------------------------------------------------- users
def make_user(db, spec: Spec, pw_hash: str, rng: random.Random, email: str | None = None) -> User:
    u = User(email=email or email_of(spec.name), full_name=spec.name, password_hash=pw_hash, role="user", is_active=True, must_change_password=False,
             created_at=ago(spec.joined, rng))
    risk = rng.choice(["0.5", "1", "1", "1.5", "2"])
    u.profile = UserProfile(onboarding_completed=spec.onboarded, onboarding_skipped=not spec.onboarded, primary_market=spec.market if spec.onboarded else None,
                            experience_level=spec.exp if spec.onboarded else None, default_timeframe=rng.choice(["15m", "1h", "4h", "1D", "1D"]),
                            theme=rng.choice(["dark", "dark", "dark", "light"]), risk_per_trade_pct=D(risk) if spec.onboarded else None)
    db.add(u)
    db.flush()
    ensure_accounts(db, u.id)
    for a in db.scalars(select(TradingAccount).where(TradingAccount.user_id == u.id)):
        a.created_at = u.created_at
    return u


# ---------------------------------------------------------------------------------------------------- trading
def seed_trading(db, user: User, spec: Spec, idx: int, ev: list) -> dict | None:
    start = user.created_at.date() + timedelta(days=1)
    end = TODAY - timedelta(days=1 + spec.quiet)
    days = (end - start).days
    if spec.level == "none" or days < 5:
        return None
    cap: dict = {}
    base.seed_user(db, user, days, seed=1000 + idx, end=end, capture=cap)
    rng = random.Random(7000 + idx)
    # tidy: open journal ideas belong to the user's last active day (not 'a few hours ago')
    for t in db.scalars(select(JournalTrade).where(JournalTrade.user_id == user.id, JournalTrade.status.in_(["ACTIVE", "PLANNED"]))):
        t.created_at = rdt(end, rng)
        t.updated_at = t.created_at
        if t.status == "ACTIVE":
            t.activated_at = t.created_at + timedelta(minutes=30)
    # some fills were limit orders (limit or better: filled at the limit price)
    for o in db.scalars(select(Order).where(Order.user_id == user.id, Order.status == "FILLED", Order.trigger.is_(None)).order_by(Order.id)):
        if rng.random() < 0.2:
            o.order_type, o.limit_price = "LIMIT", o.executed_price
    extra_orders(db, user, spec, rng, cap, end)
    return cap


def extra_orders(db, user: User, spec: Spec, rng: random.Random, cap: dict, end: date) -> None:
    f = SCALE.get(spec.level, 1.0)
    for m in ("STOCK", "US", "CRYPTO"):
        acct = db.scalar(select(TradingAccount).where(TradingAccount.user_id == user.id, TradingAccount.market == m))
        dts, init = cap["dates"][m], acct.initial_balance
        for kind, n in (("CANCELLED", round(rng.randint(3, 6) * f)), ("REJECTED", round(rng.randint(1, 3) * f)), ("PENDING", 1 if f >= 0.6 else (rng.random() < 0.5))):
            for _ in range(int(n)):
                sym, _b, vol = rng.choice(base.UNIVERSE[m])
                i = len(dts) - 1 if kind == "PENDING" else rng.randrange(len(dts))
                bar = cap["series"][m][sym][i]
                px = bar["c"]
                t = base.at(m, dts[i], rng)
                lim = px * (1 - rng.uniform(0.015, 0.05))
                lim_d = base.px_dec(m, lim)
                val = float(init) * (rng.uniform(0.02, 0.05) if kind != "REJECTED" else 1.3)
                qty = D(max(1, int(val / lim))) if m != "CRYPTO" else ledger.q6(base.dec(val / lim, 6))
                kw: dict = {}
                if kind == "CANCELLED":
                    kw = dict(executed_at=t + timedelta(hours=rng.randint(1, 30)), note="Cancelled by user")
                elif kind == "REJECTED":
                    kw = dict(executed_at=t + timedelta(hours=rng.randint(1, 20)), note="Not filled at trigger: Not enough free cash for this order.")
                db.add(Order(user_id=user.id, account_id=acct.id, market=m, symbol=sym, side="BUY", order_type="LIMIT", quantity=qty, limit_price=lim_d, status=kind,
                             client_request_id=base.Counter.next(), created_at=t, **kw))
    db.flush()


# ---------------------------------------------------------------------------------------------------- watchlist / recents / alerts
def seed_watch(db, user: User, spec: Spec, rng: random.Random, a: date, b: date, f: float) -> None:
    pool = []
    for m in user_markets(spec):
        pool += [s for s, _, _ in base.UNIVERSE[m]] + EXTRA[m]
    pm = [s for s in pool if market_of(s) == spec.market]
    rest = [s for s in pool if market_of(s) != spec.market]
    k = max(2, round(rng.randint(8, 12) * f))
    picks = list(dict.fromkeys(rng.sample(pm, min(len(pm), k * 2 // 3 + 1)) + rng.sample(rest, min(len(rest), k // 3 + 1))))[:k]
    for sym, d in zip(picks, rand_days(rng, a, b, len(picks))):
        db.add(WatchlistItem(user_id=user.id, symbol=sym, market=market_of(sym), name=NAMES.get(sym), created_at=rdt(d, rng)))
    rk = list(dict.fromkeys(picks + rng.sample(pool, min(len(pool), 6))))[:max(4, round(rng.randint(10, 16) * f))]
    lo = max(a, b - timedelta(days=12))
    for sym in rk:
        db.add(RecentInstrument(user_id=user.id, symbol=sym, market=market_of(sym), name=NAMES.get(sym), viewed_at=rdt(rng.choice(rand_days(rng, lo, b, 1)), rng)))


def seed_alerts(db, user: User, spec: Spec, rng: random.Random, cap: dict, n: int, ev_ok: float = 0.7) -> None:
    mk = user_markets(spec)
    for _ in range(n):
        m = rng.choices(mk, weights=[5, 3, 2])[0]
        sym, _b, _v = rng.choice(base.UNIVERSE[m])
        dts, bars = cap["dates"][m], cap["series"][m][sym]
        i = rng.randrange(len(dts))
        px = bars[i]["c"]
        up = rng.random() < 0.55
        target = px * (1 + rng.uniform(0.015, 0.08)) if up else px * (1 - rng.uniform(0.015, 0.08))
        created = base.at(m, dts[i], rng)
        al = PriceAlert(user_id=user.id, symbol=sym, market=m, direction="ABOVE" if up else "BELOW", target_price=base.px_dec(m, target), created_at=created)
        for j in range(i + 1, len(dts)):
            b = bars[j]
            if (up and b["h"] >= target) or (not up and b["l"] <= target):
                at = max(base.at(m, dts[j], rng), created + timedelta(minutes=5))
                if at < NOW:
                    seen_px = max(target, b["o"]) if up else min(target, b["o"])
                    al.status, al.triggered_at, al.triggered_price, al.seen = "TRIGGERED", at, base.px_dec(m, seen_px), True
                    r = rng.random()
                    al.email_status = "SENT" if r < ev_ok else "SKIPPED: email notifications are not configured" if r < 0.9 else "FAILED: Connection timed out"
                break
        db.add(al)
    db.flush()


# ---------------------------------------------------------------------------------------------------- AI
def trade_stats(db, uid: int, when: datetime, market: str | None = None) -> dict | None:
    q = select(JournalTrade).where(JournalTrade.user_id == uid, JournalTrade.status == "COMPLETED", JournalTrade.completed_at <= when).order_by(JournalTrade.completed_at)
    if market:
        q = q.where(JournalTrade.market == market)
    ts = list(db.scalars(q))
    if len(ts) < 5:
        return None
    s = analytics_service.compute_stats([t.net_pnl for t in ts], [t.risk_reward_ratio for t in ts if t.risk_reward_ratio is not None])
    emo = [t for t in ts if t.motivation in base.EMOTIONAL]
    calm = [t for t in ts if t.motivation not in base.EMOTIONAL]
    wr = lambda xs: round(100 * sum(1 for t in xs if t.net_pnl > 0) / len(xs)) if xs else None  # noqa: E731
    s.update(emoN=len(emo), emoWR=wr(emo), calmWR=wr(calm), planYes=sum(1 for t in ts if t.plan_adherence == "YES"))
    return s


def qa_scripts(c: dict) -> list[tuple[str | None, list[tuple[str, str]]]]:
    s, m, cur, bal = c["st"], c["market"], CUR[c["market"]], c["bal"]
    sym = c["sym"]
    out: list[tuple[str | None, list[tuple[str, str]]]] = [
        (None, [("What does RSI actually tell me?", "**RSI (Relative Strength Index)** compares recent gains with recent losses on a 0-100 scale.\n\n- Above ~70 is usually called *overbought*, below ~30 *oversold*.\n- In a strong trend RSI can stay overbought for a long time, so it is a prompt to look closer, not a signal to act.\n- Divergence (price makes a new high while RSI does not) is often a better clue than the level itself.\n\n*Educational only, not financial advice.*"),
                ("How would I combine it with support and resistance?", "Use support and resistance for *where* and RSI for *how stretched* price is when it gets there.\n\n1. Mark the last two or three swing highs/lows.\n2. Wait for price to reach one of them.\n3. Check whether RSI confirms (for example a rising RSI at support) before planning the trade.\n\nWrite the stop level down first; the journal's checklist helps here.")]),
        (None, [("Explain market, limit and stop orders", "| Order | Fills when | Price you get |\n|---|---|---|\n| Market | immediately | latest price |\n| Limit | price is at your limit or better | your limit or better |\n| Stop | the trigger is crossed, then becomes a market order | observed price, which can be worse after a gap |\n\nIn TradeLens paper trading the server fixes the execution price; the browser never sends it.")]),
        (m, [(f"How many {'shares' if m != 'CRYPTO' else 'units'} can I buy if I risk 1% of my {cur.strip()} wallet?", (lambda risk, entry, stop: f"Position size = risk amount / risk per unit.\n\n- Wallet: {cur}{bal:,.0f} -> 1% = **{cur}{risk:,.0f}**\n- Example entry {entry:,.2f}, stop {stop:,.2f} -> risk per unit {entry - stop:,.2f}\n- Quantity = {risk:,.0f} / {entry - stop:,.2f} = **{(risk / (entry - stop)):,.{0 if m != 'CRYPTO' else 4}f}**\n\nCheck that the order value does not exceed your cash, and remember fees are charged on both entry and exit.")(bal * 0.01, 1000.0 if m == "STOCK" else 200.0 if m == "US" else 60000.0, 940.0 if m == "STOCK" else 190.0 if m == "US" else 58000.0))]),
        (None, [("What fee does a paper trade pay?", f"Fees are a percentage of order value on both buys and sells: **{settings.STOCK_FEE_RATE * 100:.2f}%** for Indian stocks, **{settings.US_FEE_RATE * 100:.2f}%** for US stocks and **{settings.CRYPTO_FEE_RATE * 100:.2f}%** for crypto. They are booked as realised cost, so `equity - starting balance = realised + unrealised P&L`.")]),
        (m, [("Why was my order rejected?", "Common reasons in paper trading:\n\n- **Market closed** (Indian stocks): new orders are refused while NSE is closed or the feed is stale.\n- **Not enough free cash**, counting cash reserved by your other pending opening orders.\n- **Invalid stop**: a sell stop must be below the current price, a buy stop above.\n- A pending order can also be rejected *at trigger time* if cash or holdings changed meanwhile; the reason is stored in the order's note.")]),
        (None, [("What is a double bottom?", "A **double bottom** is two swing lows at about the same level separated by a rally, often read as a possible reversal. It is only *confirmed* when price breaks above the middle peak (the neckline). Traders usually put the stop below the second low. Patterns fail often, so size the trade so a failure is affordable.")]),
        (None, [("Bollinger Bands or ATR for setting a stop?", "They answer different questions. **ATR** measures typical candle range, so a stop of 1.5-2 x ATR sits outside normal noise. **Bollinger Bands** show how far price is from its recent mean in standard deviations; they are better for judging stretch than for placing stops. Many traders use ATR for the stop and Bands for context.")]),
        (m, [("How does a short position work here?", "Selling without holding opens a **short**. It is fully collateralised: opening costs the order value plus fee in cash, and the collateral returns, plus or minus P&L, when you buy back. Short P&L = (entry - price) x quantity. There is no margin call or borrow cost in this simulator, so real-world shorting is riskier.")]),
        (None, [("What are US market hours in IST?", "US stocks trade 9:30 AM-4:00 PM New York time: about **7:00 PM-1:30 AM IST** during US daylight time and **8:00 PM-2:30 AM IST** in winter. Indian stocks trade 9:15 AM-3:30 PM IST on weekdays; crypto trades 24/7.")]),
        (None, [("Help me write a pre-trade checklist", "A short checklist that fits the journal's four checks:\n\n1. Is the setup confirmed on my timeframe?\n2. Is the risk acceptable (<= my % per trade)?\n3. Is the stop-loss defined *before* entry?\n4. Is the target defined and the reward:risk at least 1.5?\n\nIf any answer is no, the trade stays PLANNED.")]),
    ]
    if s:
        pf = s["profitFactor"] if s["profitFactor"] is not None else "n/a"
        out += [
            (None, [("Summarise my journal performance so far", f"Across **{s['totalTrades']}** completed trades:\n\n| Metric | Value |\n|---|---|\n| Win rate | {s['winRate']}% |\n| Net P&L | {s['netPnl']} |\n| Profit factor | {pf} |\n| Average planned R:R | {s['averageRiskReward']} |\n| Max drawdown | {s['maxDrawdown']} |\n\nYou followed the plan fully on {s['planYes']} of them. Figures are computed by TradeLens from your journal; I only explain them.")]),
            (None, [("Do my emotional trades hurt my results?", (f"You logged **{s['emoN']}** trades motivated by FOMO, revenge or recovering losses. Their win rate was **{s['emoWR']}%** versus **{s['calmWR']}%** for the rest. A gap like that is a behavioural pattern worth acting on: for example, stop trading for the day after two losses." if s["emoN"] >= 3 else "You have very few emotional trades logged so far, so there is no reliable pattern yet. Keep recording your motivation honestly."))]),
            (None, [("What is max drawdown and why does mine matter?", f"Max drawdown is the largest fall of cumulative P&L from a peak. Yours is **{s['maxDrawdown']}** over {s['totalTrades']} trades. It tells you how much pain the strategy needed you to sit through; if you could not tolerate that, reduce size.")]),
        ]
    return out


def seed_chats(db, user: User, spec: Spec, rng: random.Random, a: date, b: date, n: int, cap: dict | None) -> None:
    days = rand_days(rng, a, b, n)
    for k, day in enumerate(days):
        m = rng.choices(user_markets(spec), weights=[5, 3, 2])[0]
        when = rdt(day, rng)
        acct = db.scalar(select(TradingAccount).where(TradingAccount.user_id == user.id, TradingAccount.market == m))
        sym = rng.choice(base.UNIVERSE[m])[0]
        ctx = {"st": trade_stats(db, user.id, when), "market": m, "bal": float(acct.initial_balance), "sym": sym}
        pool = [x for x in qa_scripts(ctx) if x[0] in (None, m)]
        if cap and k % 5 == 4:  # a chart chat (the exchange the Chart page saves)
            tf = rng.choice(["1D", "1h", "4h"])
            closes = [bar["c"] for bar in cap["series"][m][sym] if bar["date"] <= when.date()]
            if len(closes) >= 30:
                snap = indicator_snapshot(closes)
                last = snap["lastClose"]
                side = "above" if last > (snap["sma20"] or last) else "below"
                exchanges = [(f"Is {sym.split('.')[0]} in an uptrend on the {tf} chart?",
                              f"Using the verified chart data: the last close is **{last}**, {side} the 20-period average ({snap['sma20']}). RSI(14) is **{snap['rsi14']}**.\n\n- If price holds {side} its 20-period average, that supports the current direction.\n- A close back across it would weaken that view.\n\nThis describes the chart; it is not a recommendation to buy or sell.")]
                title = f"{sym} chart · {_make_title(exchanges[0][0])}"[:120]
            else:
                continue
        else:
            exchanges, title = rng.choice(pool)[1], None
            title = _make_title(exchanges[0][0])
        conv = AIConversation(user_id=user.id, title=title, market=m, created_at=when, updated_at=when)
        db.add(conv)
        db.flush()
        t = when
        for q, ans in exchanges:
            db.add(AIMessage(user_id=user.id, conversation_id=conv.id, role="user", content=q, created_at=t))
            t = min(t + timedelta(seconds=rng.randint(6, 40)), NOW)
            db.add(AIMessage(user_id=user.id, conversation_id=conv.id, role="assistant", content=ans, created_at=t))
            conv.updated_at = t
            t = min(t + timedelta(minutes=rng.randint(1, 6)), NOW)
    db.flush()


def review_text(ts: list[JournalTrade], m: str) -> dict:
    s = analytics_service.compute_stats([t.net_pnl for t in ts], [t.risk_reward_ratio for t in ts if t.risk_reward_ratio is not None])
    emo = [t for t in ts if t.motivation in base.EMOTIONAL]
    plan = sum(1 for t in ts if t.plan_adherence == "YES")
    strengths, weaknesses, patterns, focus = [], [], [], []
    if s["winRate"] is not None and D(s["winRate"]) >= 50:
        strengths.append(f"Win rate of {s['winRate']}% across {s['totalTrades']} trades.")
    if plan / len(ts) >= 0.6:
        strengths.append(f"You followed the plan fully on {plan} of {len(ts)} trades.")
    if s["averageWin"] is not None and s["averageLoss"] is not None and abs(D(s["averageWin"])) > abs(D(s["averageLoss"])):
        strengths.append("Average win was larger than the average loss.")
    if not strengths:
        strengths.append("You kept recording every trade, which makes this review possible.")
    if emo:
        enet = sum((t.net_pnl for t in emo), D(0))
        weaknesses.append(f"{len(emo)} trade(s) were driven by FOMO, revenge or recovering losses (net {enet}).")
        focus.append("After two losses in a row, pause before the next entry.")
    if s["losingTrades"] > s["winningTrades"]:
        weaknesses.append(f"More losing trades ({s['losingTrades']}) than winning ones ({s['winningTrades']}).")
    if not weaknesses:
        weaknesses.append("No clear recurring weakness in this period's data.")
    by_cond: dict = {}
    for t in ts:
        by_cond.setdefault(t.market_condition or "n/a", []).append(t.net_pnl)
    best = max(by_cond.items(), key=lambda kv: sum(kv[1], D(0)))
    patterns.append(f"Best market condition: {best[0].title()} (net {sum(best[1], D(0))}).")
    focus.append("Keep risk per trade within your own rule and define the stop before entry.")
    return {"summary": f"{s['totalTrades']} completed {MARKET_NAME[m]} trades: {s['winningTrades']} wins, {s['losingTrades']} losses, net P&L {CUR[m]}{s['netPnl']}.",
            "strengths": strengths, "weaknesses": weaknesses, "patterns": patterns, "focusForNextPeriod": focus, "market": m}


def trade_review_text(t: JournalTrade) -> dict:
    good, bad = [], []
    if t.plan_adherence == "YES":
        good.append("The plan was followed from entry to exit.")
    if t.checklist_setup_confirmed and t.checklist_stop_loss_defined:
        good.append("Setup confirmed and stop-loss defined before entry.")
    if t.exit_reason == "TARGET_HIT":
        good.append("You let the target do the work.")
    if t.motivation in base.EMOTIONAL:
        bad.append(f"Motivation was {t.motivation.replace('_', ' ').lower()}; wait for a clean setup instead.")
    if t.plan_adherence in ("NO", "PARTIALLY"):
        bad.append("The checklist or plan was only partly followed.")
    if t.result == "LOSS" and t.exit_reason == "MANUAL_EXIT":
        bad.append("Exited by hand before the stop; decide in advance when discretion is allowed.")
    return {"summary": f"{t.symbol} {t.direction} closed as a {t.result.lower()} with net P&L {t.net_pnl} (planned R:R {t.risk_reward_ratio}).",
            "whatWentWell": good or ["The trade was documented in full."], "whatToImprove": bad or ["Nothing stands out; keep the same process."],
            "planAdherenceComment": f"Plan adherence: {(t.plan_adherence or 'n/a').lower()}.", "lesson": "A good process matters more than any single outcome."}


def seed_insights(db, user: User, spec: Spec, rng: random.Random, cap: dict | None, n_trade: int, n_chart: int, weekly: bool, monthly: bool, a: date, b: date) -> None:
    done = list(db.scalars(select(JournalTrade).where(JournalTrade.user_id == user.id, JournalTrade.status == "COMPLETED").order_by(JournalTrade.completed_at)))
    for t in rng.sample(done, min(n_trade, len(done))):
        db.add(AIInsight(user_id=user.id, kind="TRADE", journal_trade_id=t.id, content=json.dumps(trade_review_text(t)),
                         created_at=min(t.completed_at + timedelta(hours=rng.randint(1, 40)), NOW)))
    spans = []
    if weekly:
        mon = a - timedelta(days=a.weekday())
        while mon + timedelta(days=6) < min(b, TODAY):
            spans.append(("WEEKLY", mon, mon + timedelta(days=6)))
            mon += timedelta(days=7)
    if monthly:
        first = a.replace(day=1)
        while True:
            nxt = (first + timedelta(days=32)).replace(day=1)
            if nxt - timedelta(days=1) >= min(b, TODAY):
                break
            spans.append(("MONTHLY", first, nxt - timedelta(days=1)))
            first = nxt
    for kind, s0, s1 in spans:
        for m in ("STOCK", "US", "CRYPTO"):
            ts = [t for t in done if t.market == m and s0 <= t.completed_at.date() <= s1]
            if len(ts) < (3 if kind == "WEEKLY" else 5) or (kind == "WEEKLY" and rng.random() > 0.65):
                continue
            db.add(AIInsight(user_id=user.id, kind=kind, period_start=str(s0), period_end=str(s1), content=json.dumps(review_text(ts, m)),
                             created_at=min(rdt(s1 + timedelta(days=1), rng, 4, 8), NOW)))
    if cap and n_chart:
        for day in rand_days(rng, a, b, n_chart):
            m = rng.choices(user_markets(spec), weights=[5, 3, 2])[0]
            sym = rng.choice(base.UNIVERSE[m])[0]
            tf = rng.choice(["1D", "1h", "4h"])
            when = rdt(day, rng)
            closes = [bar["c"] for bar in cap["series"][m][sym] if bar["date"] <= when.date()]
            if len(closes) < 50:
                continue
            snap = indicator_snapshot(closes)
            up = snap["lastClose"] > snap["sma50"]
            facts = {"symbol": sym, "timeframe": tf, "source": "Binance" if m == "CRYPTO" else "Yahoo Finance", "quoteAsOf": when.isoformat(), "quoteIsDelayed": m != "CRYPTO",
                     "indicators": snap, "trend15m": {"trend": "UPTREND" if up else "DOWNTREND", "strength": "MODERATE", "reason": "Rule-based swing analysis (seeded)."},
                     "pattern15m": {"pattern": "NONE", "status": "NONE", "match_quality": 0, "description": "No double top/bottom or head-and-shoulders detected."}, "candles": len(closes)}
            out = {"summary": f"{sym} closed at {snap['lastClose']}, {'above' if up else 'below'} its 50-period average ({snap['sma50']}), with RSI(14) at {snap['rsi14']}.",
                   "observations": [f"20-period average {snap['sma20']}, 50-period average {snap['sma50']}.",
                                    f"Bollinger bands (20): {snap['bollinger20']['lower']} to {snap['bollinger20']['upper']}."],
                   "risks": ["Indicators lag price and can fail in choppy markets.", "Data may be delayed for Indian and US stocks."],
                   "indicatorNotes": [f"RSI(14) of {snap['rsi14']} is {'elevated' if snap['rsi14'] > 65 else 'low' if snap['rsi14'] < 35 else 'in the middle of its range'}."]}
            out.update(facts=facts, market=m)
            db.add(AIInsight(user_id=user.id, kind="CHART", content=json.dumps(out), created_at=when))
            if rng.random() < 0.5:  # also written into the chat, as the app does for chart analyses
                conv = AIConversation(user_id=user.id, title=_make_title(f"Analyse {sym} on the {tf} chart"), market=m, created_at=when, updated_at=when + timedelta(seconds=20))
                db.add(conv)
                db.flush()
                db.add(AIMessage(user_id=user.id, conversation_id=conv.id, role="user", content=f"Analyse {sym} on the {tf} chart", kind="chart", created_at=when))
                db.add(AIMessage(user_id=user.id, conversation_id=conv.id, role="assistant", content=insight_markdown(out, facts), kind="chart", created_at=when + timedelta(seconds=20)))
    db.flush()


def seed_ai_prefs(db, user: User, rng: random.Random, p: float = 0.7) -> None:
    if rng.random() < p:
        db.add(AIPreference(user_id=user.id, model=rng.choice([None, "gemini-3.8-flash", "gemini-3.5-flash-lite"]),
                            reply_length=rng.choice(["concise", "balanced", "balanced", "detailed"]), use_context=rng.random() < 0.85))


# ---------------------------------------------------------------------------------------------------- research reports
COMPANIES = {  # SYNTHETIC illustrative figures, not real financials
    "RELIANCE.NS": ("Reliance Industries Limited", "Energy", "Oil & Gas Refining & Marketing", 1900000, (0.07, 0.05, 0.14, 0.08, 0.09, 0.10, 0.38, 7.1, 24.0, 2.3, 0.004), False),
    "TCS.NS": ("Tata Consultancy Services Limited", "Technology", "Information Technology Services", 1250000, (0.06, 0.08, 0.26, 0.19, 0.51, 0.62, 0.05, 60.0, 29.0, 13.5, 0.016), False),
    "INFY.NS": ("Infosys Limited", "Technology", "Information Technology Services", 640000, (0.05, 0.04, 0.21, 0.16, 0.31, 0.38, 0.09, 45.0, 24.5, 7.4, 0.022), False),
    "HDFCBANK.NS": ("HDFC Bank Limited", "Financial Services", "Banks - Regional", 1400000, (0.14, 0.12, None, 0.22, 0.14, None, None, None, 18.0, 2.6, 0.012), True),
    "ICICIBANK.NS": ("ICICI Bank Limited", "Financial Services", "Banks - Regional", 950000, (0.15, 0.17, None, 0.26, 0.17, None, None, None, 17.0, 3.0, 0.008), True),
    "ITC.NS": ("ITC Limited", "Consumer Defensive", "Tobacco & FMCG", 520000, (0.08, 0.07, 0.36, 0.27, 0.28, 0.37, 0.00, 62.0, 26.0, 7.5, 0.030), False),
    "LT.NS": ("Larsen & Toubro Limited", "Industrials", "Engineering & Construction", 500000, (0.15, 0.16, 0.10, 0.06, 0.15, 0.17, 1.10, 4.0, 33.0, 5.0, 0.009), False),
    "SBIN.NS": ("State Bank of India", "Financial Services", "Banks - Regional", 720000, (0.13, 0.20, None, 0.11, 0.17, None, None, None, 9.5, 1.5, 0.017), True),
}
METRICS = ["revenue_growth", "net_income_growth", "operating_margin", "net_margin", "roe", "roce", "debt_to_equity", "interest_coverage", "pe", "pb", "dividend_yield"]
METRIC_LABEL = dict(zip(METRICS, ["Revenue growth", "Net income growth", "Operating margin", "Net margin", "Return on equity", "Return on capital employed", "Debt to equity",
                                  "Interest coverage", "Price to earnings", "Price to book", "Dividend yield"]))


def fmt_metric(k: str, v) -> str:
    if v is None:
        return f"{METRIC_LABEL[k]}: not meaningful - financial company (ratio not applicable)"
    if k in ("revenue_growth", "net_income_growth", "operating_margin", "net_margin", "roe", "roce", "dividend_yield"):
        return f"{METRIC_LABEL[k]}: {v * 100:.1f}% (FY2026)"
    if k in ("interest_coverage", "pe", "pb"):
        return f"{METRIC_LABEL[k]}: {v:.1f}x (FY2026)"
    return f"{METRIC_LABEL[k]}: {v:.2f} (FY2026)"


def build_report(sym: str, when: datetime, ai: bool) -> dict:
    name, sector, industry, mcap, vals, fin = COMPANIES[sym]
    m = dict(zip(METRICS, vals))
    sec = lambda i, p=None, b=None: {"id": i, "title": SECTION_TITLES[i], "paragraphs": p or [], "bullets": b or []}  # noqa: E731
    strengths = [f"Revenue grew {m['revenue_growth'] * 100:.1f}% (FY2026)."] if m["revenue_growth"] > 0 else []
    if m["net_income_growth"] > 0:
        strengths.append(f"Net income grew {m['net_income_growth'] * 100:.1f}% (FY2026).")
    if m["interest_coverage"] and m["interest_coverage"] >= 3:
        strengths.append(f"Operating profit covers interest {m['interest_coverage']:.1f}x (FY2026).")
    flagged = []
    if m["debt_to_equity"] and m["debt_to_equity"] > 1:
        flagged.append(f"Leverage: debt to equity is {m['debt_to_equity']:.2f}, above 1.0 (FY2026).")
    sections = [
        sec("overview", [f"{name} ({sym}) is listed on NSE in the {sector} sector, {industry} industry.", "SEEDED TEST DATA: the business description and figures in this report are synthetic."],
            [f"Market capitalisation: INR {mcap:,} crore (illustrative)."]),
        sec("financial_performance", ["Based on the FY2026 annual statements (synthetic). Growth rates compare with the previous fiscal year."],
            [fmt_metric(k, m[k]) for k in METRICS[:8]]),
        sec("valuation", ["Valuation ratios combine the market price with the latest annual statements. A low or high multiple is not by itself a sign of cheapness or expensiveness.",
                          "No peers were selected, so no peer comparison is included."], [fmt_metric(k, m[k]) for k in METRICS[8:]]),
        sec("strengths", [] if strengths else ["No clear strengths could be evidenced from the data that was available."], strengths),
        sec("investigate", [DISCLAIMER], flagged + ["6 items could not be assessed with this data (for example promoter pledging, auditor remarks, legal and regulatory disclosures). Missing information is not evidence of safety."]),
        sec("governance", ["Board composition, promoter holding, pledged shares, related-party transactions and auditor remarks were not retrieved. Check the corporate-governance report and shareholding filings on NSE/BSE."], []),
        sec("checklist", ["Questions to research before making your own, independent decision:"],
            ["Is revenue growth driven by volume, price, acquisitions or one-offs?", "Is profit supported by operating cash flow over several years?", "Why has debt changed, and when does it fall due?",
             "How does valuation compare with similar companies and with the company's own history?", "What are the promoter holding and pledged-share trends?",
             "Did the auditor raise any qualification or emphasis of matter?"]),
        sec("sources", ["This report is a research aid, not investment advice, and makes no forecast of future prices or returns."],
            ["SEEDED TEST DATA - synthetic figures, not provider data.", "Ratios were calculated in Python; they are not audited figures."] + FILINGS_LIMITATIONS),
    ]
    note = ("Narrative sections were written by an AI model from the verified figures. The checklist and sources sections are generated by software. Verify important points against filings."
            if ai else None)
    return {"symbol": sym, "name": name, "mode": "ai" if ai else "deterministic", "content": {"sections": sections, "ai_note": note},
            "generated_at": when.replace(microsecond=0).isoformat(), "retrieved": (when - timedelta(seconds=3)).replace(microsecond=0).isoformat()}


def seed_reports(db, user: User, rng: random.Random, a: date, b: date, n: int) -> None:
    syms = rng.sample(list(COMPANIES), min(n, len(COMPANIES)))
    for sym, day in zip(syms, rand_days(rng, a, b, len(syms))):
        r = build_report(sym, rdt(day, rng), ai=rng.random() < 0.35)
        db.add(ResearchReport(user_id=user.id, symbol=sym, company_name=r["name"], title=f"{r['name']} - research report", mode=r["mode"],
                              content_json=json.dumps(r["content"]), generated_at=r["generated_at"], data_retrieved_at=r["retrieved"]))


# ---------------------------------------------------------------------------------------------------- sessions / logins / resets
def seed_sessions(db, user: User, spec: Spec, rng: random.Random, first: datetime, last_active: datetime, every: tuple[int, int], disabled_at: datetime | None,
                  ev: list | None = None, admin_login: bool = False) -> None:
    ua_main = rng.choice(UAS)
    t, logins = first + timedelta(hours=rng.randint(0, 6)), []
    while t < last_active:
        logins.append(t)
        t += timedelta(days=rng.randint(*every), hours=rng.randint(-3, 5))
    logins.append(min(last_active, NOW - timedelta(minutes=rng.randint(10, 600))))
    logins = sorted({min(x, NOW) for x in logins})
    for i, lt in enumerate(logins):
        exp = lt + timedelta(days=settings.SESSION_DAYS)
        if admin_login and ev is not None:
            ev.append((lt, "admin.login", None, "google" if rng.random() < 0.15 else "email+password"))
        recent = i >= len(logins) - 2
        if disabled_at is None and (recent and exp > NOW or exp <= NOW and rng.random() < 0.25):
            db.add(DbSession(id=token_digest(secrets.token_urlsafe(32)), user_id=user.id, created_at=lt, expires_at=exp,
                             user_agent=ua_main if rng.random() < 0.7 else rng.choice(UAS)))
    user.last_login_at = logins[-1]


def seed_resets(db, user: User, when: datetime, rng: random.Random) -> None:
    db.add(PasswordResetOtp(user_id=user.id, code_hash=secrets.token_hex(32), expires_at=when + timedelta(minutes=30), attempts=rng.randint(0, 1), used_at=when + timedelta(minutes=4)))
    db.add(PasswordResetToken(user_id=user.id, token_hash=secrets.token_hex(32), expires_at=when + timedelta(minutes=30), used_at=None if rng.random() < 0.5 else when + timedelta(minutes=9)))


# ---------------------------------------------------------------------------------------------------- admin-only content
NOTICES = [  # (days ago, title, message, category, audience)
    (118, "Welcome to TradeLens", "Your paper-trading, journal and analytics workspace is ready. Everything uses virtual money.", "general", "all"),
    (105, "New: journal analytics", "Win rate, profit factor, drawdown and behavioural analysis are now available under Analytics.", "update", "all"),
    (92, "Scheduled maintenance Sunday", "TradeLens will be unavailable on Sunday 02:00-03:00 IST while we upgrade the database.", "maintenance", "all"),
    (80, "Security tip: review your sessions", "Open Account > Sessions and sign out devices you no longer use.", "security", "all"),
    (70, "AI chat model picker", "You can now choose the free Gemini model used by the AI assistant in the chat settings.", "update", "all"),
    (58, "US stocks added", "US stocks and ETFs now have their own USD wallet and journal market.", "update", "all"),
    (47, "About your price alert e-mails", "Price alerts can e-mail you when triggered. Check your spam folder if you do not see them.", "general", "selected"),
    (38, "Maintenance completed", "The Sunday maintenance finished successfully. Thank you for your patience.", "maintenance", "all"),
    (27, "Market holiday reminder", "Indian exchanges are closed on the upcoming holiday; new stock orders will be refused that day.", "trading", "all"),
    (18, "Weekly review reminder", "You have unreviewed trades this week. Open Journal > AI review to reflect on them.", "general", "selected"),
    (9, "Password policy reminder", "Use a unique password of at least 8 characters that mixes letters and numbers.", "security", "all"),
    (3, "Journal CSV export", "You can now export your journal and orders as CSV from their pages.", "update", "all"),
]
ANNOUNCEMENTS = [  # (created ago, title, message, level, published_now, unpublished_ago | None, draft)
    (115, "Welcome to the TradeLens beta", "Thanks for testing! All trading is simulated with virtual money.", "info", False, 100, False),
    (90, "Maintenance this Sunday", "Short downtime Sunday 02:00-03:00 IST.", "warning", False, 88, False),
    (75, "Market data delayed", "Yahoo Finance data is delayed right now; prices may be up to 15 minutes old.", "critical", False, 74, False),
    (60, "US stocks are live", "You can now paper-trade US stocks in a USD wallet.", "info", False, 50, False),
    (40, "Holiday trading schedule", "Draft: list of upcoming exchange holidays.", "info", False, None, True),
    (25, "Crypto stream reconnecting", "Live crypto candles may pause briefly while the Binance relay reconnects.", "warning", False, 23, False),
    (10, "Journal CSV export is here", "Export your journal and paper orders to CSV.", "info", True, None, False),
    (4, "Reminder: virtual money only", "TradeLens is an educational simulator. Nothing here is financial advice.", "warning", True, None, False),
    (2, "Planned downtime in December", "Draft: window for the December database upgrade.", "warning", False, None, True),
]


def seed_admin_content(db, admin: User, users: list[User], specs: list[Spec], rng: random.Random, ev: list) -> None:
    # announcements
    for ago_c, title, msg, level, pub, unpub, draft in ANNOUNCEMENTS:
        created = ago(ago_c, rng)
        a = Announcement(title=title, message=msg, level=level, active=pub, created_by=admin.id, created_at=created, updated_at=ago(unpub, rng) if unpub else None)
        db.add(a)
        db.flush()
        ev.append((created, "announcement.create", None, f"#{a.id} {'draft' if draft else 'published'}: {title}"[:500]))
        if unpub:
            ev.append((a.updated_at, "announcement.unpublish", None, f"#{a.id}"))
        if title == "Crypto stream reconnecting":
            ev.append((created + timedelta(hours=5), "announcement.update", None, f"#{a.id} {title}"))
        if title == "Journal CSV export is here":
            a.updated_at = created + timedelta(hours=2)
            ev.append((a.updated_at, "announcement.update", None, f"#{a.id} {title}"))
    # notifications sent
    for ago_n, title, msg, cat, aud in NOTICES:
        sent = ago(ago_n, rng)
        ids = [u for u, s in zip(users + [admin], specs + [ADMIN_SPEC]) if u.created_at <= sent and (s.disabled_ago is None or ago(s.disabled_ago, random.Random(1)) > sent)]
        if aud == "selected":
            ids = list({*rng.sample(ids, max(3, len(ids) // 2)), admin})
        batch = secrets.token_hex(8)
        read_p = 0.9 if ago_n > 20 else 0.6 if ago_n > 5 else 0.4
        for u in ids:
            read = u.id == admin.id or rng.random() < read_p
            db.add(UserNotification(user_id=u.id, batch_id=batch, title=title, message=msg, category=cat, created_by=admin.id, created_at=sent,
                                    read_at=sent + timedelta(hours=rng.randint(1, 70)) if read and sent + timedelta(hours=2) < NOW else None))
        ev.append((sent, "notification.send", None, f"{title[:60]} -> {'all users' if aud == 'all' else 'selected'} ({len(ids)})"))
    # settings / management events (the secrets themselves are NOT seeded)
    for d, act, det in [(124, "admin.password_change", None), (121, "ai.key_test", "3 of 4 free models working"), (121, "ai.key_save", "gemini-3.8-flash"),
                        (118, "email.config", "both; 30 min; on; password updated"), (118, "email.test", "passed"), (110, "google.test", "failed"), (109, "google.config", "enabled; secret updated"),
                        (109, "google.test", "passed"), (64, "ai.model", "gemini-3.6-flash"), (63, "ai.model", "gemini-3.8-flash"), (63, "ai.key_test", "4 of 4 free models working"),
                        (52, "email.test", "failed"), (52, "email.test", "passed"), (40, "google.config", "enabled; secret unchanged")]:
        ev.append((ago(d, rng), act, None, det))
    by = {s.name: u for u, s in zip(users, specs)}
    for s, u in zip(specs, users):
        if s.admin_created:
            ev.append((u.created_at - timedelta(minutes=2), "user.create", u.id, "role=user"))
        if s.disabled_ago:
            ev.append((ago(s.disabled_ago, rng), "user.disable", u.id, None))
    dv = by["Divya Menon"]
    ev += [(ago(50, rng), "user.disable", dv.id, None), (ago(47, rng), "user.enable", dv.id, None)]
    aa = by["Aarav Sharma"]
    ev += [(ago(100, rng), "user.role", aa.id, "user->admin"), (ago(99, rng), "user.role", aa.id, "admin->user")]
    ev += [(ago(70, rng), "user.reset_password", by["Meera Joshi"].id, None), (ago(33, rng), "user.reset_password", by["Kavya Gowda"].id, None)]
    ev.append((ago(85, rng), "user.delete", 9999, "spam.signup@example.com"))


# ---------------------------------------------------------------------------------------------------- reset / guards
def wipe_admin(db, admin: User) -> None:
    uid = admin.id
    base.wipe(db, uid)
    for M in (WatchlistItem, RecentInstrument, PriceAlert, AIInsight, AIMessage, AIConversation, AIPreference, ResearchReport, UserNotification, DbSession, PasswordResetOtp, PasswordResetToken):
        db.execute(delete(M).where(M.user_id == uid))
    db.execute(delete(Strategy).where(Strategy.user_id == uid))
    db.execute(delete(UserNotification).where(UserNotification.created_by == uid))
    db.execute(delete(Announcement).where(Announcement.created_by == uid))
    db.execute(delete(AdminAuditEvent).where(AdminAuditEvent.admin_id == uid))
    db.flush()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--admin-email", default="suchethdza@gmail.com")
    ap.add_argument("--admin-password", help="only needed when the admin account does not exist yet (otherwise prompted)")
    ap.add_argument("--user-password", default="Test@12345", help="password given to the 20 test users")
    ap.add_argument("--reset", action="store_true", help="delete the 20 test users and the admin's seeded data first")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    init_db()
    admin_email = a.admin_email.strip().lower()
    with SessionLocal() as db:
        journal_service.seed_strategies(db)
        admin = db.scalar(select(User).where(User.email == admin_email))
        existing = list(db.scalars(select(User).where(User.email.in_([email_of(s.name) for s in SPECS]))))
        has_admin_data = bool(admin and (db.scalar(select(func.count()).select_from(Fill).where(Fill.user_id == admin.id)) or db.scalar(select(func.count()).select_from(AIConversation).where(AIConversation.user_id == admin.id))))
        if existing or has_admin_data:
            if not a.reset:
                sys.exit("Test users or admin data already exist. Re-run with --reset to delete and re-create them.")
            if not a.yes and input(f"--reset deletes the 20 test users and all seeded data of {admin_email}. Type 'yes': ").strip().lower() != "yes":
                sys.exit("Aborted.")
            for u in existing:
                db.delete(u)
            if admin:
                wipe_admin(db, admin)
            db.commit()
        pw = a.user_password
        if len(pw) < 8 or pw.isdigit() or pw.isalpha():
            sys.exit("--user-password must be 8+ characters mixing letters and numbers/symbols.")
        pw_hash = hash_password(pw)
        rng = random.Random(2026)
        if not admin:
            apw = a.admin_password or getpass.getpass(f"Password for the NEW admin {admin_email}: ")
            if len(apw) < 8 or apw.isdigit() or apw.isalpha():
                sys.exit("Admin password must be 8+ characters mixing letters and numbers/symbols.")
            admin = User(email=admin_email, full_name=ADMIN_SPEC.name, password_hash=hash_password(apw), role="admin", must_change_password=False)
            admin.profile = UserProfile()
            db.add(admin)
        admin.role, admin.is_active = "admin", True
        admin.created_at = ago(ADMIN_JOINED, rng)
        p = admin.profile or UserProfile()
        admin.profile = p
        p.onboarding_completed, p.onboarding_skipped, p.primary_market, p.experience_level, p.default_timeframe = True, False, "STOCK", "ADVANCED", "1D"
        p.risk_per_trade_pct = D("1")
        db.flush()
        ensure_accounts(db, admin.id)
        for acc in db.scalars(select(TradingAccount).where(TradingAccount.user_id == admin.id)):
            acc.created_at = admin.created_at
        ev: list = []

        # --- 20 ordinary users
        users: list[User] = []
        for i, s in enumerate(SPECS):
            u = make_user(db, s, pw_hash, random.Random(100 + i))
            users.append(u)
            r = random.Random(300 + i)
            f = SCALE[s.level]
            cap = seed_trading(db, u, s, i, ev)
            last_active = (datetime.combine(TODAY - timedelta(days=s.quiet), time(12), tzinfo=timezone.utc) if s.level != "none" else NOW - timedelta(days=r.randint(0, s.joined)))
            last_active = min(max(last_active, u.created_at + timedelta(hours=2)), NOW)
            a0, b0 = u.created_at.date() + timedelta(days=1), max(u.created_at.date() + timedelta(days=1), last_active.date())
            if s.level != "none":
                seed_watch(db, u, s, r, a0, b0, f)
                seed_ai_prefs(db, u, r)
                if cap:
                    seed_alerts(db, u, s, r, cap, max(2, round(10 * f)))
                    seed_chats(db, u, s, r, a0, b0, max(1, round(10 * f)), cap)
                    seed_insights(db, u, s, r, cap, n_trade=round(6 * f), n_chart=round(3 * f), weekly=False, monthly=s.level == "heavy" and s.joined > 60, a=a0, b=b0)
                    if s.level in ("heavy", "medium") and r.random() < 0.7:
                        seed_reports(db, u, r, a0, b0, 1 if s.level == "medium" else 3)
            elif s.onboarded:
                seed_watch(db, u, s, r, a0, b0, 0.4)
            dis = ago(s.disabled_ago, random.Random(1)) if s.disabled_ago else None
            seed_sessions(db, u, s, r, u.created_at, dis or last_active, (2, 7) if s.level != "light" else (4, 12), dis)
            if dis:
                u.is_active = False
            if s.admin_created or s.name in ("Meera Joshi", "Kavya Gowda"):
                seed_resets(db, u, u.created_at + timedelta(days=r.randint(2, 20)), r)
            db.commit()

        # --- the admin: 4 months of everything
        start = TODAY - timedelta(days=ADMIN_DAYS)
        end = TODAY - timedelta(days=1)
        cap = {}
        base.seed_user(db, admin, (end - start).days, seed=24, end=end, capture=cap)
        r = random.Random(77)
        for t in db.scalars(select(JournalTrade).where(JournalTrade.user_id == admin.id, JournalTrade.status.in_(["ACTIVE", "PLANNED"]))):
            t.created_at = rdt(end, r)
            t.updated_at = t.created_at
            if t.status == "ACTIVE":
                t.activated_at = t.created_at + timedelta(minutes=30)
        for o in db.scalars(select(Order).where(Order.user_id == admin.id, Order.status == "FILLED", Order.trigger.is_(None)).order_by(Order.id)):
            if r.random() < 0.2:
                o.order_type, o.limit_price = "LIMIT", o.executed_price
        extra_orders(db, admin, ADMIN_SPEC, r, cap, end)
        # custom strategies in use
        gap = Strategy(user_id=admin.id, name="Gap & Go", description="Trade continuation of a gap-up with volume in the first hour.")
        vwap = Strategy(user_id=admin.id, name="VWAP Reclaim", description="Buy the reclaim of VWAP after a flush, stop under the low of the day.")
        db.add_all([gap, vwap])
        db.flush()
        names = {s.id: s.name for s in db.scalars(select(Strategy).where(Strategy.user_id.is_(None)))}
        for t in db.scalars(select(JournalTrade).where(JournalTrade.user_id == admin.id, JournalTrade.status == "COMPLETED").order_by(JournalTrade.id)):
            if names.get(t.strategy_id) == "Breakout" and r.random() < 0.35:
                t.strategy_id = gap.id
            elif names.get(t.strategy_id) == "Pullback / Retest" and r.random() < 0.35:
                t.strategy_id = vwap.id
        a1, b1 = admin.created_at.date() + timedelta(days=1), TODAY
        seed_watch(db, admin, ADMIN_SPEC, r, a1, b1, 1.6)
        seed_alerts(db, admin, ADMIN_SPEC, r, cap, 36, ev_ok=0.85)
        seed_ai_prefs(db, admin, r, p=1.0)
        seed_chats(db, admin, ADMIN_SPEC, r, a1, b1, 48, cap)
        seed_insights(db, admin, ADMIN_SPEC, r, cap, n_trade=28, n_chart=14, weekly=True, monthly=True, a=start, b=end)
        seed_reports(db, admin, r, a1, b1, 8)
        seed_sessions(db, admin, ADMIN_SPEC, r, admin.created_at, NOW, (1, 3), None, ev, admin_login=True)
        seed_admin_content(db, admin, users, SPECS, r, ev)
        for e_t, act, tgt, det in sorted(ev, key=lambda x: x[0]):
            ev_row = AdminAuditEvent(admin_id=admin.id, action=act, target_user_id=tgt, detail=det, created_at=min(e_t, NOW))
            db.add(ev_row)
            db.flush()
        db.commit()
        report(db, admin, a.admin_email, pw)


def report(db, admin: User, email: str, pw: str) -> None:
    c = lambda M, *w: db.scalar(select(func.count()).select_from(M).where(*w)) or 0  # noqa: E731
    print(f"\nSeeded {ADMIN_DAYS} days ({TODAY - timedelta(days=ADMIN_DAYS)} -> {TODAY}) for admin {email} and 20 test users (password for them: {pw})\n")
    print(f"  Platform : {c(User)} users ({c(User, User.is_active.is_(True))} active) | orders {c(Order)} | journal trades {c(JournalTrade)} | active sessions {c(DbSession, DbSession.expires_at > NOW)}")
    print(f"  Admin    : orders {c(Order, Order.user_id == admin.id)} (filled {c(Order, Order.user_id == admin.id, Order.status == 'FILLED')}, pending {c(Order, Order.user_id == admin.id, Order.status == 'PENDING')}) | "
          f"journal {c(JournalTrade, JournalTrade.user_id == admin.id)} | alerts {c(PriceAlert, PriceAlert.user_id == admin.id)} | watchlist {c(WatchlistItem, WatchlistItem.user_id == admin.id)}")
    print(f"             AI chats {c(AIConversation, AIConversation.user_id == admin.id)} | insights {c(AIInsight, AIInsight.user_id == admin.id)} | reports {c(ResearchReport, ResearchReport.user_id == admin.id)} | "
          f"notifications {c(UserNotification, UserNotification.user_id == admin.id)}")
    print(f"  Admin log: {c(AdminAuditEvent)} events | announcements {c(Announcement)} | notification batches {db.scalar(select(func.count(func.distinct(UserNotification.batch_id))))}")
    ja = analytics_service.journal_analytics(db, admin.id)["overview"]
    print(f"  Admin journal analytics: {ja['totalTrades']} trades, win rate {ja['winRate']}%, net P&L {ja['netPnl']}, profit factor {ja['profitFactor']}")
    print("\nPrices are synthetic test data. The admin keeps the password it already had (or the one you passed).")


if __name__ == "__main__":
    main()
