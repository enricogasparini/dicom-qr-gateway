# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed (BREAKING)
- `POST /q` no longer accepts `c_move_ae_title`; it is rejected as an
  extra field. Previously it had to be supplied "for symmetry" even
  though the query-only endpoint never used it. `POST /qr` still
  requires `c_move_ae_title`. Clients that were sending the same
  payload to both endpoints must now strip it for `/q`.
- `DICOM_DEBUG=true` now sets the `pynetdicom` logger to DEBUG
  (previously it was left untouched, contradicting the README).

### Removed
- `gunicorn` runtime dependency. The Docker image now invokes `uvicorn`
  directly with `--workers`; `gunicorn`'s `UvicornWorker` was legacy
  and is being deprecated upstream.
- Custom `release.sh`/`release.ps1`/`release.config` helper scripts
  (replaced by a 4-line git snippet in the README).
- Bundled nginx reverse-proxy (`nginx/`, `nginx.Dockerfile`,
  `docker-compose-nginx.yml`). It only pass-through-proxied without
  providing TLS, authentication, or rate limiting, which risked
  suggesting it was a production-ready edge. A configuration template
  for nginx now lives in `SECURITY.md` instead.

## [2.0.0] - 2026-04-05

### Changed (BREAKING)
- Migrated from Flask + flasgger to **FastAPI + Pydantic**.
- Request validation is now performed by Pydantic models — error bodies
  now use FastAPI's structured validation error format.
- Response field names standardised: `patientid` → `patient_id` everywhere.
- `/qr` returns HTTP **207** (Multi-Status) when the C-MOVE partially
  succeeds, instead of 500.
- DICOM operation failures now return HTTP **502** with a safe,
  generic message; internal exception text is never returned to the
  client. A `correlation_id` is included for log lookup.
- `AE title` validation now enforces the DICOM default character set
  and 1-16 char length (was previously a length-only check).
- `modality` codes are now validated and normalised to upper case.
- `max_years_old` must be ≥ 1 (was silently ignored when 0).

### Removed
- `flasgger`, `Flask` runtime dependencies.
- `api/qrApi.yml` — OpenAPI spec is now generated from Pydantic models.
- `utils/validators.py` — replaced by Pydantic schemas.
- `services/logging_service.py` — replaced by native pynetdicom
  timeouts on the `AE` object.
- Thread-based timeout wrapper in DICOM service — replaced by
  pynetdicom's `acse_timeout`/`dimse_timeout`/`network_timeout`.
- Import-time `socket.setdefaulttimeout` side effect in `config.py`.

### Added
- `GET /docs` (Swagger UI), `GET /redoc`, `GET /openapi.json`.
- `correlation_id` on error responses.
- Non-root user and `HEALTHCHECK` in the Docker image.
- GitHub Actions CI (lint, test + coverage ≥ 90 %, docker build).
- `pyproject.toml` with ruff/black/mypy/pytest config.
- `LICENSE` (MIT), `CONTRIBUTING.md`, `SECURITY.md`, `Makefile`.

### Fixed
- `filter_studies`: year math now uses calendar arithmetic (no 365-day
  approximation); handles Feb 29.
- C-FIND: single association is used for multi-modality queries
  (was one association per modality).
- Redundant WSGI middleware and multi-layer error handlers consolidated.
- `PatientName` and other `PersonName` fields reliably coerced to
  strings in the response.
