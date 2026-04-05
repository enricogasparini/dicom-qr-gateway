"""Tests for services.qr_service."""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest
from pydicom.dataset import Dataset

from services import dicom_client, qr_service

from .conftest import make_dataset


class TestYearsBefore:
    def test_basic(self):
        assert qr_service._years_before(date(2024, 6, 15), 5) == date(2019, 6, 15)

    def test_feb_29_falls_back_to_feb_28(self):
        out = qr_service._years_before(date(2024, 2, 29), 1)
        assert out == date(2023, 2, 28)

    def test_zero_years(self):
        assert qr_service._years_before(date(2024, 1, 1), 0) == date(2024, 1, 1)


class TestParseStudyDate:
    def test_valid(self):
        assert qr_service._parse_study_date("20240229") == date(2024, 2, 29)

    def test_empty(self):
        assert qr_service._parse_study_date("") is None

    def test_invalid(self):
        assert qr_service._parse_study_date("notadate") is None

    def test_impossible_date(self):
        assert qr_service._parse_study_date("20240231") is None


class TestFilterAndSortStudies:
    def test_empty_input(self):
        assert qr_service.filter_and_sort_studies([]) == []

    def test_drops_none_and_missing_uid(self):
        ds_ok = make_dataset(StudyInstanceUID="1", StudyDate="20240101")
        ds_no_uid = Dataset()
        ds_no_uid.StudyDate = "20240101"
        out = qr_service.filter_and_sort_studies([None, ds_no_uid, ds_ok])
        assert [d.StudyInstanceUID for d in out] == ["1"]

    def test_max_years_old_filters_old_studies(self):
        today = date(2024, 6, 1)
        recent = make_dataset(StudyInstanceUID="new", StudyDate="20230101")
        old = make_dataset(StudyInstanceUID="old", StudyDate="20100101")
        out = qr_service.filter_and_sort_studies([recent, old], max_years_old=5, today=today)
        assert [d.StudyInstanceUID for d in out] == ["new"]

    def test_max_years_old_drops_undated(self):
        today = date(2024, 6, 1)
        undated = make_dataset(StudyInstanceUID="undated", StudyDate="")
        dated = make_dataset(StudyInstanceUID="d", StudyDate="20230101")
        out = qr_service.filter_and_sort_studies([undated, dated], max_years_old=5, today=today)
        assert [d.StudyInstanceUID for d in out] == ["d"]

    def test_without_max_years_old_keeps_undated(self):
        undated = make_dataset(StudyInstanceUID="u", StudyDate="")
        dated = make_dataset(StudyInstanceUID="d", StudyDate="20240101")
        out = qr_service.filter_and_sort_studies([undated, dated])
        # dated sorts before undated
        assert [d.StudyInstanceUID for d in out] == ["d", "u"]

    def test_sort_by_date_desc(self):
        a = make_dataset(StudyInstanceUID="a", StudyDate="20200101")
        b = make_dataset(StudyInstanceUID="b", StudyDate="20240101")
        c = make_dataset(StudyInstanceUID="c", StudyDate="20220101")
        out = qr_service.filter_and_sort_studies([a, b, c])
        assert [d.StudyInstanceUID for d in out] == ["b", "c", "a"]

    def test_max_results_applied_after_sort(self):
        datasets = [
            make_dataset(StudyInstanceUID=f"u{i}", StudyDate=f"2020010{i}") for i in range(1, 5)
        ]
        out = qr_service.filter_and_sort_studies(datasets, max_results=2)
        assert [d.StudyInstanceUID for d in out] == ["u4", "u3"]

    def test_cutoff_boundary_inclusive(self):
        today = date(2024, 6, 15)
        exact = make_dataset(StudyInstanceUID="exact", StudyDate="20190615")
        dayafter = make_dataset(StudyInstanceUID="after", StudyDate="20190616")
        out = qr_service.filter_and_sort_studies([exact, dayafter], max_years_old=5, today=today)
        assert {d.StudyInstanceUID for d in out} == {"exact", "after"}


class TestQueryStudies:
    def test_calls_client_and_filters(self):
        datasets = [
            make_dataset(StudyInstanceUID="a", StudyDate="20240101"),
            make_dataset(StudyInstanceUID="b", StudyDate="20240201"),
        ]
        with patch.object(dicom_client, "c_find_studies", return_value=datasets) as m:
            outcome = qr_service.query_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                c_find_ae_title="F",
                patient_id="P1",
                modalities=["CT"],
                max_years_old=None,
                max_results=1,
            )
        assert outcome.study_instance_uids == ["b"]
        assert len(outcome.studies) == 1
        assert outcome.studies[0].StudyInstanceUID == "b"
        m.assert_called_once()

    def test_empty_find_returns_empty_outcome(self):
        with patch.object(dicom_client, "c_find_studies", return_value=[]):
            outcome = qr_service.query_studies(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                c_find_ae_title="F",
                patient_id="P1",
                modalities=None,
                max_years_old=None,
                max_results=None,
            )
        assert outcome.studies == []
        assert outcome.study_instance_uids == []


class TestQueryAndRetrieve:
    def test_no_matches_returns_zero_counts_without_calling_move(self):
        with patch.object(dicom_client, "c_find_studies", return_value=[]):
            with patch.object(dicom_client, "c_move_studies") as move:
                out = qr_service.query_and_retrieve(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    c_find_ae_title="F",
                    c_move_ae_title="M",
                    patient_id="P1",
                    modalities=None,
                    max_years_old=None,
                    max_results=None,
                )
        assert out.total_count == 0
        assert out.success_count == 0
        assert out.all_succeeded is False
        move.assert_not_called()

    def test_successful_move(self):
        ds = make_dataset(StudyInstanceUID="x", StudyDate="20240101")
        with (
            patch.object(dicom_client, "c_find_studies", return_value=[ds]),
            patch.object(
                dicom_client,
                "c_move_studies",
                return_value=dicom_client.MoveResult(success_count=1, total_count=1),
            ) as move,
        ):
            out = qr_service.query_and_retrieve(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                c_find_ae_title="F",
                c_move_ae_title="M",
                patient_id="P1",
                modalities=None,
                max_years_old=None,
                max_results=None,
            )
        assert out.all_succeeded
        assert out.study_instance_uids == ["x"]
        move.assert_called_once()

    def test_partial_move(self):
        ds1 = make_dataset(StudyInstanceUID="a", StudyDate="20240101")
        ds2 = make_dataset(StudyInstanceUID="b", StudyDate="20240201")
        with patch.object(dicom_client, "c_find_studies", return_value=[ds1, ds2]):
            with patch.object(
                dicom_client,
                "c_move_studies",
                return_value=dicom_client.MoveResult(success_count=1, total_count=2),
            ):
                out = qr_service.query_and_retrieve(
                    pacs_ip="10.0.0.1",
                    pacs_port=104,
                    pacs_ae_title="P",
                    c_find_ae_title="F",
                    c_move_ae_title="M",
                    patient_id="P1",
                    modalities=None,
                    max_years_old=None,
                    max_results=None,
                )
        assert out.success_count == 1
        assert out.total_count == 2
        assert not out.all_succeeded

    def test_find_errors_propagate(self):
        with (
            patch.object(
                dicom_client,
                "c_find_studies",
                side_effect=dicom_client.DicomOperationError("C-FIND", "boom"),
            ),
            pytest.raises(dicom_client.DicomOperationError),
        ):
            qr_service.query_and_retrieve(
                pacs_ip="10.0.0.1",
                pacs_port=104,
                pacs_ae_title="P",
                c_find_ae_title="F",
                c_move_ae_title="M",
                patient_id="P1",
                modalities=None,
                max_years_old=None,
                max_results=None,
            )
