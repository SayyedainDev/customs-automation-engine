from pathlib import Path
import logging
import re
import time
from uuid import uuid4

from app.api.routes import compliance
from app.api.routes import compliance_explain
from app.api.routes import customs_audit
from app.api.routes import customs_chat
from app.api.routes import demo
from app.api.routes import documents
from app.api.routes import health
from app.api.routes import multi_line_shipment
from app.api.routes import regulatory_evidence
from app.api.routes import shipments
from app.api.routes import shipment_extraction
from app.api.routes import shipment_search
from app.api.routes import structured_extraction
from app.api.routes import assistant
from app.core.config import get_settings
from app.core.logging_config import configure_logging, request_id_var
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import InterfaceError, OperationalError

settings = get_settings()
configure_logging(level=settings.log_level, log_format=settings.log_format)
logger = logging.getLogger(__name__)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

app = FastAPI(
    title=settings.app_name,
    description=(
        "An enterprise API for hybrid export-document extraction, "
        "deterministic textile compliance checks over a validated PCT catalog, regulatory evidence "
        "retrieval, and resumable human-reviewed customs-audit workflows."
    ),
    version="1.0.0",
)


@app.exception_handler(OperationalError)
@app.exception_handler(InterfaceError)
async def handle_database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Database unavailable during %s %s (%s)",
        request.method,
        request.url.path,
        type(exc).__name__,
    )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "The database is temporarily unavailable. Please try again shortly."
        },
    )


_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


@app.middleware("http")
async def add_observability_headers(request: Request, call_next):
    raw_request_id = (request.headers.get("X-Request-ID") or "").strip()
    request_id = (
        raw_request_id
        if _SAFE_REQUEST_ID_RE.fullmatch(raw_request_id)
        else str(uuid4())
    )
    request.state.request_id = request_id
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
        logger.info(
            "http_request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": elapsed_ms,
            },
        )
        return response
    finally:
        request_id_var.reset(token)

app.include_router(health.router)
app.include_router(health.api_router)
app.include_router(documents.router)
app.include_router(shipments.router, include_in_schema=False)
app.include_router(structured_extraction.router)
app.include_router(compliance.router)
app.include_router(shipment_extraction.router)
app.include_router(multi_line_shipment.router)
app.include_router(regulatory_evidence.router)
app.include_router(compliance_explain.router)
app.include_router(customs_audit.router)
app.include_router(shipment_search.router)
app.include_router(assistant.router)
app.include_router(customs_chat.router)
app.include_router(demo.router)


@app.get("/")
def root():
    if settings.serve_frontend and FRONTEND_DIST.is_dir():
        return RedirectResponse(url="/app/", status_code=307)
    return {
        "message": "Welcome to the Enterprise Customs Engine API!",
        "status": "API is running",
        "documentation": "/docs",
        "frontend": "/app/",
    }


# Register the frontend after every API router so it cannot shadow /health,
# /documents, /shipments, /api/v1, or FastAPI's /docs and /openapi.json.
# The directory exists in the production image; the guard keeps backend-only
# local development and Python tests usable before `npm run build`.
if FRONTEND_DIST.is_dir():
    app.mount(
        "/app",
        StaticFiles(directory=FRONTEND_DIST, html=True),
        name="frontend",
    )
