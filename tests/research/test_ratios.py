import pytest

from app.services.research.financial_analysis import (
    build_analysis, build_statement_table, cagr, compute_ratios, ebitda, free_cash_flow, growth, is_financial_company,
    safe_div,
)

P = ["2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31"]


def stmts(income=None, balance=None, cash=None, periods=P):
    mk = lambda rows: {"periods": periods if rows else [], "rows": rows or {}}
    return {"income": mk(income), "balance": mk(balance), "cashflow": mk(cash)}


INFO = {"sector": "Industrials", "industry": "Machinery", "price": 100.0, "market_cap": 1000.0, "currency": "INR",
        "financial_currency": "INR"}


def metric(result, key):
    return next(m for m in result["metrics"] if m["key"] == key)


def run(s, info=INFO, period="annual", dividends=None):
    return compute_ratios(s, s, info, dividends, period, "2025-06-30")


def test_safe_div_zero_and_missing():
    assert safe_div(1, 0) is None
    assert safe_div(None, 5) is None
    assert safe_div(5, None) is None
    assert safe_div(0, 5) == 0.0


def test_growth_rules():
    assert growth(120, 100) == (pytest.approx(0.2), None)
    assert growth(50, 0)[0] is None
    assert growth(10, -5)[0] is None  # negative base not meaningful
    assert growth(None, 5)[0] is None


def test_cagr_rules():
    v, _ = cagr(100, 133.1, 3)
    assert v == pytest.approx(0.10, abs=1e-6)
    assert cagr(-1, 5, 3)[0] is None
    assert cagr(5, 0, 3)[0] is None


def test_margins_and_growth_values():
    s = stmts(income={"revenue": [100, 110, 121, 133.1], "operating_income": [10, 11, 12.1, 13.31], "net_income": [5, 6, 7, 8]})
    r = run(s)
    assert metric(r, "operating_margin")["value"] == pytest.approx(0.10)
    assert metric(r, "net_margin")["value"] == pytest.approx(8 / 133.1)
    assert metric(r, "revenue_growth")["value"] == pytest.approx(0.10)
    assert metric(r, "revenue_cagr_3y")["value"] == pytest.approx(0.10, abs=1e-6)
    assert metric(r, "revenue_cagr_5y")["status"] == "unavailable"


def test_negative_earnings_pe_is_not_meaningful():
    s = stmts(income={"revenue": [100] * 4, "net_income": [-5] * 4, "diluted_eps": [-1.0] * 4})
    pe = metric(run(s), "pe")
    assert pe["status"] == "not_meaningful" and pe["value"] is None and "negative" in pe["reason"]


def test_growth_not_meaningful_when_base_negative():
    s = stmts(income={"revenue": [100] * 4, "net_income": [-4, -3, -2, 5]})
    g = metric(run(s), "net_income_growth")
    assert g["status"] == "not_meaningful"
    assert metric(run(s), "net_income_cagr_3y")["status"] == "not_meaningful"


def test_zero_denominators():
    s = stmts(income={"revenue": [0] * 4, "net_income": [5] * 4, "operating_income": [1] * 4, "interest_expense": [0] * 4},
              balance={"total_equity": [0] * 4, "total_debt": [10] * 4, "current_assets": [5] * 4, "current_liabilities": [0] * 4})
    r = run(s)
    assert metric(r, "net_margin")["value"] is None
    assert metric(r, "current_ratio")["value"] is None
    assert metric(r, "roe")["status"] == "not_meaningful"
    assert metric(r, "debt_to_equity")["status"] == "not_meaningful"
    assert metric(r, "interest_coverage")["status"] == "not_meaningful"


def test_missing_values_stay_unavailable_never_zero():
    s = stmts(income={"revenue": [100] * 4})
    r = run(s)
    for key in ("roe", "roce", "current_ratio", "debt_to_equity", "interest_coverage", "ev_ebitda", "pe", "fcf_yield"):
        m = metric(r, key)
        assert m["value"] is None and m["status"] in ("unavailable", "not_meaningful")


def test_no_income_data():
    r = run(stmts())
    assert r["latest_period"] is None
    assert any("No income-statement data" in n for n in r["notes"])


def test_valuation_and_balance_ratios():
    s = stmts(income={"revenue": [200] * 4, "net_income": [20] * 4, "operating_income": [30] * 4, "interest_expense": [5] * 4,
                      "diluted_eps": [4.0] * 4, "depreciation": [10] * 4},
              balance={"total_equity": [200] * 4, "total_debt": [100] * 4, "cash": [40] * 4, "current_assets": [150] * 4,
                       "current_liabilities": [100] * 4, "inventory": [50] * 4, "total_assets": [500] * 4},
              cash={"operating_cash_flow": [30] * 4, "capex": [-10] * 4})
    r = run(s, dividends=[{"date": "2025-01-10", "amount": 2.0}, {"date": "2023-01-10", "amount": 9.0}])
    assert metric(r, "pe")["value"] == pytest.approx(25.0)
    assert metric(r, "pb")["value"] == pytest.approx(5.0)
    assert metric(r, "ps")["value"] == pytest.approx(5.0)
    assert metric(r, "ev_ebitda")["value"] == pytest.approx((1000 + 100 - 40) / 40)  # EBITDA = 30 + 10 (derived)
    assert metric(r, "fcf_yield")["value"] == pytest.approx(20 / 1000)
    assert metric(r, "current_ratio")["value"] == pytest.approx(1.5)
    assert metric(r, "quick_ratio")["value"] == pytest.approx(1.0)
    assert metric(r, "debt_to_equity")["value"] == pytest.approx(0.5)
    assert metric(r, "interest_coverage")["value"] == pytest.approx(6.0)
    assert metric(r, "net_debt")["value"] == pytest.approx(60)
    assert metric(r, "roe")["value"] == pytest.approx(0.1)
    assert metric(r, "roce")["value"] == pytest.approx(30 / 400)
    assert metric(r, "dividend_yield")["value"] == pytest.approx(0.02)  # only the last-12-month dividend counts


def test_currency_mismatch_blocks_valuation():
    s = stmts(income={"revenue": [100] * 4, "net_income": [10] * 4, "diluted_eps": [1.0] * 4})
    r = run(s, info={**INFO, "financial_currency": "USD"})
    assert metric(r, "pe")["status"] == "not_meaningful" and "currency" in metric(r, "pe")["reason"].lower()


def test_financial_company_skips_manufacturing_ratios():
    info = {**INFO, "sector": "Financial Services", "industry": "Banks - Regional"}
    s = stmts(income={"revenue": [100] * 4, "gross_profit": [50] * 4, "net_income": [20] * 4, "operating_income": [30] * 4},
              balance={"total_equity": [100] * 4, "total_debt": [100] * 4, "current_assets": [1] * 4, "current_liabilities": [1] * 4,
                       "total_assets": [1000] * 4})
    r = run(s, info=info)
    for key in ("gross_margin", "current_ratio", "debt_to_equity", "interest_coverage", "roce", "ev_ebitda"):
        assert metric(r, key)["status"] == "not_meaningful", key
    assert metric(r, "roe")["status"] == "ok"
    assert r["is_financial"] is True


def test_is_financial_company():
    assert is_financial_company("Financial Services", None)
    assert is_financial_company(None, "Insurance - Life")
    assert not is_financial_company("Technology", "Software")


def test_quarterly_growth_uses_year_ago_quarter():
    q = [f"2024-0{i}-30" for i in range(3, 10)][:5] + []
    periods = ["2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30"]
    s = stmts(income={"revenue": [100, 100, 100, 100, 150]}, periods=periods)
    r = run(s, period="quarterly")
    g = metric(r, "revenue_growth")
    assert g["value"] == pytest.approx(0.5)
    assert "2024-06-30 vs 2023-06-30" == g["period"]
    assert metric(r, "revenue_cagr_3y")["status"] == "unavailable"


def test_ebitda_and_fcf_derivation():
    income = {"periods": ["a"], "rows": {"operating_income": [10.0], "depreciation": [-3.0]}}
    assert ebitda(income, "a") == (13.0, True)
    income["rows"]["ebitda"] = [20.0]
    assert ebitda(income, "a") == (20.0, False)
    cash = {"periods": ["a"], "rows": {"operating_cash_flow": [10.0], "capex": [-4.0]}}
    assert free_cash_flow(cash, "a") == (6.0, True)


def test_statement_table_derived_rows_flagged_and_yoy():
    s = stmts(income={"revenue": [100, 110, 0, 130], "cost_of_revenue": [60, 60, 60, 60], "net_income": [5, 6, 7, 8]})
    t = build_statement_table("income", s["income"], "annual")
    gp = next(r for r in t["rows"] if r["key"] == "gross_profit")
    assert gp["kind"] == "reported_or_derived" and gp["values"][0] == 40
    rev = next(r for r in t["rows"] if r["key"] == "revenue")
    assert rev["yoy"][1] == pytest.approx(0.10)
    assert rev["yoy"][3] is None  # base of 0 -> not meaningful, never inf
    assert any(r["key"] == "net_margin" for r in t["rows"])


def test_analysis_series_and_lag_text():
    s = stmts(income={"revenue": [100, 110, 121, 133.1], "net_income": [5, 6, 7, 8]},
              balance={"total_assets": [10, 12, 15, 18], "total_debt": [1, 2, 3, 4], "total_equity": [5, 6, 7, 8]},
              cash={"operating_cash_flow": [3, 4, 5, 6], "capex": [-1, -1, -1, -1]})
    a = build_analysis(s, "annual", [{"date": "2024-05-01", "amount": 2.0}, {"date": "2024-11-01", "amount": 1.0}], INFO)
    by = {x["key"]: x for x in a["series"]}
    assert by["revenue_growth"]["points"][-1]["value"] == pytest.approx(0.10)
    assert "previous fiscal year" in by["revenue_growth"]["period_note"]
    assert by["dividends"]["points"] == [{"period": "2024", "value": 3.0}]
    assert by["free_cash_flow"]["points"][0]["value"] == 2
