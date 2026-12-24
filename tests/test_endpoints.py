"""HTTP-level tests for api.endpoints via FastAPI TestClient."""

from __future__ import annotations

import json
import logging
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydicom.dataset import Dataset

from services import dicom_client, qr_service
from services.dicom_client import DicomOperationError


def _mock_query_outcome(studies, uids):
    from api.schemas import StudyDetails
    from services.qr_service import QueryOutcome

    details = studies if studies else [StudyDetails(StudyInstanceUID=u) for u in uids]
    return QueryOutcome(studies=details)


def _mock_move_outcome(success, total, uids, warning=0, unconfirmed=0):
    from api.schemas import StudyDetails
    from services.qr_service import MoveOutcome

    return MoveOutcome(
        success_count=success,
        total_count=total,
        studies=[StudyDetails(StudyInstanceUID=u) for u in uids],
        warning_count=warning,
        unconfirmed_count=unconfirmed,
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

    @pytest.mark.parametrize(
        ("success", "warning", "unconfirmed", "total", "message"),
        [
            (0, 1, 0, 1, "Operation completed with warnings"),
            (1, 1, 0, 2, "Operation completed with warnings"),
            (0, 1, 0, 2, "Operation completed with errors"),
            (0, 0, 1, 1, "Operation completed, but not every study is confirmed as stored"),
            (1, 1, 1, 3, "Operation completed, but not every study is confirmed as stored"),
            (0, 0, 1, 2, "Operation completed with errors"),
        ],
    )
    def test_study_stored_with_warnings_or_unconfirmed_returns_207(
        self, client, qr_payload, success, warning, unconfirmed, total, message
    ):
        uids = [f"u{n}" for n in range(total)]
        with patch.object(
            qr_service,
            "query_and_retrieve",
            return_value=_mock_move_outcome(
                success, total, uids, warning=warning, unconfirmed=unconfirmed
            ),
        ):
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 207
        body = r.json()
        assert body["status"] == "partial"
        assert body["message"] == message
        assert body["success_count"] == success
        assert body["warning_count"] == warning
        assert body["unconfirmed_count"] == unconfirmed
        assert body["total_count"] == total
        assert [d["StudyInstanceUID"] for d in body["study_details"]] == uids

    def test_study_outside_the_modality_filter_is_never_sent(self, client, qr_payload):
        def match(uid, modality):
            ds = Dataset()
            ds.PatientID = qr_payload["patient_id"]
            ds.StudyInstanceUID = uid
            ds.StudyDate = date.today().strftime("%Y%m%d")
            ds.ModalitiesInStudy = modality
            return ds

        assoc = MagicMock(is_established=True)
        assoc.send_c_find.return_value = iter(
            [
                (SimpleNamespace(Status=0xFF01), match("1.2.1", "CT")),
                (SimpleNamespace(Status=0xFF01), match("1.2.2", "MR")),
                (SimpleNamespace(Status=0x0000), None),
            ]
        )
        stored = SimpleNamespace(Status=0x0000, NumberOfCompletedSuboperations=1)
        assoc.send_c_move.side_effect = lambda *_: iter([(stored, None)])
        qr_payload["modalities"] = ["CT"]
        with patch.object(dicom_client, "AE") as ae:
            ae.return_value.associate.return_value = assoc
            r = client.post("/qr", json=qr_payload)
        assert r.status_code == 200
        sent = [call.args[0].StudyInstanceUID for call in assoc.send_c_move.call_args_list]
        assert sent == ["1.2.1"]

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
        assert body["message"] == (
            f"PACS did not confirm that any study was stored in full (0 of {total})"
        )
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

    @pytest.mark.parametrize("number", ["Infinity", "-Infinity", "NaN", "1e400"])
    @pytest.mark.parametrize(
        "body", ['{"pacs_port": %s}', '{"extra": {"nested": [%s]}}', "[%s]"], ids=str
    )
    def test_non_finite_number_returns_400(self, client, body, number):
        r = client.post("/q", content=body % number, headers={"Content-Type": "application/json"})
        assert r.status_code == 400
        assert r.json()["message"] == "Invalid request payload"
        assert r.json()["correlation_id"] == r.headers["X-Correlation-ID"]

    def test_non_finite_number_is_named_in_the_errors(self, client, q_payload):
        q_payload["pacs_port"] = float("inf")
        r = client.post(
            "/q", content=json.dumps(q_payload), headers={"Content-Type": "application/json"}
        )
        errors = r.json()["errors"]
        assert [(e["loc"], e["input"]) for e in errors] == [(["body", "pacs_port"], "Infinity")]

    @pytest.mark.parametrize("content_type", ["text/plain", "application/octet-stream", None])
    @pytest.mark.parametrize("body", [b'{"patient_id": "SECRET-1"}', b"\xff\xfeSECRET-1"])
    def test_body_that_is_not_sent_as_json_returns_400(self, client, caplog, content_type, body):
        headers = {"Content-Type": content_type} if content_type else {}
        with caplog.at_level(logging.DEBUG):
            r = client.post("/q", content=body, headers=headers)
        assert r.status_code == 400
        assert r.json()["message"] == "Invalid request payload"
        assert "SECRET-1" not in caplog.text

    @pytest.mark.parametrize("depth", [200, 5000, 200_000])
    def test_deeply_nested_body_returns_400(self, client, caplog, depth):
        nested = "[" * depth + "1" + "]" * depth
        body = f'{{"patient_id": "SECRET-1", "extra": {nested}}}'
        with caplog.at_level(logging.DEBUG):
            r = client.post("/q", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 400
        assert "SECRET-1" not in caplog.text

    def test_unpaired_surrogate_returns_400(self, client):
        # JSON can carry this text, but UTF-8 cannot.
        body = r'{"patient_id": "\ud800", "\ud800": 1}'
        r = client.post("/q", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 400


def test_unexpected_error_never_logs_the_text_of_an_exception(app, q_payload, caplog):
    # The text can repeat the request. The server logs any exception that leaves the app,
    # so this client raises it as the server would.
    def fail(payload):
        try:
            raise ValueError(f"inner {payload.patient_id}")
        except ValueError as exc:
            raise RuntimeError(f"outer {payload.patient_id}") from exc

    q_payload["patient_id"] = "SECRET-1"
    with (
        caplog.at_level(logging.WARNING),
        patch.object(qr_service, "query_studies", side_effect=fail),
    ):
        r = TestClient(app, raise_server_exceptions=True).post("/q", json=q_payload)
    assert r.status_code == 500
    assert r.json()["correlation_id"] == r.headers["X-Correlation-ID"]
    assert "SECRET-1" not in caplog.text + r.text
    # Enough remains to find the fault.
    assert r.json()["correlation_id"] in caplog.text
    assert "RuntimeError" in caplog.text
    assert "in fail" in caplog.text


def test_not_found_returns_json(client):
    r = client.get("/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
