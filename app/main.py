"""TradeLens — FastAPI application entry point.

Run:  uvicorn app.main:app --reload     then open http://127.0.0.1:8000
API docs: http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from .config import BASE_DIR, settings
from .database import SessionLocal, init_db
from .routers import admin, ai, alerts, analytics, auth, dashboard, journal, market, notifications, orders, portfolio, public, research, trading, users, watchlist
from .services import auth_service, google_config, journal_service, trading_engine, watchlist_service
from .services.errors import AppError
from .services.market_analysis.validation import InvalidAnalysisInputError
from .services.market_data.base import MarketDataError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("tradelens")
STATIC = BASE_DIR / "static"


async def scheduler_loop() -> None:
    """Evaluates pending orders and price alerts on the SERVER, independent of any open browser."""
    while True:
        await asyncio.sleep(settings.SCHEDULER_INTERVAL_SECONDS)
        try:
            filled = await run_in_threadpool(trading_engine.process_pending_orders)
            fired = await run_in_threadpool(watchlist_service.process_alerts)
            if filled or fired:
                log.info("Scheduler: %d pending order(s) processed, %d alert(s) fired", len(filled), len(fired))
        except Exception:  # noqa: BLE001 - the loop must survive any provider hiccup
            log.exception("Scheduler iteration failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as db:  # type: Session
        journal_service.seed_strategies(db)
        auth_service.bootstrap_admin(db)
    task = asyncio.create_task(scheduler_loop()) if settings.SCHEDULER_ENABLED else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="TradeLens", version="1.0.0", description="Paper-trading, trading journal and market analysis (virtual money only).", lifespan=lifespan)

if settings.cors_origin_list:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # CSRF defence in depth (cookies are also SameSite=Lax): browsers attach Origin to cross-site
    # state-changing requests; reject any whose Origin is neither this host nor an allowed origin.
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host", "") and origin not in settings.cors_origin_list:
            return JSONResponse({"detail": "Cross-site request blocked."}, status_code=403)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        g = bool(google_config.cached_active_client_id())   # Google's sign-in button needs its script, frame and styles — allowed only when configured
        resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https://t2.gstatic.com" + (" https://*.googleusercontent.com" if g else "") +
                                "; style-src 'self' 'unsafe-inline'" + (" https://accounts.google.com/gsi/style" if g else "") +
                                "; script-src 'self'" + (" https://accounts.google.com/gsi/client" if g else "") +
                                "; connect-src 'self' ws: wss:" + (" https://accounts.google.com/gsi/" if g else "") +
                                ("; frame-src https://accounts.google.com/gsi/" if g else "") + "; frame-ancestors 'none'")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(AppError)
async def app_error(_: Request, e: AppError):
    body = {"detail": e.message}
    if getattr(e, "code", None):  # research errors carry a stable machine-readable code
        body["code"] = e.code
    return JSONResponse(body, status_code=e.status_code)


@app.exception_handler(MarketDataError)
async def market_error(_: Request, e: MarketDataError):
    return JSONResponse({"detail": e.message}, status_code=e.status_code)


@app.exception_handler(InvalidAnalysisInputError)
async def analysis_error(_: Request, e: InvalidAnalysisInputError):
    return JSONResponse({"detail": str(e)}, status_code=400)


for r in (auth, users, admin, market, research, portfolio, trading, orders, watchlist, alerts, journal, analytics, ai, dashboard, notifications, public):
    app.include_router(r.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok", "app": settings.APP_NAME}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return FileResponse(STATIC / "assets" / "favicon.svg")
