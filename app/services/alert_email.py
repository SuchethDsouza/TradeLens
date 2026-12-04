"""Emails the account owner when a price alert triggers (same SMTP settings as the password-reset email)."""
from __future__ import annotations

import logging
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from typing import Callable

from sqlalchemy.orm import Session

from ..config import settings
from ..models.tables import PriceAlert, User
from . import email_config

log = logging.getLogger(__name__)
_CURRENCY = {"STOCK": "₹", "US": "$", "CRYPTO": "$"}


def _fmt(value: str, market: str) -> str:
    try:
        n = float(value)
        txt = f"{n:,.2f}" if abs(n) >= 1 else f"{n:.8f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        txt = str(value)
    return f"{_CURRENCY.get(market, '')}{txt}"


def build_message(to: str, name: str, alert: dict, from_addr: str, from_name: str, base_url: str) -> EmailMessage:
    sym, mkt = alert["symbol"], alert.get("market") or ""
    word = "above" if alert["direction"] == "ABOVE" else "below"
    target, hit = _fmt(alert["targetPrice"], mkt), _fmt(alert["triggeredPrice"], mkt)
    link = f"{base_url}/#/alerts" if base_url else ""
    msg = EmailMessage()
    msg["Subject"] = f"TradeLens alert: {sym} went {word} {target}"
    msg["From"], msg["To"] = formataddr((from_name, from_addr)), to
    text = (f"Hi {name},\n\nYour price alert for {sym} has triggered.\n\nCondition: price {word} {target}\nTriggered at: {hit}\n"
            f"Time: {alert.get('triggeredAt') or ''}\n" + (f"\nOpen TradeLens: {link}\n" if link else "") +
            "\nTradeLens is an educational simulator. This is not financial advice.\n")
    msg.set_content(text)
    button = (f'<p style="margin:22px 0"><a href="{escape(link)}" style="background:#6d4aff;color:#fff;text-decoration:none;padding:11px 20px;'
              f'border-radius:8px;font-weight:600">View your alerts</a></p>') if link else ""
    msg.add_alternative(
        f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:auto;padding:24px;color:#1b2333">
<h2 style="margin:0 0 12px">Price alert triggered</h2>
<p>Hi {escape(name)}, your alert for <b>{escape(sym)}</b> has triggered.</p>
<table style="border-collapse:collapse;font-size:15px">
<tr><td style="padding:4px 16px 4px 0;color:#5d6b86">Condition</td><td>Price {word} <b>{escape(target)}</b></td></tr>
<tr><td style="padding:4px 16px 4px 0;color:#5d6b86">Triggered at</td><td><b>{escape(hit)}</b></td></tr>
<tr><td style="padding:4px 16px 4px 0;color:#5d6b86">Time</td><td>{escape(str(alert.get('triggeredAt') or ''))}</td></tr></table>{button}
<p style="font-size:12px;color:#5d6b86">TradeLens is an educational simulator. This is not financial advice.</p></div>""", subtype="html")
    return msg


def notify(alert: dict, session_factory: Callable[[], Session]) -> str:
    """Sends the email for one triggered alert and stores the outcome on the alert row. Never raises."""
    from .auth_service import friendly_smtp_error, smtp_deliver   # late import: auth_service is heavy

    status = "SKIPPED: no email address"
    try:
        with session_factory() as db:
            a = db.get(PriceAlert, alert["id"])
            user = db.get(User, a.user_id) if a else None
            if not a or not user or not user.email:
                return status
            cfg = email_config.effective(db)
            if not cfg.host:
                status = "SKIPPED: SMTP is not configured (Admin → Email & Reset)"
                log.warning("Alert %s triggered but no email sent: SMTP is not configured", a.id)
            else:
                try:
                    base = cfg.base_url or settings.APP_BASE_URL.rstrip("/")
                    smtp_deliver(build_message(user.email, user.full_name or "trader", alert, cfg.from_addr, cfg.from_name, base), cfg)
                    status = "SENT"
                    log.info("Price alert email sent to %s for %s", user.email, alert["symbol"])
                except Exception as e:  # noqa: BLE001
                    status = f"FAILED: {friendly_smtp_error(e)}"[:300]
                    log.error("Could not send price alert email to %s: %s: %s", user.email, e.__class__.__name__, e)
            a.email_status = status
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("Price alert email step failed")
        status = "FAILED: internal error"
    return status
