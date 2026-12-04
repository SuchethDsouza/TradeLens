"""The demo-data seeder must produce data that the real API, ledger and analytics accept and reconcile."""
import json
from decimal import Decimal

from sqlalchemy import select

from app.database import SessionLocal
from app.models.tables import Fill, JournalTrade, Position, TradingAccount, User
from app.schemas.journal import check_price_relationships
from app.services import journal_service
from scripts import seed_demo_data as seed


def _seed(email="alice@example.com", days=90, seed_=24):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        out = seed.seed_user(db, user, days, seed_)
        db.commit()
        return out


def test_three_months_of_paper_and_journal_data_via_the_real_api(alice):
    paper, jr, imported = _seed()
    assert all(p["closedFills"] >= 20 for p in paper)  # enough closed trades for non-"small sample" account stats
    assert jr["completed"] >= 60 and imported > 0

    for m in ("STOCK", "US", "CRYPTO"):
        a = alice.get(f"/api/analytics/account/{m}").json()
        assert a["overview"]["totalTrades"] >= 20 and a["overview"]["sampleWarning"] is None
        days = [c["date"] for c in a["calendar"]]
        assert days and (max(days) > "2000") and len(set(days)) >= 20  # trades spread over many days
    j = alice.get("/api/analytics/journal").json()
    assert j["overview"]["totalTrades"] >= 60 and j["behavioral"]["hasSufficientData"]
    assert len(j["byStrategy"]) >= 5 and len(j["equityCurve"]) == j["overview"]["totalTrades"]
    assert {r["label"] for r in j["behavioral"]["byMotivation"]} >= {"FOLLOWING_MY_PLAN", "FOMO"}
    by = {r["label"]: Decimal(r["winRate"]) for r in j["behavioral"]["byMotivation"]}
    assert by["FOLLOWING_MY_PLAN"] > by["FOMO"]  # disciplined trades outperform emotional ones in the sample

    listing = alice.get("/api/journal/trades?page_size=100").json()
    statuses = {t["status"] for t in (listing["items"] if isinstance(listing, dict) and "items" in listing else listing["trades"])}
    assert statuses == {"COMPLETED", "ACTIVE", "PLANNED"}


def test_ledger_reconciles_and_journal_follows_the_standards(alice):
    _seed()
    with SessionLocal() as db:
        for a in db.scalars(select(TradingAccount)):
            fills = list(db.scalars(select(Fill).where(Fill.account_id == a.id).order_by(Fill.id)))
            assert sum(f.realized_pnl for f in fills) == a.realized_pnl and sum(f.fee for f in fills) == a.total_fees
            assert fills[-1].cash_after == a.cash_balance and a.cash_balance >= 0
            held = sum(abs(p.quantity) * p.avg_entry_price for p in db.scalars(select(Position).where(Position.account_id == a.id)))
            assert abs(a.initial_balance + a.realized_pnl - held - a.cash_balance) < Decimal("0.0001")
        for t in db.scalars(select(JournalTrade)):
            if t.is_demo:  # imported from a paper order: no plan fields (stop/target/R:R)
                continue
            check_price_relationships(t.direction, t.entry_price, t.stop_loss, t.target_price)
            assert (t.risk_amount, t.potential_reward, t.risk_reward_ratio) == journal_service.calculate_risk_reward(
                t.direction, t.entry_price, t.quantity, t.stop_loss, t.target_price)
            if t.status == "COMPLETED":
                assert (t.gross_pnl, t.net_pnl, t.result) == journal_service.calculate_pnl(
                    t.direction, t.actual_entry_price, t.exit_price, t.quantity, t.fees, t.other_costs)
                assert t.created_at <= t.activated_at < t.completed_at
                assert t.exit_reason and t.plan_adherence and t.reflection and t.strategy_id and json.loads(t.confirmations)


def test_seed_is_deterministic_and_refuses_to_overwrite(alice):
    first = _seed()
    with SessionLocal() as db:
        user = db.scalar(select(User))
        assert seed.has_data(db, user.id)  # the CLI uses this to refuse a second run without --reset
        seed.wipe(db, user.id)
        db.commit()
        assert not seed.has_data(db, user.id)
    assert _seed() == first  # same seed -> same numbers
