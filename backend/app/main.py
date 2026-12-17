"""FastAPI application entry point."""
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError, RateLimitError
from app.core.logging import configure_logging, get_logger, request_id_var
from app.core.rate_limit import check_rate_limit, client_ip
from app.core.redis_client import ping_redis
from app.db.session import engine

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger("leadflow.request")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting LeadFlow Intelligence", extra={"extra_fields": {"environment": settings.environment}})
    yield


docs_enabled = settings.environment != "production"

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "B2B lead intelligence and GTM automation platform: CSV ingestion, deterministic enrichment, "
        "explainable lead scoring, human-approved AI email drafts, a resumable workflow engine and reliable delivery."
    ),
    lifespan=lifespan,
    docs_url="/docs" if docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if docs_enabled else None,
)

if settings.allowed_hosts_list:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts_list)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


def _error_response(status_code: int, code: str, message: str, details=None, headers=None, request_id: str | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details}, "request_id": request_id or request_id_var.get()}
    return JSONResponse(status_code=status_code, content=body, headers=headers or {})


def _body_limit(path: str, method: str) -> int:
    # CSV uploads have their own, larger limit. Every other request is kept small.
    if method == "POST" and path.startswith(f"{settings.api_v1_prefix}/imports"):
        return settings.max_upload_bytes + 64 * 1024
    return settings.max_request_bytes


def _apply_security_headers(response, request: Request) -> None:
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    path = request.url.path
    if path.startswith(settings.api_v1_prefix) or path in ("/health/live", "/health/ready"):
        headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        headers.setdefault("Cache-Control", "no-store")
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    is_https = request.url.scheme == "https" or forwarded_proto.split(",")[0].strip().lower() == "https"
    if is_https and settings.environment == "production":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    path = request.url.path
    try:
        response = None
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > _body_limit(path, request.method):
            response = _error_response(413, "payload_too_large", "The request body is too large", request_id=request_id)
        if response is None and path.startswith(settings.api_v1_prefix) and settings.api_rate_limit_per_minute > 0:
            try:
                check_rate_limit(f"api:{client_ip(request)}", limit=settings.api_rate_limit_per_minute, window_seconds=60)
            except RateLimitError as exc:
                response = _error_response(exc.status_code, exc.code, exc.message, headers=exc.headers, request_id=request_id)
        if response is None:
            response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error", extra={"extra_fields": {"path": path, "method": request.method}})
        response = _error_response(500, "internal_error", "An unexpected error occurred", request_id=request_id)
    duration_ms = int((time.perf_counter() - started) * 1000)
    response.headers["X-Request-ID"] = request_id
    _apply_security_headers(response, request)
    if path not in ("/health/live", "/health/ready"):
        logger.info(
            "request",
            extra={"extra_fields": {"method": request.method, "path": path, "status": response.status_code, "duration_ms": duration_ms}},
        )
    request_id_var.reset(token)
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    if exc.status_code >= 500:
        logger.error("Application error", extra={"extra_fields": {"code": exc.code, "error": exc.message[:300]}})
    return _error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [{"field": ".".join(str(p) for p in e.get("loc", []) if p != "body"), "message": e.get("msg", "invalid value")} for e in exc.errors()]
    return _error_response(422, "validation_error", "The request body or parameters are invalid", details)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed", 409: "conflict", 413: "payload_too_large", 415: "unsupported_media_type", 429: "rate_limited"}.get(exc.status_code, "http_error")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return _error_response(exc.status_code, code, message)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error", extra={"extra_fields": {"path": request.url.path}})
    return _error_response(500, "internal_error", "An unexpected error occurred")


@app.get("/health/live", tags=["health"])
def health_live() -> dict:
    return {"status": "alive", "service": settings.app_name, "environment": settings.environment}


@app.get("/health/ready", tags=["health"])
def health_ready() -> JSONResponse:
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    redis_ok = ping_redis()
    body = {
        "status": "ready" if db_ok else "not_ready",
        "checks": {"database": "up" if db_ok else "down", "redis": "up" if redis_ok else "down"},
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=body)


app.include_router(api_router, prefix=settings.api_v1_prefix)
