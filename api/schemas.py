"""Pydantic request and response models for the DICOM QR API.

Validation lives here as declarative Pydantic rules. Models are used
both for request validation and for OpenAPI schema generation.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

# DICOM AE titles are 1-16 chars from the DICOM default character repertoire
# (no backslash, no control chars). See DICOM PS3.5.
_AE_TITLE_RE = re.compile(r"^[A-Za-z0-9 _\-\.]{1,16}$")

# DICOM long string (patient_id) up to 64 chars: printable ASCII without the
# wildcards (* ?) or the value separator (\). The query declares no other
# character set, so any other character could reach the PACS as a different one.
_PATIENT_ID_RE = re.compile(r"[ -~]{1,64}")
_PATIENT_ID_FORBIDDEN = frozenset("*?\\")

# Modality codes: short strings, DICOM defined terms (CT, MR, CR, DX, ...)
_MODALITY_RE = re.compile(r"^[A-Z0-9]{1,16}$")


def _validate_ae_title(value: str) -> str:
    value = value.strip()
    if not _AE_TITLE_RE.match(value):
        raise ValueError("AE title must be 1-16 chars from [A-Z a-z 0-9 space _ - .]")
    return value


class QueryRequest(BaseModel):
    """Request payload for the ``/q`` endpoint (C-FIND only)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    pacs_ip: Annotated[str, Field(description="IPv4 address or hostname of the PACS.")]
    pacs_port: Annotated[int, Field(ge=1, le=65535, description="TCP port of the PACS.")]
    pacs_ae_title: Annotated[str, Field(description="AE title of the PACS.")]
    c_find_ae_title: Annotated[str, Field(description="AE title used for the C-FIND SCU.")]
    patient_id: Annotated[str, Field(description="Patient ID to query.")]
    modalities: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="Optional list of modality codes (CT, MR, ...). "
            "If omitted, all modalities are queried.",
        ),
    ] = None
    max_years_old: Annotated[
        int | None,
        Field(
            default=None,
            ge=1,
            le=200,
            description="Exclude studies older than this many years.",
        ),
    ] = None
    max_results: Annotated[
        int | None,
        Field(
            default=None,
            ge=1,
            le=1000,
            description="Return at most this many most-recent studies.",
        ),
    ] = None

    @field_validator("pacs_ip")
    @classmethod
    def _validate_ip(cls, v: str) -> str:
        # Accept a bare IP address first (fast path, no DNS lookup).
        try:
            address = ipaddress.ip_address(v)
        except ValueError:
            pass
        else:
            if address.version == 6:
                # pynetdicom 2 opens IPv4 connections only, so refuse it here with the reason.
                raise ValueError(
                    "IPv6 addresses are not supported: use an IPv4 address or hostname"
                )
            return v
        # Fall back to hostname validation via RFC-952/1123 rules.
        # socket.getaddrinfo is NOT called — we only check syntax so the
        # validator stays fast and side-effect-free.
        _HOSTNAME_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.[A-Za-z0-9-]{1,63})*$")
        if not _HOSTNAME_RE.match(v):
            raise ValueError("Invalid PACS address: must be an IPv4 address or hostname")
        return v

    @field_validator("pacs_ae_title", "c_find_ae_title")
    @classmethod
    def _validate_ae(cls, v: str) -> str:
        return _validate_ae_title(v)

    @field_validator("patient_id")
    @classmethod
    def _validate_patient_id(cls, v: str) -> str:
        if not _PATIENT_ID_RE.fullmatch(v) or not _PATIENT_ID_FORBIDDEN.isdisjoint(v):
            raise ValueError("patient_id must be 1-64 printable ASCII characters without * ? \\")
        return v

    @field_validator("modalities")
    @classmethod
    def _validate_modalities(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned: list[str] = []
        for m in v:
            m_up = m.strip().upper()
            if not _MODALITY_RE.match(m_up):
                raise ValueError(f"Invalid modality code: {m!r}")
            cleaned.append(m_up)
        return cleaned or None


class RetrieveRequest(QueryRequest):
    """Request payload for the ``/qr`` endpoint (C-FIND + C-MOVE).

    Extends :class:`QueryRequest` with the C-MOVE destination AE title.
    """

    c_move_ae_title: Annotated[str, Field(description="AE title used as C-MOVE destination.")]

    @field_validator("c_move_ae_title")
    @classmethod
    def _validate_c_move_ae(cls, v: str) -> str:
        return _validate_ae_title(v)


class StudyDetails(BaseModel):
    """Study metadata returned to the client.

    Each field is best-effort: if the PACS does not provide a value, an
    empty string (or empty list for ``ModalitiesInStudy``) is returned.
    """

    PatientName: str = ""
    PatientID: str = ""
    DateOfBirth: str = ""
    StudyInstanceUID: str = ""
    StudyDescription: str = ""
    ModalitiesInStudy: list[str] = Field(default_factory=list)
    StudyDate: str = ""
    StudyTime: str = ""
    AccessionNumber: str = ""
    ReferringPhysicianName: str = ""
    PerformingPhysicianName: str = ""
    InstitutionName: str = ""


class QueryResponse(BaseModel):
    """Response payload for /q (C-FIND only)."""

    operation: str = "C-FIND"
    status: str = "ok"
    patient_id: str
    study_details: list[StudyDetails]


class MoveResponse(BaseModel):
    """Response payload for /qr (C-FIND + C-MOVE)."""

    operation: str = "C-MOVE"
    status: str
    message: str
    success_count: int
    warning_count: int
    unconfirmed_count: int
    total_count: int
    patient_id: str
    study_details: list[StudyDetails]


class WarningResponse(BaseModel):
    """404 / empty-result response."""

    operation: str
    status: str = "warning"
    message: str
    patient_id: str


class ErrorResponse(BaseModel):
    """Generic structured error response.

    Internal exception details are NEVER included; clients may use
    ``correlation_id`` when reporting issues so operators can look up
    the underlying server-side log entry.
    """

    operation: str
    status: str = "error"
    message: str
    correlation_id: str | None = None


class HealthResponse(BaseModel):
    status: str = "ok"
    message: str = "Service is healthy"


class VersionResponse(BaseModel):
    version: str
