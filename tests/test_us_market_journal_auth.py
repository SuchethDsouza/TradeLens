"""US market, journal export / free-text fields, Google-login guard, password rules, SMTP delivery, AI model recovery."""
import smtplib
import types

from app.services.ai import model_pick
from tests.conftest import PW, second_client


def test_three_accounts_and_us_wallet_in_usd(alice, providers):
    accounts = alice.get("/api/trading/accounts").json()
    assert {a["market"]: a["currency"] for a in accounts} == {"STOCK": "INR", "US": "USD", "CRYPTO": "USDT"}


def test_us_order_uses_us_wallet_and_whole_shares(alice, providers):
    r = alice.post("/api/trading/orders", json={"symbol": "AAPL", "market": "US", "side": "BUY", "order_type": "MARKET", "quantity": "10", "client_request_id": "u1"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["order"]["symbol"] == "AAPL.US" and r.json()["order"]["market"] == "US"
    pos = alice.get("/api/portfolio/positions?market=US").json()["items"]
    assert [p["symbol"] for p in pos] == ["AAPL.US"]
    assert alice.get("/api/portfolio/positions?market=STOCK").json()["items"] == []
    frac = alice.post("/api/trading/orders", json={"symbol": "AAPL.US", "side": "BUY", "order_type": "MARKET", "quantity": "1.5", "client_request_id": "u2"})
    assert frac.status_code == 400


def test_us_symbol_never_leaks_into_other_markets(alice, providers):
    alice.post("/api/watchlist", json={"symbol": "MSFT.US"})
    alice.post("/api/watchlist", json={"symbol": "BTCUSDT"})
    assert [i["symbol"] for i in alice.get("/api/watchlist?market=US").json()["items"]] == ["MSFT.US"]
    assert [i["symbol"] for i in alice.get("/api/watchlist?market=CRYPTO").json()["items"]] == ["BTCUSDT"]


def test_journal_free_text_reason_confirmations_and_export(alice, providers):
    body = {"symbol": "BTCUSDT", "direction": "BUY", "entry_price": "60000", "quantity": "0.01", "stop_loss": "59000", "target_price": "62000",
            "motivation": "A friend's tip", "confirmations": ["RSI", " rsi ", "Fed meeting", ""], "rationale": "=1+1"}
    r = alice.post("/api/journal/trades", json=body)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["motivation"] == "A friend's tip" and t["confirmations"] == ["RSI", "Fed meeting"]
    csv = alice.get("/api/journal/export?format=csv&market=CRYPTO")
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    text = csv.content.decode("utf-8-sig")
    assert "BTCUSDT" in text and "'=1+1" in text           # formula injection neutralised
    assert alice.get("/api/journal/export?format=csv&market=US").content.decode("utf-8-sig").count("\n") == 1   # header only
    x = alice.get("/api/journal/export?format=xlsx")
    assert x.status_code in (200, 501)
    if x.status_code == 200:
        assert x.content[:2] == b"PK"                       # a real .xlsx (zip) file
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/journal/export?format=csv").status_code in (401, 403)


def test_google_login_off_by_default(client):
    assert client.get("/api/auth/providers").json() == {"google": None} or client.get("/api/auth/providers").status_code == 401
    r = client.post("/api/auth/google", json={"credential": "x" * 40})
    assert r.status_code in (400, 401)


def test_password_rules(client):
    def reg(pw, email="new@example.com", name="New User"):
        return client.post("/api/auth/register", json={"email": email, "full_name": name, "password": pw}).status_code
    assert reg("password123") == 422                  # too common
    assert reg("aaaa1111") == 422                     # repetitive
    assert reg("newuser-9x", email="newuser@example.com") == 422   # contains the email name
    assert reg("Str0ng-Pass!", name="   ") == 422     # blank name
    assert reg("Str0ng-Pass!") in (200, 201)


def test_smtp_delivery_uses_starttls_then_login_then_send(monkeypatch):
    from app.services import auth_service as a
    calls = []

    class Fake:
        def __init__(self, *args, **kw): calls.append("init")
        def __enter__(self): return self
        def __exit__(self, *e): return False
        def ehlo(self): calls.append("ehlo")
        def has_extn(self, x): return True
        def starttls(self, context=None): calls.append("starttls")
        def login(self, u, p): calls.append("login")
        def send_message(self, m): calls.append("send")

    monkeypatch.setattr(a, "smtplib", types.SimpleNamespace(SMTP=Fake, SMTP_SSL=Fake, SMTPNotSupportedError=smtplib.SMTPNotSupportedError))
    monkeypatch.setattr(a.settings, "SMTP_HOST", "smtp.test"); monkeypatch.setattr(a.settings, "SMTP_PORT", 587)
    monkeypatch.setattr(a.settings, "SMTP_USERNAME", "u"); monkeypatch.setattr(a.settings, "SMTP_PASSWORD", "p")
    a.smtp_deliver(a._build_reset_message("to@example.com", "http://127.0.0.1:8000/#/reset-password?token=abc"))
    assert calls.index("starttls") < calls.index("login") < calls.index("send")


def test_model_pick_keeps_only_free_gemini_chat_models():
    listed = ["models/gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-preview-05-20", "gemini-3.8-flash", "gemini-3.5-flash-lite",
              "gemini-3.8-live", "gemini-3.1-pro-preview", "text-embedding-004", "gemini-3.8-flash-image", "gemini-flash-latest"]
    assert model_pick.free_candidates(listed) == ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-flash-latest"]
    assert not any(model_pick.is_free_tier(m) for m in ("gemini-2.5-pro", "gemini-3.1-pro-preview", "gemini-3.8-live", "text-embedding-004", "claude-sonnet-5-5", "llama-3.3-70b-versatile", ""))
    assert model_pick.pick_default(["gemini-2.5-flash", "gemini-3.8-flash"]) == "gemini-3.8-flash"
    assert model_pick.pick_default(["gemini-2.5-flash", "gemini-3.8-flash"], current="gemini-2.5-flash") == "gemini-2.5-flash" and model_pick.pick_default([]) is None
    assert model_pick.model_label("gemini-3.5-flash-lite") == "Gemini 3.5 Flash-Lite"
    assert model_pick.is_model_missing(404, "") and not model_pick.is_model_missing(429, "quota")
    assert model_pick.is_bad_key(400, '{"error": {"message": "API key not valid. Please pass a valid API key."}}') and not model_pick.is_bad_key(429, "quota")
