"""HTTP-level tests for api.endpoints via FastAPI TestClient."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services import qr_service
from services.dicom_client import DicomOperationError


def _mock_query_outcome(studies, uids):
    from api.schemas import StudyDetails
    from services.qr_service import QueryOutcome

    details = studies if studies else [StudyDetails(StudyInstanceUID=u) for u in uids]
    return QueryOutcome(studies=details)


def _mock_move_outcome(success, total, uids):
    from api.schemas import StudyDetails
    from services.qr_service import MoveOutcome

    return MoveOutcome(
        success_count=success,
        total_count=total,
        studies=[StudyDetails(StudyInstanceUID=u) for u in uids],
    )


class TestHealthAndVersion:
    def test_health(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"

    def test_version(self, client):
        r = client.get("/version")
        assert r.status_code == 200
        assert "version" in r.json()

    def test_openapi_available(self, client):
        r = client.get("/openapi.json")
        assert r.status_code == 200
        assert r.json()["info"]["title"] == "DICOM Query/Retrieve Gateway"

    def test_docs_available(self, client):
        r = client.get("/docs")
        assert r.status_code == 200


class TestQueryEndpoint:
    def test_success(self, client, q_payload):
        outcome = _mock_query_outcome(None, ["u1", "u2"])
        with patch.object(qr_service, "query_studies", return_value=outcome):
            r = client.post("/q", json=q_payload)
        assert r.status_code == 200
        body = r.json()
        assert body["operation"] == "C-FIND"
        assert body["status"] == "ok"
        assert body["patient_id"] == q_payload["patient_id"]
        assert len(body["study_details"]) == 2

    def test_no_results_returns_404(self, client, q_payload):
        outcome = _mock_query_outcome(None, [])
        with patch.object(qr_service, "query_studies", return_value=outcome):
            r = client.post("/q", json=q_payload)
        assert r.status_code == 404
        body = r.json()
        assert body["status"] == "warning"
        assert body["operation"] == "C-FIND"

    def test_dicom_error_returns_502(self, client, q_payload):
        with patch.object(
            qr_service,
            "query_studies",
            side_effect=DicomOperationError("C-FIND", "association rejected by PACS"),
        ):
            r = client.post("/q", json=q_payload)
        assert r.status_code == 502
        body = r.json()
        assert body["status"] == "error"
        assert body["operation"] == "C-FIND"
        assert body["message"] == "association rejected by PACS"
        assert body["correlation_id"]

    def test_validation_error_returns_400(self, client, q_payload):
        q_payload["pacs_ip"] = "not an ip!"
        r = client.post("/q", json=q_payload)
        assert r.status_code == 400
        assert r.json()["status"] == "error"

    def test_unexpected_exception_returns_500(self, client, q_payload):
        with patch.object(qr_service, "query_studies", side_effect=RuntimeError("boom")):
            r = client.post("/q", json=q_payload)
        assert r.status_code == 500
        body = r.json()
        assert body["message"] == "Internal server error"
        # Never leak exception text
        assert "boom" not in body["message"]


class TestQueryRetrieveEndpoint:
    def test_full_success(self, client, qr_payload):
        with patch.object(
            qr_service,
            "query_and_retrieve",
            return_value=_mock_move_outcome(2, 2, ["u1", "u2"]),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 200
        body = r.json()
        assert body["operation"] == "C-MOVE"
        assert body["status"] == "ok"
        assert body["success_count"] == 2
        assert body["total_count"] == 2

    def test_partial_success_returns_207(self, client, qr_payload):
        with patch.object(
            qr_service,
            "query_and_retrieve",
            return_value=_mock_move_outcome(1, 2, ["u1", "u2"]),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 207
        body = r.json()
        assert body["status"] == "partial"
        assert body["success_count"] == 1
        assert body["total_count"] == 2

    @pytest.mark.parametrize("total", [1, 2])
    def test_every_study_failed_returns_502(self, client, qr_payload, total):
        with patch.object(
            qr_service,
            "query_and_retrieve",
            return_value=_mock_move_outcome(0, total, [f"u{n}" for n in range(total)]),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 502
        body = r.json()
        assert body["operation"] == "C-MOVE"
        assert body["status"] == "error"
        assert body["message"] == f"no study was fully retrieved (0 of {total})"
        assert body["correlation_id"] == r.headers["X-Correlation-ID"]

    def test_no_results_returns_404(self, client, qr_payload):
        with patch.object(
            qr_service,
            "query_and_retrieve",
            return_value=_mock_move_outcome(0, 0, []),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 404

    def test_dicom_error_returns_502(self, client, qr_payload):
        with patch.object(
            qr_service,
            "query_and_retrieve",
            side_effect=DicomOperationError("C-MOVE", "network error connecting to PACS"),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 502
        body = r.json()
        assert body["operation"] == "C-MOVE"
        assert body["correlation_id"]

    def test_unexpected_exception_returns_500(self, client, qr_payload):
        with patch.object(qr_service, "query_and_retrieve", side_effect=RuntimeError("oops")):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 500
        assert "oops" not in r.json()["message"]


class TestPayloadValidation:
    @pytest.mark.parametrize("missing", ["pacs_ip", "pacs_port", "patient_id"])
    def test_missing_required_field(self, client, q_payload, missing):
        del q_payload[missing]
        r = client.post("/q", json=q_payload)
        assert r.status_code == 400

    def test_extra_field_rejected(self, client, q_payload):
        q_payload["unknown"] = "x"
        r = client.post("/q", json=q_payload)
        assert r.status_code == 400

    def test_not_json(self, client):
        r = client.post("/q", content="not json", headers={"Content-Type": "application/json"})
        assert r.status_code in (400, 422)


def test_not_found_returns_json(client):
    r = client.get("/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
