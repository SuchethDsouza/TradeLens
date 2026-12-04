"""The admin-dashboard test-data seeder: 20 users + 4 months of data for the admin, reconciling and re-runnable."""
import sys

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models.tables import AIConversation, AIInsight, Fill, JournalTrade, Order, PriceAlert, ResearchReport, TradingAccount, User
from scripts import seed_testing_data as seed

ADMIN = "suchethdza@gmail.com"


def _run(monkeypatch, *extra):
    monkeypatch.setattr(sys, "argv", ["seed", "--admin-password", "Adm1n!Pass99", *extra])
    seed.main()


def test_seeds_twenty_users_and_four_months_for_the_admin(client, monkeypatch):
    _run(monkeypatch)
    with SessionLocal() as db:
        c = lambda M, *w: db.scalar(select(func.count()).select_from(M).where(*w))  # noqa: E731
        assert c(User, User.role == "user") == 20 and c(User, User.is_active.is_(False)) == 2
        admin = db.scalar(select(User).where(User.email == ADMIN))
        assert admin.role == "admin"
        first = db.scalar(select(func.min(Order.created_at)).where(Order.user_id == admin.id))
        assert (seed.NOW - first).days >= 110                       # about four months of history
        assert c(JournalTrade, JournalTrade.user_id == admin.id) >= 80 and c(PriceAlert, PriceAlert.user_id == admin.id) >= 20
        assert c(AIConversation, AIConversation.user_id == admin.id) >= 30 and c(ResearchReport, ResearchReport.user_id == admin.id) >= 5
        assert {r for (r,) in db.execute(select(AIInsight.kind).where(AIInsight.user_id == admin.id).distinct())} == {"TRADE", "WEEKLY", "MONTHLY", "CHART"}
        assert c(Order, Order.status == "PENDING") > 0 and c(Order, Order.status == "CANCELLED") > 0 and c(Order, Order.status == "REJECTED") > 0
        for a in db.scalars(select(TradingAccount)):               # every wallet still reconciles
            fills = list(db.scalars(select(Fill).where(Fill.account_id == a.id).order_by(Fill.id)))
            if fills:
                assert sum(f.realized_pnl for f in fills) == a.realized_pnl and fills[-1].cash_after == a.cash_balance and a.cash_balance >= 0
        assert not c(Order, Order.created_at > seed.NOW)


def test_refuses_to_run_twice_and_reset_recreates(client, monkeypatch):
    _run(monkeypatch)
    try:
        _run(monkeypatch)
        raise AssertionError("second run should have exited")
    except SystemExit as e:
        assert "--reset" in str(e)
    _run(monkeypatch, "--reset", "--yes")
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.role == "user")) == 20
