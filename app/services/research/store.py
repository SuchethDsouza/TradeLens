"""Persistence for the research module (SQLAlchemy / SQLite).

* provider cache  — shared, holds public market data only.
* saved reports   — per user; every query filters on user_id, so one user can never read,
                    list, count or delete another user's reports (another user's id => 404).

The module's own watchlist and "recently viewed" were NOT carried over: TradeLens already has
both (services/watchlist_service.py), so the research pages use those instead of a second copy.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ...config import settings
from ...database import SessionLocal
from ...models.tables import ProviderCache, ResearchReport
from .errors import LimitExceededError, NotFoundError
from .utils.time_utils import utc_now_iso


# ---------------------------------------------------------------- provider cache
def cache_get(key: str, max_age: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """{'payload','fetched_at','age_seconds'} or None. max_age=None returns any age (stale fallback)."""
    with SessionLocal() as db:
        row = db.get(ProviderCache, key)
        if row is None:
            return None
        age = max(0.0, time.time() - row.fetched_epoch)
        if max_age is not None and age > max_age:
            return None
        return {"payload": json.loads(row.payload), "fetched_at": row.fetched_at, "age_seconds": int(age)}


def cache_set(key: str, payload: Any) -> str:
    fetched_at = utc_now_iso()
    with SessionLocal() as db:
        row = db.get(ProviderCache, key)
        if row is None:
            db.add(ProviderCache(key=key, payload=json.dumps(payload), fetched_at=fetched_at, fetched_epoch=time.time()))
        else:
            row.payload, row.fetched_at, row.fetched_epoch = json.dumps(payload), fetched_at, time.time()
        db.commit()
    return fetched_at


def cache_clear() -> None:
    with SessionLocal() as db:
        db.execute(delete(ProviderCache))
        db.commit()


# ---------------------------------------------------------------- saved reports
def _summary(r: ResearchReport) -> Dict[str, Any]:
    return {"id": r.id, "symbol": r.symbol, "company_name": r.company_name, "title": r.title, "mode": r.mode,
            "generated_at": r.generated_at, "data_retrieved_at": r.data_retrieved_at}


def report_save(db: Session, user_id: int, symbol: str, company_name: Optional[str], title: str, mode: str,
                content: Dict[str, Any], generated_at: str, data_retrieved_at: Optional[str]) -> Dict[str, Any]:
    limit = settings.RESEARCH_MAX_SAVED_REPORTS
    count = db.scalar(select(func.count()).select_from(ResearchReport).where(ResearchReport.user_id == user_id)) or 0
    if count >= limit:
        raise LimitExceededError(f"You can keep at most {limit} saved reports. Delete some first.")
    row = ResearchReport(user_id=user_id, symbol=symbol, company_name=company_name, title=title[:220], mode=mode,
                         content_json=json.dumps(content), generated_at=generated_at, data_retrieved_at=data_retrieved_at)
    db.add(row)
    db.commit()
    return _summary(row)


def report_list(db: Session, user_id: int) -> List[Dict[str, Any]]:
    rows = db.scalars(select(ResearchReport).where(ResearchReport.user_id == user_id).order_by(ResearchReport.id.desc()))
    return [_summary(r) for r in rows]


def _owned(db: Session, user_id: int, report_id: int) -> ResearchReport:
    row = db.scalar(select(ResearchReport).where(ResearchReport.id == report_id, ResearchReport.user_id == user_id))
    if row is None:  # same answer whether it never existed or belongs to someone else: no existence leak
        raise NotFoundError("Saved report not found.")
    return row


def report_get(db: Session, user_id: int, report_id: int) -> Dict[str, Any]:
    row = _owned(db, user_id, report_id)
    return {**_summary(row), "content": json.loads(row.content_json)}


def report_delete(db: Session, user_id: int, report_id: int) -> None:
    db.delete(_owned(db, user_id, report_id))
    db.commit()
