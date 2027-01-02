"""Device function rules of the Topology Map auto layout (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.auth import get_current_user, verify_token
from core.database import get_db
from core.models.base import Base
from core.models.settings import Setting
from models.topology_map_functions import (
    BUILT_IN_FUNCTIONS,
    MAX_RULES,
    DeviceFunctionSettings,
    FunctionRule,
)
from services.topology_map.device_functions import SETTING_KEY, DeviceFunctionService
from tests.unit._auth_helpers import token_payload


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    # The column is JSONB on PostgreSQL.
    with patch.object(
        Setting.__table__.c.value, "type", Setting.__table__.c.value.type.as_generic()
    ):
        Base.metadata.create_all(engine, tables=[Setting.__table__])
        with Session(engine) as session:
            yield session


def _rule(**fields: str) -> dict[str, str]:
    return {"source": "tag", "value": "core", "function": "Core", **fields}


def test_nothing_saved_is_an_empty_list(db: Session) -> None:
    assert DeviceFunctionService(db).get() == DeviceFunctionSettings()


def test_saved_rules_keep_their_order(db: Session) -> None:
    settings = DeviceFunctionSettings(
        custom_functions=["Load balancer"],
        rules=[
            _rule(),
            _rule(source="name", value="^lb-", function="Load balancer"),
            _rule(source="custom_field", field="net_role", value="dist", function="Distribution"),
            _rule(source="role", value="Edge Router", function="WAN router"),
        ],
    )
    service = DeviceFunctionService(db)
    service.save(DeviceFunctionSettings(rules=[_rule()]))

    service.save(settings)

    assert service.get() == settings


def test_a_stored_value_that_is_not_valid_reads_as_empty(db: Session) -> None:
    db.add(Setting(key=SETTING_KEY, value={"rules": [{"source": "nonsense"}]}))
    db.commit()

    assert DeviceFunctionService(db).get() == DeviceFunctionSettings()


def test_a_first_save_that_lost_the_race_updates_the_row(db: Session) -> None:
    service = DeviceFunctionService(db)
    service.save(DeviceFunctionSettings())
    real = service.repo.get_by_key
    # The other request's row appears between the look and the insert.
    answers = iter([None])
    with patch.object(service.repo, "get_by_key", lambda key: next(answers, real(key))):
        service.save(DeviceFunctionSettings(rules=[_rule()]))

    assert service.get().rules[0].value == "core"


@pytest.mark.parametrize(
    "rule",
    [
        _rule(source="serial"),
        _rule(value=""),
        _rule(value="   "),
        _rule(value="x" * 201),
        _rule(source="name", value="core-("),
        _rule(source="custom_field"),
        _rule(field="net_role"),
        _rule(extra="x"),
    ],
)
def test_a_bad_rule_is_refused(rule: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        FunctionRule.model_validate(rule)


def test_only_a_name_rule_is_read_as_a_regular_expression() -> None:
    assert FunctionRule.model_validate(_rule(value="core-(")).value == "core-("


@pytest.mark.parametrize(
    "content",
    [
        {"rules": [_rule(function="Toaster")]},
        {"custom_functions": ["core"]},
        {"custom_functions": ["Unknown"]},
        {"custom_functions": ["Lab", "lab"]},
        {"custom_functions": [" "]},
        {"custom_functions": ["x" * 41]},
        {"rules": [_rule()] * (MAX_RULES + 1)},
    ],
)
def test_bad_settings_are_refused(content: dict) -> None:
    with pytest.raises(ValidationError):
        DeviceFunctionSettings.model_validate(content)


def test_the_built_in_functions() -> None:
    assert BUILT_IN_FUNCTIONS == (
        "Core",
        "Distribution",
        "Access",
        "WAN router",
        "Firewall",
        "Spine",
        "Leaf",
        "Border",
        "Server",
        "AP",
    )


@pytest.mark.parametrize(
    ("method", "path", "missing"),
    [
        ("get", "", ("sources.nautobot", "read")),
        ("get", "", ("topology_maps", "read")),
        ("put", "", ("sources.nautobot", "read")),
        ("put", "", ("topology_maps", "read")),
        ("put", "", ("settings", "write")),
        ("post", "/resolve", ("sources.nautobot", "read")),
        ("post", "/resolve", ("topology_maps", "read")),
    ],
)
def test_routes_need_their_permission(method: str, path: str, missing: tuple[str, str]) -> None:
    from routers import topology_map_functions as router

    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_current_user] = lambda: MagicMock(id=1)
    app.dependency_overrides[verify_token] = lambda: token_payload(user_id=1)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    rbac = MagicMock()
    rbac.has_permission.side_effect = lambda _u, resource, action: (resource, action) != missing

    with (
        patch("core.auth._require_active_user_id", return_value=1),
        patch("core.auth.RBACService", return_value=rbac),
    ):
        response = getattr(TestClient(app), method)(f"/topology-map/device-functions{path}")

    assert response.status_code == 403
