import dataclasses
import logging

from fastapi.testclient import TestClient

from app import planner
from app.main import create_app
from app.schemas import LLMPlan

from .conftest import FakeLLM, mock_air

SAMPLE = {"sample": "delhi_winter", "profile": {"has_young_children": True, "commute": "car", "can_wfh": True}}


def test_full_flow(client):
    plan = client.post("/api/plan", json=SAMPLE).json()
    assert plan["conditions"]["source"] == "sample" and plan["actions"] and plan["impact"]["levers"]
    brief = client.post("/api/brief", json=plan)
    assert brief.status_code == 200 and "## Today's routine" in brief.text and "not medical advice" in brief.text
    ans = client.post("/api/ask", json={**SAMPLE, "question": "Is it okay to burn leaves?"}).json()
    assert ans["actions"] and not ans["emergency"]
    assert client.post("/api/conditions", json={"sample": "clean_day"}).json()["category"] in ("good", "moderate")
    assert client.get("/api/geocode", params={"q": "Pune"}).json()[0]["label"].startswith("Pune")


def test_live_path_and_manual_override(client):
    live = client.post("/api/plan", json={"place": {"lat": 28.61234, "lon": 77.2, "name": "Delhi"}}).json()
    assert live["conditions"]["source"] == "open-meteo" and live["conditions"]["lat"] == 28.61
    manual = client.post("/api/plan", json={"place": {"lat": 0, "lon": 0, "name": "Home"}, "manual_aqi": 320}).json()
    assert manual["conditions"]["source"] == "manual" and manual["conditions"]["category"] == "hazardous"


def test_security_headers_and_no_cache(client):
    r = client.get("/api/status")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
    assert "geolocation=(self)" in r.headers["permissions-policy"] and r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff" and client.get("/").headers["x-frame-options"] == "DENY"
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_large_responses_are_compressed(client):
    r = client.post("/api/plan", json=SAMPLE, headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"


def test_validation_never_echoes_input(client):
    secret = "MY-SECRET-QUESTION-TEXT"
    for bad in ({**SAMPLE, "question": secret, "bogus": 1}, {"place": {"lat": 999, "lon": 0}, "question": secret}, {"question": secret}):
        r = client.post("/api/ask", json=bad)
        assert r.status_code == 422 and secret not in r.text
    assert client.post("/api/plan", json={"sample": "mars"}).status_code == 422
    assert client.post("/api/plan", json={"sample": "delhi_winter", "profile": {"commute_km": 5000}}).status_code == 422


def test_air_outage_gives_helpful_message(settings):
    c = TestClient(create_app(settings, air=mock_air(settings, status=500)))
    r = c.post("/api/plan", json={"place": {"lat": 10, "lon": 10}})
    assert r.status_code == 503 and "enter today's AQI" in r.json()["detail"]
    assert c.post("/api/plan", json={"sample": "delhi_winter"}).status_code == 200  # offline paths still work


def test_rate_limit_token_and_size(settings):
    c = TestClient(create_app(dataclasses.replace(settings, rate_limit_per_min=3), air=mock_air(settings)))
    assert [c.get("/api/status").status_code for _ in range(5)][3] == 429
    t = TestClient(create_app(dataclasses.replace(settings, access_token="s3cret"), air=mock_air(settings)))
    assert t.post("/api/plan", json=SAMPLE).status_code == 401
    assert t.post("/api/plan", json=SAMPLE, headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert t.get("/api/status").json()["auth_required"] is True
    big = TestClient(create_app(settings, air=mock_air(settings)))
    assert big.post("/api/plan", content=b"x" * 1_200_000, headers={"content-type": "application/json"}).status_code == 413


def test_no_user_text_in_logs_and_errors_are_generic(settings, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    c = TestClient(create_app(settings, air=mock_air(settings)), raise_server_exceptions=False)
    c.post("/api/ask", json={**SAMPLE, "question": "my phone is 9876543210 and I live at 12 Rose Lane"})
    assert "9876543210" not in caplog.text and "Rose Lane" not in caplog.text
    monkeypatch.setattr(planner, "build_plan", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("internal secret detail")))
    r = c.post("/api/plan", json=SAMPLE)
    assert r.status_code == 500 and "internal secret" not in r.text


def test_place_names_are_masked_before_reaching_the_model(settings):
    fake = FakeLLM(LLMPlan())
    c = TestClient(create_app(settings, llm=fake, air=mock_air(settings)))
    c.post("/api/plan", json={"place": {"lat": 28.6, "lon": 77.2, "name": "Call 9876543210 now"}})
    assert fake.prompts and "9876543210" not in fake.prompts[0][1]
