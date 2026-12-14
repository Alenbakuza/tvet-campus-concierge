"""Application factory. Routes live under /api/v1/concierge (section 7.1); webhooks and health at the root."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from concierge import container
from concierge.api import comms, desk, dev, documents, knowledge, services, student, webhooks
from concierge.api.common import JSON, ok
from concierge.settings import Settings, get_settings
from concierge.shared import realtime
from concierge.shared.audit import Actor
from concierge.shared.context import RequestContext, current_request
from concierge.shared.db import DbContext
from concierge.shared.errors import AppError, Forbidden

log = logging.getLogger("concierge")
PREFIX = "/api/v1/concierge"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    container.build(settings)
    import concierge.workers.tasks  # noqa: F401  (registers jobs and event consumers)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = None
        if settings.redis_url:
            await realtime.broker.use_redis(settings.redis_url)
        if settings.run_scheduler_in_process:
            from concierge.workers.tasks import run_scheduler

            task = asyncio.create_task(run_scheduler(stop))
        yield
        stop.set()
        if task:
            await task
        await container.deps().db.dispose()

    app = FastAPI(
        title="Campus Concierge API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=f"{PREFIX}/docs",
        openapi_url=f"{PREFIX}/openapi.json",
        default_response_class=JSON,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag", "X-Request-Id", "Retry-After"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Any:
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = current_request.set(
            RequestContext(
                request_id=rid,
                traceparent=request.headers.get("traceparent"),
                ip=request.client.host if request.client else None,
                user_agent=request.headers.get("user-agent"),
            )
        )
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            current_request.reset(token)
        response.headers["X-Request-Id"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if request.url.path.startswith(PREFIX) and "docs" not in request.url.path:
            response.headers.setdefault("Cache-Control", "no-store")
        log.info("%s %s %s %.0fms", request.method, request.url.path, response.status_code, (time.perf_counter() - t0) * 1000)
        return response

    def _problem(request: Request, exc: AppError) -> JSON:
        body = exc.problem(str(request.url.path), current_request.get().request_id)
        body = {k: v for k, v in body.items() if not k.startswith("_")}
        return JSON(body, status_code=exc.status, headers={**exc.headers}, media_type="application/problem+json")

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSON:
        if isinstance(exc, Forbidden):
            p = getattr(request.state, "principal", None)
            try:
                async with container.deps().db.unit_of_work(DbContext.system()) as s:
                    await container.deps().audit.write(
                        s,
                        actor=Actor(p.id, p.kind, p.primary_role) if p else Actor(None, "anonymous"),
                        action="access.denied",
                        resource_kind=str(exc.extra.get("_authz", {}).get("kind", "request")),
                        resource_id=str(exc.extra.get("_authz", {}).get("resource") or request.url.path)[:200],
                        outcome="denied",
                        detail={"action": exc.extra.get("_authz", {}).get("action")},
                    )
            except Exception:
                log.exception("could not audit a denied request")
        return _problem(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSON:
        from concierge.shared.errors import ValidationFailed

        errors = [
            {"field": ".".join(str(x) for x in e["loc"] if x != "body"), "code": e["type"].upper(), "message": e["msg"]}
            for e in exc.errors()
        ]
        return _problem(request, ValidationFailed(errors=errors))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSON:
        err = AppError(str(exc.detail))
        err.status, err.code = exc.status_code, {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        err.title = str(exc.detail)
        return _problem(request, err)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSON:
        log.exception("unhandled error on %s", request.url.path)
        return _problem(request, AppError("Something went wrong. Please try again."))

    for r in (student.router, desk.router, knowledge.router, services.router, documents.router, comms.router, documents.public):
        app.include_router(r, prefix=PREFIX)
    app.include_router(webhooks.router)
    if settings.is_local and settings.dev_login_enabled:
        app.include_router(dev.router, prefix=PREFIX)

    @app.get("/health/live", include_in_schema=False)
    async def live() -> JSON:
        return ok({"status": "ok"})

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSON:
        try:
            async with container.deps().db.unit_of_work(DbContext.system()) as s:
                await s.execute(text("SELECT 1"))
        except Exception:
            return ok({"status": "unavailable", "database": "down"}, 503)
        return ok({"status": "ok"})

    @app.get("/.well-known/jwks.json", include_in_schema=False)
    async def jwks() -> JSON:
        return ok(container.deps().tokens.jwks())

    return app


def app() -> FastAPI:  # uvicorn --factory concierge.main:app
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return create_app()
