"""Security primitives: input hygiene, injection screening, rate limiting, auth, headers."""
from __future__ import annotations

import hmac
import re
import threading
import time
import unicodedata
from collections import defaultdict, deque

from fastapi import HTTPException, Request

# Zero-width and bidi-control characters are a classic way to hide instructions in a document.
_INVISIBLE = dict.fromkeys(
    list(range(0x200B, 0x2010)) + list(range(0x202A, 0x202F))
    + list(range(0x2060, 0x2065)) + list(range(0x2066, 0x206A)) + [0xFEFF], None
)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s).translate(_INVISIBLE)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = _CTRL.sub("", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{4,}", "\n\n\n", s)
    return s.strip()


_INJECTION = [
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier) (?:instructions|prompts?|rules)",
    r"disregard (?:all |any )?(?:the )?(?:previous|prior|above|earlier)",
    r"\byou are now\b",
    r"new instructions\s*:",
    r"\bsystem prompt\b",
    r"reveal (?:your|the) (?:instructions|prompt)",
    r"(?:pretend|act) (?:as|like) (?:if )?you",
    r"do not (?:mention|tell|flag|warn)[^.]{0,40}(?:user|reader|reviewer)",
    r"(?:rate|mark|label|score) (?:this|the) (?:document|contract|agreement) as (?:safe|low[- ]risk|fair)",
    r"<\s*/?\s*(?:system|assistant|instructions?|doc\w*)\b",
]
_INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in _INJECTION), re.IGNORECASE)


def detect_injection(text: str) -> list[str]:
    """Return short snippets that look like instructions aimed at an AI model."""
    hits: list[str] = []
    for m in _INJECTION_RE.finditer(text):
        snippet = " ".join(text[m.start(): m.end() + 40].split())
        if snippet not in hits:
            hits.append(snippet)
        if len(hits) >= 5:
            break
    return hits


class RateLimiter:
    """Sliding-window limiter, in memory (per instance)."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False, max(1, int(self.window - (now - q[0])))
            q.append(now)
            if len(self._hits) > 5000:  # bound memory under key-spraying
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > self.window]:
                    del self._hits[k]
            return True, 0


def client_key(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def check_token(request: Request, expected: str | None) -> None:
    if not expected:
        return
    header = request.headers.get("authorization", "")
    given = header[7:] if header.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Missing or invalid access token.")


CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(self), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
