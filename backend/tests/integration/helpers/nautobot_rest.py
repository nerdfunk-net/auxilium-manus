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


def get(path: str, **params: Any) -> list[dict[str, Any]]:
    """The rows of one list endpoint."""
    with _client() as client:
        response = client.get(path, params=params)
        response.raise_for_status()
        return response.json()["results"]


def _create(client: httpx.Client, path: str, body: dict[str, Any]) -> str:
    response = client.post(path, json=body)
    response.raise_for_status()
    return response.json()["id"]


@contextmanager
def scratch_namespaces(prefix: str, count: int = 2) -> Iterator[list[tuple[str, str, str]]]:
    """``count`` new namespaces, each holding ``prefix``: ``(name, namespace id, prefix id)``.

    Whatever addresses a test created in them is deleted with them. Enter this block before
    ``cleanup_devices`` so the devices are deleted first.
    """
    created: list[tuple[str, str, str]] = []
    with _client() as client:
        try:
            for _ in range(count):
                name = new_device_name()
                namespace_id = _create(client, "/ipam/namespaces/", {"name": name})
                created.append((name, namespace_id, ""))
                body = {"prefix": prefix, "namespace": namespace_id, "status": "Active"}
                created[-1] = (name, namespace_id, _create(client, "/ipam/prefixes/", body))
            yield created
        finally:
            for _, namespace_id, prefix_id in created:
                for row in get("/ipam/ip-addresses/", namespace=namespace_id):
                    client.delete(f"/ipam/ip-addresses/{row['id']}/").raise_for_status()
                if prefix_id:
                    client.delete(f"/ipam/prefixes/{prefix_id}/").raise_for_status()
                client.delete(f"/ipam/namespaces/{namespace_id}/").raise_for_status()
