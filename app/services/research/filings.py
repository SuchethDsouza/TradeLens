"""Filings & news resources.

Honesty rules for this module
-----------------------------
* Yahoo Finance (yfinance) does NOT supply annual reports, exchange filings, transcripts
  or shareholding patterns. We do not scrape NSE/BSE or anyone else.
* ``official_sources`` is therefore a *directory of links* to the exchange / regulator pages
  where the user can find those documents. They open the generic search/listing pages;
  exchanges change URLs occasionally, so each link is labelled as a starting point.
* ``news`` and ``corporate_actions`` come from the provider only when it returned them. News
  items are headlines with links to the publisher; we do not store or redistribute article text.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from .utils.symbols import split_symbol
from .utils.urls import safe_http_url

LIMITATIONS = [
    "Annual reports, quarterly results, investor presentations, earnings-call transcripts and exchange "
    "announcements are not available through this module's data provider. Use the official source links.",
    "Official-source links open the exchange/regulator listing pages; search for the company there. These are "
    "starting points and may change if the exchanges reorganise their sites.",
    "News headlines (when shown) come from Yahoo Finance via yfinance and link to the original publisher. "
    "Coverage is limited and not guaranteed to be complete or timely.",
    "Corporate actions listed are dividends and splits recorded by the provider; bonus issues, rights issues, "
    "acquisitions, fundraising and credit-rating changes are not retrieved.",
]


def _source(title, publisher, doc_type, url, description) -> Dict[str, Any]:
    return {"title": title, "date": None, "publisher": publisher, "doc_type": doc_type, "url": url,
            "description": description}


def official_sources(symbol: str, website: Optional[str]) -> List[Dict[str, Any]]:
    code, suffix = split_symbol(symbol)
    items: List[Dict[str, Any]] = []
    if suffix in (None, "NS"):
        nse_quote = f"https://www.nseindia.com/get-quotes/equity?symbol={quote(code, safe='')}"
        items += [
            _source(f"NSE quote page for {code}", "NSE India", "Exchange page", nse_quote,
                    "Exchange quote page for this company. Open it, then use the Corporate Filings tabs."),
            _source("NSE corporate announcements", "NSE India", "Exchange filings",
                    "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                    "Search by company to read official announcements and disclosures."),
            _source("NSE financial results", "NSE India", "Quarterly results",
                    "https://www.nseindia.com/companies-listing/corporate-filings-financial-results",
                    "Filed quarterly/annual financial results."),
            _source("NSE annual reports", "NSE India", "Annual reports",
                    "https://www.nseindia.com/companies-listing/corporate-filings-annual-reports",
                    "Annual reports submitted to the exchange."),
            _source("NSE shareholding patterns", "NSE India", "Ownership disclosures",
                    "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern",
                    "Promoter, institutional and public shareholding, including pledged shares."),
        ]
    items += [
        _source("BSE corporate announcements", "BSE India", "Exchange filings",
                "https://www.bseindia.com/corporates/ann.html",
                "Search by company or scrip code for announcements and results filed on BSE."),
        _source("SEBI - Securities and Exchange Board of India", "SEBI", "Regulator",
                "https://www.sebi.gov.in/", "Regulator publications, orders and circulars."),
        _source("SEBI Investor website", "SEBI", "Investor education",
                "https://investor.sebi.gov.in/", "Investor-education material from the regulator."),
    ]
    site = safe_http_url(website, https_only=False)
    if site:
        items.insert(0, _source("Company website (investor-relations section)", "Company", "Company website", site,
                                "Look for 'Investors' or 'Investor Relations' for annual reports, presentations and "
                                "earnings-call transcripts."))
    return items


def build_filings(symbol: str, info: Dict[str, Any], news: Optional[List[Dict[str, Any]]],
                  corporate: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    news_items = []
    for n in news or []:
        url = safe_http_url(n.get("url"))
        if not url or not n.get("title"):
            continue
        news_items.append({"title": str(n["title"])[:300], "date": n.get("date"),
                           "publisher": n.get("publisher") or "Unknown publisher", "doc_type": "News",
                           "url": url, "description": (n.get("summary") or "")[:400] or None})
    actions: List[Dict[str, Any]] = []
    currency = info.get("currency") or ""
    if corporate:
        for d in reversed(corporate.get("dividends", [])[-12:]):
            actions.append({"title": f"Dividend: {d['amount']:g} {currency} per share".strip(), "date": d["date"],
                            "publisher": "Yahoo Finance (via yfinance)", "doc_type": "Dividend", "url": None,
                            "description": "Cash dividend recorded by the data provider. Confirm details in the "
                                           "company's exchange announcement."})
        for s in reversed(corporate.get("splits", [])[-6:]):
            actions.append({"title": f"Stock split, ratio {s['ratio']:g}:1", "date": s["date"],
                            "publisher": "Yahoo Finance (via yfinance)", "doc_type": "Stock split", "url": None,
                            "description": "Split recorded by the data provider. Confirm in the exchange announcement."})
    actions.sort(key=lambda a: a["date"] or "", reverse=True)
    return {"symbol": symbol, "official_sources": official_sources(symbol, info.get("website")),
            "company_documents": [], "corporate_actions": actions, "news": news_items,
            "limitations": LIMITATIONS}
