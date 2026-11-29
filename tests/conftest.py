import dataclasses
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.airdata import AirClient
from app.config import load_settings
from app.llm import LLMUnavailable
from app.main import create_app


class FakeLLM:
    """Stands in for Gemini; records prompts so tests can assert what leaves the server."""

    def __init__(self, reply=None, fail=False):
        self.reply, self.fail, self.prompts, self.enabled = reply, fail, [], True

    def generate(self, system, user, schema):
        self.prompts.append((system, user))
        if self.fail:
            raise LLMUnavailable("boom")
        return self.reply if self.reply is not None else schema()


def openmeteo_payload(base=120.0, hole=None):
    """48 hourly values starting 00:00 local (IST) today, shaped like a winter day."""
    ist = timezone(timedelta(hours=5, minutes=30))
    start = datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0)
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(48)]
    vals = [round(base * (1.3 if h % 24 in (7, 8, 21, 22) else 0.6 if 12 <= h % 24 <= 16 else 1.0), 1) for h in range(48)]
    if hole is not None:
        vals[hole] = None
    return {"utc_offset_seconds": 19800, "hourly": {"time": times, "pm2_5": vals}}


def mock_air(settings, payload=None, calls=None, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if status != 200:
            return httpx.Response(status)
        if "geocoding" in request.url.host:
            return httpx.Response(200, json={"results": [{"name": "Pune", "admin1": "Maharashtra", "country": "India", "latitude": 18.5196, "longitude": 73.8554}]})
        return httpx.Response(200, json=payload or openmeteo_payload())
    return AirClient(settings, httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.fixture
def settings():
    return dataclasses.replace(load_settings(), gemini_api_key=None, use_vertex=False, access_token=None,
                               rate_limit_per_min=1000, allowed_origins=(), cache_ttl_s=900)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings, air=mock_air(settings)))


@pytest.fixture(autouse=True)
def _fresh_ai_cache():
    from app import planner
    planner._AI_CACHE._d.clear()
    yield
