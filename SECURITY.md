# Security Policy

## Supported versions

Only the latest `main` branch and the most recently tagged release are
actively maintained.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security
vulnerabilities. Instead, report them privately via GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
feature on this repository.

We will acknowledge receipt within 5 business days and aim to provide
a fix or mitigation within 30 days for high-severity issues.

## Deployment hardening

`dicom-qr-gateway` is a thin HTTP-to-DICOM translator. It performs **no
authentication or authorization** of HTTP clients, and it forwards
connection details (IP, AE titles) supplied in each request to a PACS.

When deploying in production:

- Place the gateway **behind a reverse proxy** (nginx, traefik, an API
  gateway, …) that enforces TLS, authentication, rate limiting and
  request-size limits appropriate for your environment.
- Restrict outbound access so the gateway can only reach approved PACS
  hosts.
- Treat the gateway's logs as **sensitive**: they contain Patient IDs
  and PACS endpoints. Store and ship them accordingly.
- Never expose the `/docs`, `/redoc`, or `/openapi.json` endpoints on a
  public network without authentication.
- Run the container as the provided unprivileged `app` user (default).
- Pin an immutable container image tag / digest in production.

## What the gateway already does

- Validates all inbound request fields with Pydantic (IP, port range,
  AE title charset, patient ID, modality codes).
- Never returns Python exception text or stack traces to HTTP clients;
  unhandled errors return a generic message with a `correlation_id`
  for operator lookup.
- Uses pynetdicom's native per-association timeouts; no mutation of
  the process-wide socket default.
- Runs as a non-root user inside the provided Docker image.
