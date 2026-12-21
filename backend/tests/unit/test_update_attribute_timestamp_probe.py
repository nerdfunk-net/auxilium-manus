"""The timestamp preview route of the update-attribute editor."""

from __future__ import annotations

import pytest
from _auth_helpers import make_auth_db, token_payload
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user, verify_token
from core.database import get_db
from core.models.users import User
from models.update_attribute import UpdateAttributeTimestampProbeRequest
from routers.workflow_update_attribute import router as attribute_router
from services.auth.rbac_service import RBACService
from services.workflow_context import attribute_date

URL = "/api/workflow-steps/update-attribute/timestamp-probe"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: True)
    app = FastAPI()
    app.include_router(attribute_router, prefix="/api")
    user = User(username="t", password_hash="h", is_active=True)
    user.id = 1
    app.dependency_overrides[verify_token] = lambda: token_payload()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: make_auth_db()
    with TestClient(app) as test_client:
        yield test_client


def test_converts_the_sample(client) -> None:
    response = client.post(URL, json={"sample_text": "21-Dec-2026", "output_format": "%d.%m.%Y"})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "parsed": True,
        "source_text": "21-Dec-2026",
        "destination_value": "21.12.2026",
    }


def test_day_first_option_is_honoured(client) -> None:
    response = client.post(
        URL,
        json={"sample_text": "03/04/2026", "output_format": "%Y-%m-%d", "dayfirst": False},
    )
    assert response.json()["destination_value"] == "2026-03-04"


def test_a_value_that_is_not_a_date_is_reported_not_failed(client) -> None:
    response = client.post(URL, json={"sample_text": "soon", "output_format": "%Y-%m-%d"})
    assert response.status_code == 200
    assert response.json()["parsed"] is False


def test_a_bad_output_format_is_a_400(client) -> None:
    response = client.post(URL, json={"sample_text": "21-Dec-2026", "output_format": "date"})
    assert response.status_code == 400
    assert "output_format" in response.json()["detail"]


def test_unknown_fields_are_refused(client) -> None:
    response = client.post(URL, json={"sample_text": "x", "output_format": "%Y", "surprise": 1})
    assert response.status_code == 422


def test_a_sample_longer_than_the_parser_cap_is_a_422(client) -> None:
    response = client.post(URL, json={"sample_text": "1" * 65, "output_format": "%Y-%m-%d"})
    assert response.status_code == 422


def test_format_lists_and_strings_are_capped(client) -> None:
    too_many = client.post(
        URL,
        json={"sample_text": "x", "output_format": "%Y", "input_formats": ["%d"] * 21},
    )
    too_long = client.post(
        URL,
        json={"sample_text": "x", "output_format": "%Y", "input_formats": ["%d" * 101]},
    )
    assert too_many.status_code == 422
    assert too_long.status_code == 422


def test_request_limits_match_the_date_module() -> None:
    fields = UpdateAttributeTimestampProbeRequest.model_fields
    assert fields["sample_text"].metadata[0].max_length == attribute_date.MAX_TIMESTAMP_LENGTH
    assert fields["output_format"].metadata[0].max_length == attribute_date.MAX_FORMAT_LENGTH
    assert fields["input_formats"].metadata[0].max_length == attribute_date.MAX_INPUT_FORMATS


def test_now_with_an_offset_is_previewed(client) -> None:
    response = client.post(URL, json={"sample_text": "now() + 30d", "output_format": "%Y-%m-%d"})
    assert response.status_code == 200, response.text
    assert response.json()["parsed"] is True
    assert response.json()["destination_value"]


def test_now_with_a_bad_output_format_is_a_400(client) -> None:
    response = client.post(URL, json={"sample_text": "now()", "output_format": "%Q"})
    assert response.status_code == 400
    assert "output_format" in response.json()["detail"]


def test_a_malformed_now_expression_is_a_400(client) -> None:
    response = client.post(URL, json={"sample_text": "now() + 5x", "output_format": "%Y-%m-%d"})
    assert response.status_code == 400
    assert "now()" in response.json()["detail"]


def test_the_probe_needs_a_signed_in_user_with_the_permission(monkeypatch) -> None:
    app = FastAPI()
    app.include_router(attribute_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: make_auth_db()
    with TestClient(app) as anonymous:
        response = anonymous.post(URL, json={"sample_text": "x", "output_format": "%Y"})
    assert response.status_code in (401, 403)

    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: False)
    user = User(username="t", password_hash="h", is_active=True)
    user.id = 1
    app.dependency_overrides[verify_token] = lambda: token_payload()
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as without_permission:
        response = without_permission.post(URL, json={"sample_text": "x", "output_format": "%Y"})
    assert response.status_code == 403
