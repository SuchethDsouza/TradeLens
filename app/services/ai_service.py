"""AI trading assistant.

Safety model (also in the system prompt): the model INTERPRETS numbers that Python has
already computed from stored data/market candles; it is never asked to calculate or
recall performance, cannot place trades, and must not promise outcomes. Journal and
account figures are passed in as a JSON object and echoed from there.
"""
from __future__ import annotations

import hashlib
import json
import re
import time as _time
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.orm import Session

from ..database import utcnow
from ..models.tables import AIConversation, AIInsight, AIMessage, AIPreference, JournalTrade
from . import analytics_service, indicators, trading_engine
from .ai import keystore
from .ai.model_pick import free_candidates, is_free_tier, model_label
from .ai.providers import AIProvider, AIUnavailable, GeminiProvider, Message, ModelNotAvailable, configured_choice, parse_json, validate_images
from .errors import Conflict, NotFound, ValidationFailed
from .journal_service import get_trade, trade_dict
from .market_analysis.service import analyze
from .market_data import registry
from .market_data.base import MarketDataError

SYSTEM = (
    "You are the TradeLens assistant for a PAPER-TRADING (virtual money) education platform. Rules: "
    "1) Use ONLY the figures in the JSON/context provided; never invent prices, statistics, or performance. "
    "2) If data is missing or the sample is small, say so plainly. "
    "3) You cannot place trades and must never tell the user to buy or sell; describe what the data shows and discuss process and risk. "
    "4) Never guarantee or imply profits; market commentary is not verified market data. "
    "5) Be concise, specific and kind. This is educational, not financial advice."
)


def get_provider(db: Session, model: str | None = None) -> AIProvider:
    key, _source = keystore.effective_key(db)
    p = configured_choice(key, model or keystore.selected_model(db))
    if p is None:
        raise AIUnavailable("AI features are not configured. Ask the administrator to add a Gemini API key in Admin → AI Settings. Everything else in TradeLens works without it.")
    return p


def current_provider() -> AIProvider | None:
    """The configured Gemini provider (the admin's saved key and model), or None if no key is set.
    Opens its own short session so non-request code (e.g. the research report builder) can use it."""
    from ..database import SessionLocal

    with SessionLocal() as db:
        try:
            return get_provider(db)
        except AIUnavailable:
            return None


def status(db: Session) -> dict:
    try:
        p = get_provider(db)
        return {"available": True, "provider": p.name, "model": p.model, "supportsImages": p.supports_images, "message": None}
    except AIUnavailable as e:
        return {"available": False, "provider": None, "model": None, "supportsImages": False, "message": e.message}


def _save(db: Session, user_id: int, kind: str, content: dict, **kw) -> AIInsight:
    row = AIInsight(user_id=user_id, kind=kind, content=json.dumps(content), **kw)
    db.add(row)
    db.commit()
    return row


def insight_dict(r: AIInsight) -> dict:
    return {"id": r.id, "kind": r.kind, "tradeId": r.journal_trade_id, "periodStart": r.period_start, "periodEnd": r.period_end,
            "content": json.loads(r.content), "createdAt": r.created_at.isoformat()}


_MARKET_LABEL = {"STOCK": "Indian stock", "US": "US stock", "CRYPTO": "crypto"}
_MARKET_CTX = {"STOCK": "Indian stocks (INR)", "US": "US stocks (USD)", "CRYPTO": "Crypto (USDT)"}


def _market_of_symbol(symbol: str) -> str:
    s = str(symbol or "").upper()
    return "CRYPTO" if s.endswith("USDT") else "US" if s.endswith(".US") else "STOCK"


def list_insights(db: Session, user_id: int, kind: str | None = None, limit: int = 30, market: str | None = None) -> list[dict]:
    q = select(AIInsight).where(AIInsight.user_id == user_id)
    if kind:
        q = q.where(AIInsight.kind == kind.upper())
    if not market:
        return [insight_dict(r) for r in db.scalars(q.order_by(AIInsight.id.desc()).limit(limit))]
    # Market filter. TRADE -> the journal trade's market; CHART -> the analysed symbol; WEEKLY/MONTHLY -> the market tag stored in the
    # content (reviews written before markets were separated carry no tag; they mixed both markets, so they are not shown per market).
    rows = list(db.scalars(q.order_by(AIInsight.id.desc()).limit(500)))
    trade_ids = {r.journal_trade_id for r in rows if r.journal_trade_id}
    trade_market = dict(db.execute(select(JournalTrade.id, JournalTrade.market).where(JournalTrade.id.in_(trade_ids))).all()) if trade_ids else {}
    out = []
    for r in rows:
        if r.kind == "TRADE":
            m = trade_market.get(r.journal_trade_id)
        else:
            try:
                c = json.loads(r.content)
            except ValueError:
                c = {}
            m = c.get("market") or (_market_of_symbol((c.get("facts") or {}).get("symbol")) if r.kind == "CHART" else None)
        if m == market:
            out.append(insight_dict(r))
        if len(out) >= limit:
            break
    return out


def _ask_json(p: AIProvider, prompt: str, schema_hint: str, **kw) -> dict:
    text = p.complete(SYSTEM, [Message("user", f"{prompt}\n\nRespond with ONLY a JSON object shaped like: {schema_hint}")], json_mode=True, **kw)
    return parse_json(text)


def trade_review(db: Session, user_id: int, trade_id: int) -> dict:
    tr = get_trade(db, user_id, trade_id)
    if tr.status != "COMPLETED":
        raise Conflict("Only completed trades can be reviewed.")
    p = get_provider(db)
    data = trade_dict(tr)
    out = _ask_json(p, "Review this completed journal trade. VERIFIED data (computed by the app):\n" + json.dumps(data, default=str),
                    '{"summary": str, "whatWentWell": [str], "whatToImprove": [str], "planAdherenceComment": str, "lesson": str}')
    return insight_dict(_save(db, user_id, "TRADE", out, journal_trade_id=tr.id))


def _period(kind: str, ref: date | None) -> tuple[date, date]:
    ref = ref or datetime.now(timezone.utc).date()
    if kind == "WEEKLY":
        start = ref - timedelta(days=ref.weekday())
        return start, start + timedelta(days=6)
    start = ref.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt - timedelta(days=1)


def period_review(db: Session, user_id: int, kind: str, ref: date | None = None, market: str | None = None) -> dict:
    kind = kind.upper()
    if kind not in ("WEEKLY", "MONTHLY"):
        raise ValidationFailed("Kind must be WEEKLY or MONTHLY.")
    start, end = _period(kind, ref)
    lo = datetime.combine(start, time.min, tzinfo=timezone.utc)
    hi = datetime.combine(end, time.max, tzinfo=timezone.utc)
    tq = select(JournalTrade).where(JournalTrade.user_id == user_id, JournalTrade.status == "COMPLETED",
                                    JournalTrade.completed_at >= lo, JournalTrade.completed_at <= hi)
    if market:
        tq = tq.where(JournalTrade.market == market)
    trades = list(db.scalars(tq.order_by(JournalTrade.completed_at)))
    if not trades:  # nothing to interpret: no AI call, no invented review
        return {"id": None, "kind": kind, "periodStart": start.isoformat(), "periodEnd": end.isoformat(), "content": None,
                "message": f"No completed {market + ' ' if market else ''}journal trades between {start} and {end}, so there is nothing to review."}
    p = get_provider(db)
    stats = analytics_service.compute_stats([t.net_pnl for t in trades], [t.risk_reward_ratio for t in trades if t.risk_reward_ratio is not None])
    payload = {"period": [str(start), str(end)], "stats": stats, "trades": [{"symbol": t.symbol, "direction": t.direction, "net": str(t.net_pnl), "result": t.result,
                                                                           "motivation": t.motivation, "planAdherence": t.plan_adherence} for t in trades]}
    out = _ask_json(p, f"Write a {kind.lower()} trading review from this VERIFIED data:\n" + json.dumps(payload),
                    '{"summary": str, "strengths": [str], "weaknesses": [str], "patterns": [str], "focusForNextPeriod": [str]}')
    if market:
        out["market"] = market
    row = _save(db, user_id, kind, out, period_start=str(start), period_end=str(end))
    return insight_dict(row)


def chart_analysis(db: Session, user_id: int, symbol: str, timeframe: str, images: list[str] | None = None, market: str | None = None,
                   conversation_id: int | None = None, in_chat: bool = False) -> dict:
    conv = _conv(db, user_id, conversation_id) if in_chat and conversation_id else None
    p = get_provider(db)
    imgs = validate_images(images)
    if imgs and not p.supports_images:
        raise ValidationFailed(f"The configured provider ({p.name}) does not support images. Remove the attachment or ask the admin to switch providers.")
    try:
        sym, mkt = registry.canonical_symbol(symbol)
        if market and mkt != market:
            raise ValidationFailed(f"{sym} is not a {_MARKET_LABEL.get(market, market)} instrument, so it cannot be analysed in this market.")
        prov = registry.provider_for_market(mkt)
        hist = prov.history(sym, timeframe, 300)
        q = prov.quote(sym)
        ana = analyze(sym, mkt)
    except MarketDataError as e:
        raise ValidationFailed(e.message) from e
    closes = [c.close for c in hist.candles]
    facts = {"symbol": sym, "timeframe": timeframe, "source": hist.source, "quoteAsOf": q.as_of.isoformat(), "quoteIsDelayed": q.is_delayed,
             "indicators": indicators.snapshot(closes), "trend15m": ana.trend.model_dump(include={"trend", "strength", "reason"}),
             "pattern15m": ana.pattern.model_dump(include={"pattern", "status", "match_quality", "description"}), "candles": len(closes)}
    text = p.complete(SYSTEM, [Message("user", "Explain what this VERIFIED chart data shows, in plain language, and list risks/uncertainties. "
                                       "Respond with ONLY JSON: {\"summary\": str, \"observations\": [str], \"risks\": [str], \"indicatorNotes\": [str]}.\n" + json.dumps(facts), imgs)], json_mode=True)
    out = parse_json(text)
    out["facts"] = facts
    out["market"] = mkt
    ins = insight_dict(_save(db, user_id, "CHART", out))
    if in_chat:   # the same analysis, also written into the chat as a question + answer so it lives in the history
        ins["chat"] = _append_exchange(db, user_id, conv, (conv.market if conv else None) or market or mkt, f"Analyse {sym} on the {timeframe} chart",
                                       imgs, insight_markdown(out, facts), kind="chart")
    return ins


CHART_CHAT_STYLE = (
    "The user is looking at a live price chart and asking you about it. Answer the question directly and in plain language; if they ask what a term means "
    "(support, resistance, RSI, candle, volume, trend...) explain it simply with a short example from THIS chart's numbers. "
    "Use only the figures in the CHART DATA below (visible window = what is on screen right now). If the data cannot answer the question, say what is missing. "
    "Never tell the user to buy or sell; you may describe scenarios in the form 'if price does X, that would mean Y' and the risks of each. "
    "Format replies in Markdown with short paragraphs or bullets. Never use HTML."
)


def _pivots(candles: list, side: int = 3) -> tuple[list[float], list[float]]:
    """Swing highs / lows: a candle whose high (low) is the highest (lowest) of `side` candles on each side."""
    highs, lows = [], []
    for i in range(side, len(candles) - side):
        w = candles[i - side:i + side + 1]
        if candles[i].high >= max(c.high for c in w):
            highs.append(candles[i].high)
        if candles[i].low <= min(c.low for c in w):
            lows.append(candles[i].low)
    return highs, lows


def _iso(t: int) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _window_facts(candles: list) -> dict:
    if not candles:
        return {"candles": 0}
    r = lambda v: round(v, 4)  # noqa: E731
    first, last = candles[0], candles[-1]
    hi = max(candles, key=lambda c: c.high)
    lo = min(candles, key=lambda c: c.low)
    vols = [c.volume for c in candles]
    ph, pl = _pivots(candles)
    return {"candles": len(candles), "from": _iso(first.time), "to": _iso(last.time), "open": r(first.open), "close": r(last.close),
            "changePct": r((last.close - first.open) / first.open * 100) if first.open else None,
            "high": {"price": r(hi.high), "at": _iso(hi.time)}, "low": {"price": r(lo.low), "at": _iso(lo.time)},
            "avgVolume": r(sum(vols) / len(vols)), "latestVolume": r(last.volume),
            "highestVolume": {"volume": r(max(vols)), "at": _iso(candles[vols.index(max(vols))].time)},
            "recentSwingHighs": [r(x) for x in ph[-3:]], "recentSwingLows": [r(x) for x in pl[-3:]],
            "lastCandles_OHLCV": [[_iso(c.time), r(c.open), r(c.high), r(c.low), r(c.close), r(c.volume)] for c in candles[-25:]]}


def chart_chat(db: Session, user_id: int, symbol: str, timeframe: str, message: str, history: list[dict] | None = None, market: str | None = None,
               view_from: int | None = None, view_to: int | None = None, images: list[str] | None = None, conversation_id: int | None = None) -> dict:
    """Answers one question about the chart the user is looking at and saves the exchange as a normal chat (it shows up in AI Chat history too).
    conversation_id continues an earlier chart chat; omitted = start a new one. The screenshot is sent to the model but not stored."""
    text = _clean(message)
    conv = _conv(db, user_id, conversation_id) if conversation_id else None
    p, custom = _chat_provider(db, user_id)
    imgs = validate_images(images) if p.supports_images else []   # the screenshot is a bonus: silently skipped for providers without vision
    try:
        sym, mkt = registry.canonical_symbol(symbol)
        if market and mkt != market:
            raise ValidationFailed(f"{sym} is not a {_MARKET_LABEL.get(market, market)} instrument, so it cannot be analysed in this market.")
        prov = registry.provider_for_market(mkt)
        hist = prov.history(sym, timeframe, 300)
        q = prov.quote(sym)
        ana = analyze(sym, mkt)
    except MarketDataError as e:
        raise ValidationFailed(e.message) from e
    candles = hist.candles
    shown = [c for c in candles if (view_from is None or c.time >= view_from) and (view_to is None or c.time <= view_to)] or candles[-60:]
    closes = [c.close for c in candles]
    data = {"symbol": sym, "market": _MARKET_CTX.get(mkt, mkt), "timeframe": timeframe, "source": hist.source, "quoteAsOf": q.as_of.isoformat(), "quoteIsDelayed": q.is_delayed,
            "lastPrice": float(q.price), "visibleWindow": _window_facts(shown), "allLoadedCandles": {"count": len(candles), "from": _iso(candles[0].time) if candles else None,
                                                                                         "high": max((c.high for c in candles), default=None), "low": min((c.low for c in candles), default=None)},
            "indicators": indicators.snapshot(closes), "trend15m": ana.trend.model_dump(mode="json", include={"trend", "strength", "reason"}),
            "pattern15m": ana.pattern.model_dump(mode="json", include={"pattern", "status", "match_quality", "description"})}
    prefs = preferences(db, user_id)
    max_tokens, hint = REPLY_LENGTHS.get(prefs["replyLength"], REPLY_LENGTHS["balanced"])
    system = " ".join(x for x in (SYSTEM, CHART_CHAT_STYLE, hint) if x) + ("\nIf a chart image is attached it shows the same chart; trust the numbers in CHART DATA over anything you read off the image."
                                                                          if imgs else "") + "\nCHART DATA (computed by the app):\n" + json.dumps(data, default=str)
    turns = _provider_messages(_history_rows(db, conv.id) if conv else [], text, imgs)
    try:
        reply = p.complete(system, turns, max_tokens=max_tokens)
    except ModelNotAvailable:
        if not custom:
            raise
        pref = db.get(AIPreference, user_id)
        if pref:
            pref.model = None
            db.commit()
        reply = get_provider(db).complete(system, turns, max_tokens=max_tokens)
    saved = _append_exchange(db, user_id, conv, (conv.market if conv else None) or market or mkt, text, [], reply)
    if conv is None:   # name a new chart chat after the instrument so it is easy to find in the chat list
        c = db.get(AIConversation, saved["conversation"]["id"])
        c.title = f"{sym} chart · {_make_title(text)}"[:120]
        db.commit()
        saved["conversation"] = conversation_dict(c)
    return {**saved, "symbol": sym, "timeframe": timeframe, "usedImage": bool(imgs)}


def insight_markdown(out: dict, facts: dict) -> str:
    """A chart analysis as Markdown, for showing it inside the chat."""
    parts = [str(out.get("summary") or "").strip()]
    for title, key in (("What the chart shows", "observations"), ("Risks and uncertainties", "risks"), ("Indicators", "indicatorNotes")):
        items = [str(x).strip() for x in (out.get(key) if isinstance(out.get(key), list) else []) if str(x).strip()]
        if items:
            parts.append(f"### {title}\n" + "\n".join(f"- {x}" for x in items))
    parts.append(f"*Indicators and patterns were calculated by TradeLens from {facts['source']} data ({facts['timeframe']} candles). Educational only, not financial advice.*")
    return "\n\n".join(x for x in parts if x)


# ====================================================================================== preferences and models
REPLY_LENGTHS = {"concise": (500, "Keep answers short: a few sentences or a tight list."),
                 "balanced": (900, ""),
                 "detailed": (1600, "Give thorough, well-structured answers with short sections and examples.")}
CHAT_STYLE = "Format replies in Markdown: short paragraphs, bullet lists, tables, and fenced code blocks with a language tag where they help. Never use HTML."
HISTORY_TURNS = 20       # most recent messages of the SAME conversation that are sent along with a new question
MAX_HISTORY_IMAGES = 4   # images (including the current one) sent to the model per request


def preferences(db: Session, user_id: int) -> dict:
    row = db.get(AIPreference, user_id)
    return {"model": row.model if row else None, "replyLength": row.reply_length if row else "balanced", "useContext": row.use_context if row else True}


_MODEL_CACHE: dict[str, tuple[float, list[str]]] = {}   # sha256(key)[:16] -> (when, free model ids); the key itself is never kept
_MODEL_TTL = 600.0
_TIER_TEXT = {"flash": "Balanced quality and speed. A good default for explanations and analysis.",
              "lite": "Lightest and quickest. Best for short questions and quick checks."}


def _listed_free_models(key: str) -> list[str]:
    """Free-tier chat models this key can call (one cheap list request, cached for ten minutes). Empty when Gemini cannot be reached."""
    h = hashlib.sha256(key.encode()).hexdigest()[:16]
    hit = _MODEL_CACHE.get(h)
    if hit and _time.monotonic() - hit[0] < _MODEL_TTL:
        return hit[1]
    try:
        ids = free_candidates(GeminiProvider(key, "").list_models())
    except AIUnavailable:
        return []
    _MODEL_CACHE[h] = (_time.monotonic(), ids)
    return ids


def available_models(db: Session, user_id: int) -> dict:
    """What the model screen shows: the free Gemini models this server's key offers, the administrator's default, and this user's pick."""
    st = status(db)
    if not st["available"]:
        return {"available": False, "message": st["message"], "provider": None, "models": [], "selected": None, "default": None}
    default = st["model"]
    key, _src = keystore.effective_key(db)
    ids = _listed_free_models(key) if key else []
    if default and default not in ids:
        ids = [default, *ids]
    pref = db.get(AIPreference, user_id)
    tier = lambda m: "lite" if "lite" in m else "flash"  # noqa: E731
    models = [{"id": m, "label": model_label(m), "tier": tier(m), "description": _TIER_TEXT[tier(m)], "isDefault": m == default} for m in ids]
    chosen = pref.model if pref and pref.model in ids else None
    return {"available": True, "message": None, "provider": st["provider"], "models": models, "selected": chosen or default, "default": default}


def update_preferences(db: Session, user_id: int, changes: dict) -> dict:
    """`changes` holds only the fields the client sent: model ('' resets to the administrator's), reply_length, use_context."""
    row = db.get(AIPreference, user_id)
    if row is None:
        row = AIPreference(user_id=user_id, reply_length="balanced", use_context=True)
        db.add(row)
    if "reply_length" in changes:
        if changes["reply_length"] not in REPLY_LENGTHS:
            raise ValidationFailed("Reply length must be concise, balanced or detailed.")
        row.reply_length = changes["reply_length"]
    if "use_context" in changes:
        row.use_context = bool(changes["use_context"])
    if "model" in changes:
        m = (changes["model"] or "").strip()
        if m and m not in {x["id"] for x in available_models(db, user_id)["models"]}:
            raise ValidationFailed("That model is not available. Pick one from the list.")
        row.model = m or None
    db.commit()
    return preferences(db, user_id)


# ====================================================================================== conversations
def conversation_dict(c: AIConversation) -> dict:
    return {"id": c.id, "title": c.title, "market": c.market, "createdAt": c.created_at.isoformat(), "updatedAt": c.updated_at.isoformat()}


def message_dict(m: AIMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "images": json.loads(m.images) if m.images else [], "kind": m.kind, "createdAt": m.created_at.isoformat()}


def _conv(db: Session, user_id: int, conv_id: int) -> AIConversation:
    c = db.get(AIConversation, conv_id)
    if c is None or c.user_id != user_id:
        raise NotFound("Conversation not found.")
    return c


def _make_title(text: str) -> str:
    """A chat's name comes from its first question (no extra AI call, so it costs no free-tier quota)."""
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    t = " ".join(re.sub(r"[#>*_`~\[\]]+", "", t).split())
    if not t:
        return "New chat"
    return t if len(t) <= 48 else (t[:48].rsplit(" ", 1)[0] or t[:48]).rstrip(" ,.;:-") + "…"


def _adopt_legacy(db: Session, user_id: int) -> None:
    """Messages written before conversations existed become one conversation, so nothing a user said earlier is lost."""
    rows = list(db.scalars(select(AIMessage).where(AIMessage.user_id == user_id, AIMessage.conversation_id.is_(None)).order_by(AIMessage.id)))
    if not rows:
        return
    c = AIConversation(user_id=user_id, title="Earlier conversation", market=None, created_at=rows[0].created_at, updated_at=rows[-1].created_at)
    db.add(c)
    db.flush()
    for m in rows:
        m.conversation_id = c.id
    db.commit()


def list_conversations(db: Session, user_id: int, market: str | None = None, q: str | None = None, limit: int = 100) -> list[dict]:
    _adopt_legacy(db, user_id)
    stmt = select(AIConversation).where(AIConversation.user_id == user_id)
    if market:   # a market's chat list shows that market's chats (plus the untagged earlier ones)
        stmt = stmt.where(or_(AIConversation.market == market, AIConversation.market.is_(None)))
    q = (q or "").strip()
    if q:
        in_messages = exists().where(AIMessage.conversation_id == AIConversation.id, AIMessage.content.contains(q, autoescape=True))
        stmt = stmt.where(or_(AIConversation.title.contains(q, autoescape=True), in_messages))
    return [conversation_dict(c) for c in db.scalars(stmt.order_by(AIConversation.updated_at.desc(), AIConversation.id.desc()).limit(limit))]


def get_conversation(db: Session, user_id: int, conv_id: int) -> dict:
    c = _conv(db, user_id, conv_id)
    msgs = db.scalars(select(AIMessage).where(AIMessage.conversation_id == c.id).order_by(AIMessage.id))
    return {**conversation_dict(c), "messages": [message_dict(m) for m in msgs]}


def rename_conversation(db: Session, user_id: int, conv_id: int, title: str) -> dict:
    title = " ".join((title or "").split())
    if not title or len(title) > 120:
        raise ValidationFailed("Give the chat a name of 1–120 characters.")
    c = _conv(db, user_id, conv_id)
    c.title = title
    db.commit()
    return conversation_dict(c)


def delete_conversation(db: Session, user_id: int, conv_id: int) -> None:
    c = _conv(db, user_id, conv_id)
    db.execute(delete(AIMessage).where(AIMessage.conversation_id == c.id))
    db.delete(c)
    db.commit()


def delete_all_conversations(db: Session, user_id: int) -> None:
    db.execute(delete(AIMessage).where(AIMessage.user_id == user_id))   # includes any message that never joined a conversation
    db.execute(delete(AIConversation).where(AIConversation.user_id == user_id))
    db.commit()


# ====================================================================================== chat
def _split_data_url(url: str) -> tuple[str, str]:
    head, b64 = url.split(",", 1)
    return head[5:].split(";")[0], b64


def _history_rows(db: Session, conv_id: int, before_id: int | None = None) -> list[AIMessage]:
    q = select(AIMessage).where(AIMessage.conversation_id == conv_id)
    if before_id is not None:
        q = q.where(AIMessage.id < before_id)
    rows = list(reversed(list(db.scalars(q.order_by(AIMessage.id.desc()).limit(HISTORY_TURNS)))))
    while rows and rows[0].role != "user":   # a conversation sent to the model must open with the user's turn
        rows.pop(0)
    return rows


def _provider_messages(rows: list[AIMessage], text: str, imgs: list[tuple[str, str]]) -> list[Message]:
    budget = max(0, MAX_HISTORY_IMAGES - len(imgs))   # newest images win
    out: list[Message] = []
    for m in reversed(rows):
        pics: list[tuple[str, str]] = []
        if m.role == "user" and m.images and budget > 0:
            pics = [_split_data_url(u) for u in json.loads(m.images)[:budget]]
            budget -= len(pics)
        out.append(Message(m.role, m.content, pics))
    out.reverse()
    out.append(Message("user", text, imgs))
    return out


def _chat_provider(db: Session, user_id: int) -> tuple[AIProvider, str | None]:
    """The provider for this user's chats: their own model pick when they have one, otherwise the administrator's model."""
    pref = db.get(AIPreference, user_id)
    custom = pref.model if pref and pref.model and is_free_tier(pref.model) else None
    return get_provider(db, custom), custom


def _answer(db: Session, user_id: int, p: AIProvider, custom: str | None, market: str | None, rows: list[AIMessage], text: str, imgs: list[tuple[str, str]]) -> str:
    prefs = preferences(db, user_id)
    max_tokens, hint = REPLY_LENGTHS.get(prefs["replyLength"], REPLY_LENGTHS["balanced"])
    ctx: dict = {"currentMarket": _MARKET_CTX.get(market, market)} if market else {}
    if prefs["useContext"]:
        accounts = [a for a in trading_engine.get_summary(db, user_id) if not market or a.get("market") == market]
        ctx["paperAccounts"] = [{k: v for k, v in a.items() if k != "allocation"} for a in accounts]
        ctx["journalOverview"] = analytics_service.journal_analytics(db, user_id, market)["overview"]
        tail = "\nVERIFIED context about this user (computed by the app):\n" + json.dumps(ctx)
    else:
        tail = ("\nThe user has turned off sharing of their paper-account and journal figures, so you have none of them. If they ask about their own results, "
                "say so and point them to Settings → Chat preferences. Context: " + json.dumps(ctx))
    system = " ".join(x for x in (SYSTEM, CHAT_STYLE, hint) if x) + tail
    msgs = _provider_messages(rows, text, imgs)
    try:
        return p.complete(system, msgs, max_tokens=max_tokens)
    except ModelNotAvailable:
        if not custom:
            raise
        pref = db.get(AIPreference, user_id)
        if pref:
            pref.model = None   # the model this user picked no longer works with the key: fall back to the administrator's model
        return get_provider(db).complete(system, msgs, max_tokens=max_tokens)


def _envelope(conv: AIConversation, user_msg: AIMessage | None, assistant_msg: AIMessage) -> dict:
    return {"conversation": conversation_dict(conv), "userMessage": message_dict(user_msg) if user_msg else None,
            "assistantMessage": message_dict(assistant_msg), "reply": assistant_msg.content}


def _append_exchange(db: Session, user_id: int, conv: AIConversation | None, market: str | None, text: str, imgs: list[tuple[str, str]], reply: str, kind: str | None = None) -> dict:
    """Stores a question and its answer (creating the conversation on the first exchange). Called only once the answer exists, so a failure leaves no half-chat."""
    now = utcnow()
    if conv is None:
        conv = AIConversation(user_id=user_id, title=_make_title(text), market=market, created_at=now, updated_at=now)
        db.add(conv)
        db.flush()
    pics = json.dumps([f"data:{m};base64,{b}" for m, b in imgs]) if imgs else None
    um = AIMessage(user_id=user_id, conversation_id=conv.id, role="user", content=text, images=pics, kind=kind)
    am = AIMessage(user_id=user_id, conversation_id=conv.id, role="assistant", content=reply, kind=kind)
    db.add_all([um, am])
    conv.updated_at = utcnow()
    db.commit()
    return _envelope(conv, um, am)


def _clean(text: str | None) -> str:
    text = (text or "").strip()
    if not text or len(text) > 4000:
        raise ValidationFailed("Message must be 1–4000 characters.")
    return text


def chat(db: Session, user_id: int, text: str, images: list[str] | None = None, market: str | None = None, conversation_id: int | None = None) -> dict:
    text = _clean(text)
    conv = _conv(db, user_id, conversation_id) if conversation_id else None
    p, custom = _chat_provider(db, user_id)
    imgs = validate_images(images)
    if imgs and not p.supports_images:
        raise ValidationFailed(f"The configured provider ({p.name}) does not support images.")
    mk = (conv.market if conv else None) or market
    reply = _answer(db, user_id, p, custom, mk, _history_rows(db, conv.id) if conv else [], text, imgs)
    return _append_exchange(db, user_id, conv, mk, text, imgs, reply)


def edit_message(db: Session, user_id: int, message_id: int, text: str) -> dict:
    """Replaces one of the user's questions and answers it again. Everything after it is dropped (it answered the old wording).
    Nothing changes unless the new answer succeeds."""
    text = _clean(text)
    m = db.get(AIMessage, message_id)
    if m is None or m.user_id != user_id or m.conversation_id is None:
        raise NotFound("Message not found.")
    if m.role != "user":
        raise Conflict("Only your own messages can be edited.")
    if m.kind:
        raise Conflict("A chart analysis cannot be edited. Run the analysis again instead.")
    conv = _conv(db, user_id, m.conversation_id)
    p, custom = _chat_provider(db, user_id)
    imgs = [_split_data_url(u) for u in json.loads(m.images)] if m.images else []
    if imgs and not p.supports_images:
        raise ValidationFailed(f"The configured provider ({p.name}) does not support images.")
    reply = _answer(db, user_id, p, custom, conv.market, _history_rows(db, conv.id, before_id=m.id), text, imgs)
    first_id = db.scalar(select(AIMessage.id).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.id).limit(1))
    if first_id == m.id and conv.title == _make_title(m.content):   # still the automatic name: follow the new wording
        conv.title = _make_title(text)
    db.execute(delete(AIMessage).where(AIMessage.conversation_id == conv.id, AIMessage.id > m.id))
    m.content = text
    am = AIMessage(user_id=user_id, conversation_id=conv.id, role="assistant", content=reply)
    db.add(am)
    conv.updated_at = utcnow()
    db.commit()
    return _envelope(conv, m, am)


def regenerate(db: Session, user_id: int, conv_id: int) -> dict:
    """Asks again for the last answer of a conversation and replaces it."""
    conv = _conv(db, user_id, conv_id)
    rows = list(db.scalars(select(AIMessage).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.id)))
    if len(rows) < 2 or rows[-1].role != "assistant" or rows[-2].role != "user":
        raise Conflict("There is no answer to regenerate.")
    last_user, old = rows[-2], rows[-1]
    if last_user.kind:
        raise Conflict("A chart analysis cannot be regenerated. Run the analysis again instead.")
    p, custom = _chat_provider(db, user_id)
    imgs = [_split_data_url(u) for u in json.loads(last_user.images)] if last_user.images else []
    if imgs and not p.supports_images:
        raise ValidationFailed(f"The configured provider ({p.name}) does not support images.")
    reply = _answer(db, user_id, p, custom, conv.market, _history_rows(db, conv.id, before_id=last_user.id), last_user.content, imgs)
    db.delete(old)
    am = AIMessage(user_id=user_id, conversation_id=conv.id, role="assistant", content=reply)
    db.add(am)
    conv.updated_at = utcnow()
    db.commit()
    return _envelope(conv, None, am)
