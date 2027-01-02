"""Saved topology maps: ownership, names, stale saves and permissions (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.auth import get_current_user, verify_token
from core.database import get_db
from core.domain_exceptions import AccessDeniedError, ConflictError, NotFoundError
from core.models.base import Base
from core.models.topology_maps import TopologyMap
from core.models.users import User
from models.topology_maps import MapContent, TopologyMapCreate, TopologyMapUpdate
from services.topology_map.saved_maps import SavedMapService
from tests.unit._auth_helpers import token_payload

OWNER, OTHER = 1, 2


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[User.__table__, TopologyMap.__table__])
    with Session(engine) as session:
        yield session


@pytest.fixture
def not_admin() -> Iterator[None]:
    with patch("services.auth.rbac_service.RBACService.has_role", return_value=False):
        yield


def _new(name: str = "core", **fields: object) -> TopologyMapCreate:
    return TopologyMapCreate(name=name, content=MapContent(source_id="main"), **fields)


def test_create_and_read_back(db: Session) -> None:
    content = MapContent(
        source_id="main",
        devices=[{"name": "r1", "origin": "live", "links": []}],
        positions={"r1": {"x": 1.5, "y": 2}},
        layout={"template": "spine-leaf"},
        device_functions={"R1": "Spine"},
        annotations=[{"id": "a1", "kind": "box", "x": 0, "y": 0, "width": 300, "height": 200}],
    )
    service = SavedMapService(db)
    created = service.create(TopologyMapCreate(name="core", folder="", content=content), OWNER)

    loaded = service.get(created.id, OWNER)

    assert loaded.folder == "/"
    assert loaded.visibility == "private"
    assert loaded.content == content
    # Device names are looked up in lower case.
    assert loaded.content.device_functions == {"r1": "Spine"}


def test_private_maps_are_hidden_from_others(db: Session) -> None:
    service = SavedMapService(db)
    private = service.create(_new(), OWNER)
    public = service.create(_new("shared", visibility="public"), OWNER)

    assert [item.id for item in service.list(OTHER).maps] == [public.id]
    # Not told apart from a map that does not exist.
    with pytest.raises(NotFoundError):
        service.get(private.id, OTHER)
    with patch("services.auth.rbac_service.RBACService.has_role", return_value=False):
        with pytest.raises(NotFoundError):
            service.delete(private.id, OTHER)


def test_overwriting_is_offered_only_to_who_may_change_the_map(db: Session) -> None:
    service = SavedMapService(db)
    created = service.create(_new(visibility="public"), OWNER)
    check = {"name": "core", "folder": "/", "visibility": "public"}

    with patch("services.auth.rbac_service.RBACService.has_role", return_value=False):
        refused = service.check_name(**check, user_id=OTHER)
    with patch("services.auth.rbac_service.RBACService.has_role", return_value=True):
        admin = service.check_name(**check, user_id=OTHER)

    assert (refused.available, refused.existing_id) == (False, None)
    assert admin.existing_id == created.id


def test_only_creator_or_admin_changes_and_deletes(db: Session, not_admin: None) -> None:
    service = SavedMapService(db)
    created = service.create(_new(visibility="public"), OWNER)

    with pytest.raises(AccessDeniedError):
        service.update(created.id, TopologyMapUpdate(name="x"), OTHER)
    with pytest.raises(AccessDeniedError):
        service.delete(created.id, OTHER)

    service.delete(created.id, OWNER)
    with pytest.raises(NotFoundError):
        service.get(created.id, OWNER)


def test_names_are_unique_per_folder(db: Session) -> None:
    service = SavedMapService(db)
    first = service.create(_new(), OWNER)
    service.create(_new(folder="/site"), OWNER)

    with pytest.raises(ConflictError):
        service.create(_new(), OWNER)
    second = service.create(_new("edge"), OWNER)
    with pytest.raises(ConflictError):
        service.update(second.id, TopologyMapUpdate(name="core"), OWNER)

    check = service.check_name(name="core", folder="/", visibility="private", user_id=OWNER)
    assert (check.available, check.existing_id) == (False, first.id)
    assert service.check_name(
        name="core", folder="/", visibility="private", user_id=OTHER
    ).available


def test_a_stale_save_is_refused(db: Session) -> None:
    service = SavedMapService(db)
    created = service.create(_new(), OWNER)

    with pytest.raises(ConflictError):
        service.update(
            created.id,
            TopologyMapUpdate(
                description="d", expected_updated_at=created.updated_at - timedelta(seconds=5)
            ),
            OWNER,
        )
    saved = service.update(
        created.id,
        TopologyMapUpdate(description="d", expected_updated_at=created.updated_at),
        OWNER,
    )
    assert saved.description == "d"
    assert saved.content == created.content


@pytest.mark.parametrize(
    "content",
    [
        {"source_id": "s", "password": "x"},
        {"source_id": "s", "devices": [{"name": "r", "origin": "live"}] * 101},
        {
            "source_id": "s",
            "devices": [{"name": "r", "origin": "live", "notes": ["x" * 2001]}],
        },
        {"source_id": ""},
        {"source_id": "s", "positions": {"x" * 256: {"x": 1, "y": 1}}},
        {"source_id": "s", "node_styles": {"x" * 256: {}}},
        {
            "source_id": "s",
            "devices": [
                {
                    "name": "r",
                    "origin": "live",
                    "links": [{"neighbor": "n", "via": "cdp"}] * 501,
                }
            ],
        },
    ],
)
def test_content_is_validated(content: dict) -> None:
    with pytest.raises(ValidationError):
        MapContent.model_validate(content)


def test_an_update_cannot_null_a_required_field() -> None:
    for field in ("name", "visibility", "content"):
        with pytest.raises(ValidationError):
            TopologyMapUpdate.model_validate({field: None})


@pytest.mark.parametrize(
    ("method", "path", "needed"),
    [
        ("get", "/topology-map/maps", "read"),
        ("get", "/topology-map/maps/1", "read"),
        ("get", "/topology-map/maps/check-name?name=a", "read"),
        ("post", "/topology-map/maps", "write"),
        ("put", "/topology-map/maps/1", "write"),
        ("delete", "/topology-map/maps/1", "delete"),
    ],
)
@pytest.mark.parametrize("nautobot", [False, True])
def test_routes_need_their_permission(method: str, path: str, needed: str, nautobot: bool) -> None:
    """Without the map right, or (``nautobot``) without the right to read Nautobot."""
    from routers import topology_maps as router

    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_current_user] = lambda: MagicMock(id=OWNER)
    app.dependency_overrides[verify_token] = lambda: token_payload(user_id=OWNER)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    rbac = MagicMock()
    missing = ("sources.nautobot", "read") if nautobot else ("topology_maps", needed)
    rbac.has_permission.side_effect = lambda _u, resource, action: (resource, action) != missing

    with (
        patch("core.auth._require_active_user_id", return_value=OWNER),
        patch("core.auth.RBACService", return_value=rbac),
    ):
        assert getattr(TestClient(app), method)(path).status_code == 403


def test_a_slanted_line_keeps_its_direction():
    line = {"id": "a1", "kind": "line", "x": 0, "y": 0, "width": 300, "height": 200}
    old = MapContent(source_id="main", annotations=[line])
    new = MapContent(source_id="main", annotations=[{**line, "rising": True}])

    assert old.annotations[0].rising is False
    assert new.model_dump()["annotations"][0]["rising"] is True


@pytest.mark.parametrize("template", ["three-tier", "spine-leaf", "campus-edge", "ha-campus"])
def test_every_layout_template_can_be_saved(template: str) -> None:
    content = MapContent(source_id="main", layout={"template": template})

    assert content.layout is not None
    assert content.layout.template == template
