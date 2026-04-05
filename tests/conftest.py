"""Shared pytest fixtures and stub helpers."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydicom.dataset import Dataset

from api.schemas import QueryRequest
from app import create_app


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def make_dataset(
    *,
    StudyInstanceUID: str = "1.2.3",
    StudyDate: str = "20240101",
    PatientName: str = "DOE^JOHN",
    PatientID: str = "12345",
    PatientBirthDate: str = "19700101",
    StudyDescription: str = "CT ABDOMEN",
    ModalitiesInStudy: Any = "CT",
    StudyTime: str = "120000",
    AccessionNumber: str = "ACC-1",
    ReferringPhysicianName: str = "REF^MD",
    PerformingPhysicianName: str = "PERF^MD",
    InstitutionName: str = "Hospital",
) -> Dataset:
    ds = Dataset()
    ds.StudyInstanceUID = StudyInstanceUID
    ds.StudyDate = StudyDate
    ds.PatientName = PatientName
    ds.PatientID = PatientID
    ds.PatientBirthDate = PatientBirthDate
    ds.StudyDescription = StudyDescription
    ds.ModalitiesInStudy = ModalitiesInStudy
    ds.StudyTime = StudyTime
    ds.AccessionNumber = AccessionNumber
    ds.ReferringPhysicianName = ReferringPhysicianName
    ds.PerformingPhysicianName = PerformingPhysicianName
    ds.InstitutionName = InstitutionName
    return ds


@pytest.fixture
def valid_payload() -> dict[str, Any]:
    return {
        "pacs_ip": "192.168.1.100",
        "pacs_port": 4242,
        "pacs_ae_title": "PACS",
        "c_find_ae_title": "FIND-SCU",
        "c_move_ae_title": "MOVE-SCU",
        "patient_id": "12345678",
        "modalities": ["CT", "MR"],
        "max_years_old": 5,
        "max_results": 10,
    }


def make_request(**overrides: Any) -> QueryRequest:
    """Helper to build a QueryRequest for tests with sensible defaults."""
    data: dict[str, Any] = {
        "pacs_ip": "10.0.0.1",
        "pacs_port": 104,
        "pacs_ae_title": "P",
        "c_find_ae_title": "F",
        "c_move_ae_title": "M",
        "patient_id": "P1",
    }
    data.update(overrides)
    return QueryRequest(**data)
