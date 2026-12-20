"""ENFORCE_RBAC phase 2: what a step needs, and what a user is missing.

``services/auth/step_permission_service.py`` is the one resolver the later phases call (save, run
start, schedule fire, per step). It reads the declaration in ``registry.yaml``
(``required_permissions`` plus the config-dependent ``conditional_permissions`` rules) and the
user's effective permissions, and answers with the missing ``resource:action`` pairs per node.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.orm import Session

from core.models.users import User
from models.plugins import PluginDefinition, PluginPermissionRule
from repositories.user_repository import UserRepository
from services.auth.step_permission_service import (
    MissingPermission,
    StepPermissionService,
    describe_missing,
    missing_for_canvas,
    missing_for_node,
    required_permissions,
)
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session


def _plugin(
    plugin_id: str = "x",
    required: list[str] | None = None,
    rules: list[dict[str, Any]] | None = None,
    *,
    executable: bool = True,
) -> PluginDefinition:
    return PluginDefinition(
        id=plugin_id,
        name=plugin_id,
        overview="o",
        description="d",
        artifact_type="t",
        directory=plugin_id.replace("-", "_"),
        executable=executable,
        required_permissions=required or [],
        conditional_permissions=rules or [],
    )


def _rule(**kwargs: Any) -> dict[str, Any]:
    return {"config_key": "source", "require": ["git.files:read"], **kwargs}


# --------------------------------------------------------------------------- rule model


@pytest.mark.parametrize(
    "condition",
    [{}, {"equals": "git", "is_set": True}, {"equals": "a", "none_of": ["b"]}],
)
def test_a_rule_needs_exactly_one_condition(condition: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PluginPermissionRule(config_key="source", require=["git.files:read"], **condition)


def test_a_rule_needs_at_least_one_permission() -> None:
    with pytest.raises(ValidationError):
        PluginPermissionRule(config_key="source", equals="git", require=[])


def test_a_rule_rejects_a_malformed_permission() -> None:
    with pytest.raises(ValidationError):
        PluginPermissionRule(config_key="source", equals="git", require=["git"])


def test_a_rule_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        PluginPermissionRule(
            config_key="source", equals="git", require=["git.files:read"], whenever=True
        )  # type: ignore[call-arg]


# ------------------------------------------------------------------------ rule evaluation


def test_no_rules_means_only_the_declared_permissions() -> None:
    assert required_permissions(_plugin(required=["netmiko:execute"]), {}) == ["netmiko:execute"]


@pytest.mark.parametrize("value", ["git", "GIT", "  git  ", "Git\n"])
def test_equals_ignores_case_and_surrounding_space(value: str) -> None:
    plugin = _plugin(rules=[_rule(equals="git")])
    assert required_permissions(plugin, {"source": value}) == ["git.files:read"]


@pytest.mark.parametrize("value", ["filesystem", "gitlab", "", None])
def test_equals_does_not_match_another_value(value: Any) -> None:
    plugin = _plugin(rules=[_rule(equals="git")])
    assert required_permissions(plugin, {"source": value}) == []


@pytest.mark.parametrize("config", [{}, {"source": ""}, {"source": "   "}, {"source": None}])
def test_a_blank_or_missing_key_falls_back_to_the_rule_default(config: dict[str, Any]) -> None:
    plugin = _plugin(
        rules=[
            _rule(equals="filesystem", default="filesystem", require=["export_files:read"]),
            _rule(equals="git", default="filesystem"),
        ]
    )
    assert required_permissions(plugin, config) == ["export_files:read"]


def test_a_non_string_value_is_compared_as_text() -> None:
    plugin = _plugin(rules=[_rule(equals="3")])
    assert required_permissions(plugin, {"source": 3}) == ["git.files:read"]


@pytest.mark.parametrize(
    ("value", "needed"),
    [
        ("", True),  # blank: the credential's own algorithm decides
        (None, True),
        ("aes-gcm", True),
        ("cisco-type7", False),
        (" Cisco-Type8 ", False),
        ("cisco-type9", False),
    ],
)
def test_none_of_matches_everything_outside_the_list(value: Any, needed: bool) -> None:
    plugin = _plugin(
        rules=[
            _rule(
                config_key="algorithm",
                none_of=["cisco-type7", "cisco-type8", "cisco-type9"],
                require=["credentials:read"],
            )
        ]
    )
    expected = ["credentials:read"] if needed else []
    assert required_permissions(plugin, {"algorithm": value}) == expected


@pytest.mark.parametrize(
    ("value", "needed"),
    [
        (True, True),
        ("true", True),
        ("YES", True),
        (1, True),
        ("ture", True),  # unparseable: the step fails later, the permission is still required
        (False, False),
        ("false", False),
        ("", False),
        (None, False),
        (0, False),
    ],
)
def test_is_true_follows_the_step_flag_parser(value: Any, needed: bool) -> None:
    plugin = _plugin(
        rules=[_rule(config_key="push", is_true=True, require=["git.operations:execute"])]
    )
    expected = ["git.operations:execute"] if needed else []
    assert required_permissions(plugin, {"push": value}) == expected


def test_is_true_uses_the_default_when_the_key_is_missing() -> None:
    plugin = _plugin(
        rules=[
            _rule(config_key="push", is_true=True, default=True, require=["git.operations:execute"])
        ]
    )
    assert required_permissions(plugin, {}) == ["git.operations:execute"]
    assert required_permissions(plugin, {"push": False}) == []


@pytest.mark.parametrize(
    ("value", "needed"),
    [("prod", True), (" prod ", True), (7, True), ("", False), ("   ", False), (None, False)],
)
def test_is_set_needs_a_non_blank_value(value: Any, needed: bool) -> None:
    plugin = _plugin(
        rules=[
            _rule(config_key="nautobot_source_id", is_set=True, require=["sources.nautobot:read"])
        ]
    )
    expected = ["sources.nautobot:read"] if needed else []
    assert required_permissions(plugin, {"nautobot_source_id": value}) == expected


def test_declared_and_conditional_permissions_are_deduplicated_in_order() -> None:
    plugin = _plugin(
        required=["git.files:write", "sources.aci:read"],
        rules=[
            _rule(equals="git", require=["git.files:write", "git.operations:execute"]),
            _rule(config_key="other", is_set=True, require=["git.operations:execute"]),
        ],
    )
    got = required_permissions(plugin, {"source": "git", "other": "x"})
    assert got == ["git.files:write", "sources.aci:read", "git.operations:execute"]


# ------------------------------------------------------------------------------- canvas


def _node(node_id: str, kind: str, config: Any = None) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": kind}
    if config is not None:
        data["pluginConfig"] = config
    return {"id": node_id, "data": data}


PLUGINS = {
    "run-command": _plugin("run-command", ["netmiko:execute"]),
    "read-file": _plugin("read-file", [], [_rule(equals="git")]),
    "pure": _plugin("pure"),
    "label": _plugin("label", executable=False),
}


def test_missing_for_node_lists_only_what_is_not_held() -> None:
    plugin = _plugin(required=["a.b:c", "d.e:f"])
    assert missing_for_node(frozenset({"a.b:c"}), plugin, {}) == ["d.e:f"]
    assert missing_for_node(frozenset({"a.b:c", "d.e:f", "x.y:z"}), plugin, {}) == []


def test_missing_for_canvas_names_node_step_and_permission() -> None:
    nodes = [
        _node("n1", "run-command"),
        _node("n2", "read-file", {"source": "git"}),
        _node("n3", "read-file", {"source": "filesystem"}),
        _node("n4", "pure"),
    ]
    assert missing_for_canvas(frozenset(), nodes, PLUGINS) == [
        MissingPermission("n1", "run-command", "netmiko:execute"),
        MissingPermission("n2", "read-file", "git.files:read"),
    ]


def test_missing_for_canvas_is_empty_when_everything_is_held() -> None:
    nodes = [_node("n1", "run-command"), _node("n2", "read-file", {"source": "git"})]
    held = frozenset({"netmiko:execute", "git.files:read"})
    assert missing_for_canvas(held, nodes, PLUGINS) == []


def test_missing_for_canvas_reports_every_missing_permission_of_a_node() -> None:
    plugins = {"two": _plugin("two", ["a.b:c", "d.e:f"])}
    got = missing_for_canvas(frozenset(), [_node("n", "two")], plugins)
    assert [m.permission for m in got] == ["a.b:c", "d.e:f"]


def test_decorations_unknown_kinds_and_malformed_nodes_are_ignored() -> None:
    nodes: list[dict[str, Any]] = [
        _node("l", "label"),
        _node("u", "not-a-step"),
        {"id": "no-data"},
        {"id": "bad-data", "data": "text"},
        {"id": "bad-kind", "data": {"kind": 3}},
        _node("bad-config", "read-file", "not a dict"),
    ]
    assert missing_for_canvas(frozenset(), nodes, PLUGINS) == []


def test_a_decoration_is_skipped_even_if_it_declares_a_permission() -> None:
    plugins = {"sticky": _plugin("sticky", ["a.b:c"], executable=False)}
    assert missing_for_canvas(frozenset(), [_node("n", "sticky")], plugins) == []


def test_is_set_treats_a_blank_default_as_not_set() -> None:
    plugin = _plugin(rules=[_rule(config_key="k", is_set=True, default="  ")])
    assert required_permissions(plugin, {}) == []
    assert required_permissions(plugin, {"k": "x"}) == ["git.files:read"]


def test_missing_for_canvas_does_not_mutate_its_inputs() -> None:
    nodes = [_node("n1", "read-file", {"source": "git"})]
    before = repr(nodes)
    missing_for_canvas(frozenset(), nodes, PLUGINS)
    assert repr(nodes) == before


def test_describe_missing_groups_by_step_and_names_the_permissions() -> None:
    plugins = {"run-command": _plugin("run-command"), "send-webhook": _plugin("send-webhook")}
    plugins["run-command"] = plugins["run-command"].model_copy(update={"name": "Run Command"})
    text = describe_missing(
        [
            MissingPermission("n1", "run-command", "netmiko:execute"),
            MissingPermission("n2", "send-webhook", "webhooks:send"),
            MissingPermission("n3", "run-command", "netmiko:execute"),
        ],
        plugins,
    )
    assert text == "Run Command: netmiko:execute; send-webhook: webhooks:send"


def test_describe_missing_of_nothing_is_empty() -> None:
    assert describe_missing([], {}) == ""


# ---------------------------------------------------------------------------- the service


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


_user = add_user
_grant_role = grant_role
_override = override


def test_admin_holds_every_seeded_permission_including_the_new_ones(db: Session) -> None:
    admin = _user(db, "root")
    _grant_role(db, admin, "admin")
    held = StepPermissionService(db, PLUGINS).held_permissions(admin.id)
    assert {"netmiko:execute", "webhooks:send", "devices.config:replace"} <= held


def test_viewer_holds_none_of_the_step_capabilities(db: Session) -> None:
    viewer = _user(db, "view")
    _grant_role(db, viewer, "viewer")
    held = StepPermissionService(db, PLUGINS).held_permissions(viewer.id)
    assert "netmiko:execute" not in held
    assert "webhooks:send" not in held


def test_the_active_flag_is_read_from_the_database_not_the_session_cache(db: Session) -> None:
    """A run's session keeps the user row it loaded; a deactivation by someone else must show."""
    user = _user(db, "cached")
    assert db.get(User, user.id) is user  # loaded into the identity map
    other_process = update(User).where(User.id == user.id).values(is_active=False)
    db.execute(other_process.execution_options(synchronize_session=False))
    assert user.is_active is True  # the cached object is stale, as in a long-lived session
    assert UserRepository(db).is_active(user.id) is False


@pytest.mark.parametrize("step", ["run-command", "log-message"])
def test_a_step_is_denied_for_no_user(db: Session, step: str) -> None:
    plugin = _plugin(step)
    assert "no user" in (StepPermissionService(db).denial_for_step(None, plugin, {}) or "")


def test_is_active_of_an_unknown_user_is_none(db: Session) -> None:
    assert UserRepository(db).is_active(99999) is None


def test_a_user_override_adds_and_removes(db: Session) -> None:
    user = _user(db, "mixed")
    _grant_role(db, user, "viewer")
    _override(db, user, "netmiko", "execute", granted=True)
    _override(db, user, "git.files", "read", granted=False)
    held = StepPermissionService(db, PLUGINS).held_permissions(user.id)
    assert "netmiko:execute" in held
    assert "git.files:read" not in held


def test_an_inactive_user_holds_nothing(db: Session) -> None:
    gone = _user(db, "gone", active=False)
    _grant_role(db, gone, "admin")
    assert StepPermissionService(db, PLUGINS).held_permissions(gone.id) == frozenset()


@pytest.mark.parametrize("user_id", [None, 99999])
def test_no_user_or_an_unknown_user_holds_nothing(db: Session, user_id: int | None) -> None:
    assert StepPermissionService(db, PLUGINS).held_permissions(user_id) == frozenset()


def test_the_service_answers_for_a_canvas(db: Session) -> None:
    user = _user(db, "op")
    _grant_role(db, user, "viewer")
    nodes = [_node("n1", "run-command"), _node("n2", "read-file", {"source": "git"})]
    service = StepPermissionService(db, PLUGINS)
    assert service.missing_for_canvas(user.id, nodes) == [
        MissingPermission("n1", "run-command", "netmiko:execute"),
    ]  # git.files:read is held by the viewer
    _override(db, user, "netmiko", "execute", granted=True)
    assert service.missing_for_canvas(user.id, nodes) == []


def test_a_user_less_run_is_missing_every_declared_permission(db: Session) -> None:
    nodes = [_node("n1", "run-command"), _node("n4", "pure")]
    got = StepPermissionService(db, PLUGINS).missing_for_canvas(None, nodes)
    assert got == [MissingPermission("n1", "run-command", "netmiko:execute")]
