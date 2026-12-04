import json
import re

import httpx
import pytest

from app.services.research import report as rrs
from app.services.ai.providers import AIProvider, set_provider_override
from app.services.research.report import FORBIDDEN, validate_ai_output


def test_deterministic_report_has_all_sections(rclient):
    r = rclient.post("/api/research/TESTCO.NS/report", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "deterministic"
    assert [s["id"] for s in body["sections"]] == ["overview", "financial_performance", "valuation", "strengths", "investigate",
                                                    "governance", "checklist", "sources"]
    text = json.dumps(body)
    # "not guaranteed to be complete" appears in a limitation, so only test for advice/forecast language
    assert not re.search(r"target price|price target|you should (buy|sell)|strong buy|will (rise|fall|double)|guaranteed returns?", text, re.I)
    assert "SYNTHETIC" in text  # sources section names the actual provider
    assert body["data_retrieved_at"]


def test_get_report_endpoint(rclient):
    assert rclient.get("/api/research/LOSSCO.NS/report").status_code == 200


def test_loss_report_flags_concerns_not_strengths(rclient):
    body = rclient.get("/api/research/LOSSCO.NS/report").json()
    inv = next(s for s in body["sections"] if s["id"] == "investigate")
    assert any("profit" in b.lower() for b in inv["bullets"])


def test_save_open_delete_report(rclient):
    r = rclient.post("/api/research/TESTCO.NS/report", json={"save": True}).json()
    rid = r["saved_report_id"]
    assert rid
    listed = rclient.get("/api/research/reports").json()
    assert listed[0]["id"] == rid and listed[0]["data_retrieved_at"]
    detail = rclient.get(f"/api/research/reports/{rid}").json()
    assert len(detail["content"]["sections"]) == 8
    assert rclient.delete(f"/api/research/reports/{rid}").status_code == 204
    assert rclient.get(f"/api/research/reports/{rid}").status_code == 404


def test_report_with_peers(rclient):
    body = rclient.post("/api/research/TESTCO.NS/report", json={"peers": ["LOSSCO.NS"]}).json()
    val = next(s for s in body["sections"] if s["id"] == "valuation")
    assert any("Peers selected" in b for b in val["bullets"])
    assert rclient.post("/api/research/TESTCO.NS/report", json={"peers": ["bad sym"]}).status_code == 422


# ---------------------------------------------------------------- AI layer --
def test_ai_requested_without_key_falls_back(rclient):
    body = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).json()
    assert body["mode"] == "deterministic" and "not configured" in body["ai_note"]


class _StubProvider(AIProvider):
    name, supports_images = "stub", False

    def complete(self, system, messages, *, json_mode=False, max_tokens=1400):  # never reached: call_ai is monkeypatched
        raise AssertionError("network call attempted in a test")


def _enable_ai(monkeypatch):
    set_provider_override(_StubProvider("test-key", "m"))  # reset by the autouse fixture


def test_ai_failure_falls_back(rclient, monkeypatch):
    _enable_ai(monkeypatch)

    async def boom(_facts, _provider):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(rrs, "call_ai", boom)
    body = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).json()
    assert body["mode"] == "deterministic" and "unavailable" in body["ai_note"]


def _ai_payload(text):
    return {k: {"paragraphs": [text], "bullets": []} for k in rrs.NARRATIVE_SECTIONS}


def test_ai_invented_number_rejected(rclient, monkeypatch):
    _enable_ai(monkeypatch)

    async def fake(_facts, _provider):
        return _ai_payload("Revenue grew 987654% last year.")

    monkeypatch.setattr(rrs, "call_ai", fake)
    body = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).json()
    assert body["mode"] == "deterministic" and "not in the verified data" in body["ai_note"]


def test_ai_forbidden_language_rejected(rclient, monkeypatch):
    _enable_ai(monkeypatch)

    async def fake(_facts, _provider):
        return _ai_payload("This stock is a guaranteed return and a strong buy.")

    monkeypatch.setattr(rrs, "call_ai", fake)
    body = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).json()
    assert body["mode"] == "deterministic" and "forbidden" in body["ai_note"]


def test_ai_valid_output_used_checklist_and_sources_stay_deterministic(rclient, monkeypatch):
    _enable_ai(monkeypatch)

    async def fake(_facts, _provider):
        return _ai_payload("The company reports verified figures; low or high multiples are not proof of mispricing.")

    monkeypatch.setattr(rrs, "call_ai", fake)
    body = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).json()
    assert body["mode"] == "ai"
    by = {s["id"]: s for s in body["sections"]}
    assert "verified figures" in by["overview"]["paragraphs"][0]
    assert len(by["checklist"]["bullets"]) >= 8 and "SYNTHETIC" in json.dumps(by["sources"])


def test_validate_ai_output_shapes():
    assert validate_ai_output([], "") == "response was not a JSON object"
    assert "missing" in validate_ai_output({}, "")
    bad = _ai_payload("ok")
    bad["overview"]["bullets"] = [1]
    assert "invalid" in validate_ai_output(bad, "")
    assert validate_ai_output(_ai_payload("Market cap 42.5 here"), "..42.5..") is None


def test_ai_key_never_in_responses(rclient, monkeypatch):
    _enable_ai(monkeypatch)
    text = rclient.post("/api/research/TESTCO.NS/report", json={"use_ai": True}).text
    assert "test-key" not in text


# ----------------------------------------------------- misc API behaviour --
def test_filings_directory_and_honesty(rclient):
    d = rclient.get("/api/research/TESTCO.NS/filings").json()
    assert all(s["url"].startswith("https://") or s["url"].startswith("http://") for s in d["official_sources"])
    assert any("nseindia.com" in s["url"] for s in d["official_sources"])
    assert d["company_documents"] == []
    assert any("not available" in l for l in d["limitations"])
    assert d["news"][0]["url"].startswith("https://")


def test_peers_endpoint_mixed_set_and_errors(rclient):
    d = rclient.get("/api/research/TESTCO.NS/peers", params={"peers": "TESTBANK.NS,NOPE.NS"}).json()
    by = {c["symbol"]: c for c in d["companies"]}
    assert by["NOPE.NS"]["error"] and by["TESTCO.NS"]["is_target"]
    assert any("banks" in c.lower() for c in d["caveats"])
    assert by["TESTBANK.NS"]["roce"] is None  # not applied to financial companies


def test_financials_quarterly_and_validation(rclient):
    q = rclient.get("/api/research/TESTCO.NS/financials?period=quarterly").json()
    assert len(q["income"]["periods"]) == 8 and "SYNTHETIC" in q["meta"]["source"]
    assert rclient.get("/api/research/TESTCO.NS/financials?period=weekly").status_code == 422
