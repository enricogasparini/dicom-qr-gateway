"""Orchestration for Query and Query+Retrieve workflows.

This module glues together :mod:`services.dicom_client` and
:mod:`services.study_mapper` and encodes the filtering rules
(``max_years_old``, ``max_results``). HTTP concerns live one layer up,
in :mod:`api.endpoints`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from api.schemas import StudyDetails
from services import dicom_client
from services.study_mapper import dataset_to_study_details

logger = logging.getLogger(__name__)


@dataclass
class QueryOutcome:
    """Result of a C-FIND (query-only) operation."""

    studies: list[StudyDetails]
    study_instance_uids: list[str]


@dataclass
class MoveOutcome:
    """Result of a C-FIND + C-MOVE operation."""

    success_count: int
    total_count: int
    studies: list[StudyDetails]
    study_instance_uids: list[str]

    @property
    def all_succeeded(self) -> bool:
        return self.total_count > 0 and self.success_count == self.total_count


def _years_before(today: date, years: int) -> date:
    """Return the date ``years`` calendar years before ``today``.

    Handles Feb 29 by falling back to Feb 28 in non-leap target years.
    """
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        # today is Feb 29 and target year is not a leap year.
        return today.replace(year=today.year - years, day=28)


def _parse_study_date(value: str) -> date | None:
    """Parse a DICOM ``StudyDate`` (YYYYMMDD). Returns ``None`` if invalid."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        return None


def filter_and_sort_studies(
    datasets: list[Any],
    *,
    max_years_old: int | None = None,
    max_results: int | None = None,
    today: date | None = None,
) -> list[Any]:
    """Filter by age and sort by StudyDate descending, applying ``max_results``.

    ``today`` is injectable for deterministic testing. Datasets without
    a valid ``StudyDate`` are kept only when ``max_years_old`` is not
    set, and sort last when ``max_results`` is applied.
    """
    today = today or date.today()
    cutoff = _years_before(today, max_years_old) if max_years_old is not None else None

    filtered: list[tuple[date | None, Any]] = []
    for ds in datasets:
        if ds is None or not getattr(ds, "StudyInstanceUID", None):
            continue
        study_date = _parse_study_date(getattr(ds, "StudyDate", "") or "")
        if cutoff is not None and (study_date is None or study_date < cutoff):
            continue
        filtered.append((study_date, ds))

    # Sort: dated studies first (most recent first), undated studies last.
    dated = sorted(
        ((d, ds) for d, ds in filtered if d is not None),
        key=lambda t: t[0],
        reverse=True,
    )
    undated = [ds for d, ds in filtered if d is None]
    sorted_datasets = [ds for _, ds in dated] + undated

    if max_results is not None:
        sorted_datasets = sorted_datasets[:max_results]
    return sorted_datasets


def _datasets_to_details(datasets: list[Any]) -> list[StudyDetails]:
    return [dataset_to_study_details(ds) for ds in datasets]


def query_studies(
    *,
    pacs_ip: str,
    pacs_port: int,
    pacs_ae_title: str,
    c_find_ae_title: str,
    patient_id: str,
    modalities: list[str] | None,
    max_years_old: int | None,
    max_results: int | None,
) -> QueryOutcome:
    """Perform C-FIND and apply client-side filtering."""
    datasets = dicom_client.c_find_studies(
        pacs_ip=pacs_ip,
        pacs_port=pacs_port,
        pacs_ae_title=pacs_ae_title,
        scu_ae_title=c_find_ae_title,
        patient_id=patient_id,
        modalities=modalities,
    )
    filtered = filter_and_sort_studies(
        datasets, max_years_old=max_years_old, max_results=max_results
    )
    uids = [str(getattr(ds, "StudyInstanceUID", "")) for ds in filtered]
    uids = [u for u in uids if u]
    return QueryOutcome(studies=_datasets_to_details(filtered), study_instance_uids=uids)


def query_and_retrieve(
    *,
    pacs_ip: str,
    pacs_port: int,
    pacs_ae_title: str,
    c_find_ae_title: str,
    c_move_ae_title: str,
    patient_id: str,
    modalities: list[str] | None,
    max_years_old: int | None,
    max_results: int | None,
) -> MoveOutcome:
    """Perform C-FIND + client-side filtering + C-MOVE for each match."""
    query = query_studies(
        pacs_ip=pacs_ip,
        pacs_port=pacs_port,
        pacs_ae_title=pacs_ae_title,
        c_find_ae_title=c_find_ae_title,
        patient_id=patient_id,
        modalities=modalities,
        max_years_old=max_years_old,
        max_results=max_results,
    )
    if not query.study_instance_uids:
        return MoveOutcome(
            success_count=0,
            total_count=0,
            studies=query.studies,
            study_instance_uids=[],
        )

    move = dicom_client.c_move_studies(
        pacs_ip=pacs_ip,
        pacs_port=pacs_port,
        pacs_ae_title=pacs_ae_title,
        scu_ae_title=c_find_ae_title,
        move_destination_ae=c_move_ae_title,
        patient_id=patient_id,
        study_instance_uids=query.study_instance_uids,
    )
    return MoveOutcome(
        success_count=move.success_count,
        total_count=move.total_count,
        studies=query.studies,
        study_instance_uids=query.study_instance_uids,
    )
