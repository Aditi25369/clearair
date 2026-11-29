"""Mask personal identifiers BEFORE any text is sent to an AI model, restore them afterwards.

Pattern-based (India-aware). It does not detect free-form names or addresses automatically;
users can add such terms through `mask_terms`.
"""
from __future__ import annotations

import re
from collections import Counter

_PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), 0),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), 0),
    ("GSTIN", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"), 0),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), 0),
    ("ACCOUNT", re.compile(r"(?i)\baccount\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d{9,18})\b"), 1),
    ("CARD", re.compile(r"(?<!\d)\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{4}(?!\d)"), 0),
    ("AADHAAR", re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"), 0),
    ("PHONE", re.compile(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"), 0),
]
_PLACEHOLDER = re.compile(r"\[([A-Z]+_\d+)\]")


class Redactor:
    def __init__(self, extra_terms: list[str] | None = None) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._by_token: dict[str, str] = {}
        self._counts: Counter[str] = Counter()
        self._extra = [
            (re.compile(re.escape(t.strip()), re.IGNORECASE))
            for t in (extra_terms or []) if 2 <= len(t.strip()) <= 80
        ]

    def _token(self, kind: str, value: str) -> str:
        key = (kind, value.lower())
        if key not in self._by_value:
            self._counts[kind] += 1
            token = f"[{kind}_{self._counts[kind]}]"
            self._by_value[key] = token
            self._by_token[token[1:-1]] = value
        return self._by_value[key]

    def redact(self, text: str) -> str:
        for rx in self._extra:
            text = rx.sub(lambda m: self._token("NAME", m.group(0)), text)
        for kind, rx, grp in _PATTERNS:
            if grp:
                text = rx.sub(lambda m, k=kind: m.group(0).replace(m.group(1), self._token(k, m.group(1))), text)
            else:
                text = rx.sub(lambda m, k=kind: self._token(k, m.group(0)), text)
        return text

    def restore(self, text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: self._by_token.get(m.group(1), m.group(0)), text)

    @property
    def counts(self) -> dict[str, int]:
        return dict(self._counts)
