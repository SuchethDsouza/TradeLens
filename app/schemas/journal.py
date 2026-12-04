from __future__ import annotations

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from ..models.enums import ExitReason, MarketCondition, PlanAdherence, TradeDirection


def _clean_list(v: Optional[list[str]]) -> Optional[list[str]]:
    """Confirmations: trim, drop blanks and duplicates, keep each entry short."""
    if v is None:
        return None
    out: list[str] = []
    for item in v:
        s = str(item).strip()
        if s and len(s) <= 40 and s.lower() not in (x.lower() for x in out):
            out.append(s)
    return out


def _clean_text(v: Optional[str]) -> Optional[str]:
    s = (v or "").strip()
    return s or None


def check_price_relationships(direction: str, entry: Decimal, stop: Decimal, target: Decimal) -> None:
    """BUY (long): stop below entry, target above. SELL (short): stop above entry, target below."""
    if direction == "BUY":
        if stop >= entry:
            raise ValueError("For a BUY trade, stop loss must be below the entry price.")
        if target <= entry:
            raise ValueError("For a BUY trade, target price must be above the entry price.")
    else:
        if stop <= entry:
            raise ValueError("For a SELL trade, stop loss must be above the entry price.")
        if target >= entry:
            raise ValueError("For a SELL trade, target price must be below the entry price.")


class PlanCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    strategy_id: Optional[int] = None
    direction: TradeDirection
    market_condition: Optional[MarketCondition] = None
    confirmations: Optional[list[str]] = Field(default=None, max_length=10)
    motivation: Optional[str] = Field(default=None, max_length=60)  # the user's own words (suggestions are only suggestions)
    rationale: Optional[str] = Field(default=None, max_length=2000)
    entry_price: Decimal = Field(gt=0)
    quantity: Decimal = Field(gt=0)
    stop_loss: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)
    checklist_setup_confirmed: bool = False
    checklist_risk_acceptable: bool = False
    checklist_stop_loss_defined: bool = False
    checklist_target_defined: bool = False

    @model_validator(mode="after")
    def _relationships(self):
        self.confirmations, self.motivation = _clean_list(self.confirmations), _clean_text(self.motivation)
        check_price_relationships(self.direction.value, self.entry_price, self.stop_loss, self.target_price)
        return self


class PlanUpdate(BaseModel):
    strategy_id: Optional[int] = None
    market_condition: Optional[MarketCondition] = None
    confirmations: Optional[list[str]] = Field(default=None, max_length=10)
    motivation: Optional[str] = Field(default=None, max_length=60)
    rationale: Optional[str] = Field(default=None, max_length=2000)
    entry_price: Optional[Decimal] = Field(default=None, gt=0)
    quantity: Optional[Decimal] = Field(default=None, gt=0)
    stop_loss: Optional[Decimal] = Field(default=None, gt=0)
    target_price: Optional[Decimal] = Field(default=None, gt=0)
    checklist_setup_confirmed: Optional[bool] = None
    checklist_risk_acceptable: Optional[bool] = None
    checklist_stop_loss_defined: Optional[bool] = None
    checklist_target_defined: Optional[bool] = None

    @model_validator(mode="after")
    def _tidy(self):
        if "confirmations" in self.model_fields_set:
            self.confirmations = _clean_list(self.confirmations)
        if "motivation" in self.model_fields_set:
            self.motivation = _clean_text(self.motivation)
        return self


class ActivateRequest(BaseModel):
    actual_entry_price: Optional[Decimal] = Field(default=None, gt=0)


class CompleteRequest(BaseModel):
    exit_price: Decimal = Field(gt=0)
    exit_reason: ExitReason
    fees: Decimal = Field(default=Decimal("0"), ge=0)
    other_costs: Decimal = Field(default=Decimal("0"), ge=0)
    plan_adherence: Optional[PlanAdherence] = None
    reflection: Optional[str] = Field(default=None, max_length=2000)


class NotesRequest(BaseModel):
    reflection: str = Field(max_length=2000)


class StrategyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=255)
