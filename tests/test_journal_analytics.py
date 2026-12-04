import uuid
from decimal import Decimal as D

from app.services import analytics_service as an
from app.services.journal_service import calculate_pnl, calculate_risk_reward
from tests.conftest import second_client

PLAN = {"symbol": "BTCUSDT", "direction": "BUY", "entry_price": "100", "quantity": "2", "stop_loss": "95", "target_price": "115",
        "market_condition": "TRENDING", "motivation": "FOLLOWING_MY_PLAN", "checklist_setup_confirmed": True}


def plan(c, **kw):
    r = c.post("/api/journal/trades", json={**PLAN, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def complete(c, tid, exit_price="110", **kw):
    return c.post(f"/api/journal/trades/{tid}/complete", json={"exit_price": exit_price, "exit_reason": "TARGET_HIT", **kw})


def test_risk_reward_and_pnl_math():
    assert calculate_risk_reward("BUY", D(100), D(2), D(95), D(115)) == (D(10), D(30), D(3))
    assert calculate_risk_reward("SELL", D(100), D(2), D(105), D(85)) == (D(10), D(30), D(3))
    assert calculate_pnl("BUY", D(100), D(110), D(2), D("1"), D("0.5")) == (D(20), D("18.5"), "WIN")
    assert calculate_pnl("SELL", D(100), D(110), D(2), D(0), D(0)) == (D(-20), D(-20), "LOSS")
    assert calculate_pnl("BUY", D(100), D(100), D(2), D(0), D(0))[2] == "BREAKEVEN"


def test_plan_validation(alice):
    assert alice.post("/api/journal/trades", json={**PLAN, "stop_loss": "105"}).status_code == 422  # long stop above entry
    assert alice.post("/api/journal/trades", json={**PLAN, "target_price": "90"}).status_code == 422
    assert alice.post("/api/journal/trades", json={**PLAN, "direction": "SELL"}).status_code == 422  # short needs stop above entry
    assert alice.post("/api/journal/trades", json={**PLAN, "direction": "SELL", "stop_loss": "105", "target_price": "85"}).status_code == 201
    assert alice.post("/api/journal/trades", json={**PLAN, "quantity": "0"}).status_code == 422
    assert alice.post("/api/journal/trades", json={**PLAN, "strategy_id": 9999}).status_code == 400


def test_lifecycle_planned_active_completed(alice):
    t = plan(alice)
    assert t["status"] == "PLANNED" and t["plan"]["riskReward"] == "3" and t["plan"]["riskAmount"] == "10"
    # edit allowed only while PLANNED, and re-derives risk/reward
    e = alice.patch(f"/api/journal/trades/{t['id']}", json={"target_price": "125"}).json()
    assert e["plan"]["riskReward"] == "5"
    assert alice.patch(f"/api/journal/trades/{t['id']}", json={"stop_loss": "101"}).status_code == 400
    a = alice.post(f"/api/journal/trades/{t['id']}/activate", json={"actual_entry_price": "101"}).json()
    assert a["status"] == "ACTIVE" and a["actual"]["entryPrice"] == "101" and a["actual"]["entrySlippage"] == "1"
    assert alice.patch(f"/api/journal/trades/{t['id']}", json={"quantity": "3"}).status_code == 409
    assert alice.post(f"/api/journal/trades/{t['id']}/activate", json={}).status_code == 409
    c = complete(alice, t["id"], "111", fees="1", plan_adherence="YES").json()
    assert c["status"] == "COMPLETED" and c["actual"]["grossPnl"] == "20" and c["actual"]["netPnl"] == "19" and c["actual"]["result"] == "WIN"
    assert c["actual"]["rMultiple"] == "1.9"  # net P&L / planned risk
    assert complete(alice, t["id"]).status_code == 409  # no double completion
    assert alice.patch(f"/api/journal/trades/{t['id']}", json={"quantity": "3"}).status_code == 409
    assert alice.put(f"/api/journal/trades/{t['id']}/notes", json={"reflection": "stuck to plan"}).json()["reflection"] == "stuck to plan"


def test_quick_complete_from_planned_and_delete(alice):
    t = plan(alice)
    r = alice.post(f"/api/journal/trades/{t['id']}/complete", json={"exit_price": "90", "exit_reason": "STOP_LOSS"})
    assert r.json()["actual"]["netPnl"] == "-20" and r.json()["actual"]["result"] == "LOSS"
    assert alice.delete(f"/api/journal/trades/{t['id']}").status_code == 204
    assert alice.get(f"/api/journal/trades/{t['id']}").status_code == 404


def test_journal_isolation_and_listing(alice):
    t = plan(alice)
    bob = second_client()
    assert bob.get(f"/api/journal/trades/{t['id']}").status_code == 404
    assert bob.delete(f"/api/journal/trades/{t['id']}").status_code == 404
    assert complete(bob, t["id"]).status_code == 404
    assert bob.get("/api/journal/trades").json()["total"] == 0
    plan(alice, symbol="RELIANCE.NS")
    assert alice.get("/api/journal/trades?market=STOCK").json()["total"] == 1
    assert alice.get("/api/journal/trades?q=btc").json()["total"] == 1
    assert alice.get("/api/journal/trades?status=ACTIVE").json()["total"] == 0


def test_journal_never_touches_paper_cash_or_orders(alice):
    t = plan(alice)
    alice.post(f"/api/journal/trades/{t['id']}/activate", json={})
    complete(alice, t["id"])
    assert alice.get("/api/orders").json()["total"] == 0
    cash = next(a for a in alice.get("/api/portfolio/summary").json()["accounts"] if a["market"] == "CRYPTO")["cash"]
    assert cash == "10000"


def test_explicit_order_to_journal_bridge(alice, providers):
    rid = lambda: uuid.uuid4().hex  # noqa: E731
    alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.1", "client_request_id": rid()})
    buy = alice.get("/api/orders").json()["items"][0]
    assert alice.post(f"/api/journal/from-order/{buy['id']}").status_code == 400  # BUY isn't a closed trade
    providers["crypto"].set("BTCUSDT", "66000")
    sell = alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "SELL", "quantity": "0.1", "client_request_id": rid()}).json()["order"]
    assert alice.get("/api/journal/trades").json()["total"] == 0  # nothing automatic
    j = alice.post(f"/api/journal/from-order/{sell['id']}")
    assert j.status_code == 201 and j.json()["isDemo"] and j.json()["actual"]["netPnl"] == sell["realizedPnl"]
    assert alice.post(f"/api/journal/from-order/{sell['id']}").status_code == 409  # only once


def test_stats_edge_cases():
    s = an.compute_stats([])
    assert s["totalTrades"] == 0 and s["winRate"] is None and s["profitFactor"] is None and s["maxDrawdown"] == "0" and "No completed" in s["sampleWarning"]
    s = an.compute_stats([D(10), D(20)])  # zero losing trades
    assert s["profitFactor"] is None and "undefined" in s["profitFactorNote"] and s["winRate"] == "100" and s["averageLoss"] is None
    s = an.compute_stats([D(100), D(-40), D(-70), D(50), D(-10)])
    assert s["winRate"] == "40" and s["lossRate"] == "60" and s["netPnl"] == "30" and s["maxDrawdown"] == "110"  # peak 100 -> trough -10
    assert s["profitFactor"] == "1.25" and s["largestWin"] == "100" and s["largestLoss"] == "-70" and s["averageWin"] == "75" and s["averageLoss"] == "-40"
    assert an.compute_stats([D(0)])["breakevenTrades"] == 1


def test_journal_analytics_endpoint(alice):
    empty = alice.get("/api/analytics/journal").json()
    assert empty["overview"]["totalTrades"] == 0 and empty["equityCurve"] == [] and empty["behavioral"]["hasSufficientData"] is False
    for exit_, motive in (("110", "FOMO"), ("90", "FOMO"), ("112", "FOLLOWING_MY_PLAN")):
        t = plan(alice, motivation=motive)
        complete(alice, t["id"], exit_, plan_adherence="NO" if motive == "FOMO" else "YES")
    d = alice.get("/api/analytics/journal").json()
    assert d["overview"]["totalTrades"] == 3 and d["overview"]["netPnl"] == "24" and len(d["equityCurve"]) == 3
    assert d["equityCurve"][-1]["cumulativePnl"] == "24" and d["calendar"][0]["tradeCount"] == 3
    fomo = next(r for r in d["behavioral"]["byMotivation"] if r["label"] == "FOMO")
    assert fomo["tradeCount"] == 2 and fomo["netPnl"] == "0"
    assert d["behavioral"]["hasSufficientData"] is False  # < 10 trades: flagged, not over-interpreted
    assert d["overview"]["sampleWarning"]
    assert second_client("z@example.com").get("/api/analytics/journal").json()["overview"]["totalTrades"] == 0


def test_account_analytics_is_separate_from_journal(alice, providers):
    rid = lambda: uuid.uuid4().hex  # noqa: E731
    alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.1", "client_request_id": rid()})
    providers["crypto"].set("BTCUSDT", "66000")
    alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "SELL", "quantity": "0.1", "client_request_id": rid()})
    a = alice.get("/api/analytics/account/CRYPTO").json()
    assert a["overview"]["totalTrades"] == 1 and a["overview"]["winningTrades"] == 1
    assert alice.get("/api/analytics/journal").json()["overview"]["totalTrades"] == 0
