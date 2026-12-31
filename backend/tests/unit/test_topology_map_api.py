"""Topology Map router: permissions and error mapping (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from core.auth import get_current_user, verify_token
from core.database import get_db
from routers import topology_map as router
from services.ai_assistant.device_access import DeviceAccessDeniedError, DeviceNotFoundError
from services.topology_map.neighbors import TopologyMapError
from tests.unit._auth_helpers import token_payload


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_current_user] = lambda: MagicMock(id=1)
    app.dependency_overrides[verify_token] = lambda: token_payload(user_id=1)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    return TestClient(app)


@pytest.mark.parametrize(
    ("path", "allowed", "code"),
    [
        ("/topology-map/diagram", set(), 403),
        ("/topology-map/diagram", {("sources.nautobot", "read")}, 200),
        ("/topology-map/neighbors/live", {("sources.nautobot", "read")}, 403),
    ],
)
def test_permissions(path: str, allowed: set, code: int) -> None:
    rbac = MagicMock()
    rbac.has_permission.side_effect = lambda _user, resource, action: (resource, action) in allowed
    body = {"devices": []}
    if path.endswith("live"):
        body = {"source_id": "s", "device_name": "r1", "credential_id": 1}

    with (
        patch("core.auth._require_active_user_id", return_value=1),
        patch("core.auth.RBACService", return_value=rbac),
    ):
        assert _client().post(path, json=body).status_code == code


async def _raise(error: Exception):
    raise error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (DeviceAccessDeniedError(), 403),
        (DeviceNotFoundError(), 400),
        (TopologyMapError("no"), 400),
        (RuntimeError("secret text"), 500),
    ],
)
async def test_errors_are_mapped(error: Exception, code: int) -> None:
    with pytest.raises(HTTPException) as caught:
        await router._answer(_raise(error))

    assert caught.value.status_code == code
    assert "secret text" not in str(caught.value.detail)
