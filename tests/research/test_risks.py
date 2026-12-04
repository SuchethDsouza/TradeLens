from app.services.research.financial_analysis import compute_ratios
from app.services.research.risk_analysis import assess_risks

P = ["2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31"]
INFO = {"sector": "Industrials", "industry": "Machinery", "price": 100.0, "market_cap": 1000.0, "currency": "INR",
        "financial_currency": "INR"}


def annual(income=None, balance=None, cash=None):
    mk = lambda rows: {"periods": P if rows else [], "rows": rows or {}}
    return {"income": mk(income), "balance": mk(balance), "cashflow": mk(cash)}


def risks(a, info=INFO):
    ratios = compute_ratios(a, a, info, [], "annual", "2025-06-30")
    return {i["id"]: i for i in assess_risks(a, info, ratios, "2025-06-30T00:00:00+00:00", "2025-06-30")["indicators"]}


def test_declines_flagged_with_evidence():
    a = annual(income={"revenue": [100, 110, 120, 90], "operating_income": [20, 22, 24, 9], "net_income": [10, 11, 12, 5]})
    r = risks(a)
    assert r["revenue_decline"]["status"] == "flagged"
    assert r["profit_decline"]["status"] == "flagged"
    assert r["margin_decline"]["status"] == "flagged"
    ev = r["revenue_decline"]["evidence"][0]
    assert ev["period"] == "2025-03-31 vs 2024-03-31" and ev["value"] < 0
    assert r["revenue_decline"]["rule"] and r["revenue_decline"]["source"]


def test_healthy_company_not_flagged():
    a = annual(income={"revenue": [100, 110, 120, 130], "operating_income": [20, 22, 24, 26], "net_income": [10, 11, 12, 13],
                       "interest_expense": [1] * 4},
               balance={"total_debt": [10, 10, 10, 10], "total_equity": [100] * 4, "total_assets": [200] * 4},
               cash={"operating_cash_flow": [12, 13, 14, 15], "capex": [-2] * 4})
    r = risks(a)
    for k in ("revenue_decline", "profit_decline", "margin_decline", "weak_ocf", "negative_fcf", "rising_debt", "interest_coverage", "leverage"):
        assert r[k]["status"] == "not_flagged", k


def test_weak_cash_conversion_and_negative_fcf():
    a = annual(income={"revenue": [100] * 4, "net_income": [20] * 4}, cash={"operating_cash_flow": [4] * 4, "capex": [-9] * 4})
    r = risks(a)
    assert r["weak_ocf"]["status"] == "flagged"
    assert r["negative_fcf"]["status"] == "flagged"


def test_debt_and_coverage_severity():
    a = annual(income={"revenue": [100] * 4, "operating_income": [10] * 4, "interest_expense": [9] * 4, "net_income": [1] * 4},
               balance={"total_debt": [10, 20, 30, 60], "total_equity": [20] * 4})
    r = risks(a)
    assert r["rising_debt"]["status"] == "flagged"
    assert r["interest_coverage"]["severity"] == "high"  # 10/9 = 1.1x
    assert r["leverage"]["severity"] == "high"  # 3.0x


def test_missing_data_is_not_assessed_not_safe():
    r = risks(annual(income={"revenue": [100] * 4}))
    assert r["profit_decline"]["status"] == "not_assessed"
    assert r["weak_ocf"]["status"] == "not_assessed"
    for k in ("promoter_pledging", "ownership_change", "auditor", "legal_regulatory", "peer_valuation"):
        assert r[k]["status"] == "not_assessed"


def test_no_data_at_all_flags_missing_and_has_no_score():
    ratios = compute_ratios(annual(), annual(), INFO, [], "annual", "2025-06-30")
    out = assess_risks(annual(), INFO, ratios, None, "2025-06-30")
    assert any(i["id"] == "stale_data" and i["status"] == "flagged" for i in out["indicators"])
    assert "score" not in str(out["summary"].keys()).lower()
    assert "not proof" in out["disclaimer"]


def test_financial_company_debt_not_assessed():
    info = {**INFO, "sector": "Financial Services", "industry": "Banks - Regional"}
    r = risks(annual(income={"revenue": [100] * 4, "net_income": [10] * 4}), info)
    assert r["debt_metrics"]["status"] == "not_assessed" and "rising_debt" not in r


def test_stale_data_flag():
    a = annual(income={"revenue": [1] * 4, "net_income": [1] * 4})
    ratios = compute_ratios(a, a, INFO, [], "annual", "2027-12-31")
    ind = {i["id"]: i for i in assess_risks(a, INFO, ratios, None, "2027-12-31")["indicators"]}
    assert ind["stale_data"]["status"] == "flagged"


def test_risks_endpoint_loss_company(rclient):
    body = rclient.get("/api/research/LOSSCO.NS/risks").json()
    flagged = {i["id"] for i in body["indicators"] if i["status"] == "flagged"}
    assert {"profit_decline", "weak_ocf", "rising_debt"} <= flagged
