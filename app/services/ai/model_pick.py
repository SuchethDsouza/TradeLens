"""Pure helpers for Gemini model selection (no network, no imports from the app).

TradeLens only offers FREE-tier Gemini chat models. Google lists the free ones on https://ai.google.dev/gemini-api/docs/pricing
("Free of charge" input and output). Model names change often, so a model counts as free when it is either on the explicit list below
or is a plain stable Flash / Flash-Lite alias (e.g. ``gemini-2.5-flash``, ``gemini-flash-lite-latest``). Pro, preview-only, live, audio,
image, embedding and similar models are never offered. Whether a model actually WORKS with a given key is checked separately by a real
request (see providers.GeminiProvider.probe) — only models that answered are shown to the admin.
"""
from __future__ import annotations

import json
import re

# "Free of charge" text models on Google's pricing page (checked November 2026). Order = preference (best general default first).
FREE_TIER_MODELS = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

_FLASH_VERSIONED = re.compile(r"^gemini-\d+(?:\.\d+)?-flash(?:-lite)?$")      # gemini-2.5-flash, gemini-3.5-flash-lite
_FLASH_LATEST = re.compile(r"^gemini-flash(?:-lite)?-latest$")                 # gemini-flash-latest, gemini-flash-lite-latest

_NEVER = ("pro", "live", "tts", "audio", "image", "imagen", "veo", "embed", "transcribe", "translate", "robotics", "computer-use",
          "customtools", "aqa", "learnlm", "moderation", "guard", "argon", "preview", "exp", "thinking")

MAX_CANDIDATES = 8   # how many models are probed per "Test key" click


def _norm(model_id: str) -> str:
    return (model_id or "").strip().lower().removeprefix("models/")


def is_free_tier(model_id: str) -> bool:
    """True for models Google offers free of charge (explicit list, or a plain stable Flash / Flash-Lite alias)."""
    m = _norm(model_id)
    if not m:
        return False
    if m in FREE_TIER_MODELS:
        return True
    if any(w in m for w in _NEVER):
        return False
    return bool(_FLASH_VERSIONED.match(m) or _FLASH_LATEST.match(m))


def _version(m: str) -> tuple:
    found = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
    return tuple(int(x) for x in found.group(1).split(".")) if found else (0,)


def _rank(m: str) -> tuple:
    """Smaller sorts first: the explicit free list in its own order, then newest version, Flash before Flash-Lite, aliases last."""
    if m in FREE_TIER_MODELS:
        return (0, FREE_TIER_MODELS.index(m), (), 0, m)
    newest_first = tuple(-n for n in _version(m))
    return (1, 0, newest_first, 1 if "lite" in m else 0, m)


def free_candidates(available: list[str], limit: int = MAX_CANDIDATES) -> list[str]:
    """The free-tier models among `available` (a key's own model list), best first. Unknown / paid / non-chat models are dropped."""
    ids = [i for i in dict.fromkeys(_norm(x) for x in (available or [])) if is_free_tier(i)]
    return sorted(ids, key=_rank)[:limit]


def pick_default(working: list[str], current: str | None = None) -> str | None:
    """The model to preselect: the current one if it still works, otherwise the best working one."""
    ids = [_norm(w) for w in working or []]
    if current and _norm(current) in ids:
        return _norm(current)
    return sorted(ids, key=_rank)[0] if ids else None


def model_label(model_id: str) -> str:
    """Friendly name, e.g. 'gemini-3.5-flash-lite' -> 'Gemini 3.5 Flash-Lite'."""
    words = [w if w[:1].isdigit() else w.capitalize() for w in re.sub(r"^gemini-", "", _norm(model_id)).split("-") if w]
    return ("Gemini " + " ".join(words)).replace("Flash Lite", "Flash-Lite")


def error_message(body_text: str, limit: int = 220) -> str:
    """Human-readable reason out of Gemini's JSON error body ({"error": {"message": ...}})."""
    try:
        data = json.loads(body_text)
        err = data.get("error", data) if isinstance(data, dict) else data
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return (msg or body_text)[:limit].strip()
    except Exception:
        return (body_text or "").strip()[:limit]


def is_model_missing(status: int, body_text: str) -> bool:
    low = (body_text or "").lower()
    if status == 404:
        return True
    return status in (400, 403) and "model" in low and any(w in low for w in ("not found", "does not exist", "not supported", "decommissioned", "no access", "unknown model"))


def is_bad_key(status: int, body_text: str) -> bool:
    """Gemini answers an invalid key with HTTP 400 ("API key not valid"), not 401, so look at the body too."""
    low = (body_text or "").lower()
    return (status in (401, 403) and "model" not in low) or any(w in low for w in ("api key not valid", "api_key_invalid", "api key expired"))
