from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User
from ..services import ai_service as svc

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.status(db)


@router.get("/models")
def models(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.available_models(db, user.id)


class PreferencesBody(BaseModel):
    """Only the fields that are sent are changed. model: '' goes back to the administrator's model."""
    model: Optional[str] = Field(default=None, max_length=80)
    reply_length: Optional[str] = Field(default=None, pattern="^(concise|balanced|detailed)$")
    use_context: Optional[bool] = None


@router.get("/preferences")
def get_preferences(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.preferences(db, user.id)


@router.put("/preferences")
def put_preferences(body: PreferencesBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.update_preferences(db, user.id, body.model_dump(exclude_unset=True))


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: Optional[int] = None   # omitted = start a new conversation
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    images: Optional[list[str]] = Field(default=None, max_length=3)


@router.post("/chat")
def chat(body: ChatBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.chat(db, user.id, body.message, body.images, body.market, body.conversation_id)


class EditBody(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


@router.post("/chat/messages/{message_id}/edit")
def edit_message(message_id: int, body: EditBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.edit_message(db, user.id, message_id, body.message)


@router.post("/conversations/{conversation_id}/regenerate")
def regenerate(conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.regenerate(db, user.id, conversation_id)


@router.get("/conversations")
def conversations(market: Optional[str] = Query(None, pattern="^(STOCK|US|CRYPTO)$"), q: Optional[str] = Query(None, max_length=100),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": svc.list_conversations(db, user.id, market, q)}


@router.delete("/conversations", status_code=204)
def delete_all_conversations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.delete_all_conversations(db, user.id)


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.get_conversation(db, user.id, conversation_id)


class RenameBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: RenameBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.rename_conversation(db, user.id, conversation_id, body.title)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.delete_conversation(db, user.id, conversation_id)


@router.post("/review/trade/{trade_id}")
def review_trade(trade_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.trade_review(db, user.id, trade_id)


@router.post("/review/{kind}")
def review_period(kind: str, ref: Optional[date] = None, market: Optional[str] = Query(None, pattern="^(STOCK|US|CRYPTO)$"),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.period_review(db, user.id, kind, ref, market)


class ChartBody(BaseModel):
    symbol: str
    timeframe: str = "1D"
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    images: Optional[list[str]] = Field(default=None, max_length=3)
    in_chat: bool = False                    # also write the analysis into a chat (the response then carries `chat`)
    conversation_id: Optional[int] = None    # with in_chat: the conversation to add it to; omitted = a new one


@router.post("/chart-analysis")
def chart(body: ChartBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.chart_analysis(db, user.id, body.symbol, body.timeframe, body.images, body.market, body.conversation_id, body.in_chat)


class ChartChatBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(default="1D", max_length=4)
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: Optional[int] = None   # continue a saved chart chat; omitted = start a new one
    view_from: Optional[int] = None    # unix seconds: left / right edge of what is on screen, so the AI knows what the user is looking at
    view_to: Optional[int] = None
    images: Optional[list[str]] = Field(default=None, max_length=1)   # optional screenshot of the chart


@router.post("/chart-chat")
def chart_chat(body: ChartChatBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.chart_chat(db, user.id, body.symbol, body.timeframe, body.message, None, body.market,
                          body.view_from, body.view_to, body.images, body.conversation_id)


@router.get("/insights")
def insights(kind: str | None = Query(None, pattern="^(?i)(TRADE|WEEKLY|MONTHLY|CHART)$"), market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": svc.list_insights(db, user.id, kind, market=market)}
