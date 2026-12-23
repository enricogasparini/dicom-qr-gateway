<!--
type: how-to
audience: Developers who want to try the gateway end to end without a real PACS
-->

# Sample PACS test harness

This `docker-compose.yml` starts **two cross-registered Orthanc servers**, so that you can try the `/q` and `/qr` endpoints end to end without real PACS infrastructure. Orthanc is an open-source PACS (medical image archive).

> **This is a test harness only.** It has no affiliation with the Orthanc project, and does not suit production use. Both servers run with authentication turned off.

## What you get

| Service | AE title | DICOM port | Web UI |
|---|---|---|---|
| `orthanc-a` | `ORTHANCA` | `4242` | http://localhost:8042 |
| `orthanc-b` | `ORTHANCB` | `4243` | http://localhost:8043 |

Each server knows the other as a DICOM modality, which is the Orthanc name for a remote DICOM system. A C-MOVE sent to `orthanc-a` with destination `ORTHANCB` really does transfer the studies.

Both also register a modality with the AE title `SCU`, so use `SCU` as `c_find_ae_title`.

## Run the harness

From the repository root, start both servers:

```bash
docker compose -f samples/pacs/docker-compose.yml up -d
```

1. Upload a test study to `orthanc-a` through its web UI on port 8042.
2. Start the gateway with `make run`.
3. Retrieve the study, with the patient ID from your test study:

```bash
curl -sS http://localhost:6000/qr \
  -H 'content-type: application/json' \
  -d '{
    "pacs_ip": "127.0.0.1",
    "pacs_port": 4242,
    "pacs_ae_title": "ORTHANCA",
    "c_find_ae_title": "SCU",
    "c_move_ae_title": "ORTHANCB",
    "patient_id": "1112223333"
  }'
```

The study then appears in the web UI of `orthanc-b`, on port 8043.

## Stop the harness

Docker volumes keep the studies between runs. Add `-v` to delete them too:

```bash
docker compose -f samples/pacs/docker-compose.yml down
```

## Update the Orthanc image

The Compose file pins the image to one stable release, so that every run behaves the same. Check [the image tags](https://hub.docker.com/r/orthancteam/orthanc/tags) for the newest one, and update `docker-compose.yml` as needed.
