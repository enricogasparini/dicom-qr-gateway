"""Tests for config module env-variable parsing."""

from __future__ import annotations

import importlib

import pytest


def _reload_config():
    import config

    return importlib.reload(config)


@pytest.mark.parametrize(
    "val,expected",
    [
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("yes", True),
        ("on", True),
        ("false", False),
        ("0", False),
        ("", False),
        ("anything-else", False),
    ],
)
def test_env_bool(monkeypatch, val, expected):
    monkeypatch.setenv("DICOM_DEBUG", val)
    cfg = _reload_config()
    assert cfg.DICOM_DEBUG is expected


def test_env_bool_default(monkeypatch):
    monkeypatch.delenv("DICOM_DEBUG", raising=False)
    cfg = _reload_config()
    assert cfg.DICOM_DEBUG is False


@pytest.mark.parametrize(
    "val,expected",
    [("30", 30), ("", 10), ("not-a-number", 10), ("0", 10), ("-1", 10)],
)
def test_env_int(monkeypatch, val, expected):
    monkeypatch.setenv("CONNECTION_TIMEOUT", val)
    cfg = _reload_config()
    assert expected == cfg.CONNECTION_TIMEOUT


def test_env_int_default(monkeypatch):
    monkeypatch.delenv("ACSE_TIMEOUT", raising=False)
    cfg = _reload_config()
    assert cfg.ACSE_TIMEOUT == 10


def test_debug_level(monkeypatch):
    import logging

    monkeypatch.setenv("DICOM_DEBUG", "true")
    cfg = _reload_config()
    assert cfg.LOG_LEVEL == logging.DEBUG
    monkeypatch.setenv("DICOM_DEBUG", "false")
    cfg = _reload_config()
    assert cfg.LOG_LEVEL == logging.INFO


def teardown_module(_module):
    # Restore normal config state after tests.
    _reload_config()
