# DICOM Query/Retrieve (QR) API

A RESTful API service for performing DICOM Query/Retrieve operations against PACS systems.

## Quick Release Workflow

To make releases simple and consistent, use the release script:

```bash
# Linux/Mac
./release.sh

# Windows (PowerShell)
.\release.ps1
```

The release script will:
1. Check for uncommitted changes and commit them if needed
2. Show you recent commits since the last release  
3. Help you choose the right version number (patch/minor/major)
4. Create and push the git tag
5. Trigger the CI/CD pipeline automatically (builds only run on tags)

**Note:** The CI/CD pipeline only builds Docker images when you create a new version tag. Regular commits to main won't trigger builds.

### Configuration

The release script uses settings from `release.config`. This file contains project-specific variables:
- `PROJECT_NAME` - Project display name
- `REGISTRY_URL` - Container registry URL
- `REPO_OWNER` - Repository owner
- `REPO_NAME` - Repository name
- `IMAGE_NAME` - Docker image name
- `DEFAULT_BRANCH` - Main branch name

This makes the release script reusable across multiple projects.

## Overview

This API enables easy integration with DICOM PACS systems by providing HTTP endpoints for:
- Query operations (C-FIND) to search for studies by patient ID
- Retrieve operations (C-MOVE) to transfer studies to a destination AE

The service is packaged as a Docker container with multiple deployment options including standalone and behind Nginx reverse proxy.

## Features

- **C-FIND Operations**: Query PACS systems for studies by patient ID
- **C-MOVE Operations**: Retrieve studies from PACS systems
- **Filtering Capabilities**:
  - By modality (CT, MR, CR, etc.)
  - By study age (maximum years old)
  - Limited result count
- **Robust Error Handling**: Comprehensive error responses for common DICOM network issues
- **Timeout Management**: Configurable connection timeouts to prevent hanging operations
- **Detailed Logging**: Configurable logging verbosity
- **Swagger Documentation**: Interactive API documentation

## API Endpoints

### 1. `/qr` (POST)
Performs both C-FIND (query) and C-MOVE (retrieve) operations

### 2. `/q` (POST)
Performs C-FIND (query) operations only, without retrieving studies

### 3. `/health` (GET)
Simple health check endpoint for monitoring

### 4. `/version` (GET)
Returns the current API version

## API Documentation

Full Swagger/OpenAPI documentation is available at the `/docs/` endpoint when the service is running.

### Request Payload

```json
{
  "pacs_ip": "192.168.1.100",
  "pacs_port": 104,
  "pacs_ae_title": "PACS",
  "c_find_ae_title": "FIND_SCU",
  "c_move_ae_title": "MOVE_SCU",
  "patient_id": "12345678",
  "modalities": ["CT", "MR"],
  "max_years_old": 5,
  "max_results": 10
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| pacs_ip | string | Yes | IP address of the PACS system |
| pacs_port | integer | Yes | Port number of the PACS system |
| pacs_ae_title | string | Yes | AE title of the PACS system |
| c_find_ae_title | string | Yes | AE title for the C-FIND operation |
| c_move_ae_title | string | Yes | AE title for the C-MOVE operation |
| patient_id | string | Yes | ID of the patient |
| modalities | array | No | List of modalities to filter the studies (e.g., ["CT", "MR"]) |
| max_years_old | integer | No | Maximum number of years old for the studies |
| max_results | integer | No | Maximum number of results to return |

### Response Format

Successful response from `/qr` endpoint:

```json
{
  "operation": "C-MOVE",
  "status": "ok",
  "message": "Operation completed successfully",
  "success_count": 2,
  "total_count": 2,
  "patient_id": "12345678",
  "study_details": [
    {
      "PatientName": "John Doe",
      "PatientID": "12345678",
      "DateOfBirth": "19700101",
      "StudyDescription": "CT Abdomen",
      "ModalitiesInStudy": ["CT"],
      "StudyDate": "20220101",
      "StudyTime": "120000",
      "AccessionNumber": "123456789",
      "ReferringPhysicianName": "Dr. Smith",
      "PerformingPhysicianName": "Dr. Jones",
      "InstitutionName": "General Hospital"
    }
  ]
}
```

## Deployment Options

### 1. Standalone Mode

```bash
docker-compose -f docker-compose-standalone.yml up -d
```

This deploys the API service directly accessible on port 8888.

### 2. With Nginx Reverse Proxy

```bash
docker-compose -f docker-compose-nginx.yml up -d
```

This deploys the API service behind an Nginx reverse proxy accessible on port 8888, with HTTPS support on port 443.


## Configuration

The following environment variables can be configured:

| Variable | Default | Description |
|----------|---------|-------------|
| DICOM_DEBUG | False | Enable debug logging |
| CONNECTION_TIMEOUT | 10 | Socket timeout in seconds |
| LOG_TO_CONSOLE | False | Output logs to console |
| FLASK_ENV | production | Application environment |

## CI/CD Pipeline

The repository includes a GitLab CI/CD pipeline that:
- Builds the Docker image
- Tags images with version and latest
- Pushes to a registry

To use the pipeline:
1. Configure a GitLab runner with Docker capability
2. Set up registry credentials in GitLab settings
3. Pipeline will trigger on pushes to main branch or tags

## Development Environment

### Requirements

- Python 3.11+
- Docker and Docker Compose
- DICOM PACS system for testing (sample provided in samples/pacs/)

### Usage Example

```python
import requests

# API endpoint (adjust the URL to match your deployment)
url = 'http://localhost:8888/q'

# Create payload
payload = {
    "pacs_ip": "172.18.0.5",
    "pacs_port": 4242,
    "pacs_ae_title": "ORTHANCA",
    "c_find_ae_title": "SCU",
    "c_move_ae_title": "ORTHANCB",
    "patient_id": "1112223333",
    "modalities": ["CR", "MR"],
    "max_years_old": 50,
    "max_results": 2
}

# Send request
response = requests.post(url, json=payload)
print(response.json())
```

## Testing

A sample PACS environment for testing is provided in the samples/pacs directory.

```bash
cd samples/pacs
docker-compose up -d
```

## License

Proprietary - All rights reserved

## Project Status

Active development