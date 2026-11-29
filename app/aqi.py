"""PM2.5 -> AQI using the US EPA 2024 breakpoints, plus plain-language categories.

India's CPCB index uses different bands, so ClearAir always shows the PM2.5 concentration too.
"""
from __future__ import annotations

import math

# (pm_low, pm_high, aqi_low, aqi_high)
_BREAKS = [
    (0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
    (55.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500),
]
WHO_24H = 15.0          # WHO 2021 24-hour PM2.5 guideline, ug/m3
INDIA_NAAQS_24H = 60.0  # India NAAQS 24-hour PM2.5 standard, ug/m3

CATEGORIES = [  # key, label, max AQI, what it means for everyone, extra care for sensitive people
    ("good", "Good", 50, "Air is clean. Normal activity is fine.", "No special steps."),
    ("moderate", "Moderate", 100, "Fine for most people.", "Unusually sensitive people may notice symptoms; keep outdoor effort lighter."),
    ("usg", "Unhealthy for sensitive groups", 150, "Limit long or hard outdoor effort.", "Children, older adults, pregnant people and anyone with heart or lung conditions: keep activity indoors or short."),
    ("unhealthy", "Unhealthy", 200, "Everyone should cut back on outdoor exertion.", "Sensitive groups should stay indoors and keep rescue medicines at hand."),
    ("very_unhealthy", "Very unhealthy", 300, "Avoid outdoor exercise. Use a well-fitted N95 for unavoidable trips.", "Stay indoors with cleaned air; follow your doctor's action plan."),
    ("hazardous", "Hazardous", 10_000, "Emergency-level smog. Stay indoors; skip non-essential trips.", "Stay in the cleanest room; contact a doctor early if symptoms start."),
]


def pm25_to_aqi(pm25: float) -> int:
    c = math.floor(max(0.0, pm25) * 10) / 10  # EPA truncates to one decimal
    for lo, hi, a, b in _BREAKS:
        if c <= hi:
            return round((b - a) / (hi - lo) * (max(c, lo) - lo) + a)
    lo, hi, a, b = _BREAKS[-1]  # beyond the table the EPA extends the last line
    return min(1000, round((b - a) / (hi - lo) * (c - lo) + a))


def aqi_to_pm25(aqi: float) -> float:
    aqi = max(0.0, aqi)
    for lo, hi, a, b in _BREAKS:
        if aqi <= b:
            return round(lo + (max(aqi, a) - a) * (hi - lo) / (b - a), 1)
    lo, hi, a, b = _BREAKS[-1]
    return round(lo + (aqi - a) * (hi - lo) / (b - a), 1)


def category_key(aqi: int) -> str:
    return next(k for k, _, top, _, _ in CATEGORIES if aqi <= top)


def category_info(key: str) -> dict[str, str]:
    for k, label, _, everyone, sensitive in CATEGORIES:
        if k == key:
            return {"key": k, "label": label, "everyone": everyone, "sensitive": sensitive}
    raise KeyError(key)


def severity(key: str) -> int:
    return [c[0] for c in CATEGORIES].index(key)
