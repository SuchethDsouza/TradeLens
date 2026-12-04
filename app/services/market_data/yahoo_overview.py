# Ported unchanged from PaperTrade (app/overview.py). Best-effort yfinance "overview" sections.
"""Data for the Trade screen's stock "overview" (analyst view, financials,
shareholding, news ...).

Everything here is best-effort: Yahoo Finance returns different fields for
different tickers (Indian small caps often have no analysts, no news, etc.),
so each section is built independently and becomes ``None`` / empty when
the data isn't there instead of failing the whole response.

This module deliberately imports neither pandas, yfinance nor FastAPI. It
only uses the small duck-typed surface of a yfinance Ticker / DataFrame
(``.loc``, ``.index``, ``.columns``, ``.iloc``, ``.items()``), which keeps it
easy to unit-test with plain Python stand-ins.
"""
import math
import re
from datetime import datetime, timezone


# ------------------------------------------------------------------ helpers
def _num(v):
    """float(v), or None for None / NaN / inf / non-numeric."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _first(info, *keys):
    for k in keys:
        v = _num(info.get(k))
        if v is not None:
            return v
    return None


def _safe(fn, default=None):
    try:
        v = fn()
        return default if v is None else v
    except Exception:
        return default


def _round(v, nd=2):
    return None if v is None else round(v, nd)


def _frame_row(df, labels):
    """{column: value} for the first row label present in a yfinance
    financial-statement frame (rows = line items, columns = period dates)."""
    if df is None or getattr(df, "empty", True):
        return {}
    for label in labels:
        try:
            present = label in df.index
        except Exception:
            present = False
        if not present:
            continue
        out = {}
        for col, v in df.loc[label].items():
            n = _num(v)
            if n is not None:
                out[col] = n
        if out:
            return out
    return {}


def _label(col, quarterly):
    try:
        return col.strftime("%b %y") if quarterly else "FY" + col.strftime("%y")
    except Exception:
        return str(col)


def _div(a, b, scale=1.0):
    if a is None or b in (None, 0):
        return None
    return a / b * scale


# ----------------------------------------------------------------- sections
def _company(info):
    summary = (info.get("longBusinessSummary") or "").strip()
    place = ", ".join(p for p in (info.get("city"), info.get("state"), info.get("country")) if p)
    return {
        "name": info.get("longName") or info.get("shortName"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "headquarters": place or None,
        "website": info.get("website") if str(info.get("website") or "").startswith("http") else None,
        "employees": _num(info.get("fullTimeEmployees")),
        "exchange": info.get("fullExchangeName") or info.get("exchange"),
        "summary": summary[:1500] or None,
    }


def _stats(info, price, hi52, lo52, day_high, day_low):
    yld = _first(info, "trailingAnnualDividendYield")  # fraction, e.g. 0.012
    if yld is None:
        rate = _first(info, "dividendRate", "trailingAnnualDividendRate")
        yld = _div(rate, price)
    return {
        "price": _round(price),
        "marketCap": _first(info, "marketCap"),
        "peRatio": _round(_first(info, "trailingPE")),
        "forwardPE": _round(_first(info, "forwardPE")),
        "priceToBook": _round(_first(info, "priceToBook")),
        "priceToSales": _round(_first(info, "priceToSalesTrailing12Months")),
        "pegRatio": _round(_first(info, "trailingPegRatio", "pegRatio")),
        "evToEbitda": _round(_first(info, "enterpriseToEbitda")),
        "beta": _round(_first(info, "beta")),
        "eps": _round(_first(info, "trailingEps")),
        "bookValue": _round(_first(info, "bookValue")),
        "dividendYield": _round(yld, 4),
        "dividendRate": _round(_first(info, "dividendRate", "trailingAnnualDividendRate")),
        "profitMargin": _round(_div(_first(info, "profitMargins"), 1, 100)),
        "debtToEquity": _round(_first(info, "debtToEquity")),
        "fiftyTwoWeekHigh": _round(hi52),
        "fiftyTwoWeekLow": _round(lo52),
        "dayHigh": _round(day_high),
        "dayLow": _round(day_low),
    }


def _returns(closes):
    """Percent change over ~1M / 3M / 6M / 1Y of trading days."""
    out = {}
    if len(closes) < 2:
        return out
    last = closes[-1]
    for key, n in (("1M", 21), ("3M", 63), ("6M", 126), ("1Y", 252)):
        # Need a bar roughly n days back; a ticker with a shorter history
        # simply doesn't get that horizon rather than a misleading number.
        if len(closes) > n and closes[-1 - n]:
            out[key] = _round((last / closes[-1 - n] - 1) * 100)
    return out


def _analyst(t, info, price):
    counts = None
    rs = _safe(lambda: t.recommendations_summary)
    if rs is not None and not getattr(rs, "empty", True):
        row = _safe(lambda: rs.iloc[0])
        if row is not None:
            counts = {}
            for k in ("strongBuy", "buy", "hold", "sell", "strongSell"):
                v = _safe(lambda k=k: row[k])
                counts[k] = int(_num(v) or 0)
            if sum(counts.values()) == 0:
                counts = None

    tgt = {
        "low": _first(info, "targetLowPrice"),
        "mean": _first(info, "targetMeanPrice"),
        "median": _first(info, "targetMedianPrice"),
        "high": _first(info, "targetHighPrice"),
    }
    n = _first(info, "numberOfAnalystOpinions")
    if counts is None and all(v is None for v in tgt.values()):
        return None
    if counts is not None and n is None:
        n = sum(counts.values())
    return {
        "count": int(n) if n else None,
        "recommendation": info.get("recommendationKey"),
        "counts": counts,
        "target": {k: _round(v) for k, v in tgt.items()},
        "upsidePercent": _round(_div(tgt["mean"], price, 100) - 100) if tgt["mean"] and price else None,
    }


def _holders(info):
    ins = _first(info, "heldPercentInsiders")
    inst = _first(info, "heldPercentInstitutions")
    if ins is None and inst is None:
        return None
    ins_p = (ins or 0) * 100
    inst_p = (inst or 0) * 100
    return {
        "insiders": _round(ins_p),
        "institutions": _round(inst_p),
        # Whatever isn't held by insiders or institutions (mostly retail).
        "public": _round(max(0.0, 100 - ins_p - inst_p)),
    }


def _financials(t):
    out = {"quarterly": None, "annual": None}

    # ---- quarterly: revenue + net profit
    qi = _safe(lambda: t.quarterly_income_stmt)
    q_rev = _frame_row(qi, ["Total Revenue", "Operating Revenue"])
    q_ni = _frame_row(qi, ["Net Income", "Net Income Common Stockholders"])
    q_cols = sorted(set(q_rev) | set(q_ni))[-5:]
    if q_cols:
        out["quarterly"] = {
            "periods": [_label(c, True) for c in q_cols],
            "revenue": [q_rev.get(c) for c in q_cols],
            "netIncome": [q_ni.get(c) for c in q_cols],
        }

    # ---- annual: P&L, balance sheet, cash flow and the ratios built from them
    inc = _safe(lambda: t.income_stmt)
    bs = _safe(lambda: t.balance_sheet)
    cf = _safe(lambda: t.cashflow)
    rows = {
        "revenue": _frame_row(inc, ["Total Revenue", "Operating Revenue"]),
        "netIncome": _frame_row(inc, ["Net Income", "Net Income Common Stockholders"]),
        "eps": _frame_row(inc, ["Diluted EPS", "Basic EPS"]),
        "totalAssets": _frame_row(bs, ["Total Assets"]),
        "totalLiabilities": _frame_row(bs, ["Total Liabilities Net Minority Interest", "Total Liabilities"]),
        "equity": _frame_row(bs, ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"]),
        "shares": _frame_row(bs, ["Ordinary Shares Number", "Share Issued"]),
        "operatingCF": _frame_row(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
        "investingCF": _frame_row(cf, ["Investing Cash Flow", "Cash Flow From Continuing Investing Activities"]),
        "financingCF": _frame_row(cf, ["Financing Cash Flow", "Cash Flow From Continuing Financing Activities"]),
        "freeCF": _frame_row(cf, ["Free Cash Flow"]),
    }
    cols = sorted(set().union(*[set(r) for r in rows.values()]))[-5:]
    if cols:
        g = lambda name, c: rows[name].get(c)
        out["annual"] = {
            "periods": [_label(c, False) for c in cols],
            "revenue": [g("revenue", c) for c in cols],
            "netIncome": [g("netIncome", c) for c in cols],
            "eps": [g("eps", c) for c in cols],
            "totalAssets": [g("totalAssets", c) for c in cols],
            "totalLiabilities": [g("totalLiabilities", c) for c in cols],
            "equity": [g("equity", c) for c in cols],
            "operatingCF": [g("operatingCF", c) for c in cols],
            "investingCF": [g("investingCF", c) for c in cols],
            "financingCF": [g("financingCF", c) for c in cols],
            "freeCF": [g("freeCF", c) for c in cols],
            "roe": [_round(_div(g("netIncome", c), g("equity", c), 100)) for c in cols],
            "roa": [_round(_div(g("netIncome", c), g("totalAssets", c), 100)) for c in cols],
            "bvps": [_round(_div(g("equity", c), g("shares", c))) for c in cols],
        }
    return out if (out["quarterly"] or out["annual"]) else None


def _dividends(t):
    s = _safe(lambda: t.dividends)
    if s is None or getattr(s, "empty", True):
        return []
    out = []
    for when, amount in list(s.items())[-6:]:
        a = _num(amount)
        if a is None:
            continue
        try:
            d = when.strftime("%Y-%m-%d")
        except Exception:
            d = str(when)[:10]
        out.append({"date": d, "amount": round(a, 4)})
    return out[::-1]  # newest first


def _clean_text(s, limit):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + "…"


def _news(t):
    items = _safe(lambda: t.news, []) or []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        c = it.get("content") if isinstance(it.get("content"), dict) else None
        if c:  # newer yfinance shape
            title = c.get("title")
            summary = c.get("summary") or c.get("description")
            provider = (c.get("provider") or {}).get("displayName")
            link = (c.get("canonicalUrl") or c.get("clickThroughUrl") or {}).get("url")
            when = c.get("pubDate")
        else:  # older shape
            title = it.get("title")
            summary = it.get("summary")
            provider = it.get("publisher")
            link = it.get("link")
            ts = _num(it.get("providerPublishTime"))
            when = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None
        if not title:
            continue
        out.append({
            "title": _clean_text(title, 140),
            "summary": _clean_text(summary, 220) or None,
            "publisher": provider,
            "url": link if isinstance(link, str) and link.startswith(("http://", "https://")) else None,
            "time": when,
        })
        if len(out) >= 8:
            break
    return out


# -------------------------------------------------------------------- entry
def build_overview(symbol, t, info, closes, highs, lows, currency):
    """Assemble the payload. ``t`` is a yfinance Ticker, ``info`` its .info
    dict, and closes/highs/lows are ~1 year of daily values (oldest first)."""
    info = info or {}
    closes = [c for c in (_num(x) for x in closes) if c is not None]
    highs = [h for h in (_num(x) for x in highs) if h is not None]
    lows = [l for l in (_num(x) for x in lows) if l is not None]

    price = closes[-1] if closes else _first(info, "currentPrice", "regularMarketPrice")
    hi52 = _first(info, "fiftyTwoWeekHigh") or (max(highs) if highs else None)
    lo52 = _first(info, "fiftyTwoWeekLow") or (min(lows) if lows else None)
    day_high = highs[-1] if highs else None
    day_low = lows[-1] if lows else None

    return {
        "symbol": symbol,
        "currency": currency,
        "company": _company(info),
        "stats": _stats(info, price, hi52, lo52, day_high, day_low),
        "returns": _returns(closes),
        "analyst": _safe(lambda: _analyst(t, info, price)),
        "holders": _holders(info),
        "financials": _safe(lambda: _financials(t)),
        "dividends": _dividends(t),
        "news": _news(t),
    }
