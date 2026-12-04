import math

import pandas as pd

from app.services.research.market_data import clean_number, normalize_info, normalize_statement


def _frame():
    cols = [pd.Timestamp("2025-03-31"), pd.Timestamp("2024-03-31"), pd.Timestamp("2023-03-31")]  # yfinance: newest first
    return pd.DataFrame({cols[0]: [300.0, 30.0, None], cols[1]: [250.0, None, 20.0], cols[2]: [200.0, 20.0, float("nan")]},
                        index=["Total Revenue", "Net Income", "Basic EPS"])


def test_clean_number_handles_bad_values():
    assert clean_number(None) is None
    assert clean_number(float("nan")) is None
    assert clean_number(math.inf) is None
    assert clean_number("abc") is None
    assert clean_number(True) is None
    assert clean_number("12.5") == 12.5
    assert clean_number(0) == 0.0  # a real zero stays zero


def test_statement_sorted_ascending_and_missing_preserved():
    s = normalize_statement(_frame(), "income")
    assert s["periods"] == ["2023-03-31", "2024-03-31", "2025-03-31"]
    assert s["rows"]["revenue"] == [200.0, 250.0, 300.0]
    assert s["rows"]["net_income"] == [20.0, None, 30.0]  # missing stays None, not 0
    assert s["rows"]["basic_eps"] == [None, 20.0, None]
    assert "gross_profit" not in s["rows"]  # absent rows are not invented


def test_empty_statement():
    assert normalize_statement(pd.DataFrame(), "income") == {"periods": [], "rows": {}}
    assert normalize_statement(None, "balance") == {"periods": [], "rows": {}}


def test_alternate_label_used():
    f = pd.DataFrame({pd.Timestamp("2025-03-31"): [5.0]}, index=["Operating Revenue"])
    assert normalize_statement(f, "income")["rows"]["revenue"] == [5.0]


def test_normalize_info_fields_and_officers():
    info = normalize_info({"longName": "X Ltd", "currentPrice": "101.5", "marketCap": float("nan"),
                           "companyOfficers": [{"name": "A B", "title": "CEO"}, {"title": "no name"}], "regularMarketTime": 1700000000})
    assert info["name"] == "X Ltd" and info["price"] == 101.5
    assert info["market_cap"] is None
    assert info["officers"] == [{"name": "A B", "title": "CEO", "age": None}]
    assert info["price_time"].startswith("2023-")
