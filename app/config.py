"""Runtime settings from environment variables, clamped to safe bounds."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(lo, min(hi, value))


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None
    use_vertex: bool
    model: str
    rate_limit_per_min: int
    llm_timeout_s: int
    cache_ttl_s: int
    http_timeout_s: int
    access_token: str | None
    allowed_origins: tuple[str, ...]
    trust_proxy: bool


def load_settings() -> Settings:
    origins = tuple(o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip())
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None,
        use_vertex=os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in {"1", "true", "yes"},
        model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MIN", 30, 1, 1000),
        llm_timeout_s=_int("LLM_TIMEOUT_S", 60, 5, 300),
        cache_ttl_s=_int("CACHE_TTL_S", 900, 0, 7200),
        http_timeout_s=_int("HTTP_TIMEOUT_S", 8, 2, 30),
        access_token=os.getenv("ACCESS_TOKEN") or None,
        allowed_origins=origins,
        trust_proxy=os.getenv("TRUST_PROXY", "").lower() in {"1", "true", "yes"},
    )
