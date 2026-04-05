"""FastAPI routers for the DICOM Query/Retrieve API."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from __version__ import __version__
from api.schemas import (
    ErrorResponse,
    HealthResponse,
    MoveResponse,
    QueryRequest,
    QueryResponse,
    VersionResponse,
    WarningResponse,
)
from services import qr_service
from services.dicom_client import DicomOperationError

logger = logging.getLogger(__name__)

dicom_router = APIRouter(tags=["DICOM"])
system_router = APIRouter(tags=["System"])


def _correlation_id() -> str:
    return uuid.uuid4().hex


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
    )


def _warning_response(
    *, operation: str, message: str, patient_id: str, http_status: int = status.HTTP_404_NOT_FOUND
) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content=WarningResponse(
            operation=operation, message=message, patient_id=patient_id
        ).model_dump(),
    )


@dicom_router.post(
    "/q",
    response_model=QueryResponse,
    responses={
        404: {"model": WarningResponse},
        502: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
    summary="Perform a C-FIND query (no retrieval)",
)
def query_only(payload: QueryRequest) -> Any:
    cid = _correlation_id()
    logger.info("/q cid=%s patient_id=%s", cid, payload.patient_id)
    try:
        outcome = qr_service.query_studies(
            pacs_ip=payload.pacs_ip,
            pacs_port=payload.pacs_port,
            pacs_ae_title=payload.pacs_ae_title,
            c_find_ae_title=payload.c_find_ae_title,
            patient_id=payload.patient_id,
            modalities=payload.modalities,
            max_years_old=payload.max_years_old,
            max_results=payload.max_results,
        )
    except DicomOperationError as exc:
        logger.warning("/q cid=%s DICOM error: %s", cid, exc)
        return _error_response(
            operation=exc.operation,
            message=exc.reason,
            http_status=status.HTTP_502_BAD_GATEWAY,
            correlation_id=cid,
        )

    if not outcome.studies:
        return _warning_response(
            operation="C-FIND",
            message="No studies found matching the query criteria",
            patient_id=payload.patient_id,
        )

    return QueryResponse(patient_id=payload.patient_id, study_details=outcome.studies)


@dicom_router.post(
    "/qr",
    response_model=MoveResponse,
    responses={
        404: {"model": WarningResponse},
        502: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
    summary="Perform C-FIND then C-MOVE matching studies",
)
def query_and_retrieve(payload: QueryRequest) -> Any:
    cid = _correlation_id()
    logger.info("/qr cid=%s patient_id=%s", cid, payload.patient_id)
    try:
        outcome = qr_service.query_and_retrieve(
            pacs_ip=payload.pacs_ip,
            pacs_port=payload.pacs_port,
            pacs_ae_title=payload.pacs_ae_title,
            c_find_ae_title=payload.c_find_ae_title,
            c_move_ae_title=payload.c_move_ae_title,
            patient_id=payload.patient_id,
            modalities=payload.modalities,
            max_years_old=payload.max_years_old,
            max_results=payload.max_results,
        )
    except DicomOperationError as exc:
        logger.warning("/qr cid=%s DICOM error: %s", cid, exc)
        return _error_response(
            operation=exc.operation,
            message=exc.reason,
            http_status=status.HTTP_502_BAD_GATEWAY,
            correlation_id=cid,
        )

    if outcome.total_count == 0:
        return _warning_response(
            operation="C-FIND",
            message="No studies found matching the query criteria",
            patient_id=payload.patient_id,
        )

    body = MoveResponse(
        status="ok" if outcome.all_succeeded else "partial",
        message=(
            "Operation completed successfully"
            if outcome.all_succeeded
            else "Operation completed with errors"
        ),
        success_count=outcome.success_count,
        total_count=outcome.total_count,
        patient_id=payload.patient_id,
        study_details=outcome.studies,
    )
    http_status = status.HTTP_200_OK if outcome.all_succeeded else status.HTTP_207_MULTI_STATUS
    return JSONResponse(status_code=http_status, content=body.model_dump())


@system_router.get("/health", response_model=HealthResponse, summary="Liveness check")
def health() -> HealthResponse:
    return HealthResponse()


@system_router.get("/version", response_model=VersionResponse, summary="API version")
def version() -> VersionResponse:
    return VersionResponse(version=__version__)
