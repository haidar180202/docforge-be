"""FastAPI application factory: wiring, middleware, error envelope."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import (
    configure_logging,
    get_logger,
    job_id_ctx,
    log_event,
    new_request_id,
    request_id_ctx,
    user_id_ctx,
)
from app.db.session import create_all, get_engine

logger = get_logger(__name__)
VERSION = "0.1.0"

HTTP_ERROR_CODES = {
    400: "validation_error",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
}


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "request_id": request_id_ctx.get()}}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging("INFO" if settings.app_env != "test" else "WARNING")
    Path(settings.storage_root).expanduser().mkdir(parents=True, exist_ok=True)
    if settings.app_env in ("dev", "test"):
        create_all()
    log_event(logger, "app.startup", env=settings.app_env, version=VERSION)
    yield
    log_event(logger, "app.shutdown")


def create_app() -> FastAPI:
    application = FastAPI(
        title="docforge-be",
        version=VERSION,
        description="AI document generator backend (PDF / PPTX / XLSX) via 9Router.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @application.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or new_request_id()
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - re-raised after logging
            duration_ms = int((time.perf_counter() - started) * 1000)
            log_event(
                logger,
                "http.request",
                method=request.method,
                path=request.url.path,
                status_code=500,
                duration_ms=duration_ms,
                user_id=getattr(request.state, "user_id", "-"),
                job_id=getattr(request.state, "job_id", "-"),
            )
            raise
        duration_ms = int((time.perf_counter() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        if request.url.path not in ("/health",):
            log_event(
                logger,
                "http.request",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                user_id=getattr(request.state, "user_id", "-"),
                job_id=getattr(request.state, "job_id", "-"),
            )
        request_id_ctx.reset(token)
        user_id_ctx.set("-")
        job_id_ctx.set("-")
        return response

    @application.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message),
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        message = "Request validation failed"
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.get("loc", [])[1:]) or "body"
            message = f"{location}: {first.get('msg', 'invalid value')}"
        return JSONResponse(status_code=422, content=error_body("validation_error", message))

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = HTTP_ERROR_CODES.get(exc.status_code, "http_error")
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(status_code=exc.status_code, content=error_body(code, detail))

    @application.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        log_event(logger, "http.unhandled", error=type(exc).__name__)
        return JSONResponse(
            status_code=500, content=error_body("internal_error", "Internal server error")
        )

    application.include_router(api_router, prefix="/api/v1")

    @application.get("/health", tags=["ops"])
    def health():
        db_status = "ok"
        try:
            with get_engine().connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - health must never raise
            db_status = "error"
        healthy = db_status == "ok"
        body = {
            "status": "ok" if healthy else "degraded",
            "version": VERSION,
            "db": db_status,
        }
        if not healthy:
            return JSONResponse(status_code=503, content=body)
        return body

    return application


app = create_app()
