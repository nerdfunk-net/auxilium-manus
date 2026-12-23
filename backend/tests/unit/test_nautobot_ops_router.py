"""Nautobot preview routes: a malformed filter value is a 400 with its message, not a 500."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from _auth_helpers import make_auth_db, token_payload
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.auth import get_current_user, verify_token
from core.database import get_db
from core.domain_exceptions import DomainError, InvalidFilterInputError
from core.models.users import User
from models.sources_nautobot import LogicalCondition
from routers.sources.nautobot import ops
from services.auth.rbac_service import RBACService
from services.sources.nautobot.evaluator import InventoryEvaluationError


def _invalid_condition() -> ValidationError:
    try:
        LogicalCondition(field="contact_team", operator="equals", value="noc")
    except ValidationError as exc:
        return exc
    raise AssertionError("expected a validation error")


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: True)
    monkeypatch.setattr(ops, "nautobot_credentials_from_source_ref", lambda *_a, **_k: MagicMock())
    service = MagicMock()
    monkeypatch.setattr(ops, "_build_source_service", lambda *_a, **_k: service)
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(ops.router, prefix="/api")
    user = User(username="t", password_hash="h", is_active=True)
    user.id = 1
    app.dependency_overrides[verify_token] = lambda: token_payload()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: make_auth_db()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, service


def _preview_path(client: TestClient) -> str:
    for route in ops.router.routes:
        if getattr(route, "path", "").endswith("/preview"):
            return "/api" + route.path
    raise AssertionError("preview route not found")


_BODY = {
    "source_id": "lab",
    "operations": [
        {
            "operation_type": "AND",
            "conditions": [
                {"field": "prefix", "operator": "equals", "value": "10.0.0.0/8\"}"}
            ],
            "nested_operations": [],
        }
    ],
}


def test_preview_with_malformed_cidr_is_400_with_message(ctx):
    client, service = ctx
    service.preview_inventory = AsyncMock(side_effect=InvalidFilterInputError("invalid IP prefix"))
    response = client.post(_preview_path(client), json=_BODY)
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid IP prefix"


def test_other_errors_still_do_not_leak_text(ctx):
    client, service = ctx
    service.preview_inventory = AsyncMock(side_effect=RuntimeError("secret internal detail"))
    response = client.post(_preview_path(client), json=_BODY)
    assert response.status_code == 500
    assert "secret internal detail" not in response.text


def test_location_types_listing_maps_rest_payload(ctx, monkeypatch):
    client, _service = ctx
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    types_service = MagicMock()
    types_service.list_location_types = AsyncMock(
        return_value=[
            {"id": "1", "name": "Country", "display": "Country", "parent": None},
            {
                "id": "2",
                "name": "State",
                "display": "Country → State",
                "parent": {"name": "Country"},
                "nestable": True,
            },
            {"id": "3", "name": ""},
            {"name": "NoId"},
        ]
    )
    monkeypatch.setattr(ops, "_build_location_types_service", lambda *_a, **_k: types_service)

    response = client.get("/api/sources/nautobot/location-types?source_id=s")

    assert response.status_code == 200
    assert response.json()["location_types"] == [
        {
            "id": "1",
            "name": "Country",
            "display": "Country",
            "parent_name": None,
            "nestable": False,
        },
        {
            "id": "2",
            "name": "State",
            "display": "Country → State",
            "parent_name": "Country",
            "nestable": True,
        },
    ]


def test_location_types_listing_failure_is_sanitised(ctx, monkeypatch):
    client, _service = ctx
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    types_service = MagicMock()
    types_service.list_location_types = AsyncMock(side_effect=RuntimeError("secret-token"))
    monkeypatch.setattr(ops, "_build_location_types_service", lambda *_a, **_k: types_service)

    response = client.get("/api/sources/nautobot/location-types?source_id=s")

    assert response.status_code == 500
    assert "secret-token" not in response.text


def test_statuses_listing_maps_rest_payload(ctx, monkeypatch):
    client, _service = ctx
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    statuses_service = MagicMock()
    statuses_service.list_statuses = AsyncMock(
        return_value=[
            {"id": "1", "name": "Active"},
            {"id": "2", "name": "Reserved"},
            {"id": "3", "name": ""},
            {"name": "NoId"},
        ]
    )
    monkeypatch.setattr(ops, "_build_statuses_service", lambda *_a, **_k: statuses_service)

    response = client.get("/api/sources/nautobot/statuses?source_id=s")

    assert response.status_code == 200
    assert response.json()["statuses"] == [
        {"id": "1", "name": "Active"},
        {"id": "2", "name": "Reserved"},
    ]
    statuses_service.list_statuses.assert_awaited_once_with("ipam.ipaddress")


def test_statuses_listing_rejects_an_unknown_content_type(ctx, monkeypatch):
    client, _service = ctx
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    statuses_service = MagicMock()
    statuses_service.list_statuses = AsyncMock(return_value=[])
    monkeypatch.setattr(ops, "_build_statuses_service", lambda *_a, **_k: statuses_service)

    response = client.get("/api/sources/nautobot/statuses?source_id=s&content_type=../x")

    assert response.status_code == 422
    statuses_service.list_statuses.assert_not_called()


def test_statuses_listing_failure_is_sanitised(ctx, monkeypatch):
    client, _service = ctx
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    statuses_service = MagicMock()
    statuses_service.list_statuses = AsyncMock(side_effect=RuntimeError("secret-token"))
    monkeypatch.setattr(ops, "_build_statuses_service", lambda *_a, **_k: statuses_service)

    response = client.get("/api/sources/nautobot/statuses?source_id=s")

    assert response.status_code == 500
    assert "secret-token" not in response.text


def _contacts_service(client, monkeypatch) -> MagicMock:
    from dependencies import nautobot_credentials_from_source_id

    client.app.dependency_overrides[nautobot_credentials_from_source_id] = lambda: MagicMock()
    service = MagicMock()
    row = {"id": "1", "name": "Ann", "email": "a@x.test", "phone": "555"}
    service.list_contacts = AsyncMock(return_value=[row, {"id": "2", "name": ""}])
    service.list_teams = AsyncMock(return_value=[{"id": "3", "name": "Ops", "email": "o@x.test"}])
    service.list_roles = AsyncMock(return_value=[{"id": "4", "name": "Billing"}])
    monkeypatch.setattr(ops, "_build_contacts_service", lambda *_a, **_k: service)
    return service


def test_contact_listings_return_ids_and_names_only(ctx, monkeypatch):
    client, _service = ctx
    _contacts_service(client, monkeypatch)

    contacts = client.get("/api/sources/nautobot/contacts?source_id=s")
    roles = client.get("/api/sources/nautobot/contact-roles?source_id=s")

    assert contacts.json() == {
        "contacts": [{"id": "1", "name": "Ann"}],
        "teams": [{"id": "3", "name": "Ops"}],
    }
    assert roles.json() == {"roles": [{"id": "4", "name": "Billing"}]}


@pytest.mark.parametrize("path", ["contacts", "contact-roles"])
def test_contact_listings_need_the_source_read_permission(ctx, monkeypatch, path):
    client, _service = ctx
    service = _contacts_service(client, monkeypatch)
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: False)

    response = client.get(f"/api/sources/nautobot/{path}?source_id=s")

    assert response.status_code == 403
    service.list_contacts.assert_not_called()
    service.list_roles.assert_not_called()


@pytest.mark.parametrize("path", ["contacts", "contact-roles"])
def test_contact_listing_failure_is_sanitised(ctx, monkeypatch, path):
    client, _service = ctx
    service = _contacts_service(client, monkeypatch)
    service.list_contacts.side_effect = RuntimeError("secret-token")
    service.list_roles.side_effect = RuntimeError("secret-token")

    response = client.get(f"/api/sources/nautobot/{path}?source_id=s")

    assert response.status_code == 500
    assert "secret-token" not in response.text


def test_field_options_offer_all_devices_first(ctx) -> None:
    client, _service = ctx
    path = next(
        "/api" + r.path
        for r in ops.router.routes
        if getattr(r, "path", "").endswith("/field-options")
    )
    fields = client.get(path).json()["fields"]
    assert fields[0] == {"value": "all_devices", "label": "All Devices"}


def test_field_options_offer_contact_team(ctx) -> None:
    client, _service = ctx
    path = next(
        "/api" + r.path
        for r in ops.router.routes
        if getattr(r, "path", "").endswith("/field-options")
    )
    fields = client.get(path).json()["fields"]
    assert {"value": "contact_team", "label": "Contact / Team"} in fields


_FAILED = "The inventory could not be evaluated because a condition failed (contact_team equals)."


def test_preview_is_strict_so_a_failed_exclusion_cannot_widen_it(ctx) -> None:
    client, service = ctx
    service.preview_inventory = AsyncMock(side_effect=InventoryEvaluationError(_FAILED))

    response = client.post(_preview_path(client), json=_BODY)

    assert service.preview_inventory.await_args.kwargs == {"strict": True}
    assert response.status_code == 400
    assert response.json()["detail"] == _FAILED


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (InventoryEvaluationError(_FAILED), "condition failed"),
        (_invalid_condition(), "contact:<name>"),
    ],
)
def test_saved_inventory_devices_explains_a_bad_condition(ctx, error, detail) -> None:
    client, service = ctx
    persistence = MagicMock()
    client.app.dependency_overrides[ops.get_inventory_service] = lambda: persistence
    service.resolve_saved_inventory_devices = AsyncMock(side_effect=error)
    ops_credentials = lambda: MagicMock()  # noqa: E731
    client.app.dependency_overrides[ops.nautobot_credentials_from_source_id] = ops_credentials

    response = client.get("/api/sources/nautobot/7/devices?source_id=s")

    assert response.status_code == 400
    assert detail in response.json()["detail"]


def test_field_values_for_contact_team_share_the_contacts_budget(ctx, monkeypatch) -> None:
    client, service = ctx
    client.app.dependency_overrides[ops.nautobot_credentials_from_source_id] = lambda: MagicMock()
    service.get_field_values = AsyncMock(return_value=[])
    checked: list[str] = []
    limiter = MagicMock()
    limiter.check.side_effect = checked.append
    monkeypatch.setattr(ops.service_factory, "build_user_rate_limiter", lambda *_a, **_k: limiter)

    client.get("/api/sources/nautobot/field-values/role?source_id=s")
    assert checked == []
    client.get("/api/sources/nautobot/field-values/contact_team?source_id=s")
    assert checked == ["nautobot-contacts:1"]
