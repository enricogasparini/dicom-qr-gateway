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


def _counts(code: int, completed=None, failed=None, warning=None):
    """A C-MOVE status with the sub-operation counts that the PACS sent."""
    sent = {"Completed": completed, "Failed": failed, "Warning": warning}
    status = Dataset()
    status.Status = code
    for name, value in sent.items():
        if value is not None:
            setattr(status, f"NumberOf{name}Suboperations", value)
    return status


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
        ds.PatientID = "P1"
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
        ds1 = self._ds_with_modalities("a", "CT")
        ds2 = self._ds_with_modalities("b", "CT")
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

    @pytest.mark.parametrize("code", [0xFF00, 0xFF01])
    def test_match_is_kept_only_for_a_requested_modality(self, code):
        ct = self._ds_with_modalities("ct", "CT")
        mixed = self._ds_with_modalities("mixed", ["SR", "MR"])
        other = self._ds_with_modalities("other", ["US", "SR"])
        out = self._find(
            [
                (_status(code), ct),
                (_status(code), other),
                (_status(code), mixed),
                (_status(0x0000), None),
            ],
            ["CT", "MR"],
        )
        assert out == [ct, mixed]

    @pytest.mark.parametrize("returned", [" CT ", ["MR", "CT "], ["MR", " CT"], "ct", "Ct"])
    def test_padding_and_case_do_not_drop_a_requested_modality(self, returned):
        ds = self._ds_with_modalities("a", returned)
        assert self._find([(_status(0xFF01), ds), (_status(0x0000), None)], ["CT"]) == [ds]

    @pytest.mark.parametrize("code", [0xFF00, 0xFF01])
    @pytest.mark.parametrize("returned", ["absent", "", None, []])
    def test_match_without_modality_raises(self, returned, code):
        ds = self._ds()
        if returned != "absent":
            ds.ModalitiesInStudy = returned
        with pytest.raises(DicomOperationError, match="without a modality"):
            self._find([(_status(code), ds), (_status(0x0000), None)], ["CT"])

    @pytest.mark.parametrize("code", [0xFF00, 0xFF01])
    def test_match_needs_no_modality_without_a_filter(self, code):
        ds = self._ds()
        assert self._find([(_status(code), ds), (_status(0x0000), None)], None) == [ds]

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
            with pytest.raises(DicomOperationError, match="could not connect"):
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
            with pytest.raises(DicomOperationError, match="could not connect"):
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
            with pytest.raises(DicomOperationError, match="ended the association"):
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

    def test_unreadable_match_raises(self):
        with pytest.raises(DicomOperationError, match="cannot read"):
            self._find([(_status(0xFF00), None), (_status(0x0000), None)], None)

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
        assoc = self._assoc([(_counts(0x0000, completed=1, failed=0), None)])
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
            iter([(_counts(0x0000, completed=1, failed=0), None)]),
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

    def _move(self, *statuses):
        assoc = self._assoc([(status, None) for status in statuses])
        with patch.object(dicom_client, "AE", return_value=_make_ae_with_assoc(assoc)):
            return dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1"],
            )

    STORED = MoveResult(success_count=1, total_count=1)
    WARNED = MoveResult(success_count=0, total_count=1, warning_count=1)
    UNCONFIRMED = MoveResult(success_count=0, total_count=1, unconfirmed_count=1)
    FAILED = MoveResult(success_count=0, total_count=1)

    @pytest.mark.parametrize(
        ("counts", "expected"),
        [
            ({"completed": 3, "failed": 0}, STORED),
            ({"completed": 3}, STORED),
            ({"completed": 0, "failed": 0}, FAILED),
            ({"completed": 0}, FAILED),
            ({"completed": 3, "failed": 1}, FAILED),
            ({"failed": 1}, FAILED),
            ({"failed": 0}, UNCONFIRMED),
            ({}, UNCONFIRMED),
        ],
    )
    def test_success_status_needs_a_completed_count(self, counts, expected):
        assert self._move(_counts(0x0000, **counts)) == expected

    @pytest.mark.parametrize(
        ("counts", "expected"),
        [
            ({"completed": 0, "failed": 0, "warning": 3}, WARNED),
            ({"completed": 2, "failed": 0, "warning": 1}, WARNED),
            ({"completed": 2, "failed": 0}, WARNED),
            ({"completed": 0, "failed": 0, "warning": 0}, FAILED),
            ({"failed": 0}, UNCONFIRMED),
            ({"completed": 2, "failed": 1, "warning": 2}, FAILED),
            ({"completed": 2, "warning": 2}, FAILED),
            ({}, FAILED),
        ],
    )
    def test_warning_status_needs_no_failures_and_something_stored(self, counts, expected):
        assert self._move(_counts(0xB000, **counts)) == expected

    @pytest.mark.parametrize(
        ("pending", "final", "expected"),
        [
            # Some images arrived and the PACS says that all did.
            ({"completed": 2, "failed": 0}, {}, STORED),
            # A failure during the retrieve stays a failure.
            ({"completed": 2, "failed": 1}, {}, FAILED),
            ({"completed": 2, "failed": 1}, {"completed": 3, "failed": 0}, FAILED),
            # A count of 0 on the way says nothing about the end.
            ({"completed": 0, "failed": 0}, {}, UNCONFIRMED),
            ({"warning": 1, "failed": 0}, {}, UNCONFIRMED),
            # The final response has the last word where it gives a count.
            ({"completed": 2, "failed": 0}, {"completed": 0, "failed": 0}, FAILED),
            ({"completed": 1, "failed": 0}, {"completed": 2, "failed": 0}, STORED),
        ],
    )
    def test_success_uses_only_what_earlier_counts_prove(self, pending, final, expected):
        assert self._move(_counts(0xFF00, **pending), _counts(0x0000, **final)) == expected

    @pytest.mark.parametrize(
        ("pending", "final", "expected"),
        [
            ({"completed": 2, "failed": 0}, {}, FAILED),
            ({"completed": 2, "failed": 0, "warning": 1}, {"completed": 3}, FAILED),
            ({"completed": 2, "failed": 0}, {"failed": 0}, UNCONFIRMED),
            ({"completed": 2, "failed": 1}, {"completed": 3, "failed": 0}, FAILED),
            ({"completed": 1, "failed": 0}, {"completed": 2, "failed": 0, "warning": 1}, WARNED),
        ],
    )
    def test_warning_needs_its_own_final_counts(self, pending, final, expected):
        assert self._move(_counts(0xFF00, **pending), _counts(0xB000, **final)) == expected

    def test_a_later_count_does_not_hide_an_earlier_failure(self):
        steps = [_counts(0xFF00, failed=1), _counts(0xFF00, failed=0), _counts(0x0000, completed=2)]
        assert self._move(*steps) == self.FAILED

    def test_counts_without_a_final_status_are_a_failure(self):
        # pynetdicom gives an empty status when the association ends early.
        assert self._move(_counts(0xFF00, completed=2, failed=0), Dataset()) == self.FAILED

    def test_a_malformed_count_fails_only_its_own_study(self):
        stored = _counts(0x0000, completed=1, failed=0)
        assoc = MagicMock()
        assoc.is_established = True
        assoc.send_c_move.side_effect = [
            iter([(stored, None)]),
            iter([(_counts(0x0000, completed=[1, 0], failed=0), None)]),
            iter([(stored, None)]),
        ]
        with patch.object(dicom_client, "AE", return_value=_make_ae_with_assoc(assoc)):
            result = dicom_client.c_move_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                scu_ae_title="F",
                move_destination_ae="M",
                patient_id="P1",
                study_instance_uids=["u1", "u2", "u3"],
            )
        assert result == MoveResult(success_count=2, total_count=3)

    def test_per_study_exception_isolated(self):
        assoc = MagicMock()
        assoc.is_established = True
        assoc.send_c_move.side_effect = [
            iter([(_counts(0x0000, completed=1, failed=0), None)]),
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
            with pytest.raises(DicomOperationError, match="could not connect"):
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
