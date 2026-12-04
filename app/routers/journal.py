from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User
from ..schemas.journal import ActivateRequest, CompleteRequest, NotesRequest, PlanCreate, PlanUpdate, StrategyCreate
from ..services import journal_service as svc

router = APIRouter(prefix="/api/journal", tags=["journal"])


@router.get("/strategies")
def strategies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": svc.list_strategies(db, user.id)}


@router.post("/strategies", status_code=201)
def new_strategy(body: StrategyCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = svc.create_strategy(db, user.id, body.name, body.description)
    return {"id": s.id, "name": s.name, "description": s.description, "builtIn": False}


@router.get("/export")
def export(format: str = Query("xlsx", pattern="^(xlsx|csv)$"), market: str | None = Query(None, pattern="^(?i)(STOCK|US|CRYPTO)$"),
           status: str | None = Query(None, pattern="^(?i)(PLANNED|ACTIVE|COMPLETED)$"), result: str | None = Query(None, pattern="^(?i)(WIN|LOSS|BREAKEVEN)$"),
           q: str | None = Query(None, max_length=30), view: str = Query("journal", pattern="^(journal|history)$"),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Download the user's own journal entries as an Excel workbook or CSV.

    view=journal is the planning layout, view=history the results layout; the filenames differ so the two files never clash."""
    from datetime import date

    from ..services import journal_export

    rows, _ = svc.list_trades(db, user.id, status=status, market=market, result=result, q=q, sort="oldest" if view == "journal" else "newest", page=1, page_size=5000)
    flat = [journal_export.flatten(svc.trade_dict(t)) for t in rows]
    tag = {"STOCK": "india", "US": "us", "CRYPTO": "crypto"}.get((market or "").upper(), "all-markets")
    name = f"tradelens-{'trade-history' if view == 'history' else 'trading-journal'}-{tag}-{date.today().isoformat()}"
    if format == "csv":
        return Response(journal_export.to_csv(flat, view), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    try:
        label = "Trade history" if view == "history" else "Trading journal"
        data = journal_export.to_xlsx(flat, f"{label} — {journal_export.MARKET_NAME.get((market or '').upper(), 'all markets')}", view)
    except ImportError:
        return Response("Excel export needs the 'openpyxl' package: run  pip install openpyxl  and restart the server (or download the CSV instead).", status_code=501)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


@router.get("/trades")
def list_trades(status: str | None = Query(None, pattern="^(?i)(PLANNED|ACTIVE|COMPLETED)$"), market: str | None = Query(None, pattern="^(?i)(STOCK|US|CRYPTO)$"),
                result: str | None = Query(None, pattern="^(?i)(WIN|LOSS|BREAKEVEN)$"), q: str | None = Query(None, max_length=30), strategy_id: int | None = None,
                sort: str = Query("newest", pattern="^(newest|oldest)$"), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, total = svc.list_trades(db, user.id, status=status, market=market, q=q, result=result, strategy_id=strategy_id, sort=sort, page=page, page_size=page_size)
    return {"items": [svc.trade_dict(t) for t in rows], "total": total, "page": page, "pageSize": page_size}


@router.post("/trades", status_code=201)
def create(body: PlanCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.create_plan(db, user.id, body))


@router.get("/trades/{trade_id}")
def get(trade_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.get_trade(db, user.id, trade_id))


@router.patch("/trades/{trade_id}")
def update(trade_id: int, body: PlanUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.update_plan(db, user.id, trade_id, body))


@router.post("/trades/{trade_id}/activate")
def activate(trade_id: int, body: ActivateRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.activate(db, user.id, trade_id, body))


@router.post("/trades/{trade_id}/complete")
def complete(trade_id: int, body: CompleteRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.complete(db, user.id, trade_id, body))


@router.put("/trades/{trade_id}/notes")
def notes(trade_id: int, body: NotesRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_dict(svc.set_notes(db, user.id, trade_id, body.reflection))


@router.delete("/trades/{trade_id}", status_code=204)
def delete(trade_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.delete_trade(db, user.id, trade_id)


@router.post("/from-order/{order_id}", status_code=201)
def from_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Explicit, user-initiated bridge: copy a closed (SELL) paper order into the journal."""
    return svc.trade_dict(svc.add_order_to_journal(db, user.id, order_id))
