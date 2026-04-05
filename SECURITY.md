# Security Policy

## Supported versions

Fixes are made on `main` and shipped as new tagged releases. Older
tags do not receive back-ports.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security
vulnerabilities. Instead, report them privately via GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
feature on this repository.

We take security issues seriously and will investigate reports on a
best-effort basis as soon as we're able. After triage we'll coordinate
a fix and a disclosure timeline with the reporter.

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

## Reverse-proxy template (nginx)

The gateway intentionally ships **without** a reverse proxy — every
deployment has different requirements (TLS termination, authN, rate
limits, IP allow-lists, WAF). The snippet below is a *starting point*
only; adapt it to your environment before exposing the gateway.

```nginx
server {
    listen 443 ssl http2;
    server_name dicom-qr.example.com;

    ssl_certificate     /etc/ssl/certs/dicom-qr.crt;
    ssl_certificate_key /etc/ssl/private/dicom-qr.key;

    # Request-size + timeouts
    client_max_body_size 1M;
    proxy_connect_timeout 10s;
    proxy_send_timeout    30s;
    proxy_read_timeout    60s;

    # Security headers
    add_header X-Frame-Options        "SAMEORIGIN"  always;
    add_header X-Content-Type-Options "nosniff"     always;
    add_header Referrer-Policy        "no-referrer" always;
    add_header Strict-Transport-Security "max-age=31536000" always;

    # Authentication — pick one appropriate for your environment:
    #   auth_basic            "dicom-qr-gateway";
    #   auth_basic_user_file  /etc/nginx/.htpasswd;
    # or forward-auth to an OIDC/OAuth2 proxy, mTLS, etc.

    # Rate limiting (declare `limit_req_zone` in the http{} block)
    # limit_req zone=dicom_qr burst=20 nodelay;

    location / {
        proxy_pass http://dicom-qr-api:6000;
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Do not expose interactive docs on public endpoints
    location ~ ^/(docs|redoc|openapi\.json)$ {
        return 404;
    }
}
```

## What the gateway already does

- Validates all inbound request fields with Pydantic (IP, port range,
  AE title charset, patient ID, modality codes).
- Never returns Python exception text or stack traces to HTTP clients;
  unhandled errors return a generic message with a `correlation_id`
  for operator lookup.
- Uses pynetdicom's native per-association timeouts; no mutation of
  the process-wide socket default.
- Runs as a non-root user inside the provided Docker image.
