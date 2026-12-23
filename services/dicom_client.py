"""Thin, typed wrapper around pynetdicom for C-FIND and C-MOVE.

The wrapper exposes two operations — :func:`c_find_studies` and
:func:`c_move_studies` — and returns simple dataclass results. All
network and protocol-level exceptions are caught here and translated
into a :class:`DicomOperationError`; callers never see raw pynetdicom
exceptions.

Timeouts are applied per-association via pynetdicom's native
``acse_timeout``, ``dimse_timeout`` and ``network_timeout`` knobs — we
never touch the process-wide socket default.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import (  # type: ignore[attr-defined]
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove,
)

import config

logger = logging.getLogger(__name__)

_STATUS_SUCCESS = 0x0000
# Both mean "here is a match". With 0xFF01 the PACS also warns that it did not
# support one or more optional keys (DICOM PS3.4, C-FIND response status values).
_STATUS_PENDING_UNSUPPORTED_KEY = 0xFF01
_STATUSES_PENDING = frozenset({0xFF00, _STATUS_PENDING_UNSUPPORTED_KEY})
# C-MOVE only: some sub-operations gave a warning, or some but not all failed.
_STATUS_MOVE_WARNING = 0xB000

# Query fields we request from the PACS on every C-FIND.
_FIND_RETURN_FIELDS = (
    "PatientName",
    "PatientBirthDate",
    "StudyDescription",
    "StudyDate",
    "StudyTime",
    "AccessionNumber",
    "ReferringPhysicianName",
    "PerformingPhysicianName",
    "InstitutionName",
)


class DicomOperationError(Exception):
    """Raised when a DICOM C-FIND/C-MOVE operation fails.

    ``operation`` is the logical DICOM op ("C-FIND" or "C-MOVE").
    ``reason`` is a short, safe, human-readable explanation suitable
    for returning to API clients.
    """

    def __init__(self, operation: str, reason: str) -> None:
        super().__init__(f"{operation}: {reason}")
        self.operation = operation
        self.reason = reason


@dataclass
class MoveResult:
    """Aggregate result of a C-MOVE operation.

    ``success_count`` counts studies that ended in Success. ``warning_count``
    counts those stored in full, but with warnings.
    """

    success_count: int
    total_count: int
    warning_count: int = 0


def _study_query(patient_id: str) -> Dataset:
    q = Dataset()
    q.QueryRetrieveLevel = "STUDY"
    q.PatientID = patient_id
    return q


def _build_find_query(patient_id: str, modalities: list[str] | None) -> Dataset:
    """Build a single STUDY-level C-FIND query dataset.

    ``modalities`` is passed as a multi-valued ``ModalitiesInStudy``
    matching key; the PACS does the filtering server-side. ``None``
    means "all modalities" (empty matching key).
    """
    q = _study_query(patient_id)
    q.ModalitiesInStudy = list(modalities) if modalities else ""
    q.StudyInstanceUID = ""
    for field_name in _FIND_RETURN_FIELDS:
        setattr(q, field_name, "")
    return q


def _has_requested_modality(dataset: Dataset, modalities: list[str]) -> bool:
    """Apply the caller's modality filter to a match the PACS may not have filtered.

    Raises :class:`DicomOperationError` if the match names no modality,
    because the filter then cannot be honoured.
    """
    value = getattr(dataset, "ModalitiesInStudy", None)
    values = [value] if isinstance(value, str) else value or []
    # Requested codes are already trimmed and upper-case.
    returned = {str(v).strip().upper() for v in values} - {""}
    if not returned:
        logger.warning("C-FIND: match has no ModalitiesInStudy, so modalities cannot be filtered")
        raise DicomOperationError(
            "C-FIND", "PACS cannot filter by modality and returned a study without one"
        )
    return not returned.isdisjoint(modalities)


def _configure_ae(ae: AE) -> None:
    ae.acse_timeout = config.ACSE_TIMEOUT
    ae.dimse_timeout = config.DIMSE_TIMEOUT
    ae.network_timeout = config.NETWORK_TIMEOUT
    ae.connection_timeout = config.CONNECTION_TIMEOUT


@contextmanager
def _association(
    ae: AE, operation: str, pacs_ip: str, pacs_port: int, pacs_ae_title: str
) -> Iterator[Any]:
    """Open a DICOM association and guarantee it is released.

    Raises :class:`DicomOperationError` with a safe reason on network
    failure or if the PACS rejects the association. Release errors are
    logged and swallowed (non-fatal cleanup).
    """
    try:
        assoc = ae.associate(pacs_ip, pacs_port, ae_title=pacs_ae_title)
    except (OSError, ConnectionError, TimeoutError) as exc:
        logger.warning(
            "Network error connecting to PACS %s:%s for %s: %s",
            pacs_ip,
            pacs_port,
            operation,
            exc,
        )
        raise DicomOperationError(operation, "network error connecting to PACS") from exc

    if not assoc.is_established:
        logger.warning("Association rejected by %s:%s for %s", pacs_ip, pacs_port, operation)
        raise DicomOperationError(operation, "association rejected by PACS")

    try:
        yield assoc
    finally:
        try:
            assoc.release()
        except Exception as exc:  # release failure is non-fatal, just log
            logger.warning("Failed to release DICOM association cleanly: %s", exc)


def c_find_studies(
    *,
    pacs_ip: str,
    pacs_port: int,
    pacs_ae_title: str,
    scu_ae_title: str,
    patient_id: str,
    modalities: list[str] | None = None,
) -> list[Dataset]:
    """Run a STUDY-level C-FIND against a PACS.

    Returns a list of ``Dataset`` objects (one per matching study). May
    raise :class:`DicomOperationError` on protocol or network failure.
    """
    ae = AE(ae_title=scu_ae_title)
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    _configure_ae(ae)

    query = _build_find_query(patient_id, modalities)
    logger.info(
        "C-FIND patient_id=%s pacs=%s:%s modalities=%s",
        patient_id,
        pacs_ip,
        pacs_port,
        modalities,
    )

    results: list[Dataset] = []
    with _association(ae, "C-FIND", pacs_ip, pacs_port, pacs_ae_title) as assoc:
        for status, dataset in assoc.send_c_find(query, StudyRootQueryRetrieveInformationModelFind):
            if status is None:
                logger.warning("C-FIND: no status returned (timeout or abort)")
                raise DicomOperationError("C-FIND", "no status returned from PACS")
            code = int(getattr(status, "Status", -1))
            if code == _STATUS_SUCCESS:
                continue
            if code in _STATUSES_PENDING:
                if dataset is None:
                    continue
                # Modalities is the only optional key that a caller can filter on.
                if (
                    code == _STATUS_PENDING_UNSUPPORTED_KEY
                    and modalities
                    and not _has_requested_modality(dataset, modalities)
                ):
                    logger.info("C-FIND: dropped a match outside the requested modalities")
                    continue
                results.append(dataset)
                continue
            logger.warning("C-FIND unexpected status: 0x%04x", code)
            raise DicomOperationError("C-FIND", f"PACS returned status 0x{code:04x}")

    return results


def c_move_studies(
    *,
    pacs_ip: str,
    pacs_port: int,
    pacs_ae_title: str,
    scu_ae_title: str,
    move_destination_ae: str,
    patient_id: str,
    study_instance_uids: list[str],
) -> MoveResult:
    """Run STUDY-level C-MOVE for each UID to the given destination AE.

    Returns a :class:`MoveResult` with aggregate counts. Per-study
    errors are logged and counted as failures (in neither
    ``success_count`` nor ``warning_count``) but do not raise. Association-level failures raise
    :class:`DicomOperationError`.
    """
    if not study_instance_uids:
        return MoveResult(success_count=0, total_count=0)

    ae = AE(ae_title=scu_ae_title)
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelMove)
    _configure_ae(ae)

    logger.info(
        "C-MOVE patient_id=%s pacs=%s:%s destination=%s n_studies=%d",
        patient_id,
        pacs_ip,
        pacs_port,
        move_destination_ae,
        len(study_instance_uids),
    )

    success = 0
    warning = 0
    with _association(ae, "C-MOVE", pacs_ip, pacs_port, pacs_ae_title) as assoc:
        for uid in study_instance_uids:
            query = _study_query(patient_id)
            query.StudyInstanceUID = uid
            study_ok = False
            study_warned = False
            try:
                for status, _ in assoc.send_c_move(
                    query, move_destination_ae, StudyRootQueryRetrieveInformationModelMove
                ):
                    if status is None:
                        continue
                    code = int(getattr(status, "Status", -1))
                    if code == _STATUS_SUCCESS:
                        study_ok = True
                    elif code == _STATUS_MOVE_WARNING:
                        # Stored in full only if the PACS says that nothing failed.
                        study_warned = getattr(status, "NumberOfFailedSuboperations", None) == 0
            except Exception as exc:  # per-study isolation: don't abort the batch
                logger.warning("C-MOVE failed for UID %s: %s", uid, exc)
                continue
            if study_ok:
                success += 1
            elif study_warned:
                warning += 1
                logger.warning("C-MOVE stored with warnings for UID %s", uid)
            else:
                logger.warning("C-MOVE unsuccessful for UID %s", uid)

    return MoveResult(
        success_count=success, total_count=len(study_instance_uids), warning_count=warning
    )
