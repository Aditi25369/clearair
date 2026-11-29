"""Thin Gemini wrapper (google-genai). Output is always schema-validated; errors never leak content."""
from __future__ import annotations

import logging
import os
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings

log = logging.getLogger("clauselens.llm")
T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(Exception):
    """The model could not produce a usable answer; callers fall back to rules-only results."""


def _hint(exc: Exception) -> str:
    """Short, content-free reason shown to the user and logged (never includes document text)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    name = type(exc).__name__
    if code in (400, 401, 403):
        return f"Gemini rejected the API key, HTTP {code}"
    if code == 404:
        return "Gemini model not found; set GEMINI_MODEL"
    if code == 429:
        return "Gemini free-tier limit reached; wait a minute"
    if isinstance(code, int) and code >= 500:
        return f"Gemini is busy, HTTP {code}"
    if "Connect" in name or "Timeout" in name:
        return "could not reach Gemini; check the network"
    return f"error: {name}"


def _strip_fence(s: str) -> str:
    s = s.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    return m.group(1) if m else s


class LLM:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.gemini_api_key or self.settings.use_vertex)

    def _get(self):
        if self._client is None:
            from google import genai

            self._client = (
                genai.Client(vertexai=True) if self.settings.use_vertex
                else genai.Client(api_key=self.settings.gemini_api_key)
            )
        return self._client

    def _models(self) -> list[str]:
        extra = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.5-flash")
        return [self.settings.model] + [m.strip() for m in extra.split(",") if m.strip() and m.strip() != self.settings.model]

    def generate(self, system: str, user: str, schema: type[T]) -> T:
        if not self.enabled:
            raise LLMUnavailable("not configured")
        from google.genai import types

        note, last = "", "invalid output"
        for model in self._models():  # overloaded (503), rate-limited (429) or missing (404): try the next model
            for _ in range(2):
                try:
                    resp = self._get().models.generate_content(
                        model=model,
                        contents=user + note,
                        config=types.GenerateContentConfig(
                            system_instruction=system,
                            temperature=0.1,
                            response_mime_type="application/json",
                            max_output_tokens=8192,
                            http_options=types.HttpOptions(timeout=self.settings.llm_timeout_s * 1000),
                        ),
                    )
                    return schema.model_validate_json(_strip_fence(resp.text or ""))
                except ValidationError:
                    note = "\n\nYour previous reply was not valid JSON for the requested shape. Reply with ONLY the JSON object."
                except Exception as exc:  # network, quota, safety block, SDK errors
                    last = _hint(exc)
                    log.warning("gemini call failed on %s: %s", model, last)
                    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                    if code in (404, 429) or (isinstance(code, int) and code >= 500):
                        break
                    raise LLMUnavailable(last) from exc
        raise LLMUnavailable(last)
