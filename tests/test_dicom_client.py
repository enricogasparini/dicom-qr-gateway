"""Tests for services.dicom_client with pynetdicom mocked."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from pydicom.dataset import Dataset

from services import dicom_client
from services.dicom_client import DicomOperationError, MoveResult


def _status(code: int):
    return SimpleNamespace(Status=code)


def _make_ae_with_assoc(assoc: MagicMock) -> MagicMock:
    ae = MagicMock()
    ae.associate.return_value = assoc
    return ae


class TestBuildFindQuery:
    def test_modalities_none(self):
        q = dicom_client._build_find_query("P1", None)
        assert q.PatientID == "P1"
        assert q.QueryRetrieveLevel == "STUDY"
        assert q.ModalitiesInStudy == ""

    def test_modalities_list(self):
        q = dicom_client._build_find_query("P1", ["CT", "MR"])
        assert q.ModalitiesInStudy == ["CT", "MR"]

    def test_return_fields_present(self):
        q = dicom_client._build_find_query("P1", None)
        for field in dicom_client._FIND_RETURN_FIELDS:
            assert hasattr(q, field)


class TestCFindStudies:
    def _assoc(self, responses, established=True):
        assoc = MagicMock()
        assoc.is_established = established
        assoc.send_c_find.return_value = iter(responses)
        return assoc

    def _ds(self, uid: str = "1.2.3") -> Dataset:
        ds = Dataset()
        ds.StudyInstanceUID = uid
        return ds

    def test_successful_single_result(self):
        ds = self._ds()
        assoc = self._assoc([(_status(0xFF00), ds), (_status(0x0000), None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            out = dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
            )
        assert out == [ds]
        assoc.release.assert_called_once()

    def test_multiple_pending_then_success(self):
        ds1, ds2 = self._ds("a"), self._ds("b")
        assoc = self._assoc(
            [
                (_status(0xFF00), ds1),
                (_status(0xFF00), ds2),
                (_status(0x0000), None),
            ]
        )
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            out = dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
                modalities=["CT"],
            )
        assert out == [ds1, ds2]

    def test_pending_with_optional_key_warning_is_a_match(self):
        # 0xFF01: match returned, but the PACS did not support an optional key.
        ds1, ds2 = self._ds("a"), self._ds("b")
        assoc = self._assoc(
            [
                (_status(0xFF01), ds1),
                (_status(0xFF00), ds2),
                (_status(0x0000), None),
            ]
        )
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            out = dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
            )
        assert out == [ds1, ds2]

    def _find(self, responses, modalities):
        ae = _make_ae_with_assoc(self._assoc(responses))
        with patch.object(dicom_client, "AE", return_value=ae):
            return dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
                modalities=modalities,
            )

    def _ds_with_modalities(self, uid, modalities) -> Dataset:
        ds = self._ds(uid)
        ds.ModalitiesInStudy = modalities
        return ds

    def test_unsupported_key_match_is_kept_only_for_a_requested_modality(self):
        ct = self._ds_with_modalities("ct", "CT")
        mixed = self._ds_with_modalities("mixed", ["SR", "MR"])
        other = self._ds_with_modalities("other", ["US", "SR"])
        out = self._find(
            [
                (_status(0xFF01), ct),
                (_status(0xFF01), other),
                (_status(0xFF01), mixed),
                (_status(0x0000), None),
            ],
            ["CT", "MR"],
        )
        assert out == [ct, mixed]

    @pytest.mark.parametrize("returned", [" CT ", ["MR", "CT "], ["MR", " CT"], "ct", "Ct"])
    def test_padding_and_case_do_not_drop_a_requested_modality(self, returned):
        ds = Dataset()
        ds.ModalitiesInStudy = returned
        assert self._find([(_status(0xFF01), ds), (_status(0x0000), None)], ["CT"]) == [ds]

    @pytest.mark.parametrize("returned", ["absent", "", None, []])
    def test_unsupported_key_match_without_modality_raises(self, returned):
        ds = self._ds()
        if returned != "absent":
            ds.ModalitiesInStudy = returned
        with pytest.raises(DicomOperationError, match="cannot filter by modality"):
            self._find([(_status(0xFF01), ds), (_status(0x0000), None)], ["CT"])

    def test_unsupported_key_match_needs_no_modality_without_a_filter(self):
        ds = self._ds()
        assert self._find([(_status(0xFF01), ds), (_status(0x0000), None)], None) == [ds]

    def test_supported_key_match_is_not_filtered_again(self):
        ds1, ds2 = self._ds("a"), self._ds_with_modalities("b", "MR")
        responses = [(_status(0xFF00), ds1), (_status(0xFF00), ds2), (_status(0x0000), None)]
        assert self._find(responses, ["CT"]) == [ds1, ds2]

    def test_association_rejected(self):
        assoc = self._assoc([], established=False)
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="association rejected"):
                dicom_client.c_find_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    patient_id="P1",
                )

    def test_network_error_on_associate(self):
        ae = MagicMock()
        ae.associate.side_effect = ConnectionRefusedError("refused")
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="network error"):
                dicom_client.c_find_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    patient_id="P1",
                )

    def test_timeout_error_on_associate(self):
        ae = MagicMock()
        ae.associate.side_effect = TimeoutError("timeout")
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="network error"):
                dicom_client.c_find_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    patient_id="P1",
                )

    def test_no_status_raises(self):
        assoc = self._assoc([(None, None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="no status"):
                dicom_client.c_find_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    patient_id="P1",
                )

    def test_unexpected_status_raises(self):
        assoc = self._assoc([(_status(0xC000), None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="0xc000"):
                dicom_client.c_find_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    patient_id="P1",
                )
        # Release must still be called.
        assoc.release.assert_called_once()

    def test_pending_with_none_dataset_is_skipped(self):
        assoc = self._assoc([(_status(0xFF00), None), (_status(0x0000), None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            out = dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
            )
        assert out == []

    def test_release_failure_is_swallowed(self):
        assoc = self._assoc([(_status(0x0000), None)])
        assoc.release.side_effect = RuntimeError("boom")
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            out = dicom_client.c_find_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                patient_id="P1",
            )
        assert out == []


class TestCMoveStudies:
    def _assoc(self, responses, established=True):
        assoc = MagicMock()
        assoc.is_established = established
        assoc.send_c_move.return_value = iter(responses)
        return assoc

    def test_empty_uid_list_short_circuit(self):
        with patch.object(dicom_client, "AE") as ae_cls:
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=[],
            )
        assert isinstance(result, MoveResult)
        assert result.total_count == 0
        assert result.success_count == 0
        ae_cls.assert_not_called()

    def test_all_successful(self):
        assoc = self._assoc([(_status(0x0000), None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1"],
            )
        assert result.success_count == 1
        assert result.total_count == 1

    def test_mixed_results(self):
        assoc = MagicMock()
        assoc.is_established = True
        assoc.send_c_move.side_effect = [
            iter([(_status(0x0000), None)]),
            iter([(_status(0xC000), None)]),
        ]
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1", "u2"],
            )
        assert result.success_count == 1
        assert result.total_count == 2

    @pytest.mark.parametrize(
        ("counts", "warnings"),
        [
            ({"NumberOfFailedSuboperations": 0, "NumberOfWarningSuboperations": 3}, 1),
            ({"NumberOfFailedSuboperations": 1, "NumberOfWarningSuboperations": 2}, 0),
            ({"NumberOfFailedSuboperations": None}, 0),
            ({}, 0),
        ],
    )
    def test_warning_status_is_stored_in_full_only_with_no_failures(self, counts, warnings):
        assoc = self._assoc([(SimpleNamespace(Status=0xB000, **counts), None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1"],
            )
        assert result == MoveResult(success_count=0, total_count=1, warning_count=warnings)

    def test_per_study_exception_isolated(self):
        assoc = MagicMock()
        assoc.is_established = True
        assoc.send_c_move.side_effect = [
            iter([(_status(0x0000), None)]),
            RuntimeError("boom"),
        ]
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1", "u2"],
            )
        assert result.success_count == 1
        assert result.total_count == 2

    def test_none_status_does_not_count_success(self):
        assoc = self._assoc([(None, None)])
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1"],
            )
        assert result.success_count == 0

    def test_association_rejected(self):
        assoc = MagicMock()
        assoc.is_established = False
        ae = _make_ae_with_assoc(assoc)
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="association rejected"):
                dicom_client.c_move_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    move_destination_ae="M",
                    patient_id="P1",
                    study_instance_uids=["u1"],
                )

    def test_network_error(self):
        ae = MagicMock()
        ae.associate.side_effect = OSError("net down")
        with patch.object(dicom_client, "AE", return_value=ae):
            with pytest.raises(DicomOperationError, match="network error"):
                dicom_client.c_move_studies(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    scu_ae_title="F",
                    move_destination_ae="M",
                    patient_id="P1",
                    study_instance_uids=["u1"],
                )


def test_dicom_operation_error_message():
    err = DicomOperationError("C-FIND", "something")
    assert "C-FIND" in str(err)
    assert err.operation == "C-FIND"
    assert err.reason == "something"
