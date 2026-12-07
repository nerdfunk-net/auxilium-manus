"""Environment-driven configuration for the TTP shim."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

# The shim runs whatever template it is sent: refuse a guessable token.
MIN_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class ShimSettings:
    token: str
    max_concurrent_jobs: int
    job_timeout_seconds: float


@lru_cache
def get_settings() -> ShimSettings:
    token = os.environ.get("TTP_SHIM_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"TTP_SHIM_TOKEN must be set and at least {MIN_TOKEN_LENGTH} characters "
            "(openssl rand -hex 32)"
        )
    return ShimSettings(
        token=token,
        max_concurrent_jobs=int(os.environ.get("TTP_SHIM_MAX_CONCURRENT_JOBS", "4")),
        job_timeout_seconds=float(os.environ.get("TTP_SHIM_JOB_TIMEOUT_SECONDS", "60")),
    )
