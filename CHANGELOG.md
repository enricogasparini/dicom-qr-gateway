# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - 2026-04-05

Initial public release.

### Endpoints
- `POST /q` — DICOM C-FIND query for studies matching a patient ID,
  with optional modality / age / result-count filters.
- `POST /qr` — C-FIND followed by C-MOVE of matching studies to a
  destination AE.
- `GET /health`, `GET /version` — liveness and version endpoints.
- Interactive OpenAPI docs at `/docs`, `/redoc`, and `/openapi.json`.

### Operations
- Per-request correlation IDs: one UUID per request, returned in every
  error body and echoed in the `X-Correlation-ID` response header, so
  clients can cross-reference server-side logs.
- Structured JSON errors with safe, generic messages; internal
  exception text is never returned to clients.
- Partial C-MOVE success returns HTTP 207 (Multi-Status); DICOM
  protocol failures return HTTP 502.
- Native pynetdicom per-association timeouts (ACSE / DIMSE / network /
  connection); no mutation of the process-wide socket default.
- Structured logging with lazy formatting; `DICOM_DEBUG=true` also
  lifts the `pynetdicom` logger to DEBUG.

### Validation
- Pydantic models enforce DICOM AE title charset (1-16 chars), IP
  address format, TCP port range, patient ID (1-64 chars, no wildcards
  or control characters), and modality codes.
- Unknown fields are rejected with HTTP 400.

### Packaging
- Python 3.11 and 3.12 supported; `pyproject.toml` single-sources the
  build, lint, and test configuration.
- GitHub Actions CI: `ruff check`, `ruff format --check`, `mypy`,
  `pytest` (≥ 90 % line/branch coverage gate), Docker image build.
- Non-root Docker image on `python:3.12-slim-bookworm` with a
  `HEALTHCHECK`; uvicorn with `--workers`.
- MIT license.

### Documentation
- `README.md` with quickstart, API reference, and curl examples.
- `SECURITY.md` with deployment hardening guidance and an nginx
  reverse-proxy template.
- `CONTRIBUTING.md` with local-dev setup and contribution workflow.
- `samples/pacs/` test harness: two cross-registered Orthanc PACS
  instances for end-to-end `/qr` testing.
