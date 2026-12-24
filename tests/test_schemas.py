"""Tests for api.schemas validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.schemas import (
    ErrorResponse,
    HealthResponse,
    MoveResponse,
    QueryRequest,
    QueryResponse,
    RetrieveRequest,
    StudyDetails,
    VersionResponse,
    WarningResponse,
)


def _base(**overrides):
    payload = {
        "pacs_ip": "10.0.0.1",
        "pacs_port": 104,
        "pacs_ae_title": "PACS",
        "c_find_ae_title": "FIND",
        "patient_id": "ABC123",
    }
    payload.update(overrides)
    return payload


class TestQueryRequest:
    def test_minimal_valid(self):
        req = QueryRequest(**_base())
        assert req.pacs_port == 104
        assert req.modalities is None
        assert req.max_years_old is None
        assert req.max_results is None

    def test_full_valid(self):
        req = QueryRequest(
            **_base(
                modalities=["ct", "MR"],
                max_years_old=10,
                max_results=5,
            )
        )
        assert req.modalities == ["CT", "MR"]
        assert req.max_years_old == 10
        assert req.max_results == 5

    @pytest.mark.parametrize("address", ["::1", "2001:db8::1", "::ffff:10.0.0.1", "fe80::1%eth0"])
    def test_ipv6_is_refused_with_a_reason(self, address):
        # The pynetdicom version in use opens IPv4 connections only.
        with pytest.raises(ValidationError, match="IPv6 addresses are not supported"):
            QueryRequest(**_base(pacs_ip=address))

    @pytest.mark.parametrize(
        "hostname",
        [
            "orthanc-a",
            "pacs.hospital.nhs.uk",
            "my-pacs-01",
            "localhost",
            "a",
        ],
    )
    def test_hostname_accepted(self, hostname):
        req = QueryRequest(**_base(pacs_ip=hostname))
        assert req.pacs_ip == hostname

    @pytest.mark.parametrize(
        "bad",
        [
            "not an ip",  # space
            "-leading-dash",  # leading hyphen
            "trailing-.dot",  # hyphen before dot
            "",  # empty
            "a" * 64,  # label too long (>63)
        ],
    )
    def test_invalid_address(self, bad):
        with pytest.raises(ValidationError, match="Invalid PACS address"):
            QueryRequest(**_base(pacs_ip=bad))

    @pytest.mark.parametrize("port", [0, -1, 65536, 100000])
    def test_invalid_port(self, port):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(pacs_port=port))

    def test_port_min_and_max(self):
        assert QueryRequest(**_base(pacs_port=1)).pacs_port == 1
        assert QueryRequest(**_base(pacs_port=65535)).pacs_port == 65535

    @pytest.mark.parametrize(
        "title",
        ["", " ", "A" * 17, "bad\\ae", "bad|title", "bad\ttitle"],
    )
    def test_invalid_ae_titles(self, title):
        with pytest.raises(ValidationError, match="AE title"):
            QueryRequest(**_base(pacs_ae_title=title))

    def test_ae_title_16_chars_ok(self):
        req = QueryRequest(**_base(pacs_ae_title="A" * 16))
        assert req.pacs_ae_title == "A" * 16

    def test_ae_title_strip(self):
        req = QueryRequest(**_base(pacs_ae_title="  PACS  "))
        assert req.pacs_ae_title == "PACS"

    @pytest.mark.parametrize(
        "pid",
        [
            "ab*cd",
            "with?",
            "back\\slash",
            "",
            "X" * 65,
            "tab\there",
            "nul\x00byte",
            "AB\u2013123",  # en dash
            "\uff11\uff12\uff13",  # full-width digits
            "M\u00dcLLER",
            "A\u0085B",
            "\u200b",
        ],
    )
    def test_invalid_patient_id(self, pid):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(patient_id=pid))

    def test_patient_id_64_chars_ok(self):
        req = QueryRequest(**_base(patient_id="X" * 64))
        assert req.patient_id == "X" * 64

    def test_patient_id_may_hold_any_other_printable_ascii(self):
        allowed = "".join(chr(c) for c in range(0x21, 0x7F) if chr(c) not in "*?\\")
        for pid in (allowed[:64], allowed[64:], "12 34"):
            assert QueryRequest(**_base(patient_id=pid)).patient_id == pid

    def test_invalid_modality_code(self):
        with pytest.raises(ValidationError, match="Invalid modality"):
            QueryRequest(**_base(modalities=["CT", "bad code"]))

    def test_empty_modalities_list_becomes_none(self):
        req = QueryRequest(**_base(modalities=[]))
        assert req.modalities is None

    def test_explicit_modalities_none(self):
        req = QueryRequest(**_base(modalities=None))
        assert req.modalities is None

    @pytest.mark.parametrize("years", [0, -1, 201])
    def test_invalid_max_years_old(self, years):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(max_years_old=years))

    @pytest.mark.parametrize("n", [0, -1, 1001])
    def test_invalid_max_results(self, n):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(max_results=n))

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(unexpected="field"))

    def test_missing_required(self):
        payload = _base()
        del payload["pacs_ip"]
        with pytest.raises(ValidationError):
            QueryRequest(**payload)

    def test_c_move_ae_title_rejected_on_base(self):
        with pytest.raises(ValidationError):
            QueryRequest(**_base(c_move_ae_title="MOVE"))


class TestRetrieveRequest:
    def test_valid(self):
        req = RetrieveRequest(**_base(c_move_ae_title="MOVE"))
        assert req.c_move_ae_title == "MOVE"

    def test_requires_c_move_ae_title(self):
        with pytest.raises(ValidationError):
            RetrieveRequest(**_base())

    def test_invalid_c_move_ae_title(self):
        with pytest.raises(ValidationError, match="AE title"):
            RetrieveRequest(**_base(c_move_ae_title="bad\\move"))

    def test_inherits_base_validation(self):
        with pytest.raises(ValidationError, match="Invalid PACS address"):
            RetrieveRequest(**_base(pacs_ip="bad ip!", c_move_ae_title="MOVE"))


class TestResponseModels:
    def test_study_details_defaults(self):
        sd = StudyDetails()
        assert sd.PatientName == ""
        assert sd.ModalitiesInStudy == []

    def test_query_response(self):
        r = QueryResponse(patient_id="P1", study_details=[StudyDetails()])
        assert r.operation == "C-FIND"
        assert r.status == "ok"

    def test_move_response(self):
        r = MoveResponse(
            status="ok",
            message="done",
            success_count=2,
            warning_count=0,
            unconfirmed_count=0,
            total_count=2,
            patient_id="P1",
            study_details=[],
        )
        assert r.operation == "C-MOVE"

    def test_warning_response(self):
        r = WarningResponse(operation="C-FIND", message="nope", patient_id="P1")
        assert r.status == "warning"

    def test_error_response_cid_optional(self):
        r = ErrorResponse(operation="API", message="boom")
        assert r.correlation_id is None

    def test_health_and_version(self):
        assert HealthResponse().status == "ok"
        assert VersionResponse(version="1.2.3").version == "1.2.3"
