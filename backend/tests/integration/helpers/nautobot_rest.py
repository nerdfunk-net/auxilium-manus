"""Read and clean up the lab Nautobot directly (REST), outside the app.

The write tests prove what a step did by asking Nautobot, not the step, and remove every device
they created in ``finally``. Only devices whose name starts with ``itest-`` are ever deleted.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from tests.integration.helpers import env as env_helpers

TIMEOUT_SECONDS = 30.0
PREFIX = "itest-"


def _client() -> httpx.Client:
    cfg = env_helpers.nautobot()
    return httpx.Client(
        base_url=f"{cfg.url.rstrip('/')}/api",
        headers={"Authorization": f"Token {cfg.token}", "Accept": "application/json"},
        timeout=TIMEOUT_SECONDS,
        verify=cfg.verify_ssl,
    )


def device(name: str) -> dict[str, Any] | None:
    """The device called ``name`` (references expanded one level), or ``None``."""
    with _client() as client:
        rows = client.get("/dcim/devices/", params={"name": name, "depth": 1}).json()["results"]
    return rows[0] if rows else None


def new_device_name() -> str:
    return f"{PREFIX}{uuid.uuid4().hex[:8]}"


@contextmanager
def cleanup_devices(*names: str) -> Iterator[None]:
    """Delete the named devices when the block ends, whatever happened inside."""
    try:
        yield
    finally:
        with _client() as client:
            for name in names:
                assert name.startswith(PREFIX), f"refusing to delete {name!r}"
                for row in client.get("/dcim/devices/", params={"name": name}).json()["results"]:
                    client.delete(f"/dcim/devices/{row['id']}/")
