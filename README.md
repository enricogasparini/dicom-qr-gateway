<!--
type: explanation
audience: Developers and integration engineers deciding whether to use the gateway, who then run it or call its API
-->

# DICOM QR Gateway

[![CI](https://github.com/enricogasparini/dicom-qr-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/enricogasparini/dicom-qr-gateway/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

DICOM QR Gateway is a small, opinionated **REST gateway for DICOM Query/Retrieve** operations against PACS (medical image archive) systems. DICOM is the standard for medical images and the network messages that move them. It uses FastAPI and [pynetdicom](https://pydicom.github.io/pynetdicom/).

The gateway translates HTTP and JSON requests into the DICOM network operations C-FIND (query) and C-MOVE (retrieve). Applications can then integrate with PACS systems without embedding a DICOM toolkit themselves. The [glossary](docs/reference.md#glossary) explains the DICOM terms.

## Features

- `POST /q` queries the studies for a patient, with optional filters for modality, age and number of results.
- `POST /qr` queries, then retrieves the matching studies by C-MOVE to a destination AE (Application Entity, a named DICOM system).
- `GET /health` shows that the service is up, and `GET /version` gives its version.
- FastAPI generates **OpenAPI documentation** at `/docs` (Swagger UI) and `/redoc`.
- Errors come back as structured JSON that never leaks exception details, and every response has a **correlation ID** header.
- Pydantic validates each request with rules that suit DICOM, covering AE titles, the PACS address, the port range, the patient ID and modality codes.
- The gateway stops, and retrieves nothing, if any study that the PACS returns has a different patient ID, or if the studies do not share one issuer of that ID.
- One C-FIND over one association covers several modalities, so each query takes one round trip.
- Timeouts use the native pynetdicom settings, with no thread-based cancellation.
- The slim Docker image runs as a non-root user and has a built-in health check.

## Documentation

| Page | Use it to |
|---|---|
| [API and configuration](docs/reference.md) | Look up a request field, response, status code, setting or limit |
| [Troubleshooting](docs/troubleshooting.md) | Trace a failed query or retrieve to its cause |
| [Sample PACS](samples/pacs/README.md) | Try both endpoints against two local Orthanc servers |
| [Security policy](SECURITY.md) | Report a vulnerability or harden a deployment |
| [Contributing](CONTRIBUTING.md) | Set up a development copy, propose a change or make a release |
| [Changelog](CHANGELOG.md) | See what each release contains |

## Quick start

### Run locally

You need Python 3.11 or later.

```bash
git clone https://github.com/enricogasparini/dicom-qr-gateway.git
cd dicom-qr-gateway
pip install -e ".[dev]"
make run
# → API on http://localhost:6000
```

Browsers refuse to open port 6000, which is on the [list of blocked ports](https://fetch.spec.whatwg.org/#port-blocking) they share. To read the interactive documentation in a browser, choose another port:

```bash
uvicorn app:app --reload --port 8888
# → http://localhost:8888/docs
```

### Run with Docker

```bash
docker build -t dicom-qr-gateway:local .
docker run --rm -p 8888:6000 dicom-qr-gateway:local
# → http://localhost:8888/docs
```

The image runs four uvicorn workers on port 6000 inside the container. In production, put a reverse proxy in front of the gateway, such as nginx or traefik. The security policy has an [nginx template](SECURITY.md#reverse-proxy-template-nginx).

### Send a query

```bash
curl -sS http://localhost:6000/q \
  -H 'content-type: application/json' \
  -d '{
    "pacs_ip": "127.0.0.1",
    "pacs_port": 4242,
    "pacs_ae_title": "ORTHANCA",
    "c_find_ae_title": "SCU",
    "patient_id": "1112223333",
    "modalities": ["CT","MR"],
    "max_years_old": 5,
    "max_results": 10
  }'
```

This example matches the [sample PACS](samples/pacs/README.md). Inside a container, `127.0.0.1` is the container itself, so give the address of the PACS in its place.

## How a request flows

1. FastAPI validates the JSON body against the Pydantic models in `api/schemas.py`.
2. `services/qr_service.py` asks `services/dicom_client.py` for a study-level C-FIND by patient ID. The gateway checks the patient ID, its issuer and the modality of every match.
3. The service drops studies older than `max_years_old`, sorts the rest by date and time with the newest first and keeps at most `max_results`.
4. `services/study_mapper.py` turns each DICOM dataset into the JSON that the caller receives.
5. For `/qr`, the client opens a second association and sends one C-MOVE at a time, for each study. If a study ends the association, the client opens another for the rest.

The PACS sends the images straight to the C-MOVE destination. The gateway never receives them, and stores no state.

## Project layout

```
.
├── app.py                      # FastAPI app factory
├── config.py                   # Env-driven config
├── __version__.py
├── api/
│   ├── schemas.py              # Pydantic request/response models
│   └── endpoints.py            # FastAPI routers
├── services/
│   ├── dicom_client.py         # pynetdicom wrapper (C-FIND, C-MOVE)
│   ├── limited_socket.py       # Time limit on a PACS that stops part way
│   ├── qr_service.py           # Orchestration + filtering
│   └── study_mapper.py         # Dataset → DTO mapping
├── tests/                      # pytest suite
├── docs/                       # API reference and troubleshooting
├── samples/pacs/               # Two-Orthanc test harness (see its README)
└── Dockerfile
```

## Security

The gateway **does not authenticate** HTTP clients. Deploy it behind a reverse proxy or API gateway that enforces the authentication and authorisation your environment needs, as the [security policy](SECURITY.md) explains.

Each request supplies the PACS connection details (AE titles, address and port). The gateway stores no state, but its logs record the PACS address and port.

## Licence

The project uses the [MIT licence](./LICENSE).
