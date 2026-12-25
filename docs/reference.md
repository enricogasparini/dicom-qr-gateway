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
| `pacs_ip` | string | yes | IPv4 address or hostname of the PACS. An [IPv6 address](#limits) returns 400 |
| `pacs_port` | integer, 1 to 65535 | yes | TCP port of the PACS |
| `pacs_ae_title` | string, 1 to 16 characters | yes | AE title of the PACS |
| `c_find_ae_title` | string, 1 to 16 characters | yes | AE title that the gateway uses as the C-FIND SCU, and as the C-MOVE SCU for `/qr` |
| `patient_id` | string, 1 to 64 characters | yes | Patient ID, in [printable ASCII](#patient-id-check) without `*`, `?` or `\` |
| `modalities` | string array | no | Restrict by modality, such as `["CT","MR"]`. The gateway converts the codes to upper case, and checks each study that the PACS returns |
| `max_years_old` | integer, 1 to 200 | no | Drop studies older than this many years, and studies with no valid date |
| `max_results` | integer, 1 to 1000 | no | Return at most this many of the most recent studies. Undated studies are the first to go |

AE titles may hold letters, digits, spaces, `_`, `-` and `.` only. The gateway trims white space from both ends of every string, and rejects unknown fields.

### Response

A match returns 200, with the newest study first by date and time. Studies with no valid time come last for their day, and undated studies come last of all:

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

### Patient ID check

The gateway sends the patient ID exactly as the request gives it, so it accepts printable ASCII only. DICOM treats `*` and `?` as wildcards and `\` as a separator, and the query declares no character set for accented or other letters.

Every study that the PACS returns must carry the same patient ID. The gateway compares each character, including case and leading zeros, and ignores only the spaces at either end. `AB-123` does not match `ab-123`, and `00123` does not match `123`.

If one study has a different patient ID, or none, the whole request returns 502 and `/qr` retrieves nothing. The gateway makes this check before it applies any filter. The message and the gateway's own log lines never contain the other ID, but the pynetdicom logs that `DICOM_DEBUG` turns on do.

### Issuer check

A patient ID is unique only within the organisation that issued it, so two people can share one in an archive that serves several sites. The gateway asks the PACS for the Issuer of Patient ID, and returns 502 if the studies do not all have the same one. `/qr` then retrieves nothing.

| Issuers that the PACS returns | Result |
|---|---|
| The same issuer on every study | Accepted |
| Two or more issuers | 502 |
| An issuer on some studies and none on others | 502, because the others could belong to someone else |
| No issuer on any study | Accepted. The gateway cannot tell whether two people share the ID |

The gateway ignores spaces at either end of an issuer, and compares the rest exactly. It cannot tell you which issuer it found, or let you ask for one.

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
  "warning_count": 0,
  "unconfirmed_count": 0,
  "total_count": 2,
  "patient_id": "1112223333",
  "study_details": [ /* ... */ ]
}
```

For 207, `status` is `partial` and `message` gives the outcome:

| `message` | Meaning |
|---|---|
| `Operation completed with warnings` | The destination stored every study in full, but at least one with warnings |
| `Operation completed, but not every study is confirmed as stored` | No study failed, but for at least one the PACS did not say how many images it sent. Check the destination |
| `Operation completed with errors` | At least one study failed, but the destination stored at least one in full, or may have |

Use the counts rather than the message text in a client:

| Field | Counts the studies that |
|---|---|
| `success_count` | the destination stored in full, with no warning. It can be 0 in a 207 |
| `warning_count` | the destination stored in full, but with warnings |
| `unconfirmed_count` | did not fail, but the PACS did not say how many images it sent |
| `total_count` | the gateway asked for. The studies in none of the other counts failed |

The response does not name the studies that failed, had warnings or lack confirmation, but the gateway logs the UID of each.

When every study fails, `/qr` returns 502 with the error body below, which has no counts or `study_details`. Some images may still have reached the destination.

### How the gateway judges a retrieve

A PACS can report success when it sent no images, so the gateway also reads the counts that come with the final status. The progress responses come while the retrieve is still running, so the gateway takes only two facts from them: that an image failed, or that at least one arrived.

| Final status | Counts | Result |
|---|---|---|
| `0x0000` | At least one image completed | Stored |
| `0x0000` | No completed count, but a progress response had one above 0 | Stored |
| `0x0000` | No completed count, and no progress response had one above 0 | Unconfirmed |
| `0xB000` | A failed count of 0, and at least one image completed or gave a warning | Stored with warnings |
| `0xB000` | A failed count of 0, with no completed or warning count | Unconfirmed |
| Any | An image failed, in the final or any progress response | Failed |
| Any other case | Any | Failed |

The C-MOVEs share one association. If a study times out, or the PACS ends the association, only that study fails. The gateway opens a new association for the studies after it, and sends no study twice.

If the new association does not open, or three studies in a row fail in this way, the gateway stops. The studies that are left count as failed. The logs name each of them.

## Status codes

| Code | Meaning |
|---|---|
| 200 | Success |
| 207 | The destination stored at least one study in full, or may have, but the response is not a clean success |
| 400 | Invalid request. The `errors` list names each field, the problem and the value sent. A number such as `Infinity` comes back as a string, and a body not sent as `application/json` as the name of its type |
| 404 | No studies matched the query |
| 500 | Unexpected server error |
| 502 | The DICOM operation failed. Examples are a rejected association, a failed connection, a timeout, a study for a different patient ID or issuer, and a retrieve in which every study failed |

Every response has an `X-Correlation-ID` header. The bodies of 400, 500 and 502 responses also carry a `correlation_id`, but the body of a 404 does not. For 500 and 502, use the ID to find the error in the server logs. For a 500, the log gives the type of error and its place in the code, but not its text, which could hold patient data. The gateway does not log the reason for a 400, so read its `errors` list instead.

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
| `NETWORK_TIMEOUT` | `10` | Longest pause of the PACS part way through a message, in seconds. A slow PACS that still takes or sends data does not reach it |
| `CONNECTION_TIMEOUT` | `10` | TCP connection timeout, in seconds |

For the two switches, `true`, `1`, `yes` and `on` mean on, and any other value means off. If a timeout is empty or not a whole number above 0, the gateway uses the default.

The port is not a setting. `make run` and the Docker image both pass `--port 6000` to uvicorn.

## Limits

| Limit | Effect |
|---|---|
| Queries use the Study Root model at study level, by patient ID only | No search by accession number, date or name |
| A PACS can ignore an optional key, such as the one for `modalities` | The gateway applies `modalities` to every study itself, and returns 502 if one names no modality. Other fields may be empty |
| The gateway sends several `modalities` as one list, and DICOM does not define how a PACS must match a list in that field | A PACS that reads the list as one value may return no studies, and the gateway then answers 404. Send one modality for each request to such a PACS |
| Some PACS return no Issuer of Patient ID | The gateway cannot tell apart [two people who share an ID](#issuer-check). Do not use it with such an archive if that archive holds IDs from more than one issuer |
| The request cannot name an issuer | If only one issuer has studies, the gateway returns them, even if you meant a patient of another issuer |
| pynetdicom 2.x opens IPv4 sockets only | An IPv6 `pacs_ip` returns 400. A hostname must resolve to an IPv4 address |
| `/qr` keeps the HTTP request open until the last C-MOVE ends | A client or proxy with a short timeout may give up first |
| A C-MOVE that gets no response within `DIMSE_TIMEOUT` ends the association | That study counts as failed, though its images may still arrive. The gateway never asks for it again, and [opens a new association](#how-the-gateway-judges-a-retrieve) for the rest. Each such study adds up to `DIMSE_TIMEOUT` to the request, and the gateway stops after three in a row |
| The gateway does not support DICOM TLS | The gateway sends PACS traffic without encryption |

## Glossary

| Term | Meaning |
|---|---|
| ACSE | Association Control Service Element, the part of DICOM that opens and closes associations |
| AE | Application Entity, a DICOM system on the network. Its AE title is its name |
| ASCII | American Standard Code for Information Interchange, the basic Latin letters, digits and symbols |
| Association | The connection that two DICOM systems negotiate before they exchange messages |
| C-FIND | The DICOM operation that searches a PACS |
| C-MOVE | The DICOM operation that asks a PACS to send studies to a destination |
| CI | Continuous integration, the checks that GitHub Actions runs on each change |
| CT, MR | Computed tomography and magnetic resonance, two kinds of scan |
| DICOM | Digital Imaging and Communications in Medicine, the standard for medical images and the network messages that move them |
| DIMSE | DICOM Message Service Element, the message protocol behind C-FIND and C-MOVE |
| Issuer of Patient ID | The DICOM field that names the organisation that issued a patient ID |
| Modality | A type of imaging, such as CT or MR. Orthanc also uses the word for a remote DICOM system |
| PACS | Picture Archiving and Communication System, which stores medical images |
| QR | Query/Retrieve, the DICOM service that C-FIND and C-MOVE belong to |
| SCU | Service Class User, the side that makes a DICOM request |
| TLS | Transport Layer Security, which encrypts network traffic |
| UID | Unique identifier, such as the one that names each study |
