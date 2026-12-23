---
type: reference
audience: Developers calling the API, and operators configuring the gateway
---

# API and configuration reference

This reference covers the code on `main`, which can be ahead of the latest release. The [changelog](../CHANGELOG.md) lists what differs from version 1.0.0. The [glossary](#glossary) explains the DICOM terms.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /q` | C-FIND query, with no retrieval |
| `POST /qr` | C-FIND query, then C-MOVE of the matching studies |
| `GET /health` | Liveness: `{"status": "ok", "message": "Service is healthy"}`. It does not contact a PACS |
| `GET /version` | Gateway version: `{"version": "1.0.0"}` |
| `GET /docs`, `GET /redoc`, `GET /openapi.json` | OpenAPI documentation |

## Query only: `POST /q`

### Request

| Field | Type | Required | Description |
|---|---|---|---|
| `pacs_ip` | string | yes | IPv4 address or hostname of the PACS. Validation also accepts IPv6, but [the connection fails](#limits) |
| `pacs_port` | integer, 1 to 65535 | yes | TCP port of the PACS |
| `pacs_ae_title` | string, 1 to 16 characters | yes | AE title of the PACS |
| `c_find_ae_title` | string, 1 to 16 characters | yes | AE title that the gateway uses as the C-FIND SCU, and as the C-MOVE SCU for `/qr` |
| `patient_id` | string, 1 to 64 characters | yes | Patient ID, without `*`, `?`, `\` or control characters |
| `modalities` | string array | no | Restrict by modality, such as `["CT","MR"]`. The gateway converts the codes to upper case |
| `max_years_old` | integer, 1 to 200 | no | Drop studies older than this many years, and studies with no valid date |
| `max_results` | integer, 1 to 1000 | no | Return at most this many of the most recent studies. Undated studies are the first to go |

AE titles may hold letters, digits, spaces, `_`, `-` and `.` only. The gateway trims white space from both ends of every string, and rejects unknown fields.

### Response

A match returns 200, with the newest study first and any undated studies last:

```json
{
  "operation": "C-FIND",
  "status": "ok",
  "patient_id": "1112223333",
  "study_details": [
    {
      "PatientName": "DOE^JOHN",
      "PatientID": "1112223333",
      "DateOfBirth": "19700101",
      "StudyInstanceUID": "1.2.3.4",
      "StudyDescription": "CT ABDOMEN",
      "ModalitiesInStudy": ["CT"],
      "StudyDate": "20240101",
      "StudyTime": "120000",
      "AccessionNumber": "ACC-1",
      "ReferringPhysicianName": "REF^MD",
      "PerformingPhysicianName": "PERF^MD",
      "InstitutionName": "Hospital"
    }
  ]
}
```

A field that the PACS does not return is an empty string, or an empty list for `ModalitiesInStudy`.

## Query and retrieve: `POST /qr`

The request takes the same fields as `/q`, plus one more:

| Field | Type | Required | Description |
|---|---|---|---|
| `c_move_ae_title` | string, 1 to 16 characters | yes | AE title of the C-MOVE destination, which the PACS must know |

The response has the same shape for 200 and 207:

```json
{
  "operation": "C-MOVE",
  "status": "ok",
  "message": "Operation completed successfully",
  "success_count": 2,
  "total_count": 2,
  "patient_id": "1112223333",
  "study_details": [ /* ... */ ]
}
```

For 207, `status` is `partial` and `message` gives the outcome:

| `message` | Meaning |
|---|---|
| `Operation completed with warnings` | The destination stored every study in full, but at least one with warnings |
| `Operation completed with errors` | The destination stored at least one study in full, but not all of them |

`success_count` leaves out studies stored with warnings, so it can be 0 in a 207. The response does not name the studies that failed or had warnings, but the gateway logs the UID of each one.

When the PACS confirms no study as stored in full, `/qr` returns 502 with the error body below, which has no counts or `study_details`. Some images may still have reached the destination.

## Status codes

| Code | Meaning |
|---|---|
| 200 | Success |
| 207 | The destination stored at least one study in full, but some studies failed or had warnings |
| 400 | Invalid request. The `errors` list names each field, the problem and the value sent |
| 404 | No studies matched the query |
| 500 | Unexpected server error |
| 502 | The DICOM operation failed, such as a rejected association, a network error or a retrieve in which the PACS confirmed no study as stored in full |

Every response has an `X-Correlation-ID` header. The bodies of 400, 500 and 502 responses also carry a `correlation_id`, but the body of a 404 does not. For 500 and 502, use the ID to find the error in the server logs. The gateway does not log the reason for a 400, so read its `errors` list instead.

An error body has this form:

```json
{
  "operation": "C-FIND",
  "status": "error",
  "message": "association rejected by PACS",
  "correlation_id": "0123456789abcdef0123456789abcdef"
}
```

## Configuration

Environment variables hold all the settings, and the gateway reads them at startup:

| Variable | Default | Description |
|---|---|---|
| `DICOM_DEBUG` | `false` | Detailed logs. Sets the application and pynetdicom to `DEBUG` |
| `LOG_TO_CONSOLE` | `true` | Writes logs to the console, on standard error. With `false`, Python still prints warnings and errors there |
| `ACSE_TIMEOUT` | `10` | Association negotiation timeout, in seconds |
| `DIMSE_TIMEOUT` | `10` | Longest wait for each DIMSE message, in seconds |
| `NETWORK_TIMEOUT` | `10` | Low-level network timeout, in seconds |
| `CONNECTION_TIMEOUT` | `10` | TCP connection timeout, in seconds |

For the two switches, `true`, `1`, `yes` and `on` mean on, and any other value means off. If a timeout is empty or not a whole number, the gateway uses the default.

The port is not a setting. `make run` and the Docker image both pass `--port 6000` to uvicorn.

## Limits

| Limit | Effect |
|---|---|
| Queries use the Study Root model at study level, by patient ID only | No search by accession number, date or name |
| A PACS answers `0xFF01` when it does not support an optional key, such as the one for `modalities` | The gateway applies `modalities` to those matches itself, and returns 502 if one names no modality. Other fields may be empty |
| pynetdicom 2.x opens IPv4 sockets only | A request with an IPv6 address passes validation, then returns 502 |
| `/qr` keeps the HTTP request open until the last C-MOVE ends | A client or proxy with a short timeout may give up first |
| A C-MOVE that gets no response within `DIMSE_TIMEOUT` ends the association | That study and all those after it count as failed |
| `success_count` counts only a C-MOVE that ends with `0x0000` | A study that ends with `0xB000` and a failed count of 0 has warnings. A study with any other status, or with no failed count, counts as failed |
| The gateway does not support DICOM TLS | The gateway sends PACS traffic without encryption |

## Glossary

| Term | Meaning |
|---|---|
| ACSE | Association Control Service Element, the part of DICOM that opens and closes associations |
| AE | Application Entity, a DICOM system on the network. Its AE title is its name |
| Association | The connection that two DICOM systems negotiate before they exchange messages |
| C-FIND | The DICOM operation that searches a PACS |
| C-MOVE | The DICOM operation that asks a PACS to send studies to a destination |
| CI | Continuous integration, the checks that GitHub Actions runs on each change |
| CT, MR | Computed tomography and magnetic resonance, two kinds of scan |
| DICOM | Digital Imaging and Communications in Medicine, the standard for medical images and the network messages that move them |
| DIMSE | DICOM Message Service Element, the message protocol behind C-FIND and C-MOVE |
| Modality | A type of imaging, such as CT or MR. Orthanc also uses the word for a remote DICOM system |
| PACS | Picture Archiving and Communication System, which stores medical images |
| QR | Query/Retrieve, the DICOM service that C-FIND and C-MOVE belong to |
| SCU | Service Class User, the side that makes a DICOM request |
| TLS | Transport Layer Security, which encrypts network traffic |
| UID | Unique identifier, such as the one that names each study |
