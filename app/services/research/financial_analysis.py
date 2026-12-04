"""Financial statement tables, ratio engine and growth/profitability series.

Everything numeric the UI or the AI report shows is calculated here, in Python,
from normalised statements. Rules applied throughout:

* Missing inputs give ``None`` / status "unavailable" - never zero.
* Zero or negative denominators, negative earnings bases and currency mismatches give
  status "not_meaningful" (shown as N/M) with a reason.
* Ratios are computed only from values of the *same* reporting period.
* Banks/financial companies skip ratios whose manufacturing-style assumptions do not apply.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

Statement = Dict[str, Any]

FINANCIAL_INDUSTRY_HINTS = ("bank", "insurance", "credit services", "asset management", "capital markets",
                            "mortgage finance", "financial")

# ------------------------------------------------------------------ helpers --


def is_financial_company(sector: Optional[str], industry: Optional[str]) -> bool:
    if sector and sector.lower() == "financial services":
        return True
    return bool(industry and any(h in industry.lower() for h in FINANCIAL_INDUSTRY_HINTS))


def safe_div(num: Optional[float], den: Optional[float]) -> Optional[float]:
    if num is None or den is None or den == 0:
        return None
    return num / den


def growth(current: Optional[float], base: Optional[float]) -> Tuple[Optional[float], Optional[str]]:
    """Period-over-period growth. The base must be positive, otherwise the percentage is
    not meaningful (sign flips and tiny bases distort it)."""
    if current is None or base is None:
        return None, "missing data for one of the two periods"
    if base <= 0:
        return None, "the earlier-period base is zero or negative, so a growth rate is not meaningful"
    return (current - base) / base, None


def cagr(first: Optional[float], last: Optional[float], years: int) -> Tuple[Optional[float], Optional[str]]:
    if first is None or last is None:
        return None, "missing data at the start or end of the window"
    if first <= 0 or last <= 0:
        return None, "start or end value is zero or negative, so CAGR is not meaningful"
    return (last / first) ** (1.0 / years) - 1.0, None


def val(stmt: Optional[Statement], key: str, period: str) -> Optional[float]:
    if not stmt:
        return None
    periods = stmt.get("periods", [])
    column = stmt.get("rows", {}).get(key)
    if column is None or period not in periods:
        return None
    return column[periods.index(period)]


def ebit(income: Statement, period: str) -> Optional[float]:
    op = val(income, "operating_income", period)
    if op is not None:
        return op
    pretax, interest = val(income, "pretax_income", period), val(income, "interest_expense", period)
    if pretax is not None and interest is not None:
        return pretax + abs(interest)
    return None


def total_debt(balance: Statement, period: str) -> Optional[float]:
    td = val(balance, "total_debt", period)
    if td is not None:
        return td
    short, long_ = val(balance, "short_term_debt", period), val(balance, "long_term_debt", period)
    if short is not None and long_ is not None:
        return short + long_
    return None


def ebitda(income: Statement, period: str) -> Tuple[Optional[float], bool]:
    """Returns (value, derived?). Reported EBITDA wins; otherwise operating income + D&A."""
    reported = val(income, "ebitda", period)
    if reported is not None:
        return reported, False
    op, dep = val(income, "operating_income", period), val(income, "depreciation", period)
    if op is not None and dep is not None:
        return op + abs(dep), True
    return None, False


def free_cash_flow(cash: Statement, period: str) -> Tuple[Optional[float], bool]:
    reported = val(cash, "free_cash_flow", period)
    if reported is not None:
        return reported, False
    ocf, capex = val(cash, "operating_cash_flow", period), val(cash, "capex", period)
    if ocf is not None and capex is not None:
        return ocf - abs(capex), True
    return None, False


def latest_period(stmt: Statement, keys: Tuple[str, ...] = ("revenue", "net_income")) -> Optional[str]:
    for period in reversed(stmt.get("periods", [])):
        if any(val(stmt, k, period) is not None for k in keys):
            return period
    return None


def lag_for(period: str) -> int:
    return 4 if period == "quarterly" else 1


def _points(periods: List[str], fn: Callable[[str], Optional[float]]) -> List[Dict[str, Any]]:
    out = []
    for p in periods:
        v = fn(p)
        if v is not None:
            out.append({"period": p, "value": v})
    return out


def yoy_points(periods: List[str], getter: Callable[[str], Optional[float]], lag: int) -> List[Dict[str, Any]]:
    out = []
    for i, p in enumerate(periods):
        if i - lag < 0:
            continue
        g, _ = growth(getter(p), getter(periods[i - lag]))
        if g is not None:
            out.append({"period": p, "value": g})
    return out


# ------------------------------------------------------- statement tables --
INCOME_ROWS = [
    ("revenue", "Total revenue", "currency"), ("cost_of_revenue", "Cost of revenue", "currency"),
    ("gross_profit", "Gross profit", "currency"), ("operating_expense", "Operating expenses", "currency"),
    ("operating_income", "Operating income", "currency"), ("ebitda", "EBITDA", "currency"),
    ("depreciation", "Depreciation & amortization", "currency"), ("interest_expense", "Interest expense", "currency"),
    ("pretax_income", "Profit before tax", "currency"), ("tax_provision", "Income tax", "currency"),
    ("net_income", "Net income", "currency"), ("basic_eps", "Basic EPS", "per_share"),
    ("diluted_eps", "Diluted EPS", "per_share"),
]
BALANCE_ROWS = [
    ("total_assets", "Total assets", "currency"), ("current_assets", "Current assets", "currency"),
    ("non_current_assets", "Non-current assets", "currency"), ("cash", "Cash & cash equivalents", "currency"),
    ("inventory", "Inventory", "currency"), ("total_liabilities", "Total liabilities", "currency"),
    ("current_liabilities", "Current liabilities", "currency"),
    ("non_current_liabilities", "Non-current liabilities", "currency"),
    ("short_term_debt", "Short-term debt", "currency"), ("long_term_debt", "Long-term debt", "currency"),
    ("total_debt", "Total debt", "currency"), ("total_equity", "Total equity", "currency"),
]
CASH_ROWS = [
    ("operating_cash_flow", "Operating cash flow", "currency"),
    ("investing_cash_flow", "Investing cash flow", "currency"),
    ("financing_cash_flow", "Financing cash flow", "currency"),
    ("capex", "Capital expenditure", "currency"), ("free_cash_flow", "Free cash flow", "currency"),
    ("beginning_cash", "Beginning cash balance", "currency"), ("ending_cash", "Ending cash balance", "currency"),
    ("change_in_cash", "Change in cash", "currency"),
]
YOY_KEYS = {"revenue", "gross_profit", "operating_income", "ebitda", "pretax_income", "net_income", "basic_eps",
            "diluted_eps", "total_assets", "total_equity", "total_debt", "operating_cash_flow", "free_cash_flow"}


def _row(key, label, unit, kind, values, periods, lag, formula=None, derived_periods=None) -> Dict[str, Any]:
    yoy = None
    if key in YOY_KEYS and any(v is not None for v in values):
        yoy = [None] * len(values)
        for i in range(lag, len(values)):
            yoy[i], _ = growth(values[i], values[i - lag])
    return {"key": key, "label": label, "kind": kind, "unit": unit, "values": values, "yoy": yoy,
            "formula": formula, "derived_periods": derived_periods or []}


def build_statement_table(kind: str, stmt: Statement, period: str) -> Dict[str, Any]:
    """Rows in display order: reported fields present in the data, plus clearly labelled derived rows."""
    periods = stmt.get("periods", [])
    rows_in = stmt.get("rows", {})
    lag = lag_for(period)
    spec = {"income": INCOME_ROWS, "balance": BALANCE_ROWS, "cashflow": CASH_ROWS}[kind]
    out: List[Dict[str, Any]] = []

    for key, label, unit in spec:
        values = list(rows_in.get(key, [None] * len(periods))) if key in rows_in else None
        derived_periods: List[str] = []
        formula = None
        if key == "ebitda":
            values = values or [None] * len(periods)
            for i, p in enumerate(periods):
                if values[i] is None:
                    d, was_derived = ebitda(stmt, p)
                    if d is not None and was_derived:
                        values[i], derived_periods = d, derived_periods + [p]
            if derived_periods:
                formula = "Where not reported: Operating income + Depreciation & amortization"
        elif key == "free_cash_flow":
            values = values or [None] * len(periods)
            for i, p in enumerate(periods):
                if values[i] is None:
                    d, was_derived = free_cash_flow(stmt, p)
                    if d is not None and was_derived:
                        values[i], derived_periods = d, derived_periods + [p]
            if derived_periods:
                formula = "Where not reported: Operating cash flow - |Capital expenditure|"
        elif key == "gross_profit":
            values = values or [None] * len(periods)
            for i, p in enumerate(periods):
                if values[i] is None:
                    rev, cost = val(stmt, "revenue", p), val(stmt, "cost_of_revenue", p)
                    if rev is not None and cost is not None:
                        values[i], derived_periods = rev - abs(cost), derived_periods + [p]
            if derived_periods:
                formula = "Where not reported: Revenue - Cost of revenue"
        if values is None or not any(v is not None for v in values):
            continue
        kind_label = "reported_or_derived" if derived_periods else "reported"
        out.append(_row(key, label, unit, kind_label, values, periods, lag, formula, derived_periods))

    if kind == "income":
        for key, label, num_key, formula in [
            ("gross_margin", "Gross margin", "gross_profit", "Gross profit / Revenue"),
            ("operating_margin", "Operating margin", "operating_income", "Operating income / Revenue"),
            ("net_margin", "Net profit margin", "net_income", "Net income / Revenue"),
        ]:
            vals = []
            for p in periods:
                num = next((r["values"][periods.index(p)] for r in out if r["key"] == num_key), None)
                vals.append(safe_div(num, val(stmt, "revenue", p)) if (val(stmt, "revenue", p) or 0) > 0 else None)
            if any(v is not None for v in vals):
                out.append(_row(key, label, "percent", "derived", vals, periods, lag, formula))
    if kind == "balance":
        vals = []
        for p in periods:
            ca, cl = val(stmt, "current_assets", p), val(stmt, "current_liabilities", p)
            vals.append(ca - cl if ca is not None and cl is not None else None)
        if any(v is not None for v in vals):
            out.append(_row("working_capital", "Working capital", "currency", "derived", vals, periods, lag,
                            "Current assets - Current liabilities"))
    return {"statement": kind, "period": period, "periods": periods, "rows": out}


def availability(*statements: Statement) -> str:
    have = [bool(s.get("periods")) and bool(s.get("rows")) for s in statements]
    if all(have):
        return "complete"
    return "partial" if any(have) else "unavailable"


# ------------------------------------------------------------- ratio engine --


def _metric(key: str, name: str, category: str, unit: str, period: Optional[str], formula: str,
            explanation: str, limitations: str, value: Optional[float] = None,
            trend: Optional[List[Dict[str, Any]]] = None, reason: Optional[str] = None,
            not_meaningful: bool = False) -> Dict[str, Any]:
    if not_meaningful:
        status = "not_meaningful"
        value = None
    elif value is None:
        status = "unavailable"
    else:
        status = "ok"
    return {"key": key, "name": name, "category": category, "unit": unit, "value": value, "status": status,
            "reason": reason, "period": period, "formula": formula, "explanation": explanation,
            "limitations": limitations, "trend": trend or []}


FIN_REASON = "Not applied to banks and other financial companies: their balance sheets and income statements " \
             "work differently from non-financial businesses, so this ratio's usual interpretation does not hold."


def compute_ratios(stmts: Dict[str, Statement], annual: Dict[str, Statement], info: Dict[str, Any],
                   dividends: Optional[List[Dict[str, Any]]], period: str = "annual",
                   today_iso: Optional[str] = None) -> Dict[str, Any]:
    income, balance, cash = stmts["income"], stmts["balance"], stmts["cashflow"]
    periods = income.get("periods", [])
    p = latest_period(income)
    fin = is_financial_company(info.get("sector"), info.get("industry"))
    lag = lag_for(period)
    notes: List[str] = []
    if fin:
        notes.append("This is a bank or other financial company. Margin-on-gross-profit, current-ratio, "
                     "debt-to-equity, interest-coverage, ROCE and EV/EBITDA assumptions do not apply, so those "
                     "metrics are marked N/M. Sector-specific measures (net interest margin, NPAs, capital adequacy) "
                     "are not available from this data provider.")
    if period == "quarterly":
        notes.append("Quarterly ratios use single-quarter flows and are NOT annualised. Growth compares each quarter "
                     "with the same quarter a year earlier. CAGRs are only available on the annual view.")
    if p is None:
        notes.append("No income-statement data was available from the provider for this period type.")
    metrics: List[Dict[str, Any]] = []

    def rev(q): return val(income, "revenue", q)

    def ratio_metric(key, name, category, formula, explanation, limitations, fn, unit="percent",
                     fin_nm=False, extra_nm=None):
        trend = _points(periods, fn)
        if fin and fin_nm:
            metrics.append(_metric(key, name, category, unit, p, formula, explanation, limitations,
                                   reason=FIN_REASON, not_meaningful=True))
            return
        v = fn(p) if p else None
        if v is None and p:
            nm = extra_nm(p) if extra_nm else None
            if nm:
                metrics.append(_metric(key, name, category, unit, p, formula, explanation, limitations,
                                       trend=trend, reason=nm, not_meaningful=True))
                return
        metrics.append(_metric(key, name, category, unit, p, formula, explanation, limitations, value=v,
                               trend=trend, reason=None if v is not None else "Required inputs not provided for this period."))

    def gross_margin(q):
        gp = val(income, "gross_profit", q)
        if gp is None and val(income, "cost_of_revenue", q) is not None and rev(q) is not None:
            gp = rev(q) - abs(val(income, "cost_of_revenue", q))
        return safe_div(gp, rev(q)) if (rev(q) or 0) > 0 else None

    # ---- profitability ----
    ratio_metric("gross_margin", "Gross margin", "Profitability", "Gross profit / Revenue",
                 "Share of each rupee of revenue left after the direct cost of goods or services.",
                 "Definitions of 'cost of revenue' differ between companies and industries; compare within an industry.",
                 gross_margin, fin_nm=True)
    ratio_metric("operating_margin", "Operating margin", "Profitability", "Operating income / Revenue",
                 "Operating profit generated per unit of revenue, before interest and tax.",
                 "Operating income definitions differ (one-off items, other income). Banks report differently.",
                 lambda q: safe_div(val(income, "operating_income", q), rev(q)) if (rev(q) or 0) > 0 else None)
    ratio_metric("net_margin", "Net profit margin", "Profitability", "Net income / Revenue",
                 "Share of revenue that ends up as profit for shareholders.",
                 "One-off gains/losses and tax effects can distort a single period.",
                 lambda q: safe_div(val(income, "net_income", q), rev(q)) if (rev(q) or 0) > 0 else None)

    def roe(q):
        eq = val(balance, "total_equity", q)
        if eq is None or eq <= 0:
            return None
        return safe_div(val(income, "net_income", q), eq)

    ratio_metric("roe", "Return on equity (ROE)", "Profitability", "Net income / Period-end total equity",
                 "Profit earned on the shareholders' money invested in the business.",
                 "Uses period-end (not average) equity. High debt can inflate ROE; buybacks can shrink equity. "
                 "Negative equity makes ROE meaningless.",
                 roe, extra_nm=lambda q: ("Total equity is zero or negative, so ROE is not meaningful."
                                          if (val(balance, "total_equity", q) is not None
                                              and val(balance, "total_equity", q) <= 0) else None))

    def roce(q):
        e = ebit(income, q)
        ta, cl = val(balance, "total_assets", q), val(balance, "current_liabilities", q)
        if e is None or ta is None or cl is None or ta - cl <= 0:
            return None
        return e / (ta - cl)

    ratio_metric("roce", "Return on capital employed (ROCE)", "Profitability",
                 "EBIT / (Total assets - Current liabilities)",
                 "Operating profit earned on all long-term capital (equity plus long-term debt) used in the business.",
                 "EBIT is operating income, or pre-tax income + interest expense if operating income is missing. "
                 "Uses period-end capital, not average.", roce, fin_nm=True)

    # ---- liquidity ----
    ratio_metric("current_ratio", "Current ratio", "Liquidity", "Current assets / Current liabilities",
                 "Whether short-term assets cover short-term obligations.",
                 "A very high ratio can signal idle assets; norms differ by industry.",
                 lambda q: safe_div(val(balance, "current_assets", q), val(balance, "current_liabilities", q)),
                 unit="ratio", fin_nm=True)
    ratio_metric("quick_ratio", "Quick ratio", "Liquidity", "(Current assets - Inventory) / Current liabilities",
                 "A stricter liquidity test that excludes inventory.",
                 "Needs an inventory figure; unavailable when the provider does not report one.",
                 lambda q: (safe_div(val(balance, "current_assets", q) - val(balance, "inventory", q),
                                     val(balance, "current_liabilities", q))
                            if val(balance, "current_assets", q) is not None and val(balance, "inventory", q) is not None
                            else None), unit="ratio", fin_nm=True)

    # ---- debt ----
    def d_to_e(q):
        eq = val(balance, "total_equity", q)
        if eq is None or eq <= 0:
            return None
        return safe_div(total_debt(balance, q), eq)

    ratio_metric("debt_to_equity", "Debt-to-equity", "Debt", "Total debt / Total equity",
                 "How much borrowed money the company uses relative to shareholders' funds.",
                 "Total debt may include lease obligations depending on the provider. Acceptable levels vary by industry.",
                 d_to_e, unit="ratio", fin_nm=True,
                 extra_nm=lambda q: ("Total equity is zero or negative, so debt-to-equity is not meaningful."
                                     if (val(balance, "total_equity", q) is not None
                                         and val(balance, "total_equity", q) <= 0) else None))

    def int_cov(q):
        e, i = ebit(income, q), val(income, "interest_expense", q)
        if e is None or i is None or i == 0:
            return None
        return e / abs(i)

    ratio_metric("interest_coverage", "Interest coverage", "Debt", "EBIT / |Interest expense|",
                 "How many times operating profit covers the interest bill.",
                 "Interest expense may be reported net of interest income by some providers. Negative EBIT gives a negative value.",
                 int_cov, unit="multiple", fin_nm=True,
                 extra_nm=lambda q: ("No interest expense was reported for this period, so coverage is not meaningful."
                                     if val(income, "interest_expense", q) == 0 else None))

    def net_debt(q):
        td, c = total_debt(balance, q), val(balance, "cash", q)
        return td - c if td is not None and c is not None else None

    ratio_metric("net_debt", "Net debt", "Debt", "Total debt - Cash & cash equivalents",
                 "Debt remaining if all cash were used to repay borrowings. Negative means net cash.",
                 "Ignores short-term investments that are not classed as cash equivalents.",
                 net_debt, unit="currency")

    # ---- valuation (market data + latest ANNUAL statements) ----
    a_income, a_balance, a_cash = annual["income"], annual["balance"], annual["cashflow"]
    ap = latest_period(a_income)
    price, mcap = info.get("price"), info.get("market_cap")
    cur, fcur = info.get("currency"), info.get("financial_currency")
    mismatch = bool(cur and fcur and cur != fcur)
    val_notes = ("Valuation uses the current market price/market cap with the latest ANNUAL statements"
                 + (f" (period ending {ap})" if ap else "") + ". No historical valuation trend is available "
                 "because point-in-time prices are not tied to each statement.")
    notes.append(val_notes)

    def valuation(key, name, formula, explanation, limitations, compute, unit):
        reason_nm = None
        v = None
        if mismatch:
            reason_nm = f"Price currency ({cur}) differs from reporting currency ({fcur}); not converted."
        elif ap is None:
            reason_nm = None
        else:
            v, reason_nm = compute()
        if reason_nm:
            metrics.append(_metric(key, name, "Valuation", unit, ap, formula, explanation, limitations,
                                   reason=reason_nm, not_meaningful=True))
        else:
            metrics.append(_metric(key, name, "Valuation", unit, ap, formula, explanation, limitations, value=v,
                                   reason=None if v is not None else "Required inputs not provided."))

    def pe():
        eps = val(a_income, "diluted_eps", ap)
        if eps is None:
            eps = val(a_income, "basic_eps", ap)
        if price is None or eps is None:
            return None, None
        if eps <= 0:
            return None, "Earnings per share is zero or negative, so P/E is not meaningful."
        return price / eps, None

    valuation("pe", "P/E ratio", "Share price / Annual diluted EPS (latest annual period)",
              "How many rupees investors pay for each rupee of annual earnings.",
              "A low P/E does not mean undervalued and a high P/E does not mean overvalued: growth, risk, "
              "cyclicality and accounting all matter. Annual EPS lags the current price.", pe, "multiple")

    def pb():
        eq = val(a_balance, "total_equity", ap)
        if mcap is None or eq is None:
            return None, None
        if eq <= 0:
            return None, "Total equity is zero or negative, so P/B is not meaningful."
        return mcap / eq, None

    valuation("pb", "P/B ratio", "Market cap / Total equity (latest annual period)",
              "Market value relative to the accounting value of equity.",
              "Most informative for banks and asset-heavy firms; weak for asset-light or intangible-heavy businesses.",
              pb, "multiple")

    def ps():
        r = val(a_income, "revenue", ap)
        if mcap is None or r is None:
            return None, None
        if r <= 0:
            return None, "Revenue is zero or negative, so P/S is not meaningful."
        return mcap / r, None

    valuation("ps", "P/S ratio", "Market cap / Revenue (latest annual period)",
              "Market value relative to annual sales.",
              "Ignores profitability and debt; margins differ widely between industries.", ps, "multiple")

    def ev_ebitda():
        if fin:
            return None, FIN_REASON
        td, c = total_debt(a_balance, ap), val(a_balance, "cash", ap)
        e, _ = ebitda(a_income, ap)
        if mcap is None or td is None or c is None or e is None:
            return None, None
        if e <= 0:
            return None, "EBITDA is zero or negative, so EV/EBITDA is not meaningful."
        return (mcap + td - c) / e, None

    valuation("ev_ebitda", "EV/EBITDA", "(Market cap + Total debt - Cash) / EBITDA (latest annual period)",
              "Value of the whole business (equity plus net debt) relative to operating cash earnings.",
              "Enterprise value here ignores minority interests, preferred shares and non-cash investments. "
              "EBITDA is reported by the provider or Operating income + D&A.", ev_ebitda, "multiple")

    def div_yield():
        if price is None or price <= 0:
            return None, None
        if dividends is None:
            return None, None
        cutoff_year_ago = _one_year_before(today_iso)
        total = sum(d["amount"] for d in dividends if d.get("amount") is not None and d["date"] > cutoff_year_ago)
        return total / price, None

    dy = None
    if mismatch:
        metrics.append(_metric("dividend_yield", "Dividend yield", "Valuation", "percent", None,
                               "Dividends paid in the last 12 months / Share price", "Annual cash dividend as a share of the price.",
                               "Currency mismatch.", reason=f"Dividend/price currency ({cur}) differs from reporting currency ({fcur}).",
                               not_meaningful=True))
    else:
        dy, _ = div_yield()
        metrics.append(_metric("dividend_yield", "Dividend yield", "Valuation", "percent", None,
                               "Dividends paid in the last 12 months / Share price",
                               "Cash dividends received over the past year as a share of today's price.",
                               "Special dividends inflate it; past dividends do not guarantee future ones. A value of 0 means the "
                               "provider recorded no dividend in the last 12 months (provider coverage may be incomplete).",
                               value=dy, reason=None if dy is not None else "Dividend history or price unavailable."))

    def fcf_yield():
        f, _ = free_cash_flow(a_cash, ap)
        if mcap is None or f is None or mcap <= 0:
            return None, None
        if f <= 0:
            return None, "Free cash flow is zero or negative, so the yield is not meaningful."
        return f / mcap, None

    valuation("fcf_yield", "Free-cash-flow yield", "Free cash flow / Market cap (latest annual period)",
              "Cash left after investment, relative to the company's market value.",
              "Free cash flow is lumpy; capex can be growth or maintenance and the data does not distinguish them.",
              fcf_yield, "percent")

    # ---- growth ----
    def growth_metric(key, name, getter, explanation, limitations):
        trend = yoy_points(periods, getter, lag)
        value = reason = None
        if p is not None and periods.index(p) - lag >= 0:
            base_p = periods[periods.index(p) - lag]
            value, reason = growth(getter(p), getter(base_p))
            label = f"{p} vs {base_p}"
        else:
            label = p
            reason = "Not enough periods in the data to compare."
        metric = _metric(key, name, "Growth", "percent", label, "(Latest period - Comparison period) / Comparison period",
                         explanation, limitations, value=value, trend=trend, reason=reason,
                         not_meaningful=(value is None and reason is not None and "not meaningful" in reason))
        metrics.append(metric)

    growth_metric("revenue_growth", "Revenue growth", rev,
                  "Change in revenue versus the comparison period.",
                  "Year-over-year compares like periods; acquisitions or disposals can distort it.")
    growth_metric("net_income_growth", "Net income growth", lambda q: val(income, "net_income", q),
                  "Change in net profit versus the comparison period.",
                  "Not meaningful when the earlier profit was zero or negative.")
    growth_metric("eps_growth", "EPS growth",
                  lambda q: val(income, "diluted_eps", q) if val(income, "diluted_eps", q) is not None
                  else val(income, "basic_eps", q),
                  "Change in earnings per share versus the comparison period.",
                  "Share splits or bonus issues can distort EPS history if the provider does not restate it.")

    def cagr_metric(key, name, getter, years):
        label = f"{years}-year CAGR"
        formula = "(Ending value / Starting value)^(1/years) - 1"
        expl = f"Smoothed yearly growth rate over {years} years."
        lim = "Needs positive start and end values; hides volatility between the two points."
        if period != "annual":
            metrics.append(_metric(key, name, "Growth", "percent", None, formula, expl, lim,
                                   reason="CAGR is only computed on the annual view."))
            return
        if p is None or periods.index(p) - years < 0:
            have = len(periods)
            metrics.append(_metric(key, name, "Growth", "percent", p, formula, expl, lim,
                                   reason=f"Needs {years + 1} annual observations; provider returned {have}."))
            return
        start_p = periods[periods.index(p) - years]
        v, reason = cagr(getter(start_p), getter(p), years)
        metrics.append(_metric(key, name, "Growth", "percent", f"{start_p} to {p}", formula, expl, lim, value=v,
                               reason=reason, not_meaningful=(v is None and reason is not None and "not meaningful" in reason)))

    for years in (3, 5):
        cagr_metric(f"revenue_cagr_{years}y", f"Revenue CAGR ({years}y)", rev, years)
        cagr_metric(f"net_income_cagr_{years}y", f"Net income CAGR ({years}y)",
                    lambda q: val(income, "net_income", q), years)

    return {"latest_period": p, "is_financial": fin, "metrics": metrics, "notes": notes}


def _one_year_before(today_iso: Optional[str]) -> str:
    from datetime import date, timedelta

    today = date.fromisoformat(today_iso) if today_iso else date.today()
    return (today - timedelta(days=365)).isoformat()


# --------------------------------------------- growth / profitability series --


def build_analysis(stmts: Dict[str, Statement], period: str, dividends: Optional[List[Dict[str, Any]]],
                   info: Dict[str, Any]) -> Dict[str, Any]:
    income, balance, cash = stmts["income"], stmts["balance"], stmts["cashflow"]
    periods = income.get("periods", [])
    lag = lag_for(period)
    lag_text = "same quarter in the prior year" if period == "quarterly" else "previous fiscal year"
    fin = is_financial_company(info.get("sector"), info.get("industry"))

    def rev(q): return val(income, "revenue", q)

    def eps(q):
        v = val(income, "diluted_eps", q)
        return v if v is not None else val(income, "basic_eps", q)

    def roe(q):
        eq = val(balance, "total_equity", q)
        return safe_div(val(income, "net_income", q), eq) if eq and eq > 0 else None

    def roce(q):
        e = ebit(income, q)
        ta, cl = val(balance, "total_assets", q), val(balance, "current_liabilities", q)
        return e / (ta - cl) if e is not None and ta is not None and cl is not None and ta - cl > 0 else None

    series = [
        ("revenue_growth", "Revenue growth", "percent", yoy_points(periods, rev, lag),
         f"Compared with the {lag_text}. Not shown where the earlier period was zero/negative."),
        ("net_income_growth", "Net profit growth", "percent",
         yoy_points(periods, lambda q: val(income, "net_income", q), lag),
         f"Compared with the {lag_text}. Not meaningful when the earlier-period profit was zero or negative."),
        ("eps_growth", "EPS growth", "percent", yoy_points(periods, eps, lag), f"Compared with the {lag_text}."),
        ("operating_margin", "Operating margin", "percent",
         _points(periods, lambda q: safe_div(val(income, "operating_income", q), rev(q)) if (rev(q) or 0) > 0 else None),
         "Operating income / Revenue for each period."),
        ("net_margin", "Net profit margin", "percent",
         _points(periods, lambda q: safe_div(val(income, "net_income", q), rev(q)) if (rev(q) or 0) > 0 else None),
         "Net income / Revenue for each period."),
        ("roe", "Return on equity", "percent", _points(periods, roe),
         "Net income / period-end equity" + ("; quarterly values are not annualised." if period == "quarterly" else ".")),
        ("operating_cash_flow", "Operating cash flow", "currency",
         _points(cash.get("periods", []), lambda q: val(cash, "operating_cash_flow", q)), "Reported by the provider."),
        ("free_cash_flow", "Free cash flow", "currency",
         _points(cash.get("periods", []), lambda q: free_cash_flow(cash, q)[0]),
         "Reported, or Operating cash flow - |Capex| where not reported."),
        ("total_debt", "Total debt", "currency",
         _points(balance.get("periods", []), lambda q: total_debt(balance, q)), "Period-end balance."),
        ("asset_growth", "Asset growth", "percent",
         yoy_points(balance.get("periods", []), lambda q: val(balance, "total_assets", q), lag),
         f"Total assets vs the {lag_text}."),
    ]
    if not fin:
        series.insert(6, ("roce", "Return on capital employed", "percent", _points(periods, roce),
                          "EBIT / (Total assets - Current liabilities), period-end."))
    out = [{"key": k, "label": l, "unit": u, "points": pts, "period_note": n} for k, l, u, pts, n in series]

    if dividends:
        by_year: Dict[str, float] = {}
        for d in dividends:
            if d.get("amount") is not None:
                by_year[d["date"][:4]] = by_year.get(d["date"][:4], 0.0) + d["amount"]
        years = sorted(by_year)[-8:]
        out.append({"key": "dividends", "label": "Dividends per share (calendar year)", "unit": "per_share",
                    "points": [{"period": y, "value": by_year[y]} for y in years],
                    "period_note": "Sum of dividends paid per share in each calendar year, as recorded by the provider."})
    return {"period": period, "series": out}
