"""Maintainable company-symbol catalogue.

Yahoo Finance has no complete NSE/BSE directory endpoint we can rely on, and an NSE
ticker does not always equal the Yahoo ticker. This catalogue is a *starter list* of
NSE-listed companies mapped to their Yahoo Finance symbols. To add coverage, append
rows here; search also falls back to Yahoo's own search endpoint (see
``CompanyService.search``) for names outside this list.

Row format: (nse_code, company name, yahoo_symbol, sector)
"""
from __future__ import annotations

from typing import Dict, List, Optional

_ROWS = [
    ("RELIANCE", "Reliance Industries Limited", "RELIANCE.NS", "Energy"),
    ("TCS", "Tata Consultancy Services Limited", "TCS.NS", "Technology"),
    ("HDFCBANK", "HDFC Bank Limited", "HDFCBANK.NS", "Financial Services"),
    ("INFY", "Infosys Limited", "INFY.NS", "Technology"),
    ("ICICIBANK", "ICICI Bank Limited", "ICICIBANK.NS", "Financial Services"),
    ("HINDUNILVR", "Hindustan Unilever Limited", "HINDUNILVR.NS", "Consumer Defensive"),
    ("ITC", "ITC Limited", "ITC.NS", "Consumer Defensive"),
    ("SBIN", "State Bank of India", "SBIN.NS", "Financial Services"),
    ("BHARTIARTL", "Bharti Airtel Limited", "BHARTIARTL.NS", "Communication Services"),
    ("KOTAKBANK", "Kotak Mahindra Bank Limited", "KOTAKBANK.NS", "Financial Services"),
    ("LT", "Larsen & Toubro Limited", "LT.NS", "Industrials"),
    ("AXISBANK", "Axis Bank Limited", "AXISBANK.NS", "Financial Services"),
    ("ASIANPAINT", "Asian Paints Limited", "ASIANPAINT.NS", "Basic Materials"),
    ("MARUTI", "Maruti Suzuki India Limited", "MARUTI.NS", "Consumer Cyclical"),
    ("SUNPHARMA", "Sun Pharmaceutical Industries Limited", "SUNPHARMA.NS", "Healthcare"),
    ("TITAN", "Titan Company Limited", "TITAN.NS", "Consumer Cyclical"),
    ("BAJFINANCE", "Bajaj Finance Limited", "BAJFINANCE.NS", "Financial Services"),
    ("WIPRO", "Wipro Limited", "WIPRO.NS", "Technology"),
    ("HCLTECH", "HCL Technologies Limited", "HCLTECH.NS", "Technology"),
    ("ULTRACEMCO", "UltraTech Cement Limited", "ULTRACEMCO.NS", "Basic Materials"),
    ("NESTLEIND", "Nestle India Limited", "NESTLEIND.NS", "Consumer Defensive"),
    ("ONGC", "Oil and Natural Gas Corporation Limited", "ONGC.NS", "Energy"),
    ("NTPC", "NTPC Limited", "NTPC.NS", "Utilities"),
    ("POWERGRID", "Power Grid Corporation of India Limited", "POWERGRID.NS", "Utilities"),
    ("TATAMOTORS", "Tata Motors Limited", "TATAMOTORS.NS", "Consumer Cyclical"),
    ("TATASTEEL", "Tata Steel Limited", "TATASTEEL.NS", "Basic Materials"),
    ("M&M", "Mahindra & Mahindra Limited", "M&M.NS", "Consumer Cyclical"),
    ("ADANIENT", "Adani Enterprises Limited", "ADANIENT.NS", "Industrials"),
    ("COALINDIA", "Coal India Limited", "COALINDIA.NS", "Energy"),
    ("TECHM", "Tech Mahindra Limited", "TECHM.NS", "Technology"),
    ("DRREDDY", "Dr. Reddy's Laboratories Limited", "DRREDDY.NS", "Healthcare"),
    ("CIPLA", "Cipla Limited", "CIPLA.NS", "Healthcare"),
    ("BAJAJFINSV", "Bajaj Finserv Limited", "BAJAJFINSV.NS", "Financial Services"),
    ("HINDALCO", "Hindalco Industries Limited", "HINDALCO.NS", "Basic Materials"),
    ("JSWSTEEL", "JSW Steel Limited", "JSWSTEEL.NS", "Basic Materials"),
    ("GRASIM", "Grasim Industries Limited", "GRASIM.NS", "Basic Materials"),
    ("EICHERMOT", "Eicher Motors Limited", "EICHERMOT.NS", "Consumer Cyclical"),
    ("BRITANNIA", "Britannia Industries Limited", "BRITANNIA.NS", "Consumer Defensive"),
    ("DIVISLAB", "Divi's Laboratories Limited", "DIVISLAB.NS", "Healthcare"),
    ("HEROMOTOCO", "Hero MotoCorp Limited", "HEROMOTOCO.NS", "Consumer Cyclical"),
    ("INDUSINDBK", "IndusInd Bank Limited", "INDUSINDBK.NS", "Financial Services"),
    ("BPCL", "Bharat Petroleum Corporation Limited", "BPCL.NS", "Energy"),
    ("APOLLOHOSP", "Apollo Hospitals Enterprise Limited", "APOLLOHOSP.NS", "Healthcare"),
    ("SBILIFE", "SBI Life Insurance Company Limited", "SBILIFE.NS", "Financial Services"),
    ("HDFCLIFE", "HDFC Life Insurance Company Limited", "HDFCLIFE.NS", "Financial Services"),
    ("ADANIPORTS", "Adani Ports and Special Economic Zone Limited", "ADANIPORTS.NS", "Industrials"),
    ("TATACONSUM", "Tata Consumer Products Limited", "TATACONSUM.NS", "Consumer Defensive"),
    ("BAJAJ-AUTO", "Bajaj Auto Limited", "BAJAJ-AUTO.NS", "Consumer Cyclical"),
    ("APOLLOTYRE", "Apollo Tyres Limited", "APOLLOTYRE.NS", "Consumer Cyclical"),
    ("MRF", "MRF Limited", "MRF.NS", "Consumer Cyclical"),
    ("CEATLTD", "CEAT Limited", "CEATLTD.NS", "Consumer Cyclical"),
    ("BALKRISIND", "Balkrishna Industries Limited", "BALKRISIND.NS", "Consumer Cyclical"),
    ("ASHOKLEY", "Ashok Leyland Limited", "ASHOKLEY.NS", "Industrials"),
    ("TVSMOTOR", "TVS Motor Company Limited", "TVSMOTOR.NS", "Consumer Cyclical"),
    ("MOTHERSON", "Samvardhana Motherson International Limited", "MOTHERSON.NS", "Consumer Cyclical"),
    ("BOSCHLTD", "Bosch Limited", "BOSCHLTD.NS", "Consumer Cyclical"),
    ("IOC", "Indian Oil Corporation Limited", "IOC.NS", "Energy"),
    ("HINDPETRO", "Hindustan Petroleum Corporation Limited", "HINDPETRO.NS", "Energy"),
    ("GAIL", "GAIL (India) Limited", "GAIL.NS", "Utilities"),
    ("PETRONET", "Petronet LNG Limited", "PETRONET.NS", "Energy"),
    ("IGL", "Indraprastha Gas Limited", "IGL.NS", "Utilities"),
    ("NHPC", "NHPC Limited", "NHPC.NS", "Utilities"),
    ("TATAPOWER", "The Tata Power Company Limited", "TATAPOWER.NS", "Utilities"),
    ("ADANIGREEN", "Adani Green Energy Limited", "ADANIGREEN.NS", "Utilities"),
    ("ADANIPOWER", "Adani Power Limited", "ADANIPOWER.NS", "Utilities"),
    ("BHEL", "Bharat Heavy Electricals Limited", "BHEL.NS", "Industrials"),
    ("HAL", "Hindustan Aeronautics Limited", "HAL.NS", "Industrials"),
    ("BEL", "Bharat Electronics Limited", "BEL.NS", "Industrials"),
    ("SIEMENS", "Siemens Limited", "SIEMENS.NS", "Industrials"),
    ("ABB", "ABB India Limited", "ABB.NS", "Industrials"),
    ("HAVELLS", "Havells India Limited", "HAVELLS.NS", "Industrials"),
    ("IRCTC", "Indian Railway Catering and Tourism Corporation Limited", "IRCTC.NS", "Consumer Cyclical"),
    ("INDIGO", "InterGlobe Aviation Limited", "INDIGO.NS", "Industrials"),
    ("SAIL", "Steel Authority of India Limited", "SAIL.NS", "Basic Materials"),
    ("VEDL", "Vedanta Limited", "VEDL.NS", "Basic Materials"),
    ("NMDC", "NMDC Limited", "NMDC.NS", "Basic Materials"),
    ("JINDALSTEL", "Jindal Steel & Power Limited", "JINDALSTEL.NS", "Basic Materials"),
    ("ACC", "ACC Limited", "ACC.NS", "Basic Materials"),
    ("AMBUJACEM", "Ambuja Cements Limited", "AMBUJACEM.NS", "Basic Materials"),
    ("SHREECEM", "Shree Cement Limited", "SHREECEM.NS", "Basic Materials"),
    ("PIDILITIND", "Pidilite Industries Limited", "PIDILITIND.NS", "Basic Materials"),
    ("UPL", "UPL Limited", "UPL.NS", "Basic Materials"),
    ("PNB", "Punjab National Bank", "PNB.NS", "Financial Services"),
    ("BANKBARODA", "Bank of Baroda", "BANKBARODA.NS", "Financial Services"),
    ("CANBK", "Canara Bank", "CANBK.NS", "Financial Services"),
    ("IDFCFIRSTB", "IDFC First Bank Limited", "IDFCFIRSTB.NS", "Financial Services"),
    ("YESBANK", "Yes Bank Limited", "YESBANK.NS", "Financial Services"),
    ("FEDERALBNK", "The Federal Bank Limited", "FEDERALBNK.NS", "Financial Services"),
    ("LICI", "Life Insurance Corporation of India", "LICI.NS", "Financial Services"),
    ("SBICARD", "SBI Cards and Payment Services Limited", "SBICARD.NS", "Financial Services"),
    ("CHOLAFIN", "Cholamandalam Investment and Finance Company Limited", "CHOLAFIN.NS", "Financial Services"),
    ("MUTHOOTFIN", "Muthoot Finance Limited", "MUTHOOTFIN.NS", "Financial Services"),
    ("LUPIN", "Lupin Limited", "LUPIN.NS", "Healthcare"),
    ("AUROPHARMA", "Aurobindo Pharma Limited", "AUROPHARMA.NS", "Healthcare"),
    ("TORNTPHARM", "Torrent Pharmaceuticals Limited", "TORNTPHARM.NS", "Healthcare"),
    ("BIOCON", "Biocon Limited", "BIOCON.NS", "Healthcare"),
    ("ZYDUSLIFE", "Zydus Lifesciences Limited", "ZYDUSLIFE.NS", "Healthcare"),
    ("DABUR", "Dabur India Limited", "DABUR.NS", "Consumer Defensive"),
    ("GODREJCP", "Godrej Consumer Products Limited", "GODREJCP.NS", "Consumer Defensive"),
    ("MARICO", "Marico Limited", "MARICO.NS", "Consumer Defensive"),
    ("COLPAL", "Colgate-Palmolive (India) Limited", "COLPAL.NS", "Consumer Defensive"),
    ("VBL", "Varun Beverages Limited", "VBL.NS", "Consumer Defensive"),
    ("PAGEIND", "Page Industries Limited", "PAGEIND.NS", "Consumer Cyclical"),
    ("TRENT", "Trent Limited", "TRENT.NS", "Consumer Cyclical"),
    ("DMART", "Avenue Supermarts Limited", "DMART.NS", "Consumer Defensive"),
    ("DLF", "DLF Limited", "DLF.NS", "Real Estate"),
    ("GODREJPROP", "Godrej Properties Limited", "GODREJPROP.NS", "Real Estate"),
    ("LTIM", "LTIMindtree Limited", "LTIM.NS", "Technology"),
    ("MPHASIS", "Mphasis Limited", "MPHASIS.NS", "Technology"),
    ("PERSISTENT", "Persistent Systems Limited", "PERSISTENT.NS", "Technology"),
    ("COFORGE", "Coforge Limited", "COFORGE.NS", "Technology"),
    ("IDEA", "Vodafone Idea Limited", "IDEA.NS", "Communication Services"),
]

CATALOGUE: List[Dict[str, str]] = [
    {"code": c, "name": n, "symbol": s, "sector": sec, "exchange": "NSE"} for c, n, s, sec in _ROWS
]
_BY_CODE: Dict[str, Dict[str, str]] = {r["code"]: r for r in CATALOGUE}
_BY_SYMBOL: Dict[str, Dict[str, str]] = {r["symbol"]: r for r in CATALOGUE}

COVERAGE_NOTE = (
    f"Built-in catalogue of {len(CATALOGUE)} NSE-listed companies, plus Yahoo Finance search "
    "results for NSE/BSE-listed companies when Yahoo's search is reachable. Not every listed Indian "
    "company is covered, and data for smaller companies may be incomplete."
)


def by_code(code: str) -> Optional[Dict[str, str]]:
    return _BY_CODE.get(code.upper())


def by_symbol(symbol: str) -> Optional[Dict[str, str]]:
    return _BY_SYMBOL.get(symbol.upper())


def same_sector(symbol: str, limit: int = 8) -> List[Dict[str, str]]:
    entry = by_symbol(symbol)
    if not entry:
        return []
    return [r for r in CATALOGUE if r["sector"] == entry["sector"] and r["symbol"] != entry["symbol"]][:limit]
