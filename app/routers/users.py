from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User, UserProfile
from ..schemas.auth import OnboardingRequest, ProfileUpdate
from .auth import user_public

router = APIRouter(prefix="/api/users", tags=["users"])


def _profile(db: Session, u: User) -> UserProfile:
    if not u.profile:
        u.profile = UserProfile()
        db.flush()
    return u.profile


@router.get("/me")
def get_me(user: User = Depends(current_user)):
    return user_public(user)


@router.patch("/me")
def update_me(body: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _profile(db, user)
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.theme:
        p.theme = body.theme
    if body.default_timeframe:
        p.default_timeframe = body.default_timeframe
    db.commit()
    return user_public(user)


@router.post("/me/onboarding")
def complete_onboarding(body: OnboardingRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every field is optional: users may skip any step. Saved values feed the rest of the app
    (default market/timeframe on the chart page, theme, risk % suggestion in the journal)."""
    p = _profile(db, user)
    if body.primary_market:
        p.primary_market = body.primary_market
    if body.experience_level:
        p.experience_level = body.experience_level.value
    if body.default_timeframe:
        p.default_timeframe = body.default_timeframe
    if body.risk_per_trade_pct is not None:
        p.risk_per_trade_pct = str(body.risk_per_trade_pct)
    if body.theme:
        p.theme = body.theme
    p.onboarding_completed, p.onboarding_skipped = True, False
    db.commit()
    return user_public(user)


@router.post("/me/onboarding/skip")
def skip_onboarding(user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _profile(db, user)
    p.onboarding_skipped = True
    db.commit()
    return user_public(user)
