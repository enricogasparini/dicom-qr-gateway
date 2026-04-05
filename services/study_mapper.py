"""Conversion helpers from pydicom ``Dataset`` objects to API DTOs."""

from __future__ import annotations

from typing import Any

from api.schemas import StudyDetails


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _as_str_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [value]
    try:
        return [str(item) for item in value]
    except TypeError:
        return [str(value)]


def dataset_to_study_details(ds: Any) -> StudyDetails:
    """Map a pydicom ``Dataset`` to a :class:`StudyDetails` DTO.

    Every field is safely extracted via ``getattr``; missing values
    become empty strings (or empty list for ``ModalitiesInStudy``). This
    function never raises.
    """
    return StudyDetails(
        PatientName=_as_str(getattr(ds, "PatientName", "")),
        PatientID=_as_str(getattr(ds, "PatientID", "")),
        DateOfBirth=_as_str(getattr(ds, "PatientBirthDate", "")),
        StudyInstanceUID=_as_str(getattr(ds, "StudyInstanceUID", "")),
        StudyDescription=_as_str(getattr(ds, "StudyDescription", "")),
        ModalitiesInStudy=_as_str_list(getattr(ds, "ModalitiesInStudy", None)),
        StudyDate=_as_str(getattr(ds, "StudyDate", "")),
        StudyTime=_as_str(getattr(ds, "StudyTime", "")),
        AccessionNumber=_as_str(getattr(ds, "AccessionNumber", "")),
        ReferringPhysicianName=_as_str(getattr(ds, "ReferringPhysicianName", "")),
        PerformingPhysicianName=_as_str(getattr(ds, "PerformingPhysicianName", "")),
        InstitutionName=_as_str(getattr(ds, "InstitutionName", "")),
    )
