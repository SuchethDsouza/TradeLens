from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from ..models.enums import ExperienceLevel


_COMMON_PASSWORDS = {"password", "password1", "password123", "passw0rd", "qwerty123", "qwertyuiop", "letmein123", "welcome123", "admin123", "abc12345",
                     "iloveyou1", "12345678a", "tradelens1", "tradelens123", "changeme123", "123456789a", "1q2w3e4r", "monkey123", "dragon123"}


def _strong(pw: str) -> str:
    from ..config import settings

    if len(pw) < settings.MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {settings.MIN_PASSWORD_LENGTH} characters.")
    if len(pw) > 128:
        raise ValueError("Password is too long (max 128 characters).")
    if pw.isdigit() or pw.isalpha():
        raise ValueError("Password must mix letters with numbers or symbols.")
    if pw.lower() in _COMMON_PASSWORDS or len(set(pw)) < 4:
        raise ValueError("That password is too common or too repetitive. Choose something harder to guess.")
    return pw


def _name(v: str) -> str:
    v = " ".join((v or "").split())  # trim and collapse whitespace
    if not v:
        raise ValueError("Please enter your name.")
    if any(ord(c) < 32 for c in v) or any(c in v for c in "<>"):
        raise ValueError("Name contains characters that are not allowed.")
    return v


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str

    _pw = field_validator("password")(_strong)
    _nm = field_validator("full_name")(_name)

    @model_validator(mode="after")
    def _not_email(self):
        local = str(self.email).split("@")[0].lower()
        if len(local) >= 4 and local in self.password.lower():
            raise ValueError("Password must not contain your email name.")
        return self


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str

    _pw = field_validator("new_password")(_strong)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str

    _pw = field_validator("new_password")(_strong)


class ResetWithCodeRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=12)
    new_password: str

    _pw = field_validator("new_password")(_strong)


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=20, max_length=4096)  # Google ID token (JWT)


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    theme: Optional[str] = Field(default=None, pattern="^(dark|light)$")
    default_timeframe: Optional[str] = Field(default=None, pattern="^(1m|5m|15m|1h|4h|1D|1W|1M)$")


class OnboardingRequest(BaseModel):
    primary_market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    experience_level: Optional[ExperienceLevel] = None
    default_timeframe: Optional[str] = Field(default=None, pattern="^(1m|5m|15m|1h|4h|1D|1W|1M)$")
    risk_per_trade_pct: Optional[float] = Field(default=None, gt=0, le=100)
    theme: Optional[str] = Field(default=None, pattern="^(dark|light)$")
