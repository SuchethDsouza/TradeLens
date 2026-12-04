"""What changed when the research module joined TradeLens: login, per-user data, shared watchlist/recents,
the unified AI transport, rate limiting and error format."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.tables import ResearchReport, User
from app.services.ai.providers import AIProvider, set_provider_override
from app.services.research import report as rep
from app.services.research.errors import ProviderUnavailableError
from app.services.research.market_data import MarketDataService, get_market_data_service, set_market_data_service
from tests.conftest import make_user, second_client

SYM = "TESTCO.NS"
ENDPOINTS = ["search?q=test", f"{SYM}/overview", f"{SYM}/background", f"{SYM}/financials", f"{SYM}/ratios", f"{SYM}/history",
             f"{SYM}/peers", f"{SYM}/filings", f"{SYM}/risks", f"{SYM}/report", "reports", "reports/1"]


def test_every_research_endpoint_requires_login(client):
    for path in ENDPOINTS:
        assert client.get(f"/api/research/{path}").status_code == 401, path
    assert client.post(f"/api/research/{SYM}/report", json={}).status_code == 401
    assert client.delete("/api/research/reports/1").status_code == 401


def test_password_change_lock_applies_to_research(client):
    from tests.conftest import make_admin
    from app.services import auth_service
    with SessionLocal() as db:  # an account flagged must_change_password
        u = make_user(client)
        row = db.get(User, u["id"]); row.must_change_password = True; db.commit()
    assert client.get(f"/api/research/{SYM}/overview").status_code == 403


def test_errors_use_unified_shape_with_machine_code(rclient):
    r = rclient.get("/api/research/NOSUCHCO.NS/overview")
    assert r.status_code == 404 and r.json()["code"] == "symbol_not_found" and "detail" in r.json() and "error" not in r.json()
    r = rclient.get("/api/research/bad$symbol/overview")
    assert r.status_code in (404, 422) and "detail" in r.json()
    assert rclient.get("/api/research/search").status_code == 422  # missing q: FastAPI validation, same envelope as the rest of TradeLens


def test_saved_reports_are_private_per_user(rclient):
    saved = rclient.post(f"/api/research/{SYM}/report", json={"save": True}).json()
    rid = saved["saved_report_id"]
    assert rid and len(rclient.get("/api/research/reports").json()) == 1
    bob = second_client("bob2@example.com")
    assert bob.get("/api/research/reports").json() == []  # not listed
    assert bob.get(f"/api/research/reports/{rid}").status_code == 404  # not readable
    assert bob.delete(f"/api/research/reports/{rid}").status_code == 404  # not deletable
    assert rclient.get(f"/api/research/reports/{rid}").status_code == 200  # owner unaffected
    r = bob.post(f"/api/research/{SYM}/report", json={"save": True})
    assert r.json()["saved_report_id"] != rid and len(bob.get("/api/research/reports").json()) == 1
    assert len(rclient.get("/api/research/reports").json()) == 1


def test_saved_report_limit_is_per_user(rclient, monkeypatch):
    monkeypatch.setattr(settings, "RESEARCH_MAX_SAVED_REPORTS", 2)
    for _ in range(2):
        assert rclient.post(f"/api/research/{SYM}/report", json={"save": True}).status_code == 200
    r = rclient.post(f"/api/research/{SYM}/report", json={"save": True})
    assert r.status_code == 409 and r.json()["code"] == "limit_exceeded"
    other = second_client("carol@example.com")  # someone else's quota is untouched
    assert other.post(f"/api/research/{SYM}/report", json={"save": True}).status_code == 200


def test_deleting_a_user_removes_their_saved_reports(rclient):
    from tests.conftest import make_admin
    rclient.post(f"/api/research/{SYM}/report", json={"save": True})
    admin = make_admin()
    uid = next(u["id"] for u in admin.get("/api/admin/users").json()["items"] if u["email"] == "researcher@example.com")
    assert admin.post(f"/api/admin/users/{uid}/delete", json={"confirm_email": "researcher@example.com"}).status_code == 200
    with SessionLocal() as db:
        assert db.query(ResearchReport).count() == 0


def test_overview_feeds_shared_recently_viewed_and_watchlist(rclient):
    assert rclient.get(f"/api/research/{SYM}/overview").status_code == 200
    recent = rclient.get("/api/market/recent").json()
    assert recent and recent[0]["symbol"] == SYM and recent[0]["market"] == "STOCK"
    # the research page adds to TradeLens' own watchlist (no second, parallel watchlist exists)
    assert rclient.post("/api/watchlist", json={"symbol": SYM, "market": "STOCK", "name": "Test Co"}).status_code in (201, 400, 409)
    paths = rclient.get("/openapi.json").json()["paths"]
    assert not any("watchlist" in p for p in paths if p.startswith("/api/research"))


def test_research_does_not_touch_trading_or_journal(rclient):
    before = rclient.get("/api/portfolio/summary").json()
    for p in ENDPOINTS[1:11]:
        rclient.get(f"/api/research/{p}")
    rclient.post(f"/api/research/{SYM}/report", json={"save": True})
    assert rclient.get("/api/portfolio/summary").json() == before
    assert rclient.get("/api/orders").json()["total"] == 0 and rclient.get("/api/journal/trades").json()["total"] == 0


def test_rate_limit_per_user_not_global(rclient, monkeypatch):
    from app.security import research_limiter
    monkeypatch.setattr(research_limiter, "attempts", 5)
    codes = [rclient.get(f"/api/research/{SYM}/overview").status_code for _ in range(8)]
    assert codes.count(429) >= 1 and codes[0] == 200
    assert second_client("dave@example.com").get(f"/api/research/{SYM}/overview").status_code == 200  # another user is not throttled


def test_synthetic_provider_refused_in_production(monkeypatch):
    set_market_data_service(None)
    monkeypatch.setattr(settings, "RESEARCH_PROVIDER", "fixture")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ProviderUnavailableError, match="disabled"):
        get_market_data_service()


class _JsonProvider(AIProvider):
    name = "stub"

    def __init__(self, reply):
        super().__init__("secret-key-123", "m")
        self.reply, self.seen = reply, None

    def complete(self, system, messages, *, json_mode=False, max_tokens=1400):
        self.seen = (system, messages[0].text, json_mode)
        return self.reply


def test_call_ai_uses_unified_provider_and_extracts_json_from_fenced_text():
    p = _JsonProvider('Here you go:\n```json\n{"summary": "ok"}\n```')
    out = asyncio.run(rep.call_ai({"a": 1}, p))
    assert out == {"summary": "ok"} and p.seen[2] is True
    assert "VERIFIED FACTS" in p.seen[1] and "never" in p.seen[0].lower()  # the module's guard-rail prompt is still what is sent
    with pytest.raises(ValueError):
        asyncio.run(rep.call_ai({}, _JsonProvider("no json here")))


def test_report_ai_end_to_end_through_unified_provider_rejects_invented_numbers(rclient):
    det = rclient.post(f"/api/research/{SYM}/report", json={}).json()
    facts = rep.build_facts if hasattr(rep, "build_facts") else None
    set_provider_override(_JsonProvider(json.dumps({"summary": "Revenue grew 987654321% last year."})))
    r = rclient.post(f"/api/research/{SYM}/report", json={"use_ai": True}).json()
    assert r["mode"] == "deterministic" and r["ai_note"]  # unsupported figure => AI text discarded, deterministic report served
    assert "987654321" not in json.dumps(r)
    assert "secret-key-123" not in json.dumps(r)


def test_default_provider_is_built_from_settings_without_injection(monkeypatch):
    """The path every other test bypasses by injecting a provider: what a real deployment uses."""
    from app.services.research.market_data import YFinanceProvider, build_provider
    from app.services.research.fixture_provider import FixtureProvider
    set_market_data_service(None)
    monkeypatch.setattr(settings, "RESEARCH_PROVIDER", "yfinance")
    assert isinstance(build_provider(), YFinanceProvider) and isinstance(get_market_data_service().provider, YFinanceProvider)
    set_market_data_service(None)
    monkeypatch.setattr(settings, "RESEARCH_PROVIDER", "fixture")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert isinstance(build_provider(), FixtureProvider)
