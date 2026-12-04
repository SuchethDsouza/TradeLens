"""Company research: statements, ratios, charts, peers, filings directory, risk checklist, reports.

Research & education only — no orders, no price predictions, no advice. Every route requires a
logged-in user (and is rate-limited per user); saved reports belong to their owner.
Merged from the standalone "company research" module; its separate watchlist / recently-viewed
were replaced by TradeLens' own (/api/watchlist, /api/market/recent).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user, require_admin
from ..models.tables import User
from ..schemas.research import (BackgroundResponse, FilingsResponse, FinancialsResponse, HistoryResponse, OverviewResponse, PeersResponse,
                                RatiosResponse, ReportRequest, ReportResponse, RisksResponse, SavedReportDetail, SavedReportSummary,
                                SearchResponse)
from ..security import research_limiter
from ..config import settings
from ..services import watchlist_service
from ..services.research import store
from ..services.research.company import CompanyService, combine_meta, load_bundle
from ..services.research.errors import AppError as ResearchError
from ..services.research.filings import build_filings
from ..services.research.financial_analysis import availability, build_analysis, build_statement_table
from ..services.research.market_data import MarketDataService, classify_provider_error, get_market_data_service
from ..services.research.report import generate_report
from ..services.research.risk_analysis import assess_risks
from ..services.research.utils.history import available_ranges, first_date, slice_range
from ..services.research.utils.symbols import validate_symbol

log = logging.getLogger(__name__)


def research_user(user: User = Depends(current_user)) -> User:
    if not research_limiter.hit(f"research:{user.id}"):
        raise HTTPException(429, "You are making research requests too quickly. Please wait a moment and try again.")
    return user


router = APIRouter(prefix="/api/research", tags=["research"], dependencies=[Depends(research_user)])

SymbolPath = Path(..., description="NSE/BSE ticker, e.g. RELIANCE, RELIANCE.NS or 500325.BO", max_length=24)
UNITS_NOTE = ("Monetary values are absolute amounts in the reporting currency shown (not scaled); EPS is per share. "
              "Missing values are shown as unavailable, never as zero.")
BASIS_NOTE = ("The data provider does not say whether figures are consolidated or standalone. Treat them as the company's "
              "headline reported figures and confirm the basis in the annual report.")


def market_service() -> MarketDataService:
    return get_market_data_service()


def company_service(market: MarketDataService = Depends(market_service)) -> CompanyService:
    return CompanyService(market)


# ----------------------------------------------------------------- saved reports
# (declared first: "/reports" must never be mistaken for a {symbol})
@router.get("/reports", response_model=List[SavedReportSummary], summary="My saved reports")
def list_reports(user: User = Depends(research_user), db: Session = Depends(get_db)):
    return store.report_list(db, user.id)


@router.get("/reports/{report_id}", response_model=SavedReportDetail)
def get_report(report_id: int = Path(..., ge=1), user: User = Depends(research_user), db: Session = Depends(get_db)):
    return store.report_get(db, user.id, report_id)


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: int = Path(..., ge=1), user: User = Depends(research_user), db: Session = Depends(get_db)):
    store.report_delete(db, user.id, report_id)


# --------------------------------------------------------------------- diagnostics
async def _check(label: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    try:
        await asyncio.wait_for(asyncio.to_thread(fn), timeout=20)
        return {"check": label, "ok": True, "detail": "worked"}
    except Exception as exc:  # noqa: BLE001 - provider errors are unpredictable
        return {"check": label, "ok": False, "error_type": type(exc).__name__, "error": str(exc)[:300],
                "meaning": classify_provider_error(exc)}


def _imports() -> Dict[str, str]:
    """Import the compiled packages the provider needs; raises ImportError if the environment is broken."""
    import platform
    import sys

    import numpy
    import pandas
    import yfinance

    return {"python": sys.version.split()[0], "platform": platform.platform(), "numpy": numpy.__version__,
            "pandas": pandas.__version__, "yfinance": getattr(yfinance, "__version__", "unknown")}


@router.get("/diagnostics", summary="Admin: test the Python environment and the connection to the data provider",
            dependencies=[Depends(require_admin)])
async def diagnostics():
    provider = get_market_data_service().provider
    sym = settings.RESEARCH_DIAGNOSTICS_SYMBOL
    env = await _check("Python packages import (numpy, pandas, yfinance)", _imports)
    if not env["ok"]:  # no point testing the network when the environment itself is broken
        return {"provider": provider.name, "all_ok": False, "checks": [env],
                "hint": "The Python environment is broken. Recreate the virtualenv and reinstall requirements.txt."}
    checks = [
        env,
        await _check(f"Company profile (Ticker.info) for {sym}", lambda: provider.fetch_info(sym)),
        await _check(f"Price history for {sym}", lambda: provider.fetch_history(sym)),
        await _check("Company search for 'apollo'", lambda: provider.search("apollo")),
    ]
    return {"provider": provider.name, "all_ok": all(c["ok"] for c in checks), "checks": checks,
            "hint": "If a check fails, 'meaning' explains the likely cause. Fixes: pip install -U yfinance; check internet/VPN/proxy; wait if rate-limited."}


# --------------------------------------------------------------------- companies
@router.get("/search", response_model=SearchResponse, summary="Search NSE/BSE companies by name or ticker")
async def search_companies(q: str = Query(..., min_length=1, max_length=60), svc: CompanyService = Depends(company_service)):
    return await svc.search(q)


@router.get("/{symbol}/overview", response_model=OverviewResponse, summary="Company overview and price snapshot")
async def company_overview(symbol: str = SymbolPath, svc: CompanyService = Depends(company_service),
                           user: User = Depends(research_user), db: Session = Depends(get_db)):
    resolved = await svc.resolve_symbol(symbol)
    data = await svc.overview(resolved)
    try:  # feeds TradeLens' shared "recently viewed"; must never break the overview
        watchlist_service.touch_recent(db, user.id, resolved, "STOCK", data.get("name"))
    except Exception:  # noqa: BLE001
        log.info("Could not record recently-viewed for %s", resolved)
    return data


@router.get("/{symbol}/background", response_model=BackgroundResponse, summary="Business background, management and ownership (as supplied by the provider)")
async def company_background(symbol: str = SymbolPath, svc: CompanyService = Depends(company_service)):
    return await svc.background(await svc.resolve_symbol(symbol))


@router.get("/{symbol}/financials", response_model=FinancialsResponse, summary="Income statement, balance sheet, cash flow")
async def financials(symbol: str = SymbolPath, period: Literal["annual", "quarterly"] = "annual",
                     svc: CompanyService = Depends(company_service), market: MarketDataService = Depends(market_service)):
    sym = await svc.resolve_symbol(symbol)
    info_r = await market.get_info(sym)
    stm_r = await market.get_statements(sym, period)
    stm = stm_r["data"]
    avail = availability(stm["income"], stm["balance"], stm["cashflow"])
    notes = []
    if avail != "complete":
        notes.append("The provider returned incomplete or no statements for this company/period. Missing statements are "
                     "left empty; nothing has been estimated.")
    if period == "quarterly":
        notes.append("Year-over-year change compares each quarter with the same quarter a year earlier.")
    info = info_r["data"]
    return {"symbol": sym, "period": period, "currency": info.get("financial_currency") or info.get("currency"),
            "units_note": UNITS_NOTE, "basis_note": BASIS_NOTE, "availability": avail,
            "income": build_statement_table("income", stm["income"], period), "balance": build_statement_table("balance", stm["balance"], period),
            "cashflow": build_statement_table("cashflow", stm["cashflow"], period), "notes": notes,
            "meta": combine_meta(info_r["meta"], stm_r["meta"])}


@router.get("/{symbol}/ratios", response_model=RatiosResponse, summary="Financial ratios, trends and analysis series")
async def ratios(symbol: str = SymbolPath, period: Literal["annual", "quarterly"] = "annual", svc: CompanyService = Depends(company_service)):
    sym = await svc.resolve_symbol(symbol)
    b = await load_bundle(svc.market, sym, period)
    r = b["ratios"]
    return {"symbol": sym, "period": period, "latest_period": r["latest_period"], "is_financial_company": r["is_financial"], "metrics": r["metrics"],
            "analysis": build_analysis(b["stmts"], period, b["dividends"], b["info"]), "notes": r["notes"], "meta": b["meta"]}


@router.get("/{symbol}/history", response_model=HistoryResponse, summary="Historical daily prices (real provider data)")
async def history(symbol: str = SymbolPath, range: Literal["1m", "3m", "6m", "1y", "3y", "5y"] = Query("1y"),
                  svc: CompanyService = Depends(company_service), market: MarketDataService = Depends(market_service)):
    sym = await svc.resolve_symbol(symbol)
    hist_r = await market.get_history(sym)
    bars = hist_r["data"]
    avail = available_ranges(bars)
    notes = []
    if not avail.get(range):
        notes.append(f"Only {len(bars)} trading days of history are available - not enough for the {range} range. Showing all available data.")
        window = bars
    else:
        window = slice_range(bars, range)
    try:
        info = (await market.get_info(sym))["data"]
    except ResearchError:
        info = {}
    return {"symbol": sym, "range": range, "currency": info.get("currency"), "bars": window, "available_ranges": avail,
            "first_available_date": first_date(bars), "notes": notes, "meta": hist_r["meta"]}


@router.get("/{symbol}/peers", response_model=PeersResponse, summary="Compare with manually selected peers")
async def peers(symbol: str = SymbolPath, peers: Optional[str] = Query(None, max_length=200, description="Comma-separated peer symbols (max 5)"),
                svc: CompanyService = Depends(company_service)):
    sym = await svc.resolve_symbol(symbol)
    wanted: List[str] = []
    for raw in (peers or "").split(","):
        if raw.strip():
            wanted.append(await svc.resolve_symbol(validate_symbol(raw)))
    return await svc.peers(sym, wanted[: settings.RESEARCH_MAX_PEERS])


@router.get("/{symbol}/filings", response_model=FilingsResponse, summary="Official source directory, news and corporate actions")
async def filings(symbol: str = SymbolPath, svc: CompanyService = Depends(company_service)):
    sym = await svc.resolve_symbol(symbol)
    info = (await svc.market.get_info(sym))["data"]
    news = corp = None
    try:
        news = (await svc.market.get_news(sym))["data"]
    except ResearchError:
        pass
    try:
        corp = (await svc.market.get_dividends(sym))["data"]
    except ResearchError:
        pass
    return build_filings(sym, info, news, corp)


@router.get("/{symbol}/risks", response_model=RisksResponse, summary="Evidence-backed risk checklist")
async def risks(symbol: str = SymbolPath, svc: CompanyService = Depends(company_service)):
    sym = await svc.resolve_symbol(symbol)
    b = await load_bundle(svc.market, sym, "annual")
    return {"symbol": sym, **assess_risks(b["annual"], b["info"], b["ratios"], b["meta"]["retrieved_at"]), "meta": b["meta"]}


@router.get("/{symbol}/report", response_model=ReportResponse, summary="Deterministic research report (no AI, not saved)")
async def get_research_report(symbol: str = SymbolPath, svc: CompanyService = Depends(company_service)):
    return await generate_report(svc, await svc.resolve_symbol(symbol), use_ai=False)


@router.post("/{symbol}/report", response_model=ReportResponse, summary="Generate a research report (optionally AI-narrated) and optionally save it")
async def post_research_report(body: ReportRequest, symbol: str = SymbolPath, svc: CompanyService = Depends(company_service),
                               user: User = Depends(research_user), db: Session = Depends(get_db)):
    sym = await svc.resolve_symbol(symbol)
    peers_resolved = [await svc.resolve_symbol(p) for p in body.peers]
    report = await generate_report(svc, sym, use_ai=body.use_ai, peers=peers_resolved)
    report["saved_report_id"] = None
    if body.save:
        saved = store.report_save(db, user.id, sym, report["company_name"], report["title"], report["mode"],
                                  {"sections": report["sections"], "ai_note": report["ai_note"]}, report["generated_at"], report["data_retrieved_at"])
        report["saved_report_id"] = saved["id"]
    return report
