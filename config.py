"""Application configuration sourced from environment variables.

All values are loaded on import as simple module-level constants. No
side effects (e.g. socket timeouts, logging configuration) happen at
import time; those are applied explicitly by ``app.configure_logging``
and by the DICOM client.
"""

from __future__ import annotations

import logging
import os


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value > 0:
        return value
    logging.getLogger(__name__).warning(
        "%s=%r is not a whole number above 0; falling back to %d", name, raw, default
    )
    return default


# Logging
DICOM_DEBUG: bool = _env_bool("DICOM_DEBUG", False)
LOG_TO_CONSOLE: bool = _env_bool("LOG_TO_CONSOLE", True)
LOG_LEVEL: int = logging.DEBUG if DICOM_DEBUG else logging.INFO
LOG_FORMAT: str = "%(asctime)s %(levelname)s %(name)s: %(message)s"

# DICOM network timeouts (seconds). These are applied per-association by
# the DICOM client and never mutate global socket state.
ACSE_TIMEOUT: int = _env_int("ACSE_TIMEOUT", 10)
DIMSE_TIMEOUT: int = _env_int("DIMSE_TIMEOUT", 10)
NETWORK_TIMEOUT: int = _env_int("NETWORK_TIMEOUT", 10)
CONNECTION_TIMEOUT: int = _env_int("CONNECTION_TIMEOUT", 10)
