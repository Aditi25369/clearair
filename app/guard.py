"""Checks applied to model output: no invented numbers, only known action ids."""
from __future__ import annotations

import re

_STRIP = re.compile(r"PM\s?2\.5|PM\s?10|KN95|N95|FFP2|MERV[- ]?13|CO2|NO2|O3|CO\b", re.I)
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_OK_INTS = set(range(0, 25)) | {25, 30, 40, 45, 50, 60, 90}


def numbers_in(text: str) -> set[float]:
    out = set()
    for m in _NUM.findall(_STRIP.sub(" ", text)):
        try:
            out.add(float(m.replace(",", ".")))
        except ValueError:
            pass
    return out


def numbers_ok(text: str, allowed: set[float]) -> bool:
    """True if every number in `text` comes from the supplied facts (or is a small count or time)."""
    for n in numbers_in(text):
        if n in allowed or (n.is_integer() and int(n) in _OK_INTS):
            continue
        if any(abs(n - a) <= 0.051 for a in allowed):
            continue
        return False
    return True


def trim(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "\u2026"
