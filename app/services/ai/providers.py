"""Google Gemini over plain HTTPS (no SDK) — the only AI backend in TradeLens.

The API key is managed by the administrator in Admin → AI Settings (stored encrypted, see keystore.py); a GEMINI_API_KEY environment variable
is only a fallback. If no key is configured the rest of the app is unaffected: AI endpoints answer 503 with a clear explanation.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx

from ...config import settings
from ..errors import AppError, ValidationFailed
from .model_pick import error_message, free_candidates, is_bad_key, is_model_missing, model_label

log = logging.getLogger(__name__)

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
WHERE = "Admin → AI Settings"


class AIUnavailable(AppError):
    status_code = 503


class ModelNotAvailable(AIUnavailable):
    """The configured model name is unknown to Gemini or not usable with this key."""


@dataclass
class Message:
    role: str  # "user" | "assistant"
    text: str
    images: list[tuple[str, str]] = field(default_factory=list)  # (mime, base64)


class AIProvider:
    name = "base"
    label = "AI provider"
    supports_images = False

    def __init__(self, key: str, model: str):
        self.key, self.model = key, model

    def complete(self, system: str, messages: list[Message], *, json_mode: bool = False, max_tokens: int = 1400) -> str:  # pragma: no cover
        raise NotImplementedError


class GeminiProvider(AIProvider):
    name, label, supports_images = "gemini", "Gemini", True

    # -- HTTP ---------------------------------------------------------------------------------------------------------------------
    def _raise_for(self, r: httpx.Response) -> None:
        reason = error_message(r.text)
        if is_bad_key(r.status_code, r.text):
            raise AIUnavailable(f"Gemini rejected the API key ({reason}). Add a valid key in {WHERE}.")
        if is_model_missing(r.status_code, r.text):
            raise ModelNotAvailable(f"The model '{self.model}' is not available for this API key ({reason}). Test the key in {WHERE} and choose one of the working models.")
        if r.status_code == 429:
            raise AIUnavailable(f"Gemini free-tier rate limit or quota reached ({reason}). Wait a minute, or choose another free model in {WHERE}.")
        raise AIUnavailable(f"Gemini returned an error (HTTP {r.status_code}): {reason}")

    def _post(self, url: str, body: dict, timeout: float = 60) -> dict:
        try:
            r = httpx.post(url, headers={"x-goog-api-key": self.key}, json=body, timeout=timeout)
        except httpx.HTTPError as e:
            raise AIUnavailable("Gemini could not be reached. Check the internet connection and try again.") from e
        if r.status_code >= 400:
            log.warning("Gemini error %s: %s", r.status_code, r.text[:300])   # the key is sent in a header, so it can never appear in this text
            self._raise_for(r)
        return r.json()

    def _get(self, url: str, timeout: float = 20) -> dict:
        try:
            r = httpx.get(url, headers={"x-goog-api-key": self.key}, timeout=timeout)
        except httpx.HTTPError as e:
            raise AIUnavailable("Gemini could not be reached. Check the internet connection and try again.") from e
        if r.status_code >= 400:
            self._raise_for(r)
        return r.json()

    # -- API ----------------------------------------------------------------------------------------------------------------------
    def list_models(self) -> list[str]:
        """Ids of every model this key can call generateContent on (also the cheapest way to check that the key itself is valid)."""
        data = self._get(f"{API_ROOT}/models?pageSize=200")
        return [m.get("name", "").removeprefix("models/") for m in data.get("models", []) if "generateContent" in (m.get("supportedGenerationMethods") or [])]

    def probe(self, model: str) -> tuple[bool, str]:
        """Sends a tiny real request to `model`. Returns (works, reason). Only a 200 answer counts as working."""
        try:
            GeminiProvider(self.key, model)._post(f"{API_ROOT}/models/{model}:generateContent",
                                                  {"contents": [{"role": "user", "parts": [{"text": "Reply with the single word OK."}]}],
                                                   "generationConfig": {"maxOutputTokens": 32}}, timeout=25)
            return True, ""
        except AIUnavailable as e:
            return False, e.message

    def complete(self, system: str, messages: list[Message], *, json_mode: bool = False, max_tokens: int = 1400) -> str:
        contents = []
        for m in messages:
            parts = [{"inlineData": {"mimeType": mt, "data": b64}} for mt, b64 in m.images] + [{"text": m.text}]
            contents.append({"role": "model" if m.role == "assistant" else "user", "parts": parts})
        cfg = {"maxOutputTokens": max_tokens}
        if json_mode:
            cfg["responseMimeType"] = "application/json"
        data = self._post(f"{API_ROOT}/models/{self.model}:generateContent", {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": cfg})
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError) as e:
            raise AIUnavailable("Gemini returned an empty answer (it may have blocked the request).") from e


def discover_working_models(key: str) -> dict:
    """Tests an API key: lists the models it can use, keeps only FREE-tier chat models, and sends each a tiny real request.

    Returns {"models": [{"id", "label"}...] (working, best first), "checked": n, "failed": [{"id", "reason"}...]}.
    Raises AIUnavailable when the key is invalid or Gemini cannot be reached."""
    gem = GeminiProvider(key, "")
    candidates = free_candidates(gem.list_models())
    if not candidates:
        return {"models": [], "checked": 0, "failed": []}
    with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as pool:
        results = list(pool.map(gem.probe, candidates))
    working = [{"id": m, "label": model_label(m)} for m, (ok, _) in zip(candidates, results) if ok]
    failed = [{"id": m, "reason": why} for m, (ok, why) in zip(candidates, results) if not ok]
    return {"models": working, "checked": len(candidates), "failed": failed}


_override: AIProvider | None = None  # tests inject a fake


def set_provider_override(p: AIProvider | None) -> None:
    global _override
    _override = p


def configured_choice(key: str = "", model: str = "") -> AIProvider | None:
    """The provider to use for a given key/model, or None when no key is configured."""
    if _override is not None:
        return _override
    if not key:
        return None
    return GeminiProvider(key, model or settings.GEMINI_MODEL)


def parse_json(text: str) -> dict:
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        out = json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            raise AIUnavailable("The AI answer could not be read. Please try again.")
        try:
            out = json.loads(m.group(0))
        except ValueError as e:
            raise AIUnavailable("The AI answer could not be read. Please try again.") from e
    if not isinstance(out, dict):
        raise AIUnavailable("The AI answer was not in the expected format.")
    return out


_MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp"}


def validate_images(images: list[str] | None) -> list[tuple[str, str]]:
    """Accepts data-URL or raw base64; verifies real image bytes (not just the claimed MIME) and size."""
    out = []
    for raw in (images or [])[:3]:
        b64 = raw.split(",", 1)[1] if raw.startswith("data:") else raw
        try:
            blob = base64.b64decode(b64, validate=True)
        except Exception:
            raise ValidationFailed("An attached image is not valid base64.")
        if len(blob) > settings.AI_MAX_IMAGE_BYTES:
            raise ValidationFailed(f"Images must be smaller than {settings.AI_MAX_IMAGE_BYTES // 1_000_000} MB.")
        mime = next((m for sig, m in _MAGIC.items() if blob.startswith(sig)), None)
        if not mime or (mime == "image/webp" and blob[8:12] != b"WEBP"):
            raise ValidationFailed("Only PNG, JPEG or WebP images can be attached.")
        out.append((mime, base64.b64encode(blob).decode()))
    return out
