---
type: reference
audience: Security researchers reporting a vulnerability, and operators hardening a production deployment
---

# Security policy

## Supported versions

The maintainer makes fixes on `main` and releases them under new tags. Older tags do not receive back-ports.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities. Instead, report them privately through GitHub's [private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) feature on this repository.

We take security issues seriously and will investigate reports on a best-effort basis as soon as we're able. After triage we'll coordinate a fix and a disclosure timeline with the reporter.

## Deployment hardening

`dicom-qr-gateway` is a thin HTTP-to-DICOM translator. It performs **no authentication or authorisation** of HTTP clients, and it connects to whatever PACS address, port and AE titles a request supplies. Anyone who can reach the gateway can ask it to query any PACS it can reach, and to send studies to any destination that PACS knows.

When you deploy to production:

- Place the gateway **behind a reverse proxy** (nginx, traefik or an API gateway) that enforces TLS, authentication, rate limiting and request-size limits to suit your environment.
- Protect the network path to the PACS. The gateway does not support DICOM TLS, so patient data passes between it and the PACS [without encryption](docs/reference.md#limits), and the proxy does not cover that traffic.
- Restrict outbound access so that the gateway can only reach approved PACS hosts.
- Do not point the gateway at an archive that holds patient IDs from more than one issuer, unless that PACS returns the Issuer of Patient ID on every study. Without it, the gateway [cannot tell apart](docs/reference.md#issuer-check) two people who share an ID.
- Treat the logs as **sensitive**. They contain patient IDs and PACS endpoints, so store and send them with the same care.
- Leave `DICOM_DEBUG` off, because the detailed pynetdicom logs it turns on hold more patient data.
- Never expose the `/docs`, `/redoc` or `/openapi.json` endpoints on a public network without authentication.
- Run the container as the provided unprivileged `app` user, which is the default.
- Pin an immutable container image tag or digest.

## Reverse-proxy template (nginx)

The gateway deliberately comes **without** a reverse proxy, because every deployment has different needs for TLS termination, authentication, rate limits, IP allow-lists and a web application firewall (WAF). This snippet is only a starting point. Adapt it to your environment before you expose the gateway.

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

A `/qr` request stays open until its last C-MOVE ends, so set `proxy_read_timeout` longer than your slowest retrieve.

## What the gateway already does

- It validates every inbound request field with Pydantic. The rules cover the PACS address, port range, AE title characters, patient ID and modality codes.
- It accepts a patient ID only in printable ASCII, and checks that [every study returned](docs/reference.md#patient-id-check) has exactly that ID and the same [issuer](docs/reference.md#issuer-check). It stops the request if one does not.
- It never returns Python exception text or stack traces to HTTP clients. Unhandled errors return a generic message, with a `correlation_id` for operators to look up. The log entry leaves out the text of the error, because it can hold patient data. A 400 response does return the validation message and the value sent.
- It uses the native pynetdicom timeouts for each association, and does not change the process-wide socket default.
- It runs as a non-root user inside the provided Docker image.
