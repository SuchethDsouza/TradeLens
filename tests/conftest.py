"""Test harness: temp SQLite file, fake market-data providers, no internet, no scheduler."""
import os
import tempfile
from datetime import datetime, timezone
from decimal import Decimal

_tmp = tempfile.mkdtemp(prefix="tradelens-test-")
os.environ.update({"DATABASE_URL": f"sqlite:///{_tmp}/test.db", "SCHEDULER_ENABLED": "false", "SECRET_KEY": "test-secret-key-test-secret-key",
                   "ENVIRONMENT": "test", "GEMINI_API_KEY": "", "ADMIN_EMAIL": "", "ADMIN_PASSWORD": ""})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tables import User, UserProfile  # noqa: E402
from app.security import auth_limiter, hash_password  # noqa: E402
from app.services import google_config, journal_service  # noqa: E402
from app.services.ai.providers import set_provider_override  # noqa: E402
from app.services.market_data import registry  # noqa: E402
from tests.fakes import FakeProvider  # noqa: E402
from app.security import research_limiter  # noqa: E402
from app.services.research.fixture_provider import FixtureProvider  # noqa: E402
from app.services.research.market_data import MarketDataService, set_market_data_service  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_state():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        journal_service.seed_strategies(db)
    auth_limiter.reset()
    research_limiter.reset()
    google_config.invalidate()   # the CSP header caches the Google client ID for a few seconds
    set_provider_override(None)
    research = FixtureProvider()  # SYNTHETIC company-research data; never real
    set_market_data_service(MarketDataService(research))
    stock, crypto, us = FakeProvider("STOCK", "INR"), FakeProvider("CRYPTO", "USDT"), FakeProvider("US", "USD")
    us.set("AAPL.US", "200"); us.set("MSFT.US", "400")
    stock.set("RELIANCE.NS", "2500"); stock.set("TCS.NS", "4000")
    crypto.set("BTCUSDT", "60000"); crypto.set("ETHUSDT", "3000")
    registry.set_providers(stock, crypto, us)
    yield {"stock": stock, "crypto": crypto, "us": us, "research": research}
    registry.reset_providers()
    set_market_data_service(None)


@pytest.fixture
def providers(fresh_state):
    return fresh_state


@pytest.fixture
def client():
    with TestClient(app) as c:  # lifespan runs init_db/seed; scheduler disabled
        yield c


PW = "Sup3rSecret!"


def make_user(client: TestClient, email="alice@example.com", name="Alice"):
    r = client.post("/api/auth/register", json={"email": email, "full_name": name, "password": PW})
    assert r.status_code == 201, r.text
    return r.json()["user"]


@pytest.fixture
def alice(client):
    make_user(client)
    return client


def second_client(email="bob@example.com") -> TestClient:
    c = TestClient(app)
    make_user(c, email, "Bob")
    return c


def make_admin(email="root@example.com") -> TestClient:
    with SessionLocal() as db:
        u = User(email=email, full_name="Root", password_hash=hash_password(PW), role="admin")
        u.profile = UserProfile()
        db.add(u)
        db.commit()
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def research_provider(fresh_state):
    return fresh_state["research"]
