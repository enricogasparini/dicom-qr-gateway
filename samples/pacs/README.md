# Sample PACS test harness

A `docker-compose.yml` that spins up **two cross-registered Orthanc
PACS instances** so you can exercise the gateway's `/q` and `/qr`
endpoints end-to-end without real PACS infrastructure.

> **Test harness only.** Not affiliated with the Orthanc project, and
> not suitable for production use.

## What you get

| Service     | AE title   | DICOM port | Web UI               |
|-------------|------------|------------|----------------------|
| `orthanc-a` | `ORTHANCA` | `4242`     | http://localhost:8042 |
| `orthanc-b` | `ORTHANCB` | `4243`     | http://localhost:8043 |

Both instances know each other as DICOM modalities, which means a
C-MOVE issued against `orthanc-a` with destination `ORTHANCB` will
actually transfer studies.

## Usage

```bash
docker compose -f samples/pacs/docker-compose.yml up -d
# upload a test study via the web UI at :8042
# then point the gateway at orthanc-a and /qr to ORTHANCB
```

## Updating the Orthanc image

The image is pinned to a specific stable release for reproducibility.
Check https://hub.docker.com/r/orthancteam/orthanc/tags for the newest
tag and update `docker-compose.yml` as needed.
