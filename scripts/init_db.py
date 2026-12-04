"""Create all tables and seed built-in data. Safe to run repeatedly.

    python -m scripts.init_db
"""
from app.database import SessionLocal, init_db
from app.services import journal_service


def main() -> None:
    init_db()
    with SessionLocal() as db:
        journal_service.seed_strategies(db)
    print("Database ready (tables created, built-in journal strategies seeded).")


if __name__ == "__main__":
    main()
