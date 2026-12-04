"""Company search, symbol resolution, overview, background and peer snapshots.

Also hosts ``load_bundle`` - the single place that gathers provider data and runs the
ratio engine - so every endpoint (ratios, risks, report, peers) works from identical numbers.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, Dict, List, Optional

from ...config import settings
from .errors import AppError, InvalidInputError, SymbolNotFoundError
from .utils.history import first_date, performance
from .utils.symbols import exchange_for, split_symbol, validate_symbol
from .utils.time_utils import utc_now
from . import symbol_catalogue as cat
from .financial_analysis import compute_ratios, is_financial_company, latest_period, val
from .market_data import MarketDataService

PRICE_LABEL = ("Latest available price - delayed or end-of-day data from the provider. "
               "This is not a live quote.")


def combine_meta(*metas: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    metas = [m for m in metas if m]
    if not metas:
        return {"source": "none", "retrieved_at": utc_now().replace(microsecond=0).isoformat(),
                "cache_status": "fresh", "age_seconds": 0, "notice": None}
    statuses = [m["cache_status"] for m in metas]
    status = "stale_cache" if "stale_cache" in statuses else ("cached" if "cached" in statuses else "fresh")
    notices = [m["notice"] for m in metas if m.get("notice")]
    oldest = min(metas, key=lambda m: m["retrieved_at"])
    return {"source": metas[0]["source"], "retrieved_at": oldest["retrieved_at"], "cache_status": status,
            "age_seconds": max(m["age_seconds"] for m in metas), "notice": notices[0] if notices else None}


async def load_bundle(market: MarketDataService, symbol: str, period: str = "annual") -> Dict[str, Any]:
    """Info + statements (+ annual statements + dividends) and the computed ratios."""
    need_annual = period != "annual"
    coros = [market.get_info(symbol), market.get_statements(symbol, period), market.get_dividends(symbol)]
    if need_annual:
        coros.append(market.get_statements(symbol, "annual"))
    results = await asyncio.gather(*coros, return_exceptions=True)
    info_r, stm_r, div_r = results[0], results[1], results[2]
    for r in (info_r, stm_r):
        if isinstance(r, BaseException):
            raise r
    annual_r = results[3] if need_annual else stm_r
    if isinstance(annual_r, BaseException):
        raise annual_r
    dividends = None if isinstance(div_r, BaseException) else div_r["data"]["dividends"]
    info, stmts, annual = info_r["data"], stm_r["data"], annual_r["data"]
    ratios = compute_ratios(stmts, annual, info, dividends, period, utc_now().date().isoformat())
    metas = [info_r["meta"], stm_r["meta"], annual_r["meta"]] + ([] if isinstance(div_r, BaseException) else [div_r["meta"]])
    meta = combine_meta(*metas)
    if isinstance(div_r, BaseException) and not meta["notice"]:
        meta["notice"] = "Dividend history could not be retrieved; dividend yield is unavailable."
    return {"symbol": symbol, "info": info, "stmts": stmts, "annual": annual, "dividends": dividends,
            "ratios": ratios, "meta": meta, "period": period}


class CompanyService:
    def __init__(self, market: MarketDataService):
        self.market = market

    # ----------------------------------------------------------------- search
    async def search(self, query: str) -> Dict[str, Any]:
        q = (query or "").strip()
        if not q:
            raise InvalidInputError("Enter a company name or ticker to search.")
        if len(q) > 60:
            raise InvalidInputError("Search text is too long (60 characters maximum).")
        ql = q.lower()
        scored: List[tuple] = []
        for row in cat.CATALOGUE:
            code, name = row["code"].lower(), row["name"].lower()
            if ql == code:
                score = 0
            elif code.startswith(ql):
                score = 1
            elif name.startswith(ql):
                score = 2
            elif ql in name or ql in code:
                score = 3
            else:
                continue
            scored.append((score, row))
        scored.sort(key=lambda t: (t[0], t[1]["name"]))
        results = [{"symbol": r["symbol"], "code": r["code"], "name": r["name"], "exchange": r["exchange"],
                    "sector": r["sector"], "source": "Built-in NSE catalogue"} for _, r in scored]
        notice = None
        if len(q) >= 2 and len(results) < 8:
            try:
                live = (await self.market.search(q))["data"]
                seen = {r["symbol"] for r in results}
                for item in live:
                    if item["symbol"] not in seen:
                        code, _ = split_symbol(item["symbol"])
                        results.append({"symbol": item["symbol"], "code": code, "name": item["name"],
                                        "exchange": item.get("exchange"), "sector": item.get("sector"),
                                        "source": "Yahoo Finance search"})
                        seen.add(item["symbol"])
            except AppError:
                notice = "Live Yahoo Finance search was unavailable; showing built-in catalogue matches only."
        return {"query": q, "results": results[:15], "coverage": cat.COVERAGE_NOTE, "provider_notice": notice}

    # --------------------------------------------------------------- resolve
    async def resolve_symbol(self, raw: str) -> str:
        symbol = validate_symbol(raw)
        code, suffix = split_symbol(symbol)
        if suffix:
            return symbol
        entry = cat.by_code(code)
        if entry:
            return entry["symbol"]
        for candidate in (f"{code}.NS", f"{code}.BO"):
            try:
                await self.market.get_info(candidate)
                return candidate
            except SymbolNotFoundError:
                continue
        raise SymbolNotFoundError(
            f"No NSE/BSE company found for '{symbol}'. Try the full Yahoo symbol (for example RELIANCE.NS or 500325.BO) "
            "or search by company name."
        )

    # -------------------------------------------------------------- overview
    async def overview(self, symbol: str) -> Dict[str, Any]:
        info_r = await self.market.get_info(symbol)
        info = info_r["data"]
        if not info.get("name"):  # lightweight provider fallback has no profile; use our own catalogue name
            entry = cat.by_symbol(symbol)
            if entry:
                info = {**info, "name": entry["name"]}
        metas = [info_r["meta"]]
        bars: List[Dict[str, Any]] = []
        notes_missing: List[str] = []
        hist_r, div_r = await asyncio.gather(self.market.get_history(symbol), self.market.get_dividends(symbol),
                                              return_exceptions=True)
        if isinstance(hist_r, BaseException):
            notes_missing.append("price history")
        else:
            bars, _ = hist_r["data"], metas.append(hist_r["meta"])
        trailing = last_div = None
        if isinstance(div_r, BaseException):
            notes_missing.append("dividend history")
        else:
            metas.append(div_r["meta"])
            divs = div_r["data"]["dividends"]
            if divs:
                last_div = divs[-1]["date"]
                year_ago = (utc_now().date() - timedelta(days=365)).isoformat()
                trailing = sum(d["amount"] for d in divs if d["date"] > year_ago)
            else:
                trailing = 0.0
        price, prev = info.get("price"), info.get("previous_close")
        if price is None and bars:
            price = bars[-1]["close"]
        day_change = ((price - prev) / prev * 100) if price is not None and prev not in (None, 0) else None
        fields = ["name", "sector", "industry", "summary", "website", "price", "previous_close", "market_cap",
                  "fifty_two_week_high", "fifty_two_week_low", "volume", "currency"]
        missing = [f for f in fields if (price if f == "price" else info.get(f)) is None] + notes_missing
        meta = combine_meta(*metas)
        return {
            "symbol": symbol, "name": info.get("name"), "exchange": info.get("exchange") or exchange_for(symbol),
            "sector": info.get("sector"), "industry": info.get("industry"), "summary": info.get("summary"),
            "website": info.get("website"), "country": info.get("country"), "currency": info.get("currency"),
            "financial_currency": info.get("financial_currency"), "price": price, "previous_close": prev,
            "day_change_pct": day_change, "price_label": PRICE_LABEL,
            "last_bar_date": bars[-1]["time"] if bars else None, "market_cap": info.get("market_cap"),
            "fifty_two_week_high": info.get("fifty_two_week_high"), "fifty_two_week_low": info.get("fifty_two_week_low"),
            "volume": info.get("volume"), "average_volume": info.get("average_volume"),
            "dividend_rate": info.get("dividend_rate"), "trailing_12m_dividends": trailing,
            "last_dividend_date": last_div,
            "is_financial_company": is_financial_company(info.get("sector"), info.get("industry")),
            "performance": performance(bars) if bars else [], "missing_fields": missing, "meta": meta,
        }

    # ------------------------------------------------------------ background
    async def background(self, symbol: str) -> Dict[str, Any]:
        r = await self.market.get_info(symbol)
        info = r["data"]
        officers = [{"name": o["name"], "title": o.get("title"), "age": o.get("age")} for o in info.get("officers", [])]
        ownership = {
            "insiders_percent": info.get("insiders_percent"),
            "institutions_percent": info.get("institutions_percent"),
            "note": ("Percentages are aggregate figures from Yahoo Finance. 'Insiders' is not the same as promoter "
                     "holding under Indian disclosure rules, and pledged shares are not included."),
        }
        where = "NSE/BSE shareholding-pattern filings"
        not_retrieved = [
            {"item": "Business segments and geographic breakdown", "where_to_look": "Segment note in the annual report"},
            {"item": "Board composition and committees", "where_to_look": "Corporate governance report in the annual report"},
            {"item": "Promoter holding and pledged shares", "where_to_look": where},
            {"item": "Institutional ownership history (FII/DII/mutual funds)", "where_to_look": where},
            {"item": "Related-party transactions", "where_to_look": "Related-party notes in the annual report / exchange filings"},
            {"item": "Auditor qualifications or resignations", "where_to_look": "Auditor's report; exchange announcements"},
            {"item": "Material regulatory or legal disclosures", "where_to_look": "Exchange announcements; SEBI orders"},
        ]
        return {"symbol": symbol,
                "business": {"name": info.get("name"), "summary": info.get("summary"), "sector": info.get("sector"),
                             "industry": info.get("industry"), "website": info.get("website"),
                             "country": info.get("country"), "employees": info.get("employees")},
                "management": officers, "ownership": ownership, "not_retrieved": not_retrieved, "meta": r["meta"]}

    # ----------------------------------------------------------------- peers
    async def peers(self, symbol: str, peer_symbols: List[str]) -> Dict[str, Any]:
        peer_symbols = [s for s in dict.fromkeys(peer_symbols) if s != symbol][: settings.RESEARCH_MAX_PEERS]
        targets = [symbol] + peer_symbols
        bundles = await asyncio.gather(*[load_bundle(self.market, s, "annual") for s in targets],
                                       return_exceptions=True)
        companies: List[Dict[str, Any]] = []
        for sym, b in zip(targets, bundles):
            if isinstance(b, BaseException):
                msg = b.message if isinstance(b, AppError) else "Data could not be retrieved."
                companies.append({"symbol": sym, "is_target": sym == symbol, "error": msg})
                continue
            m = {x["key"]: x for x in b["ratios"]["metrics"]}

            def v(k):
                return m[k]["value"] if k in m else None

            income = b["annual"]["income"]
            p = latest_period(income)
            companies.append({
                "symbol": sym, "name": b["info"].get("name"), "is_target": sym == symbol,
                "currency": b["info"].get("financial_currency") or b["info"].get("currency"),
                "fiscal_period": p, "is_financial": b["ratios"]["is_financial"],
                "market_cap": b["info"].get("market_cap"), "revenue": val(income, "revenue", p) if p else None,
                "revenue_growth": v("revenue_growth"), "net_income": val(income, "net_income", p) if p else None,
                "operating_margin": v("operating_margin"), "net_margin": v("net_margin"), "roe": v("roe"),
                "roce": v("roce"), "debt_to_equity": v("debt_to_equity"), "pe": v("pe"),
                "dividend_yield": v("dividend_yield"), "error": None,
                "statuses": {k: m[k]["status"] for k in ("roce", "debt_to_equity", "pe") if k in m},
            })
        ok = [c for c in companies if not c.get("error")]
        caveats = [
            "All figures are the latest ANNUAL statements the provider returned; fiscal year-ends can differ between companies "
            "(see 'fiscal period').",
            "Values are in each company's own reporting currency and are not converted. Compare ratios, not absolute amounts, "
            "when currencies differ.",
            "Peers are chosen by you; there is no automatic competitor discovery, so the comparison is only as good as the peer set.",
        ]
        if len({c.get("currency") for c in ok if c.get("currency")}) > 1:
            caveats.append("The selected companies report in different currencies.")
        if len({c["is_financial"] for c in ok}) > 1:
            caveats.append("The set mixes banks/financial companies with non-financial companies. Margins, debt ratios and ROCE "
                           "are not comparable across the two groups (N/M is shown where a ratio does not apply).")
        if any(c.get("error") for c in companies):
            caveats.append("Some companies could not be loaded; they are shown with an error instead of estimated numbers.")
        columns = [
            {"key": "market_cap", "label": "Market cap", "unit": "currency"},
            {"key": "revenue", "label": "Revenue", "unit": "currency"},
            {"key": "revenue_growth", "label": "Revenue growth", "unit": "percent"},
            {"key": "net_income", "label": "Net profit", "unit": "currency"},
            {"key": "operating_margin", "label": "Operating margin", "unit": "percent"},
            {"key": "net_margin", "label": "Net margin", "unit": "percent"},
            {"key": "roe", "label": "ROE", "unit": "percent"},
            {"key": "roce", "label": "ROCE", "unit": "percent"},
            {"key": "debt_to_equity", "label": "Debt/Equity", "unit": "ratio"},
            {"key": "pe", "label": "P/E", "unit": "multiple"},
            {"key": "dividend_yield", "label": "Dividend yield", "unit": "percent"},
        ]
        suggestions = [{"symbol": r["symbol"], "name": r["name"]} for r in cat.same_sector(symbol)]
        return {"symbol": symbol, "columns": columns, "companies": companies, "suggestions": suggestions,
                "caveats": caveats}
