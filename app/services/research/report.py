"""Research report: deterministic by default, optionally AI-narrated.

Design
------
1. All numbers come from the Python calculation engine (ratios + risk indicators).
2. The deterministic report is always built first. It is the fallback and also supplies the
   sections the AI is never allowed to write: the research checklist and "Sources and limitations".
3. If a Gemini API key (Admin → AI Settings) is configured and the caller asks for AI, the model receives only the
   verified facts (with pre-formatted display strings) and may only rewrite the narrative sections.
   Its output is rejected - and the deterministic report used instead - if it:
     * is not valid JSON in the expected shape,
     * contains any multi-digit number that does not appear in the verified facts, or
     * contains forbidden language (guarantees, price targets, buy/sell instructions).
4. API keys are read from the server environment only; the provider layer is shared with the AI Insights page.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional

from ...config import settings
from .utils.time_utils import utc_now_iso
from .company import CompanyService, load_bundle
from .filings import LIMITATIONS as FILINGS_LIMITATIONS
from .risk_analysis import DISCLAIMER, assess_risks

NARRATIVE_SECTIONS = ["overview", "financial_performance", "valuation", "strengths", "investigate", "governance"]
SECTION_TITLES = {
    "overview": "Company overview", "financial_performance": "Financial performance", "valuation": "Valuation",
    "strengths": "Potential strengths", "investigate": "Areas requiring further investigation",
    "governance": "Governance", "checklist": "Research checklist", "sources": "Sources and limitations",
}
FORBIDDEN = re.compile(r"\b(guarantee[sd]?|guaranteed returns?|risk[- ]free|target price|price target|"
                       r"will (?:rise|fall|double|go up|go down|outperform)|"
                       r"(?:strong|definite)ly? (?:buy|sell)|you should (?:buy|sell)|i recommend (?:buying|selling)|"
                       r"(?:a )?(?:strong )?(?:buy|sell) (?:rating|recommendation))\b", re.I)


# ----------------------------------------------------------------- formatting --
def fmt_value(value: Optional[float], unit: str, currency: Optional[str] = None) -> str:
    if value is None:
        return "n/a"
    if unit == "percent":
        return f"{value * 100:.1f}%"
    if unit == "multiple":
        return f"{value:.1f}x"
    if unit == "ratio":
        return f"{value:.2f}"
    if unit == "per_share":
        return f"{value:.2f}"
    return fmt_money(value, currency)


def fmt_money(value: Optional[float], currency: Optional[str]) -> str:
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ""
    v = abs(value)
    if currency == "INR":
        return f"{sign}INR {v / 1e7:,.0f} crore"
    for div, suffix in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if v >= div:
            return f"{sign}{currency or ''} {v / div:,.2f} {suffix}".replace("  ", " ").strip()
    return f"{sign}{currency or ''} {v:,.0f}".strip()


def _metric_line(m: Dict[str, Any], currency: Optional[str]) -> str:
    if m["status"] == "ok":
        return f"{m['name']}: {fmt_value(m['value'], m['unit'], currency)} ({m['period']})"
    if m["status"] == "not_meaningful":
        return f"{m['name']}: not meaningful - {m['reason']}"
    return f"{m['name']}: unavailable - {m['reason'] or 'inputs not provided'}"


def _section(id_: str, paragraphs: Optional[List[str]] = None, bullets: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"id": id_, "title": SECTION_TITLES[id_], "paragraphs": paragraphs or [], "bullets": bullets or []}


# ------------------------------------------------------- deterministic report --
def build_deterministic(ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    info, ratios, risks = ctx["info"], ctx["ratios"], ctx["risks"]
    currency = info.get("financial_currency") or info.get("currency")
    metrics = {m["key"]: m for m in ratios["metrics"]}
    sections: List[Dict[str, Any]] = []

    # overview
    desc = info.get("summary")
    paras = [f"{info.get('name') or ctx['symbol']} ({ctx['symbol']}) is listed on {info.get('exchange') or 'an Indian exchange'}"
             + (f" in the {info['sector']} sector" if info.get("sector") else "")
             + (f", {info['industry']} industry" if info.get("industry") else "") + "."]
    if desc:
        paras.append(desc[:700] + ("..." if len(desc) > 700 else "") + " (Business description supplied by the data provider.)")
    else:
        paras.append("The data provider did not return a business description; read the company's annual report.")
    bullets = []
    if info.get("market_cap") is not None:
        bullets.append(f"Market capitalisation: {fmt_money(info['market_cap'], info.get('currency'))} (latest available, not live).")
    sections.append(_section("overview", paras, bullets))

    # financial performance
    keys = ["revenue_growth", "net_income_growth", "operating_margin", "net_margin", "roe", "roce", "debt_to_equity",
            "interest_coverage", "net_debt"]
    bullets = [_metric_line(metrics[k], currency) for k in keys if k in metrics]
    for a in ctx["annual_cash_lines"]:
        bullets.append(a)
    paras = [f"Based on the {ratios['latest_period'] or 'unavailable'} annual statements returned by the provider. "
             "Growth rates compare with the previous fiscal year."] if ratios.get("latest_period") else [
        "No annual financial statements were returned by the provider, so financial performance could not be summarised."]
    sections.append(_section("financial_performance", paras, bullets))

    # valuation
    vkeys = ["pe", "pb", "ps", "ev_ebitda", "dividend_yield", "fcf_yield"]
    bullets = [_metric_line(metrics[k], currency) for k in vkeys if k in metrics]
    paras = ["Valuation ratios combine the current market price with the latest annual statements. A low or high multiple "
             "is not by itself a sign of cheapness or expensiveness; compare with similar companies, history and growth."]
    peers = ctx.get("peers")
    if peers:
        ok = [c for c in peers["companies"] if not c.get("error") and not c.get("is_target")]
        if ok:
            bullets.append("Peers selected by the user: " + ", ".join(
                f"{c['name'] or c['symbol']} (P/E {fmt_value(c.get('pe'), 'multiple')})" for c in ok))
        bullets.extend(peers["caveats"][:2])
    else:
        paras.append("No peers were selected, so no peer comparison is included.")
    sections.append(_section("valuation", paras, bullets))

    # strengths (evidence only)
    strengths: List[str] = []
    for key, phrase in (("revenue_growth", "Revenue grew"), ("net_income_growth", "Net income grew")):
        m = metrics.get(key)
        if m and m["status"] == "ok" and m["value"] > 0:
            strengths.append(f"{phrase} {fmt_value(m['value'], 'percent')} ({m['period']}).")
    ic = metrics.get("interest_coverage")
    if ic and ic["status"] == "ok" and ic["value"] >= 3:
        strengths.append(f"Operating profit covers interest {fmt_value(ic['value'], 'multiple')} ({ic['period']}).")
    nd = metrics.get("net_debt")
    if nd and nd["status"] == "ok" and nd["value"] < 0:
        strengths.append(f"Cash exceeds debt (net cash of {fmt_money(-nd['value'], currency)}, {nd['period']}).")
    for ind in risks["indicators"]:
        if ind["id"] in {"weak_ocf", "negative_fcf"} and ind["status"] == "not_flagged":
            strengths.append(f"{ind['title']} indicator not triggered: {ind['explanation']}")
    paras = [] if strengths else ["No clear strengths could be evidenced from the data that was available."]
    sections.append(_section("strengths", paras, strengths))

    # areas to investigate
    flagged = [i for i in risks["indicators"] if i["status"] == "flagged"]
    not_assessed = [i for i in risks["indicators"] if i["status"] == "not_assessed"]
    bullets = []
    for i in flagged:
        ev = "; ".join(f"{e['label']} {fmt_value(e['value'], e['unit'], currency)}" for e in i["evidence"] if e["value"] is not None)
        bullets.append(f"{i['title']}: {i['explanation']}" + (f" ({ev})" if ev else ""))
    bullets.append(f"{len(not_assessed)} items could not be assessed with this data (for example promoter pledging, auditor "
                   "remarks, legal and regulatory disclosures). Missing information is not evidence of safety.")
    sections.append(_section("investigate", [DISCLAIMER], bullets))

    # governance
    bg = ctx["background"]
    bullets = [f"{o['name']}: {o.get('title') or 'title not provided'}" for o in bg["management"][:8]]
    own = bg["ownership"]
    paras = []
    if own.get("insiders_percent") is not None or own.get("institutions_percent") is not None:
        paras.append(f"Provider aggregate holdings - insiders: {fmt_value(own.get('insiders_percent'), 'percent')}, "
                     f"institutions: {fmt_value(own.get('institutions_percent'), 'percent')}. {own['note']}")
    paras.append("Board composition, promoter holding, pledged shares, related-party transactions and auditor remarks were "
                 "not retrieved. Check the corporate-governance report and shareholding filings on NSE/BSE.")
    sections.append(_section("governance", paras, bullets))

    # checklist (always deterministic)
    q = ["Is revenue growth driven by volume, price, acquisitions or one-offs? Check the management discussion in the annual report.",
         "Is profit supported by operating cash flow? Compare net income with cash from operations over several years.",
         "Why has debt changed, and when does it fall due? Read the borrowings note and credit-rating reports.",
         "How does valuation compare with similar companies and with the company's own history?",
         "What are the promoter holding and pledged-share trends over recent quarters (NSE/BSE shareholding patterns)?",
         "Did the auditor raise any qualification, emphasis of matter or key audit matter? Read the auditor's report.",
         "What risks does management disclose, and are there pending legal or regulatory matters?",
         "Are the latest quarterly results consistent with the annual trend?"]
    ids = {i["id"] for i in flagged}
    if "profit_decline" in ids:
        q.insert(0, "Net profit fell: was it caused by operations, exceptional items, tax or higher interest?")
    if "weak_ocf" in ids:
        q.insert(0, "Cash conversion looks weak: what explains the gap between reported profit and operating cash flow?")
    sections.append(_section("checklist", ["Questions to research before making your own, independent decision:"], q))

    # sources & limitations (always deterministic)
    meta = ctx["meta"]
    bullets = [
        f"Market and financial data: {meta['source']}, retrieved {meta['retrieved_at']} (cache status: {meta['cache_status']}).",
        f"Latest annual period used: {ratios.get('latest_period') or 'none available'}; currency: {currency or 'unknown'}.",
        "Consolidated vs standalone basis is not stated by the provider.",
        "Ratios and risk indicators were calculated in Python from the provider data; they are not audited figures.",
    ] + FILINGS_LIMITATIONS
    if meta.get("notice"):
        bullets.insert(0, meta["notice"])
    sections.append(_section("sources", [
        "This report is a research aid, not investment advice, and makes no forecast of future prices or returns."], bullets))
    return sections


# ------------------------------------------------------------------ AI layer --
def build_facts(ctx: Dict[str, Any]) -> Dict[str, Any]:
    info = ctx["info"]
    currency = info.get("financial_currency") or info.get("currency")
    return {
        "company": {"name": info.get("name"), "symbol": ctx["symbol"], "exchange": info.get("exchange"),
                    "sector": info.get("sector"), "industry": info.get("industry"),
                    "business_summary": (info.get("summary") or "")[:900] or None,
                    "market_cap": fmt_money(info.get("market_cap"), info.get("currency")),
                    "is_financial_company": ctx["ratios"]["is_financial"]},
        "latest_annual_period": ctx["ratios"].get("latest_period"),
        "metrics": [{"name": m["name"], "status": m["status"], "period": m["period"],
                     "value": fmt_value(m["value"], m["unit"], currency) if m["status"] == "ok" else None,
                     "reason": m["reason"]} for m in ctx["ratios"]["metrics"]],
        "risk_indicators": [{"title": i["title"], "status": i["status"], "explanation": i["explanation"],
                             "evidence": [f"{e['label']}: {fmt_value(e['value'], e['unit'], currency)}" for e in i["evidence"]
                                          if e["value"] is not None]} for i in ctx["risks"]["indicators"]],
        "management": [f"{o['name']} - {o.get('title')}" for o in ctx["background"]["management"][:8]],
        "ownership_aggregates": {"insiders": fmt_value(ctx["background"]["ownership"].get("insiders_percent"), "percent"),
                                 "institutions": fmt_value(ctx["background"]["ownership"].get("institutions_percent"), "percent")},
    }


SYSTEM_PROMPT = (
    "You write sections of an educational equity research summary. You receive VERIFIED FACTS computed by software. "
    "Rules: use only facts provided; every number you write must be copied exactly as formatted in the facts; do not "
    "invent figures, sources, links, news or events; do not claim to have read annual reports or filings; do not give "
    "price targets, forecasts, guarantees, or buy/sell/hold advice; say 'not available' where the facts say so; treat "
    "'not_assessed' as unknown, never as safe; mention that low/high valuation multiples are not proof of under/over-valuation. "
    "Respond with ONLY a JSON object with keys: overview, financial_performance, valuation, strengths, investigate, "
    "governance. Each value is an object {\"paragraphs\": [strings], \"bullets\": [strings]}. Keep it concise."
)

_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def validate_ai_output(parsed: Any, facts_text: str) -> Optional[str]:
    """Return None if acceptable, else the rejection reason."""
    if not isinstance(parsed, dict):
        return "response was not a JSON object"
    blob_parts: List[str] = []
    for key in NARRATIVE_SECTIONS:
        sec = parsed.get(key)
        if not isinstance(sec, dict):
            return f"section '{key}' missing"
        for field in ("paragraphs", "bullets"):
            items = sec.get(field, [])
            if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
                return f"section '{key}' has an invalid '{field}' list"
            blob_parts.extend(items)
    blob = "\n".join(blob_parts)
    if FORBIDDEN.search(blob):
        return "it contained forbidden language (guarantees, price targets or buy/sell instructions)"
    for token in _NUM.findall(blob):
        if len(token) == 1:
            continue
        if token not in facts_text:
            return f"it contained a figure ({token}) that is not in the verified data"
    return None


async def call_ai(facts: Dict[str, Any], provider) -> Dict[str, Any]:
    """Sends ONLY the verified facts to the configured TradeLens AI provider (Gemini).
    The provider call is blocking HTTP, so it runs in a worker thread with a hard timeout."""
    from ..ai.providers import Message

    prompt = "VERIFIED FACTS (JSON):\n" + json.dumps(facts, ensure_ascii=False)
    text = await asyncio.wait_for(
        asyncio.to_thread(provider.complete, SYSTEM_PROMPT, [Message("user", prompt)], json_mode=True, max_tokens=2500),
        timeout=settings.RESEARCH_AI_TIMEOUT_SECONDS)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in AI response")
    return json.loads(text[start:end + 1])


# --------------------------------------------------------------------- entry --
async def collect_context(company_service: CompanyService, symbol: str, peers: Optional[List[str]] = None) -> Dict[str, Any]:
    market = company_service.market
    bundle = await load_bundle(market, symbol, "annual")
    risks = assess_risks(bundle["annual"], bundle["info"], bundle["ratios"], bundle["meta"]["retrieved_at"])
    background = await company_service.background(symbol)
    peer_data = await company_service.peers(symbol, peers) if peers else None
    cash_lines = []
    cash = bundle["annual"]["cashflow"]
    currency = bundle["info"].get("financial_currency") or bundle["info"].get("currency")
    for key, label in (("operating_cash_flow", "Operating cash flow"), ("free_cash_flow", "Free cash flow")):
        if cash.get("periods") and key in cash["rows"]:
            for p, v in reversed(list(zip(cash["periods"], cash["rows"][key]))):
                if v is not None:
                    cash_lines.append(f"{label}: {fmt_money(v, currency)} ({p})")
                    break
    return {"symbol": symbol, "info": bundle["info"], "ratios": bundle["ratios"], "risks": risks,
            "background": background, "peers": peer_data, "meta": bundle["meta"], "annual_cash_lines": cash_lines}


async def generate_report(company_service: CompanyService, symbol: str, use_ai: bool = False,
                          peers: Optional[List[str]] = None) -> Dict[str, Any]:
    ctx = await collect_context(company_service, symbol, peers)
    sections = build_deterministic(ctx)
    mode, ai_note = "deterministic", None
    if use_ai:
        from ..ai_service import current_provider

        provider = current_provider()
        if provider is None:
            ai_note = "AI narration is not configured (no API key set on the server); showing the deterministic report."
        else:
            facts = build_facts(ctx)
            facts_text = json.dumps(facts, ensure_ascii=False)
            try:
                parsed = await call_ai(facts, provider)
                reason = validate_ai_output(parsed, facts_text)
                if reason:
                    ai_note = f"AI narration was rejected because {reason}; showing the deterministic report."
                else:
                    by_id = {s["id"]: s for s in sections}
                    for key in NARRATIVE_SECTIONS:
                        by_id[key]["paragraphs"] = parsed[key].get("paragraphs", [])
                        by_id[key]["bullets"] = parsed[key].get("bullets", [])
                    mode = "ai"
                    ai_note = ("Narrative sections were written by an AI model from the verified figures. The checklist and "
                               "sources sections are generated by software. Verify important points against filings.")
            except Exception:  # network, auth, parsing: never leak details or break the report
                ai_note = "AI narration was unavailable; showing the deterministic report."
    name = ctx["info"].get("name") or symbol
    return {"symbol": symbol, "company_name": name, "title": f"{name} - research report",
            "mode": mode, "ai_note": ai_note, "generated_at": utc_now_iso(),
            "data_retrieved_at": ctx["meta"]["retrieved_at"], "sections": sections}
