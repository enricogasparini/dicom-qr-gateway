"""Tests for services.study_mapper."""

from __future__ import annotations

from pydicom.dataset import Dataset

from services.study_mapper import _as_str, _as_str_list, dataset_to_study_details


def test_as_str_handles_none():
    assert _as_str(None) == ""
    assert _as_str(42) == "42"


def test_as_str_list_handles_none():
    assert _as_str_list(None) == []


def test_maps_all_fields():
    ds = Dataset()
    ds.PatientName = "DOE^JANE"
    ds.PatientID = "P1"
    ds.PatientBirthDate = "19800101"
    ds.StudyInstanceUID = "1.2.3"
    ds.StudyDescription = "MR BRAIN"
    ds.ModalitiesInStudy = ["MR", "CT"]
    ds.StudyDate = "20240102"
    ds.StudyTime = "100000"
    ds.AccessionNumber = "A1"
    ds.ReferringPhysicianName = "REF^MD"
    ds.PerformingPhysicianName = "PERF^MD"
    ds.InstitutionName = "Hosp"

    out = dataset_to_study_details(ds)
    assert out.PatientName == "DOE^JANE"
    assert out.PatientID == "P1"
    assert out.DateOfBirth == "19800101"
    assert out.StudyInstanceUID == "1.2.3"
    assert out.StudyDescription == "MR BRAIN"
    assert out.ModalitiesInStudy == ["MR", "CT"]
    assert out.StudyDate == "20240102"
    assert out.StudyTime == "100000"
    assert out.AccessionNumber == "A1"
    assert out.ReferringPhysicianName == "REF^MD"
    assert out.PerformingPhysicianName == "PERF^MD"
    assert out.InstitutionName == "Hosp"


def test_missing_fields_become_empty():
    ds = Dataset()
    ds.StudyInstanceUID = "uid"
    out = dataset_to_study_details(ds)
    assert out.PatientName == ""
    assert out.ModalitiesInStudy == []
    assert out.StudyDate == ""


def test_modalities_string_becomes_single_item_list():
    ds = Dataset()
    ds.ModalitiesInStudy = "CT"
    out = dataset_to_study_details(ds)
    assert out.ModalitiesInStudy == ["CT"]


def test_modalities_empty_string_becomes_empty_list():
    ds = Dataset()
    ds.ModalitiesInStudy = ""
    out = dataset_to_study_details(ds)
    assert out.ModalitiesInStudy == []


def test_non_iterable_modality_becomes_single_item_list():
    class Obj:
        def __str__(self) -> str:
            return "XR"

    ds = Dataset()
    ds.ModalitiesInStudy = Obj()
    out = dataset_to_study_details(ds)
    assert out.ModalitiesInStudy == ["XR"]
