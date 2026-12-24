"""FastAPI routers for the DICOM Query/Retrieve API."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from __version__ import __version__
from api.schemas import (
    ErrorResponse,
    HealthResponse,
    MoveResponse,
    QueryRequest,
    QueryResponse,
    RetrieveRequest,
    VersionResponse,
    WarningResponse,
)
from services import qr_service
from services.dicom_client import DicomOperationError

logger = logging.getLogger(__name__)

dicom_router = APIRouter(tags=["DICOM"])
system_router = APIRouter(tags=["System"])

_NO_STUDIES_MESSAGE = "No studies found matching the query criteria"


def _no_studies_response(patient_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=WarningResponse(
            operation="C-FIND", message=_NO_STUDIES_MESSAGE, patient_id=patient_id
        ).model_dump(),
    )


@dicom_router.post(
    "/q",
    response_model=QueryResponse,
    responses={
        404: {"model": WarningResponse},
        502: {"model": ErrorResponse},
    },
    summary="Perform a C-FIND query (no retrieval)",
)
def query_only(request: Request, payload: QueryRequest) -> QueryResponse | JSONResponse:
    logger.info("/q cid=%s patient_id=%s", request.state.correlation_id, payload.patient_id)
    outcome = qr_service.query_studies(payload)
    if not outcome.studies:
        return _no_studies_response(payload.patient_id)
    return QueryResponse(patient_id=payload.patient_id, study_details=outcome.studies)


@dicom_router.post(
    "/qr",
    response_model=MoveResponse,
    responses={
        207: {"model": MoveResponse},
        404: {"model": WarningResponse},
        502: {"model": ErrorResponse},
    },
    summary="Perform C-FIND then C-MOVE matching studies",
)
def query_and_retrieve(
    request: Request, payload: RetrieveRequest, response: Response
) -> MoveResponse | JSONResponse:
    logger.info("/qr cid=%s patient_id=%s", request.state.correlation_id, payload.patient_id)
    outcome = qr_service.query_and_retrieve(payload)
    if outcome.total_count == 0:
        return _no_studies_response(payload.patient_id)
    if outcome.stored_count + outcome.unconfirmed_count == 0:
        raise DicomOperationError(
            "C-MOVE",
            f"PACS did not confirm that any study was stored in full (0 of {outcome.total_count})",
        )

    if outcome.all_succeeded:
        message = "Operation completed successfully"
    elif outcome.stored_count == outcome.total_count:
        message = "Operation completed with warnings"
    elif outcome.stored_count + outcome.unconfirmed_count == outcome.total_count:
        message = "Operation completed, but not every study is confirmed as stored"
    else:
        message = "Operation completed with errors"

    response.status_code = (
        status.HTTP_200_OK if outcome.all_succeeded else status.HTTP_207_MULTI_STATUS
    )
    return MoveResponse(
        status="ok" if outcome.all_succeeded else "partial",
        message=message,
        success_count=outcome.success_count,
        warning_count=outcome.warning_count,
        unconfirmed_count=outcome.unconfirmed_count,
        total_count=outcome.total_count,
        patient_id=payload.patient_id,
        study_details=outcome.studies,
    )


@system_router.get("/health", response_model=HealthResponse, summary="Liveness check")
def health() -> HealthResponse:
    return HealthResponse()


@system_router.get("/version", response_model=VersionResponse, summary="API version")
def version() -> VersionResponse:
    return VersionResponse(version=__version__)
