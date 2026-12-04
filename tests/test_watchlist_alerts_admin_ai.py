import base64

from app.services import watchlist_service
from app.services.ai.providers import AIProvider, set_provider_override
from app.database import SessionLocal
from tests.conftest import PW, make_admin, make_user, second_client


def test_watchlist_crud_sorting_isolation(alice, providers):
    assert alice.post("/api/watchlist", json={"symbol": "reliance"}).status_code == 201
    assert alice.post("/api/watchlist", json={"symbol": "BTCUSDT"}).status_code == 201
    assert alice.post("/api/watchlist", json={"symbol": "RELIANCE.NS"}).status_code == 409
    items = alice.get("/api/watchlist?sort=symbol").json()["items"]
    assert [i["symbol"] for i in items] == ["BTCUSDT", "RELIANCE.NS"] and items[0]["price"] == "60000"
    assert second_client().get("/api/watchlist").json()["items"] == []
    providers["crypto"].fail = True  # one failing provider doesn't break the list
    items = alice.get("/api/watchlist").json()["items"]
    assert next(i for i in items if i["symbol"] == "BTCUSDT")["error"] and next(i for i in items if i["symbol"] != "BTCUSDT")["price"] == "2500"
    assert alice.delete("/api/watchlist/BTCUSDT").status_code == 204
    assert alice.delete("/api/watchlist/BTCUSDT").status_code == 404


def test_price_alert_triggers_in_scheduler_not_browser(alice, providers):
    assert alice.post("/api/alerts", json={"symbol": "BTCUSDT", "direction": "ABOVE", "target_price": "59000"}).status_code == 400  # already true
    a = alice.post("/api/alerts", json={"symbol": "BTCUSDT", "direction": "ABOVE", "target_price": "65000"}).json()
    assert a["status"] == "ACTIVE"
    assert watchlist_service.process_alerts() == []
    providers["crypto"].set("BTCUSDT", "65500")
    fired = watchlist_service.process_alerts()
    assert len(fired) == 1 and fired[0]["triggeredPrice"] == "65500"
    assert alice.get("/api/alerts/unseen").json()["items"][0]["id"] == a["id"]
    alice.post("/api/alerts/ack")
    assert alice.get("/api/alerts/unseen").json()["items"] == []
    assert watchlist_service.process_alerts() == []  # fires once
    assert second_client().delete(f"/api/alerts/{a['id']}").status_code == 404


def test_stock_alert_does_not_fire_on_stale_closed_market_price(alice, providers):
    alice.post("/api/alerts", json={"symbol": "TCS.NS", "direction": "ABOVE", "target_price": "4100"})
    providers["stock"].set("TCS.NS", "4200")
    providers["stock"].market_open = False
    assert watchlist_service.process_alerts() == []


def test_admin_endpoints_require_admin_server_side(alice):
    for path in ("/api/admin/stats", "/api/admin/users", "/api/admin/orders", "/api/admin/audit", "/api/admin/ai-config"):
        assert alice.get(path).status_code == 403
    assert alice.post("/api/admin/users", json={"email": "x@example.com", "full_name": "x", "password": PW}).status_code == 403
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/admin/stats").status_code == 401


def test_admin_user_management_and_audit():
    admin = make_admin()
    bob = second_client()
    users = admin.get("/api/admin/users").json()["items"]
    assert len(users) == 2 and all("hash" not in k.lower() and k.lower() != "password" for u in users for k in u) and "argon2" not in str(users)
    bob_id = next(u["id"] for u in users if u["email"] == "bob@example.com")
    r = admin.post("/api/admin/users", json={"email": "new@example.com", "full_name": "New", "password": PW, "role": "user"})
    assert r.status_code == 201 and r.json()["mustChangePassword"] is True
    assert admin.patch(f"/api/admin/users/{bob_id}", json={"role": "admin"}).json()["role"] == "admin"
    assert admin.patch(f"/api/admin/users/{bob_id}", json={"role": "user"}).json()["role"] == "user"
    admin_id = next(u["id"] for u in users if u["role"] == "admin")
    assert admin.patch(f"/api/admin/users/{admin_id}", json={"role": "user"}).status_code == 403  # last admin / self
    assert admin.patch(f"/api/admin/users/{admin_id}", json={"is_active": False}).status_code == 403
    assert admin.post(f"/api/admin/users/{bob_id}/reset-password", json={"temporary_password": "Temp12345!"}).status_code == 200
    assert bob.get("/api/auth/me").json()["authenticated"] is False  # sessions revoked
    assert admin.post(f"/api/admin/users/{bob_id}/delete", json={"confirm_email": "wrong@example.com"}).status_code == 400
    assert admin.post(f"/api/admin/users/{admin_id}/delete", json={"confirm_email": "root@example.com"}).status_code == 403
    assert admin.post(f"/api/admin/users/{bob_id}/delete", json={"confirm_email": "bob@example.com"}).status_code == 200
    actions = [e["action"] for e in admin.get("/api/admin/audit").json()["items"]]
    assert {"user.create", "user.role", "user.reset_password", "user.delete"} <= set(actions)
    assert "Temp12345" not in str(admin.get("/api/admin/audit").json())  # secrets never logged


def test_admin_announcements_orders_and_stats(alice):
    admin = make_admin()
    alice.post("/api/trading/orders", json={"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01", "client_request_id": "k1"})
    assert admin.get("/api/admin/orders").json()["items"][0]["userEmail"] == "alice@example.com"
    assert admin.get("/api/admin/stats").json()["filledOrders"] == 1
    assert admin.post("/api/admin/announcements", json={"message": "Maintenance tonight", "level": "warning"}).status_code == 201
    assert alice.get("/api/announcements").json()["items"][0]["message"] == "Maintenance tonight"
    aid = admin.get("/api/admin/announcements").json()["items"][0]["id"]
    assert admin.delete(f"/api/admin/announcements/{aid}").status_code == 204
    assert alice.get("/api/announcements").json()["items"] == []


# ---------------------------------------------------------------------------- AI
class FakeAI(AIProvider):
    name, supports_images = "fake", True

    def __init__(self, reply='{"summary": "ok", "whatWentWell": [], "whatToImprove": [], "planAdherenceComment": "", "lesson": "x"}'):
        super().__init__("k", "m")
        self.reply, self.calls = reply, []

    def complete(self, system, messages, *, json_mode=False, max_tokens=1400):
        self.calls.append((system, messages))
        return self.reply


def test_ai_unavailable_is_graceful(alice):
    s = alice.get("/api/ai/status").json()
    assert s["available"] is False and "not configured" in s["message"]
    r = alice.post("/api/ai/chat", json={"message": "hi"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"]
    assert alice.get("/api/portfolio/summary").status_code == 200  # core app unaffected


def test_ai_trade_review_uses_python_numbers_and_guardrails(alice):
    fake = FakeAI()
    set_provider_override(fake)
    t = alice.post("/api/journal/trades", json={"symbol": "BTCUSDT", "direction": "BUY", "entry_price": "100", "quantity": "2", "stop_loss": "95", "target_price": "115"}).json()
    assert alice.post(f"/api/ai/review/trade/{t['id']}").status_code == 409  # not completed yet
    alice.post(f"/api/journal/trades/{t['id']}/complete", json={"exit_price": "110", "exit_reason": "TARGET_HIT"})
    r = alice.post(f"/api/ai/review/trade/{t['id']}")
    assert r.status_code == 200 and r.json()["content"]["lesson"] == "x"
    system, msgs = fake.calls[-1]
    assert '"netPnl": "20"' in msgs[0].text and "never tell the user to buy or sell" in system and "Never guarantee" in system
    assert alice.get("/api/ai/insights?kind=TRADE").json()["items"][0]["tradeId"] == t["id"]
    assert second_client().post(f"/api/ai/review/trade/{t['id']}").status_code == 404


def test_ai_period_review_without_trades_makes_no_ai_call(alice):
    fake = FakeAI()
    set_provider_override(fake)
    r = alice.post("/api/ai/review/weekly").json()
    assert r["content"] is None and "nothing to review" in r["message"] and fake.calls == []


def test_ai_chat_bad_json_and_image_validation(alice):
    set_provider_override(FakeAI(reply="You hold nothing yet."))
    assert alice.post("/api/ai/chat", json={"message": "how am I doing?"}).json()["reply"] == "You hold nothing yet."
    cid = alice.get("/api/ai/conversations").json()["items"][0]["id"]
    assert len(alice.get(f"/api/ai/conversations/{cid}").json()["messages"]) == 2
    bad = base64.b64encode(b"not an image").decode()
    assert alice.post("/api/ai/chat", json={"message": "see", "images": [bad]}).status_code == 400
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    assert alice.post("/api/ai/chat", json={"message": "see", "images": [f"data:image/png;base64,{png}"]}).status_code == 200
    set_provider_override(FakeAI(reply="not json"))
    t = alice.post("/api/journal/trades", json={"symbol": "BTCUSDT", "direction": "BUY", "entry_price": "100", "quantity": "2", "stop_loss": "95", "target_price": "115"}).json()
    alice.post(f"/api/journal/trades/{t['id']}/complete", json={"exit_price": "110", "exit_reason": "TARGET_HIT"})
    assert alice.post(f"/api/ai/review/trade/{t['id']}").status_code == 503


def test_ai_chart_analysis_passes_verified_indicators(alice):
    fake = FakeAI(reply='{"summary": "s", "observations": [], "risks": [], "indicatorNotes": []}')
    set_provider_override(fake)
    r = alice.post("/api/ai/chart-analysis", json={"symbol": "BTCUSDT", "timeframe": "1h"})
    assert r.status_code == 200 and r.json()["content"]["facts"]["indicators"]["sma20"] is not None
    assert "quoteAsOf" in fake.calls[-1][1][0].text


GOOD_KEY = "AIzaSyTestKey0123456789abcdefghijk"


def _fake_gemini(monkeypatch, working=("gemini-3.8-flash", "gemini-3.5-flash-lite"), listed=None, bad_key=False):
    """No network: Gemini's model list and the per-model test request are faked."""
    from app.services.ai import providers

    listed = listed or ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-pro", "gemini-3.8-live", "text-embedding-004"]
    calls = []

    def list_models(self):
        if bad_key:
            raise providers.AIUnavailable("Gemini rejected the API key (API key not valid).")
        calls.append(("list", self.key))
        return listed

    def probe(self, model):
        calls.append(("probe", model))
        return (model in working, "" if model in working else "HTTP 429: quota exceeded")

    monkeypatch.setattr(providers.GeminiProvider, "list_models", list_models)
    monkeypatch.setattr(providers.GeminiProvider, "probe", probe)
    return calls


def test_admin_ai_settings_require_admin(alice):
    assert alice.post("/api/admin/ai-config/test", json={}).status_code == 403
    assert alice.put("/api/admin/ai-config", json={"model": "gemini-3.8-flash"}).status_code == 403
    assert alice.delete("/api/admin/ai-config/key").status_code == 403


def test_admin_ai_old_multi_provider_settings_are_gone(alice):
    admin = make_admin()
    cfg = admin.get("/api/admin/ai-config").json()
    assert "keysConfigured" not in cfg and cfg["key"]["configured"] is False and cfg["status"]["available"] is False
    assert admin.put("/api/admin/ai-config", json={"provider": "groq", "model": "llama-3.3-70b-versatile"}).status_code in (400, 422)   # no provider choice any more


def test_admin_tests_key_and_lists_only_working_free_models(alice, monkeypatch):
    admin = make_admin()
    calls = _fake_gemini(monkeypatch, working=("gemini-3.8-flash", "gemini-3.5-flash-lite"))
    r = admin.post("/api/admin/ai-config/test", json={"api_key": GOOD_KEY}).json()
    assert r["ok"] is True and [m["id"] for m in r["models"]] == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert r["checked"] == 3 and [f["id"] for f in r["failed"]] == ["gemini-3.1-flash-lite"]
    probed = {c[1] for c in calls if c[0] == "probe"}
    assert probed == {"gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"}   # Pro, live and embedding models are never even tried
    assert GOOD_KEY not in str(r)
    assert admin.get("/api/admin/ai-config").json()["key"]["configured"] is False   # testing never saves anything


def test_admin_test_reports_bad_key_and_bad_input(alice, monkeypatch):
    admin = make_admin()
    _fake_gemini(monkeypatch, bad_key=True)
    r = admin.post("/api/admin/ai-config/test", json={"api_key": GOOD_KEY}).json()
    assert r["ok"] is False and r["models"] == [] and "rejected" in r["message"]
    assert admin.post("/api/admin/ai-config/test", json={"api_key": "not a key!"}).status_code == 400
    assert admin.post("/api/admin/ai-config/test", json={}).status_code == 400   # nothing typed and nothing saved
    _fake_gemini(monkeypatch, working=())
    r = admin.post("/api/admin/ai-config/test", json={"api_key": GOOD_KEY}).json()
    assert r["ok"] is False and "none of the free" in r["message"]


def test_admin_saves_key_encrypted_never_returns_it_and_ai_uses_it(alice, monkeypatch):
    admin = make_admin()
    _fake_gemini(monkeypatch)
    r = admin.put("/api/admin/ai-config", json={"api_key": GOOD_KEY, "model": "gemini-3.5-flash-lite"})
    assert r.status_code == 200
    cfg = r.json()
    assert cfg["key"] == {"configured": True, "source": "database", "hint": "AIza…hijk", "unreadable": False}
    assert cfg["model"] == "gemini-3.5-flash-lite" and cfg["modelIsFree"] is True and cfg["status"] == {**cfg["status"], "available": True, "provider": "gemini", "model": "gemini-3.5-flash-lite"}
    assert GOOD_KEY not in admin.get("/api/admin/ai-config").text and GOOD_KEY not in admin.get("/api/admin/audit").text
    from app.models.tables import AppSetting
    with SessionLocal() as db:
        stored = db.get(AppSetting, "ai_gemini_key").value
    assert stored.startswith("enc1:") and GOOD_KEY not in stored    # encrypted at rest
    assert alice.get("/api/ai/status").json()["available"] is True   # every user's AI now runs on the saved key
    # model-only change keeps the key; the saved key is tested instead of a typed one
    assert admin.put("/api/admin/ai-config", json={"model": "gemini-3.8-flash"}).json()["model"] == "gemini-3.8-flash"
    assert admin.post("/api/admin/ai-config/test", json={}).json()["ok"] is True
    # removing the key switches the AI off again
    assert admin.delete("/api/admin/ai-config/key").json()["key"]["configured"] is False
    assert alice.get("/api/ai/status").json()["available"] is False
    assert admin.delete("/api/admin/ai-config/key").status_code == 404


def test_admin_cannot_save_paid_unknown_or_non_working_models(alice, monkeypatch):
    admin = make_admin()
    _fake_gemini(monkeypatch, working=("gemini-3.8-flash",))
    for model in ("gemini-2.5-pro", "gemini-3.1-pro-preview", "claude-sonnet-5-5", "gemini-3.8-live"):
        assert admin.put("/api/admin/ai-config", json={"api_key": GOOD_KEY, "model": model}).status_code == 400
    r = admin.put("/api/admin/ai-config", json={"api_key": GOOD_KEY, "model": "gemini-3.5-flash-lite"})   # free, but did not answer
    assert r.status_code == 400 and "Nothing was saved" in r.json()["detail"]
    assert admin.put("/api/admin/ai-config", json={"model": "gemini-3.8-flash"}).status_code == 400   # no key anywhere
    assert admin.get("/api/admin/ai-config").json()["key"]["configured"] is False


def test_saved_key_that_cannot_be_decrypted_is_reported_not_leaked(alice, monkeypatch):
    admin = make_admin()
    _fake_gemini(monkeypatch)
    admin.put("/api/admin/ai-config", json={"api_key": GOOD_KEY, "model": "gemini-3.8-flash"})
    from app.config import settings
    monkeypatch.setattr(settings, "SECRET_KEY", "a-different-secret-key-after-restart")
    admin.post("/api/auth/login", json={"email": "root@example.com", "password": PW})   # sessions are keyed by SECRET_KEY too, so sign in again
    cfg = admin.get("/api/admin/ai-config").json()
    assert cfg["key"]["unreadable"] is True and cfg["key"]["configured"] is False and cfg["status"]["available"] is False


def test_environment_key_is_only_a_fallback(alice, monkeypatch):
    admin = make_admin()
    from app.config import settings
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "envkey0123456789abcdefghij")
    cfg = admin.get("/api/admin/ai-config").json()
    assert cfg["key"]["source"] == "environment" and cfg["status"]["available"] is True and "envkey0123456789abcdefghij" not in str(cfg)
    _fake_gemini(monkeypatch)
    assert admin.put("/api/admin/ai-config", json={"api_key": GOOD_KEY, "model": "gemini-3.8-flash"}).json()["key"]["source"] == "database"   # the admin's key wins


def test_triggered_alert_sends_email(alice, providers, monkeypatch):
    import threading
    from app.services import auth_service, alert_email
    from app.models.tables import PriceAlert

    sent = []
    monkeypatch.setattr(auth_service, "smtp_deliver", lambda msg, cfg=None: sent.append(msg))
    monkeypatch.setattr(alert_email.email_config, "effective", lambda db: type("C", (), {"host": "smtp.test", "from_addr": "noreply@test", "from_name": "TradeLens", "base_url": ""})())
    a = alice.post("/api/alerts", json={"symbol": "BTCUSDT", "direction": "ABOVE", "target_price": "65000"}).json()
    providers["crypto"].set("BTCUSDT", "65500")
    watchlist_service.process_alerts()
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(timeout=5)
    assert len(sent) == 1 and sent[0]["To"] == "alice@example.com" and "BTCUSDT" in sent[0]["Subject"]
    with SessionLocal() as db:
        assert db.get(PriceAlert, a["id"]).email_status == "SENT"
    assert alice.get("/api/alerts").json()["items"][0]["emailStatus"] == "SENT"


def test_alert_email_failure_is_recorded_not_raised(alice, providers, monkeypatch):
    import threading
    from app.services import auth_service, alert_email

    def boom(msg, cfg=None):
        raise OSError("down")

    monkeypatch.setattr(auth_service, "smtp_deliver", boom)
    monkeypatch.setattr(alert_email.email_config, "effective", lambda db: type("C", (), {"host": "smtp.test", "from_addr": "n@test", "from_name": "T", "base_url": ""})())
    alice.post("/api/alerts", json={"symbol": "BTCUSDT", "direction": "ABOVE", "target_price": "65000"})
    providers["crypto"].set("BTCUSDT", "65500")
    assert len(watchlist_service.process_alerts()) == 1
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(timeout=5)
    assert alice.get("/api/alerts").json()["items"][0]["emailStatus"].startswith("FAILED")
