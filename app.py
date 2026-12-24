"""FastAPI application factory for the DICOM QR Gateway."""

from __future__ import annotations

import json
import logging
import traceback
import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from __version__ import __version__
from api.endpoints import dicom_router, system_router
from api.schemas import ErrorResponse
from config import LOG_FORMAT, LOG_LEVEL, LOG_TO_CONSOLE
from services.dicom_client import DicomOperationError

logger = logging.getLogger(__name__)

CORRELATION_ID_HEADER = "X-Correlation-ID"


def configure_logging() -> None:
    """Configure the root logger based on environment settings.

    Idempotent: safe to call multiple times (e.g. in tests and in the
    uvicorn entrypoint).
    """
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    if LOG_TO_CONSOLE:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)

    pynetdicom_level = logging.DEBUG if LOG_LEVEL <= logging.DEBUG else logging.WARNING
    logging.getLogger("pynetdicom").setLevel(pynetdicom_level)


_SAFE_ERROR_KEYS = frozenset({"type", "loc", "msg", "input"})


def _sanitise_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
    """Drop non-serialisable / noisy keys (``ctx``, ``url``) from Pydantic errors.

    Python reads ``Infinity`` and ``NaN`` in a request body, but JSON cannot
    hold them as numbers. They come back as strings. A body that was not sent
    as JSON arrives as bytes, and only the name of that type comes back.
    """
    safe = [{k: v for k, v in err.items() if k in _SAFE_ERROR_KEYS} for err in errors]
    result: list[dict[str, Any]] = json.loads(
        json.dumps(safe, default=lambda value: type(value).__name__), parse_constant=str
    )
    return result


def _describe_exception(exc: BaseException) -> str:
    """Return where an exception came from, without its text.

    The text can repeat the request or a reply from the PACS, and so hold
    patient data that must not reach the logs.
    """
    lines: list[str] = []
    current: BaseException | None = exc
    while current is not None:
        lines.append(f"{type(current).__name__}\n")
        lines.extend(traceback.format_tb(current.__traceback__))
        current = current.__cause__ or current.__context__
    return "".join(lines).rstrip()


def _get_correlation_id(request: Request) -> str:
    """Return the per-request correlation ID set by the middleware."""
    return getattr(request.state, "correlation_id", None) or uuid.uuid4().hex


def _error_response(
    *, operation: str, message: str, http_status: int, correlation_id: str
) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content=ErrorResponse(
            operation=operation,
            status="error",
            message=message,
            correlation_id=correlation_id,
        ).model_dump(),
        headers={CORRELATION_ID_HEADER: correlation_id},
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

    @app.middleware("http")
    async def _correlation_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        cid = uuid.uuid4().hex
        request.state.correlation_id = cid
        try:
            response = await call_next(request)
        except Exception as exc:
            # Handled here and not in an exception handler: Starlette raises the
            # exception again after that, and the server then logs all of its text.
            logger.error(
                "Unhandled exception on %s %s cid=%s: %s",
                request.method,
                request.url.path,
                cid,
                _describe_exception(exc),
            )
            return _error_response(
                operation="API",
                message="Internal server error",
                http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                correlation_id=cid,
            )
        response.headers.setdefault(CORRELATION_ID_HEADER, cid)
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> Response:
        cid = _get_correlation_id(request)
        content = {
            "operation": "API",
            "status": "error",
            "message": "Invalid request payload",
            "correlation_id": cid,
            "errors": _sanitise_errors(exc.errors()),
        }
        # json.dumps escapes everything outside ASCII, so this also returns
        # text that UTF-8 cannot encode. JSONResponse would raise an error.
        return Response(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=json.dumps(content),
            media_type="application/json",
            headers={CORRELATION_ID_HEADER: cid},
        )

    @app.exception_handler(DicomOperationError)
    async def _dicom_error_handler(request: Request, exc: DicomOperationError) -> JSONResponse:
        cid = _get_correlation_id(request)
        logger.warning(
            "DICOM operation failed on %s %s cid=%s operation=%s reason=%s",
            request.method,
            request.url.path,
            cid,
            exc.operation,
            exc.reason,
        )
        return _error_response(
            operation=exc.operation,
            message=exc.reason,
            http_status=status.HTTP_502_BAD_GATEWAY,
            correlation_id=cid,
        )

    return app


app: Any = create_app()
