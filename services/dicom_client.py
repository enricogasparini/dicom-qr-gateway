"""Thin, typed wrapper around pynetdicom for C-FIND and C-MOVE.

The wrapper exposes two operations — :func:`c_find_studies` and
:func:`c_move_studies` — and returns simple dataclass results. All
network and protocol-level exceptions are caught here and translated
into a :class:`DicomOperationError`; callers never see raw pynetdicom
exceptions.

Timeouts are applied per-association via pynetdicom's native
``acse_timeout``, ``dimse_timeout`` and ``network_timeout`` knobs — we
never touch the process-wide socket default. Those do not cover a PACS that
stops part way through a message, so :mod:`services.limited_socket` does.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydicom import config as pydicom_config
from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom.pdu import A_ABORT_RQ
from pynetdicom.sop_class import (  # type: ignore[attr-defined]
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove,
)

import config
from services.limited_socket import limit_transfers

logger = logging.getLogger(__name__)

# By default pydicom replaces a character that it cannot encode with "?", which is
# a DICOM wildcard. Refuse to send the text instead. This covers every field.
pydicom_config.settings.writing_validation_mode = pydicom_config.RAISE

_STATUS_SUCCESS = 0x0000
# Both mean "here is a match". With 0xFF01 the PACS also warns that it did not
# support one or more optional keys (DICOM PS3.4, C-FIND response status values).
_STATUSES_PENDING = frozenset({0xFF00, 0xFF01})
# C-MOVE only: some sub-operations gave a warning, or some but not all failed.
_STATUS_MOVE_WARNING = 0xB000

# After this many studies in a row that end the association, the PACS is not working. Each one
# can cost a whole DIMSE_TIMEOUT, so the gateway stops asking.
_MAX_BROKEN_IN_A_ROW = 3

# Query fields we request from the PACS on every C-FIND.
_FIND_RETURN_FIELDS = (
    "IssuerOfPatientID",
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

    ``success_count`` counts studies that ended in Success, with at least one
    image sent and none failed. ``warning_count`` counts those stored in full,
    but with warnings. ``unconfirmed_count`` counts those for which the PACS
    reported no failure, but not how many images it sent.
    """

    success_count: int
    total_count: int
    warning_count: int = 0
    unconfirmed_count: int = 0


class _MoveOutcome(Enum):
    STORED = "stored"
    WARNED = "stored with warnings"
    UNCONFIRMED = "unconfirmed, because the PACS did not say how many images it sent"
    FAILED = "unsuccessful"


def _study_query(patient_id: str) -> Dataset:
    q = Dataset()
    q.QueryRetrieveLevel = "STUDY"
    q.PatientID = patient_id
    return q


def _build_find_query(patient_id: str, modalities: list[str] | None) -> Dataset:
    """Build a single STUDY-level C-FIND query dataset.

    ``modalities`` is passed as a multi-valued ``ModalitiesInStudy``
    matching key, and the caller checks what comes back. ``None``
    means "all modalities" (empty matching key).
    """
    q = _study_query(patient_id)
    q.ModalitiesInStudy = list(modalities) if modalities else ""
    q.StudyInstanceUID = ""
    for field_name in _FIND_RETURN_FIELDS:
        setattr(q, field_name, "")
    return q


def _check_match(dataset: Dataset | None, patient_id: str) -> Dataset:
    """Return a match, once it proves to be a study for the requested patient.

    The patient ID must be the same in every character, including case and
    leading zeros. Only spaces at either end do not count, as in DICOM.
    Raises :class:`DicomOperationError` for any other match. The reason never
    holds the returned ID, because it can belong to another patient.
    """
    if dataset is None:
        raise DicomOperationError("C-FIND", "PACS returned a study that the gateway cannot read")
    returned_id = str(getattr(dataset, "PatientID", None) or "").strip(" ")
    if not returned_id:
        raise DicomOperationError("C-FIND", "PACS returned a study without a patient ID")
    if returned_id != patient_id.strip(" "):
        raise DicomOperationError(
            "C-FIND",
            "PACS returned a study for a different patient ID, or the same ID written another way",
        )
    if not str(getattr(dataset, "StudyInstanceUID", None) or "").strip():
        raise DicomOperationError("C-FIND", "PACS returned a study without a Study Instance UID")
    return dataset


def _has_requested_modality(dataset: Dataset, modalities: list[str]) -> bool:
    """Check a match against the caller's modality filter.

    A PACS can ignore the filter, because DICOM makes that key optional.

    Raises :class:`DicomOperationError` if the match names no modality,
    because the filter then cannot be honoured.
    """
    value = getattr(dataset, "ModalitiesInStudy", None)
    values = [value] if isinstance(value, str) else value or []
    # Requested codes are already trimmed and upper-case.
    returned = {str(v).strip().upper() for v in values} - {""}
    if not returned:
        raise DicomOperationError(
            "C-FIND", "PACS returned a study without a modality, so the filter cannot be checked"
        )
    return not returned.isdisjoint(modalities)


def _sub_operations(status: Dataset | None, name: str) -> int | None:
    count = getattr(status, f"NumberOf{name}Suboperations", None)
    return None if count is None else int(count)


def _move_outcome(responses: list[Dataset | None]) -> _MoveOutcome:
    """Judge one C-MOVE from its final response.

    An earlier response describes a retrieve that is still running, so a count
    of 0 in it proves nothing. A count above 0 does: that many images had
    already failed, or had already arrived.
    """
    final = responses[-1]
    code = getattr(final, "Status", None)
    completed = _sub_operations(final, "Completed")
    failed = _sub_operations(final, "Failed")
    warned = _sub_operations(final, "Warning")
    if any(_sub_operations(response, "Failed") for response in responses):
        return _MoveOutcome.FAILED
    if code == _STATUS_SUCCESS:
        if completed is None:
            arrived = any(_sub_operations(response, "Completed") for response in responses)
            return _MoveOutcome.STORED if arrived else _MoveOutcome.UNCONFIRMED
        return _MoveOutcome.STORED if completed > 0 else _MoveOutcome.FAILED
    # A warning can mean that some images failed, so here the PACS must say that none did.
    if code == _STATUS_MOVE_WARNING and failed == 0:
        if completed or warned:
            return _MoveOutcome.WARNED
        if completed is None and warned is None:
            return _MoveOutcome.UNCONFIRMED
    return _MoveOutcome.FAILED


def _configure_ae(ae: AE) -> None:
    ae.acse_timeout = config.ACSE_TIMEOUT
    ae.dimse_timeout = config.DIMSE_TIMEOUT
    ae.network_timeout = config.NETWORK_TIMEOUT
    ae.connection_timeout = config.CONNECTION_TIMEOUT


class _Association:
    """An open association, with what is needed to say why it failed."""

    def __init__(self) -> None:
        self.assoc: Any = None
        self._connected = False
        self._aborted_here = False
        self._messages = 0
        self._answers = 0

    def handlers(self) -> list[Any]:
        return [
            (evt.EVT_CONN_OPEN, self._on_connection),
            (evt.EVT_PDU_SENT, self._on_sent),
            (evt.EVT_DIMSE_RECV, self._on_message),
        ]

    def _on_connection(self, event: Any) -> None:
        self._connected = True

        def has_ended() -> bool:
            # After one of its own timeouts, pynetdicom cannot send an abort while a message
            # is still part way through, so note here that the gateway gave up.
            if event.assoc._kill:
                self._aborted_here = True
            return bool(event.assoc._kill)

        limit_transfers(event, config.NETWORK_TIMEOUT, self._on_timeout, has_ended)

    def _on_timeout(self) -> None:
        logger.warning(
            "NETWORK_TIMEOUT: the PACS stopped part way through a message for %g seconds",
            config.NETWORK_TIMEOUT,
        )
        self._aborted_here = True

    def _on_sent(self, event: Any) -> None:
        if isinstance(event.pdu, A_ABORT_RQ):
            self._aborted_here = True

    def _on_message(self, _event: Any) -> None:
        self._messages += 1

    def answers(self, responses: Iterable[Any]) -> Iterator[Any]:
        """Pass on the responses to one request, and count those that hold a status."""
        self._messages = self._answers = 0
        for status, dataset in responses:
            if getattr(status, "Status", None) is not None:
                self._answers += 1
            yield status, dataset

    def refusal(self, operation: str) -> str:
        """Say why the association did not open."""
        if self.assoc.is_rejected:
            return "association rejected by PACS"
        if not self._connected:
            return "could not connect to PACS"
        if self.assoc.rejected_contexts:
            return f"PACS does not support {operation} at study level"
        return self.failure()

    def failure(self) -> str:
        """Say why the association ended with no final response.

        pynetdicom reports each case with the same empty status. It sends an abort
        itself after a timeout or a response that breaks the protocol, and only the
        second of these comes with a message.
        """
        if not self._aborted_here:
            return "PACS ended the association"
        if self._messages > self._answers:
            return "PACS sent a response that the gateway cannot read"
        return "PACS did not answer in time"

    def close(self) -> None:
        """Release the association. A failure here is not fatal, so only log it."""
        try:
            self.assoc.release()
        except Exception as exc:
            logger.warning("Failed to release DICOM association cleanly: %s", exc)


def _open_association(
    ae: AE, operation: str, pacs_ip: str, pacs_port: int, pacs_ae_title: str
) -> _Association:
    """Open a DICOM association. The caller must close it.

    Raises :class:`DicomOperationError` with a safe reason if it does not open.
    """
    link = _Association()
    try:
        link.assoc = ae.associate(
            pacs_ip, pacs_port, ae_title=pacs_ae_title, evt_handlers=link.handlers()
        )
    except OSError as exc:
        logger.warning(
            "Network error connecting to PACS %s:%s for %s: %s",
            pacs_ip,
            pacs_port,
            operation,
            exc,
        )
        raise DicomOperationError(operation, "could not connect to PACS") from exc

    if not link.assoc.is_established:
        reason = link.refusal(operation)
        logger.warning(
            "No association with %s:%s for %s: %s", pacs_ip, pacs_port, operation, reason
        )
        raise DicomOperationError(operation, reason)
    return link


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
    raise :class:`DicomOperationError` on protocol or network failure, or if
    any match is not shown to be a study for ``patient_id``, or if the
    matches do not share one issuer of that ID. A study that the PACS returns
    twice appears once.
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

    results: dict[str, Dataset] = {}
    issuers: set[str] = set()
    link = _open_association(ae, "C-FIND", pacs_ip, pacs_port, pacs_ae_title)
    try:
        try:
            responses = link.assoc.send_c_find(query, StudyRootQueryRetrieveInformationModelFind)
        except ValueError as exc:
            raise DicomOperationError("C-FIND", "the query cannot be sent as DICOM text") from exc
        except RuntimeError as exc:  # the association has already ended
            raise DicomOperationError("C-FIND", link.failure()) from exc
        for status, dataset in link.answers(responses):
            code = getattr(status, "Status", None)
            if code is None:
                reason = link.failure()
                logger.warning("C-FIND: no final response: %s", reason)
                raise DicomOperationError("C-FIND", reason)
            if code == _STATUS_SUCCESS:
                continue
            if code in _STATUSES_PENDING:
                match = _check_match(dataset, patient_id)
                # An ID is unique only within its issuer. Without an issuer, a study could
                # belong to anyone with that ID, so "none" counts as an issuer of its own.
                issuers.add(str(getattr(match, "IssuerOfPatientID", None) or "").strip(" "))
                if len(issuers) > 1:
                    raise DicomOperationError(
                        "C-FIND",
                        "PACS returned studies that do not share one issuer of the patient ID",
                    )
                if modalities and not _has_requested_modality(match, modalities):
                    logger.info("C-FIND: dropped a match outside the requested modalities")
                    continue
                results.setdefault(str(match.StudyInstanceUID).strip(), match)
                continue
            logger.warning("C-FIND unexpected status: 0x%04x", code)
            raise DicomOperationError("C-FIND", f"PACS returned status 0x{code:04x}")
    finally:
        link.close()

    return list(results.values())


def _log_not_sent(uids: list[str], reason: str) -> None:
    for uid in uids:
        logger.warning("C-MOVE not sent for UID %s: %s", uid, reason)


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
    errors are logged and counted as failures (in ``total_count`` only)
    but do not raise. A study whose C-MOVE ends the association fails alone,
    and the ones after it go over a new association. No study is sent twice.

    Raises :class:`DicomOperationError` if the first association does not open.
    If a later one does not, or if three studies in a row end theirs, the studies
    that are left count as failed, because the destination can already have the
    earlier ones.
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

    outcomes: Counter[_MoveOutcome] = Counter()
    broken = 0
    link: _Association | None = _open_association(ae, "C-MOVE", pacs_ip, pacs_port, pacs_ae_title)
    try:
        for position, uid in enumerate(study_instance_uids):
            if broken == _MAX_BROKEN_IN_A_ROW:
                _log_not_sent(study_instance_uids[position:], "the retrieves before it all broke")
                break
            if link is None or not link.assoc.is_established:
                link = None
                try:
                    link = _open_association(ae, "C-MOVE", pacs_ip, pacs_port, pacs_ae_title)
                except DicomOperationError as exc:
                    _log_not_sent(study_instance_uids[position:], exc.reason)
                    break
            query = _study_query(patient_id)
            query.StudyInstanceUID = uid
            try:
                responses = [
                    status
                    for status, _ in link.answers(
                        link.assoc.send_c_move(
                            query, move_destination_ae, StudyRootQueryRetrieveInformationModelMove
                        )
                    )
                ]
            except Exception as exc:  # per-study isolation: don't abort the batch
                logger.warning("C-MOVE failed for UID %s: %s", uid, exc)
                # An answer to this study could still arrive and pass for one to the next.
                link.close()
                link = None
                broken += 1
                continue
            if not responses or getattr(responses[-1], "Status", None) is None:
                logger.warning("C-MOVE failed for UID %s: %s", uid, link.failure())
                link.close()
                link = None
                broken += 1
                continue
            broken = 0
            try:
                outcome = _move_outcome(responses)
            except Exception as exc:  # a count that is not a number
                logger.warning("C-MOVE failed for UID %s: %s", uid, exc)
                continue
            outcomes[outcome] += 1
            if outcome is not _MoveOutcome.STORED:
                logger.warning("C-MOVE %s for UID %s", outcome.value, uid)
    finally:
        if link is not None:
            link.close()

    return MoveResult(
        success_count=outcomes[_MoveOutcome.STORED],
        total_count=len(study_instance_uids),
        warning_count=outcomes[_MoveOutcome.WARNED],
        unconfirmed_count=outcomes[_MoveOutcome.UNCONFIRMED],
    )
