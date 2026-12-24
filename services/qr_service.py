"""Orchestration for Query and Query+Retrieve workflows.

Consumes :class:`api.schemas.QueryRequest` directly, calls
:mod:`services.dicom_client`, and encodes the client-side filtering
rules (``max_years_old``, ``max_results``). HTTP concerns live one
layer up, in :mod:`api.endpoints`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from api.schemas import QueryRequest, RetrieveRequest, StudyDetails
from services import dicom_client
from services.study_mapper import dataset_to_study_details

logger = logging.getLogger(__name__)

_STUDY_TIME_RE = re.compile(r"\d{2}(\d{2}(\d{2}(\.\d{1,6})?)?)?")


@dataclass
class QueryOutcome:
    """Result of a C-FIND (query-only) operation."""

    studies: list[StudyDetails]

    @property
    def study_instance_uids(self) -> list[str]:
        return [s.StudyInstanceUID for s in self.studies]


@dataclass
class MoveOutcome:
    """Result of a C-FIND + C-MOVE operation."""

    success_count: int
    total_count: int
    studies: list[StudyDetails]
    warning_count: int = 0
    unconfirmed_count: int = 0

    @property
    def all_succeeded(self) -> bool:
        return self.total_count > 0 and self.success_count == self.total_count

    @property
    def stored_count(self) -> int:
        """Studies stored in full, with or without warnings."""
        return self.success_count + self.warning_count


def _years_before(today: date, years: int) -> date:
    """Return the date ``years`` calendar years before ``today``.

    Handles Feb 29 by falling back to Feb 28 in non-leap target years.
    """
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def _parse_study_date(value: str) -> date | None:
    """Parse a DICOM ``StudyDate`` (YYYYMMDD). Returns ``None`` if invalid."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        return None


def _study_time_key(value: Any) -> str:
    """Return a DICOM ``StudyTime`` (HH[MM[SS[.F]]]) that sorts as text.

    An absent or invalid time gives an empty string, which sorts first.
    """
    text = str(value or "").strip().replace(":", "")
    return text if _STUDY_TIME_RE.fullmatch(text) else ""


def filter_and_sort_studies(
    datasets: list[Any],
    *,
    max_years_old: int | None = None,
    max_results: int | None = None,
    today: date | None = None,
) -> list[Any]:
    """Filter by age, sort with the newest first and apply ``max_results``.

    ``today`` is injectable for deterministic testing. Datasets without
    a valid ``StudyDate`` are kept only when ``max_years_old`` is not
    set, and sort last when ``max_results`` is applied. A study without a
    valid ``StudyTime`` sorts after the timed studies of the same day.
    """
    today = today or date.today()
    cutoff = _years_before(today, max_years_old) if max_years_old is not None else None

    filtered: list[tuple[date | None, Any]] = []
    for ds in datasets:
        study_date = _parse_study_date(getattr(ds, "StudyDate", "") or "")
        if cutoff is not None and (study_date is None or study_date < cutoff):
            continue
        filtered.append((study_date, ds))

    dated = sorted(
        ((d, ds) for d, ds in filtered if d is not None),
        key=lambda t: (t[0], _study_time_key(getattr(t[1], "StudyTime", ""))),
        reverse=True,
    )
    undated = [ds for d, ds in filtered if d is None]
    sorted_datasets = [ds for _, ds in dated] + undated

    if max_results is not None:
        sorted_datasets = sorted_datasets[:max_results]
    return sorted_datasets


def query_studies(request: QueryRequest) -> QueryOutcome:
    """Perform C-FIND and apply client-side filtering."""
    datasets = dicom_client.c_find_studies(
        pacs_ip=request.pacs_ip,
        pacs_port=request.pacs_port,
        pacs_ae_title=request.pacs_ae_title,
        scu_ae_title=request.c_find_ae_title,
        patient_id=request.patient_id,
        modalities=request.modalities,
    )
    filtered = filter_and_sort_studies(
        datasets, max_years_old=request.max_years_old, max_results=request.max_results
    )
    return QueryOutcome(studies=[dataset_to_study_details(ds) for ds in filtered])


def query_and_retrieve(request: RetrieveRequest) -> MoveOutcome:
    """Perform C-FIND + client-side filtering + C-MOVE for each match."""
    query = query_studies(request)
    uids = query.study_instance_uids
    if not uids:
        return MoveOutcome(success_count=0, total_count=0, studies=query.studies)

    move = dicom_client.c_move_studies(
        pacs_ip=request.pacs_ip,
        pacs_port=request.pacs_port,
        pacs_ae_title=request.pacs_ae_title,
        scu_ae_title=request.c_find_ae_title,
        move_destination_ae=request.c_move_ae_title,
        patient_id=request.patient_id,
        study_instance_uids=uids,
    )
    return MoveOutcome(
        success_count=move.success_count,
        total_count=move.total_count,
        studies=query.studies,
        warning_count=move.warning_count,
        unconfirmed_count=move.unconfirmed_count,
    )
