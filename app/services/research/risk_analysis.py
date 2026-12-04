"""Transparent, evidence-backed risk checklist.

Every indicator reports: category, explanation, supporting evidence (metric + period),
source and status. There is deliberately NO aggregate "health score".

Status values
  flagged       - the stated rule fired on the available data
  not_flagged   - data was available and the rule did not fire
  not_assessed  - data/disclosure could not be retrieved; this is NOT the same as "no risk"

Severity is attached only to the two indicators whose thresholds are stated below
(interest coverage and leverage). Those thresholds are common rules of thumb and vary by
industry; for everything else severity is None ("indicator only").
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from .financial_analysis import (
    Statement, ebit, free_cash_flow, growth, is_financial_company, latest_period, safe_div, total_debt, val,
)

DISCLAIMER = ("These indicators are prompts for further investigation. They are not proof of wrongdoing, "
              "financial distress, or a prediction of future losses or share-price moves.")
METHODOLOGY_NOTE = ("All quantitative indicators are computed in Python from the latest two ANNUAL statements the "
                    "provider returned. Rules and thresholds are shown on each indicator. Governance and legal items "
                    "that this data provider cannot supply are listed as 'not assessed'.")


def _ind(id_: str, category: str, title: str, status: str, explanation: str, rule: str,
         evidence: Optional[List[Dict[str, Any]]] = None, period: Optional[str] = None,
         severity: Optional[str] = None, source: str = "Calculated from provider financial statements") -> Dict[str, Any]:
    return {"id": id_, "category": category, "title": title, "status": status, "severity": severity,
            "explanation": explanation, "rule": rule, "evidence": evidence or [], "period": period, "source": source}


def _ev(label: str, value: Optional[float], unit: str, period: Optional[str]) -> Dict[str, Any]:
    return {"label": label, "value": value, "unit": unit, "period": period}


def assess_risks(annual: Dict[str, Statement], info: Dict[str, Any], ratios: Dict[str, Any],
                 data_retrieved_at: Optional[str], today_iso: Optional[str] = None,
                 peer_note: Optional[str] = None) -> Dict[str, Any]:
    income, balance, cash = annual["income"], annual["balance"], annual["cashflow"]
    periods = income.get("periods", [])
    fin = is_financial_company(info.get("sector"), info.get("industry"))
    out: List[Dict[str, Any]] = []
    cur = latest_period(income)
    prev = periods[periods.index(cur) - 1] if cur and periods.index(cur) >= 1 else None

    def no_data(id_, category, title, why):
        out.append(_ind(id_, category, title, "not_assessed", why, "Needs two annual periods of data."))

    # --- growth / profitability ---
    if cur and prev:
        label = f"{cur} vs {prev}"
        g, why = growth(val(income, "revenue", cur), val(income, "revenue", prev))
        if g is None:
            no_data("revenue_decline", "Growth", "Declining revenue", why or "Revenue data missing.")
        else:
            out.append(_ind("revenue_decline", "Growth", "Declining revenue", "flagged" if g < 0 else "not_flagged",
                            "Revenue fell compared with the previous fiscal year." if g < 0
                            else "Revenue did not fall versus the previous fiscal year.",
                            "Flag if latest annual revenue < previous annual revenue.",
                            [_ev("Revenue growth", g, "percent", label)], label))
        ni_c, ni_p = val(income, "net_income", cur), val(income, "net_income", prev)
        if ni_c is None or ni_p is None:
            no_data("profit_decline", "Profitability", "Declining profit", "Net income missing for one of the periods.")
        else:
            flagged = ni_c < ni_p
            g, _ = growth(ni_c, ni_p)
            out.append(_ind("profit_decline", "Profitability", "Declining profit", "flagged" if flagged else "not_flagged",
                            "Net income was lower than in the previous fiscal year." if flagged
                            else "Net income was not lower than in the previous fiscal year.",
                            "Flag if latest annual net income < previous annual net income (works for negative values too).",
                            [_ev("Net income (latest)", ni_c, "currency", cur), _ev("Net income (previous)", ni_p, "currency", prev),
                             _ev("Growth", g, "percent", label)], label))
        rc, rp = val(income, "revenue", cur), val(income, "revenue", prev)
        mc, mp = (safe_div(val(income, "operating_income", cur), rc) if (rc or 0) > 0 else None,
                  safe_div(val(income, "operating_income", prev), rp) if (rp or 0) > 0 else None)
        if mc is None or mp is None:
            no_data("margin_decline", "Profitability", "Falling operating margin", "Operating income or revenue missing.")
        else:
            drop = mc - mp
            out.append(_ind("margin_decline", "Profitability", "Falling operating margin",
                            "flagged" if drop <= -0.02 else "not_flagged",
                            "Operating margin fell by at least 2 percentage points." if drop <= -0.02
                            else "Operating margin did not fall by 2 percentage points or more.",
                            "Flag if operating margin fell by >= 2 percentage points year over year.",
                            [_ev("Operating margin (latest)", mc, "percent", cur), _ev("Operating margin (previous)", mp, "percent", prev)],
                            label))
    else:
        for id_, cat, title in [("revenue_decline", "Growth", "Declining revenue"),
                                ("profit_decline", "Profitability", "Declining profit"),
                                ("margin_decline", "Profitability", "Falling operating margin")]:
            no_data(id_, cat, title, "Fewer than two annual income-statement periods were available.")

    # --- cash flow ---
    cash_p = latest_period(cash, ("operating_cash_flow", "free_cash_flow"))
    if cash_p:
        ocf = val(cash, "operating_cash_flow", cash_p)
        ni = val(income, "net_income", cash_p)
        if ocf is None:
            no_data("weak_ocf", "Cash flow", "Weak operating cash flow", "Operating cash flow missing.")
        else:
            weak = ocf < 0 or (ni is not None and ni > 0 and ocf < 0.5 * ni)
            out.append(_ind("weak_ocf", "Cash flow", "Weak operating cash flow", "flagged" if weak else "not_flagged",
                            "Operating cash flow is negative, or under half of reported net profit (profit not converting to cash)."
                            if weak else "Operating cash flow is positive and not far below reported profit.",
                            "Flag if operating cash flow < 0, or < 50% of net income when net income > 0.",
                            [_ev("Operating cash flow", ocf, "currency", cash_p), _ev("Net income", ni, "currency", cash_p)],
                            cash_p))
        f, _ = free_cash_flow(cash, cash_p)
        if f is None:
            no_data("negative_fcf", "Cash flow", "Negative free cash flow", "Free cash flow or its inputs missing.")
        else:
            out.append(_ind("negative_fcf", "Cash flow", "Negative free cash flow", "flagged" if f < 0 else "not_flagged",
                            "Free cash flow is negative; growth capex may explain it, so check what the spending is for."
                            if f < 0 else "Free cash flow is not negative.",
                            "Flag if free cash flow < 0 (definition: operating cash flow - |capex| unless reported).",
                            [_ev("Free cash flow", f, "currency", cash_p)], cash_p))
    else:
        no_data("weak_ocf", "Cash flow", "Weak operating cash flow", "No cash-flow statement available.")
        no_data("negative_fcf", "Cash flow", "Negative free cash flow", "No cash-flow statement available.")

    # --- debt ---
    bal_cur = latest_period(balance, ("total_assets", "total_debt"))
    bal_prev = (balance["periods"][balance["periods"].index(bal_cur) - 1]
                if bal_cur and balance["periods"].index(bal_cur) >= 1 else None)
    if fin:
        out.append(_ind("debt_metrics", "Debt", "Debt, leverage and interest-coverage indicators", "not_assessed",
                        "Not applied to banks and financial companies: borrowing is part of their business model and needs "
                        "sector-specific measures (capital adequacy, asset quality) that this provider does not supply.",
                        "Skipped for financial companies."))
    else:
        if bal_cur and bal_prev:
            d_c, d_p = total_debt(balance, bal_cur), total_debt(balance, bal_prev)
            g, why = growth(d_c, d_p)
            if g is None:
                no_data("rising_debt", "Debt", "Rising debt", why or "Debt data missing.")
            else:
                out.append(_ind("rising_debt", "Debt", "Rising debt", "flagged" if g > 0.2 else "not_flagged",
                                "Total debt grew by more than 20% in a year." if g > 0.2
                                else "Total debt did not grow by more than 20%.",
                                "Flag if total debt grew > 20% year over year.",
                                [_ev("Total debt (latest)", d_c, "currency", bal_cur),
                                 _ev("Total debt (previous)", d_p, "currency", bal_prev), _ev("Growth", g, "percent", bal_cur)],
                                bal_cur))
        else:
            no_data("rising_debt", "Debt", "Rising debt", "Fewer than two balance-sheet periods available.")
        ic = next((m for m in ratios.get("metrics", []) if m["key"] == "interest_coverage"), None)
        if ic and ic["value"] is not None:
            v = ic["value"]
            sev = "high" if v < 1.5 else ("moderate" if v < 3 else None)
            out.append(_ind("interest_coverage", "Debt", "Weak interest coverage", "flagged" if sev else "not_flagged",
                            "Operating profit covers interest costs by a thin margin." if sev
                            else "Operating profit comfortably covers interest costs.",
                            "Severity: high if EBIT/interest < 1.5x, moderate if < 3x (rules of thumb; vary by industry).",
                            [_ev("Interest coverage", v, "multiple", ic["period"])], ic["period"], severity=sev))
        else:
            no_data("interest_coverage", "Debt", "Weak interest coverage",
                    (ic or {}).get("reason") or "Interest or EBIT data missing.")
        de = next((m for m in ratios.get("metrics", []) if m["key"] == "debt_to_equity"), None)
        if de and de["value"] is not None:
            v = de["value"]
            sev = "high" if v > 2 else ("moderate" if v > 1 else None)
            out.append(_ind("leverage", "Debt", "High leverage", "flagged" if sev else "not_flagged",
                            "Debt is large relative to equity." if sev else "Debt is modest relative to equity.",
                            "Severity: high if debt/equity > 2, moderate if > 1 (rules of thumb; vary by industry).",
                            [_ev("Debt-to-equity", v, "ratio", de["period"])], de["period"], severity=sev))
        else:
            no_data("leverage", "Debt", "High leverage", (de or {}).get("reason") or "Debt or equity data missing.")

    # --- valuation vs peers ---
    out.append(_ind("peer_valuation", "Valuation", "Valuation substantially different from peers", "not_assessed",
                    peer_note or "Not assessed automatically: requires a consistent peer set. Use the Competitor Comparison "
                    "page, pick comparable companies manually and compare P/E, P/B and EV/EBITDA yourself.",
                    "Needs a user-selected peer group."))

    # --- governance / disclosures we cannot retrieve ---
    for id_, title, why in [
        ("promoter_pledging", "Significant promoter pledging",
         "Promoter shareholding and pledged shares are exchange disclosures that Yahoo Finance data does not provide. "
         "Check the NSE/BSE shareholding-pattern filings."),
        ("ownership_change", "Material changes in ownership",
         "Ownership history is not available from this provider. Check quarterly shareholding patterns on NSE/BSE."),
        ("auditor", "Auditor qualifications, resignations or emphasis of matter",
         "Audit reports are not available from this provider. Read the auditor's report in the annual report."),
        ("legal_regulatory", "Legal or regulatory disclosures",
         "Litigation and regulatory actions are not retrieved. Check exchange announcements and SEBI orders."),
    ]:
        out.append(_ind(id_, "Governance", title, "not_assessed", why, "Requires official filings not retrieved by this module.",
                        source="Not retrieved"))

    # --- data quality ---
    today = date.fromisoformat(today_iso) if today_iso else date.today()
    if cur:
        age_days = (today - date.fromisoformat(cur)).days
        stale = age_days > 548
        out.append(_ind("stale_data", "Data quality", "Stale financial data", "flagged" if stale else "not_flagged",
                        f"The latest annual statement the provider returned is for the period ending {cur} ({age_days} days ago)."
                        if stale else f"Latest annual statement period ending {cur} is reasonably recent.",
                        "Flag if the latest annual period ended more than ~18 months ago.",
                        [_ev("Days since period end", float(age_days), "days", cur)], cur,
                        source="Provider retrieval " + (data_retrieved_at or "unknown")))
    else:
        out.append(_ind("stale_data", "Data quality", "Missing financial data", "flagged",
                        "No annual financial statements were returned by the provider. Missing data is not evidence of safety.",
                        "Flag if no annual statements are available."))
    cur_c, cur_f = info.get("currency"), info.get("financial_currency")
    if cur_c and cur_f and cur_c != cur_f:
        out.append(_ind("currency_conflict", "Data quality", "Price and reporting currencies differ", "flagged",
                        f"Prices are in {cur_c} but financials are in {cur_f}; valuation ratios were not computed.",
                        "Flag if price currency != reporting currency."))
    missing = [m["name"] for m in ratios.get("metrics", []) if m["status"] == "unavailable"]
    if missing:
        out.append(_ind("missing_metrics", "Data quality", "Some metrics could not be calculated", "flagged",
                        "These ratios lacked inputs from the provider: " + ", ".join(missing[:8]) +
                        (" and others." if len(missing) > 8 else "."),
                        "Flag if any ratio status is 'unavailable'.", period=ratios.get("latest_period")))

    counts = {s: sum(1 for i in out if i["status"] == s) for s in ("flagged", "not_flagged", "not_assessed")}
    return {"indicators": out,
            "summary": {**counts, "note": "Counts are not a score. 'Not assessed' means the module could not check it."},
            "disclaimer": DISCLAIMER, "methodology_note": METHODOLOGY_NOTE}
