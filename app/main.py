"""ClearAir API. Stateless: nothing about a household is stored or logged."""
from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import airdata, planner, qa, report
from .airdata import AirClient, AirDataError
from .config import Settings, load_settings
from .llm import LLM
from .schemas import (
    AskRequest,
    AskResult,
    Conditions,
    ConditionsRequest,
    GeoResult,
    PlanRequest,
    PlanResult,
)
from .security import SECURITY_HEADERS, RateLimiter, check_token, client_key

log = logging.getLogger("clearair")
STATIC = Path(__file__).parent / "static"
BODY_CAP = 1_000_000


def create_app(settings: Settings | None = None, llm: LLM | None = None, air: AirClient | None = None) -> FastAPI:
    settings = settings or load_settings()
    llm = llm or LLM(settings)
    air = air or AirClient(settings)
    limiter = RateLimiter(settings.rate_limit_per_min)
    app = FastAPI(title="ClearAir", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings, app.state.llm, app.state.air = settings, llm, air
    app.add_middleware(GZipMiddleware, minimum_size=800)
    if settings.allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins),
                           allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"], max_age=600)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        started, rid, path = time.perf_counter(), uuid.uuid4().hex[:12], request.url.path
        try:
            if path.startswith("/api/"):
                size = request.headers.get("content-length")
                if size and size.isdigit() and int(size) > BODY_CAP:
                    return _json(413, "Request is too large.")
                ok, retry = limiter.allow(client_key(request, settings.trust_proxy))
                if not ok:
                    resp = _json(429, "Too many requests. Please wait a moment.")
                    resp.headers["Retry-After"] = str(retry)
                    return resp
                if path != "/api/status":
                    check_token(request, settings.access_token)
            response = await call_next(request)
        except HTTPException as exc:
            response = _json(exc.status_code, str(exc.detail))
        except Exception as exc:  # never leak internals
            log.error("unhandled %s on %s [%s]", type(exc).__name__, path, rid)
            response = _json(500, "Something went wrong. Please try again.")
        for k, v in SECURITY_HEADERS.items():
            response.headers[k] = v
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = rid
        log.info("%s %s -> %s %.0fms [%s]", request.method, path, response.status_code,
                 (time.perf_counter() - started) * 1000, rid)  # metadata only
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        issues = [{"field": ".".join(str(p) for p in e["loc"][1:]), "problem": e["msg"]} for e in exc.errors()[:5]]
        return JSONResponse(status_code=422, content={"detail": "Invalid request.", "issues": issues})

    @app.exception_handler(AirDataError)
    async def air_error(_: Request, exc: AirDataError):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    def resolve(req: ConditionsRequest | PlanRequest) -> Conditions:
        name = req.place.name if req.place else ""
        if req.manual_aqi is not None or req.manual_pm25 is not None:
            return airdata.manual(name, req.manual_aqi, req.manual_pm25)
        if req.sample:
            return airdata.sample(req.sample)
        assert req.place is not None
        return air.conditions(req.place.lat, req.place.lon, name)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/api/status")
    def status():
        return {"ai_enabled": llm.enabled, "auth_required": bool(settings.access_token),
                "samples": ["delhi_winter", "bengaluru_winter", "clean_day"]}

    @app.get("/api/geocode", response_model=list[GeoResult])
    def geocode(q: str = Query(min_length=2, max_length=80)):
        return air.geocode(q)

    @app.post("/api/conditions", response_model=Conditions)
    def conditions(req: ConditionsRequest):
        return resolve(req)

    @app.post("/api/plan", response_model=PlanResult)
    def plan(req: PlanRequest):
        return planner.build_plan(req, resolve(req), llm)

    @app.post("/api/ask", response_model=AskResult)
    def ask(req: AskRequest):
        return qa.ask(req, resolve(req), llm)

    @app.post("/api/brief", response_class=PlainTextResponse)
    def brief(result: PlanResult):
        return PlainTextResponse(report.to_markdown(result), media_type="text/markdown; charset=utf-8",
                                 headers={"Content-Disposition": 'attachment; filename="clearair-plan.md"'})

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app


def _json(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


app = create_app()
