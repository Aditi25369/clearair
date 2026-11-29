"""Tiny dependency-free BM25 used to match a question to the advice library."""
from __future__ import annotations

import math
import re
from collections import Counter

_STOP = set("a an the of to in on at by for from with and or is are was were be been it its this that these those as if "
            "then than so not no do does did can could may might shall will would should i me my we our you your what "
            "which who how when where why any all each per into about over after before".split())


def tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in _STOP and len(t) > 1]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.4, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(tokens(d)) for d in docs]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1.0
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 4) -> list[tuple[int, float]]:
        q, scored = tokens(query), []
        for i, (doc, ln) in enumerate(zip(self.docs, self.lens, strict=True)):
            s = sum(self.idf.get(t, 0.0) * doc[t] * (self.k1 + 1) / (doc[t] + self.k1 * (1 - self.b + self.b * ln / self.avg))
                    for t in q if doc.get(t))
            if s > 0:
                scored.append((i, s))
        return sorted(scored, key=lambda x: -x[1])[:k]
