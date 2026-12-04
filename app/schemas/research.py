"""Pydantic request/response schemas (these also drive the OpenAPI docs)."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from ..services.research.utils.symbols import validate_symbol


class DataMeta(BaseModel):
    source: str
    retrieved_at: str
    cache_status: Literal["fresh", "cached", "stale_cache"]
    age_seconds: int = 0
    notice: Optional[str] = None


# ------------------------------------------------------------------ search --
class SearchResult(BaseModel):
    symbol: str
    code: str
    name: str
    exchange: Optional[str] = None
    sector: Optional[str] = None
    source: str


class SearchResponse(BaseModel):
    query: str
    results: List[SearchResult]
    coverage: str
    provider_notice: Optional[str] = None


# ---------------------------------------------------------------- overview --
class PerformancePoint(BaseModel):
    range: str
    label: str
    change_pct: Optional[float] = None
    note: Optional[str] = None


class OverviewResponse(BaseModel):
    symbol: str
    name: Optional[str] = None
    exchange: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    summary: Optional[str] = None
    website: Optional[str] = None
    country: Optional[str] = None
    currency: Optional[str] = None
    financial_currency: Optional[str] = None
    price: Optional[float] = None
    previous_close: Optional[float] = None
    day_change_pct: Optional[float] = None
    price_label: str
    last_bar_date: Optional[str] = None
    market_cap: Optional[float] = None
    fifty_two_week_high: Optional[float] = None
    fifty_two_week_low: Optional[float] = None
    volume: Optional[float] = None
    average_volume: Optional[float] = None
    dividend_rate: Optional[float] = None
    trailing_12m_dividends: Optional[float] = None
    last_dividend_date: Optional[str] = None
    is_financial_company: bool = False
    performance: List[PerformancePoint] = []
    missing_fields: List[str] = []
    meta: DataMeta


# --------------------------------------------------------------- financials --
class StatementRow(BaseModel):
    key: str
    label: str
    kind: Literal["reported", "derived", "reported_or_derived"]
    unit: Literal["currency", "per_share", "percent"] = "currency"
    values: List[Optional[float]]
    yoy: Optional[List[Optional[float]]] = None
    formula: Optional[str] = None
    derived_periods: List[str] = []


class StatementTable(BaseModel):
    statement: str
    period: str
    periods: List[str]
    rows: List[StatementRow]


class FinancialsResponse(BaseModel):
    symbol: str
    period: Literal["annual", "quarterly"]
    currency: Optional[str] = None
    units_note: str
    basis_note: str
    availability: Literal["complete", "partial", "unavailable"]
    income: StatementTable
    balance: StatementTable
    cashflow: StatementTable
    notes: List[str] = []
    meta: DataMeta


class RatiosResponse(BaseModel):
    symbol: str
    period: Literal["annual", "quarterly"]
    latest_period: Optional[str] = None
    is_financial_company: bool
    metrics: List[Dict[str, Any]]
    analysis: Dict[str, Any]
    notes: List[str]
    meta: DataMeta


class HistoryBar(BaseModel):
    time: str
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: float
    volume: Optional[float] = None


class HistoryResponse(BaseModel):
    symbol: str
    range: str
    currency: Optional[str] = None
    bars: List[HistoryBar]
    available_ranges: Dict[str, bool]
    first_available_date: Optional[str] = None
    notes: List[str] = []
    meta: DataMeta


# ---------------------------------------------------------------- research --
class PeersResponse(BaseModel):
    symbol: str
    columns: List[Dict[str, Any]]
    companies: List[Dict[str, Any]]
    suggestions: List[Dict[str, Any]]
    caveats: List[str]


class FilingsResponse(BaseModel):
    symbol: str
    official_sources: List[Dict[str, Any]]
    company_documents: List[Dict[str, Any]]
    corporate_actions: List[Dict[str, Any]]
    news: List[Dict[str, Any]]
    limitations: List[str]


class RisksResponse(BaseModel):
    symbol: str
    indicators: List[Dict[str, Any]]
    summary: Dict[str, Any]
    disclaimer: str
    methodology_note: str
    meta: DataMeta


class BackgroundResponse(BaseModel):
    symbol: str
    business: Dict[str, Any]
    management: List[Dict[str, Any]]
    ownership: Dict[str, Any]
    not_retrieved: List[Dict[str, str]]
    meta: DataMeta


class ReportRequest(BaseModel):
    use_ai: bool = False
    save: bool = False
    peers: List[str] = Field(default_factory=list, max_length=5)

    @field_validator("peers")
    @classmethod
    def _validate_peers(cls, v: List[str]) -> List[str]:
        return [validate_symbol(p) for p in v]


class ReportResponse(BaseModel):
    symbol: str
    company_name: Optional[str] = None
    title: str
    mode: Literal["deterministic", "ai"]
    ai_note: Optional[str] = None
    generated_at: str
    data_retrieved_at: Optional[str] = None
    sections: List[Dict[str, Any]]
    saved_report_id: Optional[int] = None


# --------------------------------------------------------------- watchlist --
class SavedReportSummary(BaseModel):
    id: int
    symbol: str
    company_name: Optional[str] = None
    title: str
    mode: str
    generated_at: str
    data_retrieved_at: Optional[str] = None


class SavedReportDetail(SavedReportSummary):
    content: Dict[str, Any]
