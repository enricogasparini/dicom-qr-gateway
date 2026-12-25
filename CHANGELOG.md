---
type: reference
audience: Operators and developers checking what a release contains before they install or upgrade
---

# Changelog

This file records every change to this project that is worth noting.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- **Breaking:** the gateway checks the patient ID of every study that the PACS returns. If one has a
  different ID or none, the request returns 502 and `/qr` retrieves nothing. The
  comparison is exact, including case and leading zeros. A site whose PACS returns
  the ID in another form must send it in that form.
- **Breaking:** `patient_id` accepts printable ASCII only, and any other character returns 400.
  In 1.0.0 a request with such a character could return and retrieve the studies of other
  patients. Upgrade, then review past requests whose patient ID held one. The gateway logs
  the ID of each request.
- **Breaking:** the gateway asks for the Issuer of Patient ID, and returns 502 if the studies
  do not all have the same one. Different issuers can give the same ID to different people.
  If the PACS returns no issuer, the gateway cannot tell them apart.
- The log entry for an unexpected error no longer holds the text of the error, which could
  repeat the request.

### Added

- The `/qr` response has `warning_count` and `unconfirmed_count`.

### Changed

- **Breaking:** `POST /qr` returns 502 when every study fails. In 1.0.0 it returned
  207 with `status` set to `partial` and a `success_count` of 0. The 502 has the
  standard error body, without the counts or `study_details`. Clients that
  tested for a `success_count` of 0 must now handle the 502. A 207 can still have
  a `success_count` of 0, when the PACS stored studies with warnings.
- **Breaking:** an IPv6 `pacs_ip` returns 400 with the reason. In 1.0.0 it returned 502, because
  the DICOM library opens IPv4 connections only.
- The message of a 502 separates a failed connection from a rejection, and a timeout from an
  association that the PACS ended. A missing service and an unreadable response also have their own.
  In 1.0.0 several of these shared `association rejected by PACS` or `PACS returned status 0x-001`.
- The message of a 207 is `Operation completed with warnings` when the destination stored
  every study in full, but some with warnings. In 1.0.0 it said `with errors`.
- A 207 can have the message `Operation completed, but not every study is confirmed as stored`.
  It means that no study failed, but the PACS did not say how many images it sent for at
  least one. `success_count` leaves that study out. In 1.0.0 it counted as a success.
- If the request has `modalities`, the gateway checks every match itself, because a PACS can ignore
  the filter. It drops the ones outside the filter, and returns 502 if a match names no modality.

### Fixed

- C-FIND accepts the pending status `0xFF01`, which a PACS sends with a match
  when it does not support an optional key. In 1.0.0 it caused a 502.
- `/qr` counts a study as stored only if the PACS reports at least one image sent and none
  failed. In 1.0.0 a PACS that reported success without sending an image counted as a success.
- Studies sort by date and time. In 1.0.0 `max_results` could keep the older of two
  studies from the same day.
- A match without a Study Instance UID returns 502. In 1.0.0 the gateway dropped it, and
  could answer 404 as if the patient had no studies.
- `/qr` retrieves a study once if the PACS returns it twice.
- A C-MOVE that times out, or that ends the association, fails only its own study. In 1.0.0 every
  later study in the request failed too. The gateway never sends the failed
  study again, and stops after three such failures in a row.
- An installed package holds `app.py`, `config.py` and `__version__.py`. In 1.0.0 it lacked them
  and could not start.
- A number such as `Infinity` or `NaN` in the request returns 400, and so does a body that is not
  sent as JSON. In 1.0.0 both caused a 500.
- A PACS that stops part way through a message, sent or received, for `NETWORK_TIMEOUT` ends the
  request with a 502, or fails that study. In 1.0.0 the request and its worker waited without end.
- A timeout setting of 0 or below uses the default, with a warning in the log.

## [1.0.0] - 2026-04-05

Initial public release.

### Endpoints
- `POST /q`, a DICOM C-FIND query for studies matching a patient ID,
  with optional modality / age / result-count filters.
- `POST /qr`, a C-FIND followed by C-MOVE of matching studies to a
  destination AE.
- `GET /health`, `GET /version`: liveness and version endpoints.
- Interactive OpenAPI docs at `/docs`, `/redoc`, and `/openapi.json`.

### Operations
- Per-request correlation IDs: one UUID per request. Every error body returns it
  and the `X-Correlation-ID` response header repeats it, so clients can cross-reference server-side logs.
- Structured JSON errors with safe, generic messages; internal
  exception text is never returned to clients.
- Partial C-MOVE success returns HTTP 207 (Multi-Status); DICOM
  protocol failures return HTTP 502.
- Native pynetdicom per-association timeouts (ACSE / DIMSE / network /
  connection), with no mutation of the process-wide socket default.
- Structured logging with lazy formatting; `DICOM_DEBUG=true` also
  lifts the `pynetdicom` logger to DEBUG.

### Validation
- Pydantic models enforce DICOM AE title charset (1-16 chars), IP
  address format, TCP port range, patient ID (1-64 chars, no wildcards
  or control characters), and modality codes.
- The API rejects unknown fields with HTTP 400.

### Packaging
- Python 3.11 and 3.12 supported; `pyproject.toml` single-sources the
  build, lint, and test configuration.
- GitHub Actions CI: `ruff check`, `ruff format --check`, `mypy`,
  `pytest` with a ≥ 90 % line/branch coverage gate.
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
