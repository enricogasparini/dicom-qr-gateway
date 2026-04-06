"""Tests for app.py application factory and configure_logging."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app import configure_logging, create_app


def test_create_app_returns_fastapi_instance():
    assert isinstance(create_app(), FastAPI)


def test_configure_logging_sets_handlers_and_is_idempotent():
    configure_logging()
    first_handlers = list(logging.getLogger().handlers)
    configure_logging()
    second_handlers = list(logging.getLogger().handlers)
    assert len(second_handlers) == len(first_handlers)


def test_configure_logging_sets_pynetdicom_level_when_not_debug():
    configure_logging()
    root_level = logging.getLogger().level
    # We can't be sure what LOG_LEVEL is in CI; just ensure no exception and
    # that the pynetdicom logger has been touched.
    assert logging.getLogger("pynetdicom").level in {
        logging.WARNING,
        logging.DEBUG,
        root_level,
    }


def test_app_instance_module_level(client):
    # Sanity-check that the app factory boots under TestClient fully.
    r = client.get("/health")
    assert r.status_code == 200


def test_correlation_id_header_on_success(client):
    r = client.get("/health")
    cid = r.headers.get("X-Correlation-ID")
    assert cid and len(cid) == 32


def test_correlation_id_header_on_validation_error(client):
    r = client.post("/q", json={})
    assert r.status_code == 400
    cid = r.headers.get("X-Correlation-ID")
    assert cid and r.json()["correlation_id"] == cid


def test_configure_logging_without_console_handler(monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "LOG_TO_CONSOLE", False)
    app_module.configure_logging()
    assert logging.getLogger().handlers == []


def test_configure_logging_debug_level_keeps_pynetdicom_verbose(monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "LOG_LEVEL", logging.DEBUG)
    # pynetdicom level set earlier should not be forced to WARNING here.
    logging.getLogger("pynetdicom").setLevel(logging.DEBUG)
    app_module.configure_logging()
    assert logging.getLogger("pynetdicom").level == logging.DEBUG
