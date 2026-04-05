"""FastAPI application factory for the DICOM QR Gateway."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from __version__ import __version__
from api.endpoints import dicom_router, system_router
from api.schemas import ErrorResponse
from config import LOG_FORMAT, LOG_LEVEL, LOG_TO_CONSOLE

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    """Configure the root logger based on environment settings.

    Idempotent: safe to call multiple times (e.g. in tests and in the
    gunicorn/uvicorn entrypoint).
    """
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    if LOG_TO_CONSOLE:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)

    # Keep pynetdicom quieter than our app loggers unless DICOM_DEBUG.
    if LOG_LEVEL > logging.DEBUG:
        logging.getLogger("pynetdicom").setLevel(logging.WARNING)


def _sanitise_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop non-serialisable / noisy keys (``ctx``, ``url``) from Pydantic errors."""
    cleaned: list[dict[str, Any]] = []
    for err in errors:
        cleaned.append({k: v for k, v in err.items() if k in {"type", "loc", "msg", "input"}})
    return cleaned


def _generic_error(message: str, http_status: int) -> JSONResponse:
    cid = uuid.uuid4().hex
    return JSONResponse(
        status_code=http_status,
        content=ErrorResponse(
            operation="API", status="error", message=message, correlation_id=cid
        ).model_dump(),
    )


def create_app() -> FastAPI:
    """Build and return the FastAPI application."""
    configure_logging()

    app = FastAPI(
        title="DICOM Query/Retrieve Gateway",
        description=(
            "REST API for performing DICOM Query/Retrieve "
            "(C-FIND, C-MOVE) operations against PACS systems."
        ),
        version=__version__,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.include_router(dicom_router)
    app.include_router(system_router)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Pydantic validation errors are safe to surface; they describe
        # the *client's* payload, not server internals.
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "operation": "API",
                "status": "error",
                "message": "Invalid request payload",
                "errors": _sanitise_errors(exc.errors()),
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Log the full exception server-side; return a generic message to the client.
        logger.exception("Unhandled exception on %s %s: %s", request.method, request.url.path, exc)
        return _generic_error("Internal server error", status.HTTP_500_INTERNAL_SERVER_ERROR)

    return app


# ASGI application instance for uvicorn/gunicorn.
app: Any = create_app()
