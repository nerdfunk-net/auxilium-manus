"""A Nautobot config context assigned to the lab devices, removed afterwards.

Workflows such as Set SNMP Config and Set Credentials read their desired state from the config
context of each device. The test creates one context (``itest-<uuid>``, a high weight so it wins a
merge with any existing context) for the devices it names and deletes it in ``finally``; the lab's
own contexts are not touched. This is a Nautobot write (REST), so tests using it carry
``mutations``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from tests.integration.helpers import env as env_helpers

TIMEOUT_SECONDS = 30.0
WEIGHT = 5000


def _client() -> httpx.Client:
    cfg = env_helpers.nautobot()
    return httpx.Client(
        base_url=f"{cfg.url.rstrip('/')}/api",
        headers={"Authorization": f"Token {cfg.token}", "Accept": "application/json"},
        timeout=TIMEOUT_SECONDS,
        verify=cfg.verify_ssl,
    )


def _device_ids(client: httpx.Client, names: frozenset[str]) -> list[str]:
    ids = []
    for name in sorted(names):
        rows = client.get("/dcim/devices/", params={"name": name}).raise_for_status().json()
        (row,) = rows["results"]
        ids.append(row["id"])
    return ids


@contextmanager
def config_context(device_names: frozenset[str], data: dict[str, Any]) -> Iterator[str]:
    """Yield the context name while it exists; it is deleted when the block ends."""
    name = f"itest-{uuid.uuid4().hex[:10]}"
    with _client() as client:
        created = client.post(
            "/extras/config-contexts/",
            json={
                "name": name,
                "weight": WEIGHT,
                "is_active": True,
                "data": data,
                "devices": _device_ids(client, device_names),
            },
        )
        created.raise_for_status()
        context_id = created.json()["id"]
        try:
            yield name
        finally:
            client.delete(f"/extras/config-contexts/{context_id}/")
