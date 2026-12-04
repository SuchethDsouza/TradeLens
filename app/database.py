"""SQLite engine, session handling and the decimal-safe column type.

Money columns use `DecimalText`: the value is stored as a TEXT string such as
"1234.560000" and converted to/from `decimal.Decimal`, so no float ever touches
a balance, price or P&L figure.

Concurrency: WAL journal, foreign keys ON, busy_timeout. Balance-changing code
calls `lock_for_write(db)` as its FIRST statement, which makes SQLite take the
database write lock before any read — so two simultaneous orders can never both
spend the same cash (see services/trading_engine.py).
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterator

from sqlalchemy import String, create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DecimalText(TypeDecorator):
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(value if isinstance(value, Decimal) else Decimal(str(value)))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class UTCDateTime(TypeDecorator):
    """Stores timezone-aware datetimes as ISO-8601 UTC strings."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()

    def process_result_value(self, value, dialect):
        return None if value is None else datetime.fromisoformat(value)


class Base(DeclarativeBase):
    pass


def _make_engine(url: str) -> Engine:
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 15}}
    if ":memory:" in url:
        from sqlalchemy.pool import StaticPool

        kwargs["poolclass"] = StaticPool
    eng = create_engine(url, **kwargs)

    @event.listens_for(eng, "connect")
    def _pragmas(dbapi_conn, _):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()

    return eng


engine = _make_engine(settings.DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def lock_for_write(db: Session) -> None:
    """Acquire SQLite's write lock now (before any read in this transaction)."""
    # A write statement takes the lock when it starts, even if it changes no row.
    db.execute(text("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('__write_lock__', '1')"))


def init_db(bind: Engine | None = None) -> None:
    from . import models  # noqa: F401  (registers tables)

    Base.metadata.create_all(bind or engine)
    _add_missing_columns(bind or engine)


def _add_missing_columns(bind: Engine) -> None:
    """create_all() never alters existing tables, so databases created by an older version of the app would miss
    newly added columns. Adds any missing NULLABLE column (safe, no data change). No-op on a fresh database."""
    from sqlalchemy import inspect

    insp = inspect(bind)
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have and col.nullable and not col.primary_key:
                    ddl = col.type.compile(dialect=bind.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
