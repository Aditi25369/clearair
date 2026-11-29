"""Air-quality data: Open-Meteo (free, no key) with a bounded cache, plus offline scenarios.

Only fixed, allow-listed hosts are contacted, coordinates are rounded to ~1 km, and nothing
about the household is ever sent to these services.
"""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone
import httpx

from .aqi import (
    INDIA_NAAQS_24H,
    WHO_24H,
    aqi_to_pm25,
    category_info,
    category_key,
    pm25_to_aqi,
)
from .config import Settings
from .schemas import Conditions, GeoResult, HourPoint, Window
from .security import clean_text

AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
IST = timezone(timedelta(hours=5, minutes=30))
_DAY_START, _DAY_END = 6, 21  # hours people are normally awake and out

# Typical winter-smog shape (night/morning and evening peaks, afternoon dip): relative multipliers by clock hour.
_CURVE = [1.15, 1.2, 1.2, 1.2, 1.2, 1.2, 1.25, 1.3, 1.25, 1.1, 0.95, 0.8,
          0.7, 0.62, 0.58, 0.6, 0.7, 0.85, 1.0, 1.15, 1.25, 1.3, 1.3, 1.25]
_SAMPLES = {
    "delhi_winter": ("Delhi (sample winter smog day)", 230.0, 28.6, 77.2),
    "bengaluru_winter": ("Bengaluru (sample winter day)", 45.0, 12.97, 77.59),
    "clean_day": ("Sample clean-air day", 12.0, None, None),
}


class AirDataError(Exception):
    """A user-presentable problem getting air data. `status` is the HTTP status to return."""

    def __init__(self, message: str, status: int = 503) -> None:
        super().__init__(message)
        self.status = status


def point(hour: int, pm: float) -> HourPoint:
    aqi = pm25_to_aqi(pm)
    return HourPoint(hour=hour, label=f"{hour:02d}:00", pm25=round(pm, 1), aqi=aqi, category=category_key(aqi))


def _window(series: list[tuple[int, float]], pick) -> Window:
    spans = [(h, (p + q) / 2) for (h, p), (h2, q) in zip(series, series[1:], strict=False)
             if h2 == h + 1 and _DAY_START <= h <= _DAY_END - 1]
    h, avg = pick(spans or [(series[0][0], series[0][1])], key=lambda x: x[1])
    aqi = pm25_to_aqi(avg)
    return Window(start_label=f"{h:02d}:00", end_label=f"{(h + 2) % 24:02d}:00", start_hour=h,
                  avg_pm25=round(avg, 1), aqi=aqi, category=category_key(aqi))


def build(place: str, lat: float | None, lon: float | None, source: str, note: str,
          start_hour: int, series: list[float]) -> Conditions:
    if len(series) != 24:
        raise AirDataError("Air data was incomplete. Please try again.")
    pts = [point((start_hour + i) % 24, v) for i, v in enumerate(series)]
    pairs = [(p.hour, p.pm25) for p in pts]
    avg = sum(series) / 24
    info = category_info(pts[0].category)
    return Conditions(
        place=place, lat=lat, lon=lon, source=source, note=note,  # type: ignore[arg-type]
        now=pts[0], hours=pts, best=_window(pairs, min), worst=_window(pairs, max),
        day_avg_pm25=round(avg, 1), category=info["key"], category_label=info["label"],
        everyone=info["everyone"], sensitive=info["sensitive"],
        who_multiple=round(avg / WHO_24H, 1), india_multiple=round(avg / INDIA_NAAQS_24H, 1))


def _shaped(now_pm: float, start_hour: int) -> list[float]:
    """A typical-day shape scaled so the current hour equals `now_pm`."""
    scale = now_pm / _CURVE[start_hour]
    return [round(scale * _CURVE[(start_hour + i) % 24], 1) for i in range(24)]


def sample(name: str, hour: int | None = None) -> Conditions:
    label, base, lat, lon = _SAMPLES[name]
    hour = datetime.now(IST).hour if hour is None else hour
    series = [round(base * _CURVE[(hour + i) % 24], 1) for i in range(24)]
    return build(label, lat, lon, "sample",
                 "Illustrative sample data for demonstration. It is not live.", hour, series)


def manual(place: str, aqi: int | None, pm25: float | None, hour: int | None = None) -> Conditions:
    hour = datetime.now(IST).hour if hour is None else hour
    pm = pm25 if pm25 is not None else aqi_to_pm25(aqi or 0)
    return build(place or "Your area", None, None, "manual",
                 "Built from the reading you entered. The rest of the day is a typical winter pattern, not a forecast.",
                 hour, _shaped(max(pm, 0.1), hour))


def parse_openmeteo(data: dict, place: str, lat: float, lon: float, now_utc: datetime | None = None) -> Conditions:
    try:
        times, pm = data["hourly"]["time"], data["hourly"]["pm2_5"]
        offset = int(data.get("utc_offset_seconds", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise AirDataError("The air-quality service sent an unexpected reply.") from exc
    if not isinstance(times, list) or not isinstance(pm, list) or len(times) != len(pm):
        raise AirDataError("The air-quality service sent an unexpected reply.")
    local = (now_utc or datetime.now(timezone.utc)) + timedelta(seconds=offset)
    key = local.strftime("%Y-%m-%dT%H:00")
    idx = next((i for i, t in enumerate(times) if t >= key), None)
    if idx is None or idx + 24 > len(pm):
        raise AirDataError("The air-quality forecast does not cover the next 24 hours.")
    window = pm[idx: idx + 24]
    valid = [v for v in window if isinstance(v, (int, float)) and math.isfinite(v)]
    if len(valid) < 18:
        raise AirDataError("Air data is missing for this location right now.")
    fill, last = [], valid[0]
    for v in window:  # carry the last good value across small gaps
        last = float(v) if isinstance(v, (int, float)) and math.isfinite(v) else last
        fill.append(min(max(last, 0.0), 1500.0))
    return build(place, round(lat, 2), round(lon, 2), "open-meteo",
                 "Modelled forecast (CAMS via Open-Meteo, coarse grid). Street-level air can be worse.",
                 int(times[idx][11:13]), fill)


class AirClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self._http = http
        self._cache: dict[tuple[float, float], tuple[float, Conditions]] = {}
        self._lock = threading.Lock()

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=self.settings.http_timeout_s, follow_redirects=False,
                                      headers={"User-Agent": "ClearAir/1.0"})
        return self._http

    def _get(self, url: str, params: dict) -> dict:
        try:
            r = self.http.get(url, params=params)
            r.raise_for_status()
            if len(r.content) > 2_000_000:
                raise AirDataError("The air-quality service sent too much data.")
            return r.json()
        except AirDataError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise AirDataError("Could not reach the live air-quality service. You can enter today's AQI by hand "
                               "or try a sample scenario.") from exc

    def geocode(self, query: str) -> list[GeoResult]:
        q = clean_text(query)
        if not (2 <= len(q) <= 80) or not re.fullmatch(r"[\w .,'\-()\u0900-\u0DFF]+", q):
            raise AirDataError("Type a city or town name (2 to 80 letters).", 422)
        data = self._get(GEO_URL, {"name": q, "count": 5, "language": "en", "format": "json"})
        out = []
        for r in (data.get("results") or [])[:5]:
            try:
                label = ", ".join(x for x in (r["name"], r.get("admin1"), r.get("country")) if x)
                out.append(GeoResult(label=label[:120], lat=round(float(r["latitude"]), 2), lon=round(float(r["longitude"]), 2)))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def conditions(self, lat: float, lon: float, name: str = "") -> Conditions:
        lat, lon = round(lat, 2), round(lon, 2)  # about 1 km: enough for a 45 km model, better for privacy
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get((lat, lon))
            if hit and now - hit[0] < self.settings.cache_ttl_s:
                return hit[1].model_copy(update={"place": clean_text(name) or hit[1].place})
        data = self._get(AQ_URL, {"latitude": lat, "longitude": lon, "hourly": "pm2_5",
                                  "forecast_days": 2, "timezone": "auto"})
        cond = parse_openmeteo(data, clean_text(name) or f"{lat}, {lon}", lat, lon)
        with self._lock:
            if len(self._cache) > 500:
                self._cache.clear()
            self._cache[(lat, lon)] = (now, cond)
        return cond
