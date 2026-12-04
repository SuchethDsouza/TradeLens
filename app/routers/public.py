"""Public (no login) read-only endpoints for the marketing homepage.

Only market *snapshot* data that the signed-in dashboard already shows (index levels, a few Binance majors).
Everything is served from the existing providers through a short server-side cache, so anonymous traffic can
never cause more than one provider fetch per TTL. Nothing here reads or writes user data.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from fastapi import APIRouter

from ..services.market_data import registry
from ..services.market_data.base import TTLCache

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/public", tags=["public"])

SNAPSHOT_TTL_SECONDS = 60
CRYPTO_MAJORS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
_cache = TTLCache()
_lock = threading.Lock()


def _build() -> dict:
    """Never raises: each block degrades to an empty list with an `error` note, so the page can show 'unavailable'."""
    out: dict = {"indices": [], "crypto": [], "errors": {}, "asOf": datetime.now(timezone.utc).isoformat()}
    try:
        india = registry.provider_for_market("STOCK").indices("IN")  # type: ignore[attr-defined]
        us = registry.provider_for_market("US").indices()  # type: ignore[attr-defined]
        out["indices"] = [{k: i.get(k) for k in ("symbol", "name", "region", "currency", "price", "change", "changePercent", "asOf", "isDelayed", "spark", "error")}
                          for i in [*india, *us]]
    except Exception as e:  # noqa: BLE001 - public page must degrade, not 500
        log.warning("public snapshot: indices unavailable: %s", e)
        out["errors"]["indices"] = "unavailable"
    try:
        rows = {r["symbol"]: r for r in registry.provider_for_market("CRYPTO").tickers_24h()}  # type: ignore[attr-defined]
        out["crypto"] = [{"symbol": s, "display": rows[s]["display"], "price": rows[s]["price"], "changePercent": rows[s]["changePercent"]}
                         for s in CRYPTO_MAJORS if s in rows]
        if not out["crypto"]:
            out["errors"]["crypto"] = "unavailable"
    except Exception as e:  # noqa: BLE001
        log.warning("public snapshot: crypto unavailable: %s", e)
        out["errors"]["crypto"] = "unavailable"
    return out


@router.get("/market-snapshot")
def market_snapshot():
    """Index levels (India + US, Yahoo, possibly delayed) and Binance 24h majors. Cached for 60 s; failures return empty lists."""
    with _lock:  # one provider fetch at a time even under concurrent anonymous requests
        data = _cache.get_or_fetch(("snapshot",), SNAPSHOT_TTL_SECONDS, _build)
    return {**data, "ttlSeconds": SNAPSHOT_TTL_SECONDS, "sources": {"indices": "Yahoo Finance (may be delayed ~15 min)", "crypto": "Binance public 24h ticker"}}
