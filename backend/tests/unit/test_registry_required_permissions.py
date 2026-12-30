"""ENFORCE_RBAC phase 1: every registry step declares the permissions it needs.

``doc/plans/ENFORCE_RBAC.md``. The declaration (``required_permissions`` in ``registry.yaml``) is
the single source of truth the later phases enforce (save, run start, schedule fire, per step).
This guard keeps it complete and honest:

* every step, canvas decorations included, declares the field (an empty list is a decision);
* every declared ``resource:action`` exists in the seeded catalogue (a typo would otherwise
  silently require a permission nobody can hold, or none at all);
* the destructive / outward-facing steps keep the permission that guards the same capability on
  the REST routes and in Ask the Net (pinned by name, so a refactor cannot quietly drop one);
* what depends on a step's configuration (``conditional_permissions``: export directory vs git, a
  push flag, a non-Cisco crypto algorithm, ...) is pinned, names a real config key and mirrors
  the step's own default for it;
* the permissions this feature adds are seeded, never given to the viewer or the ai-assistant,
  and the high-impact ones are admin-granted only (policy P3).
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from core.models.rbac import Permission
from models.plugins import PluginDefinition
from services.auth.rbac_seed import (
    AI_ASSISTANT_PERMISSIONS,
    DEFAULT_PERMISSIONS,
    VIEWER_PERMISSIONS,
)
from services.auth.rbac_service import _is_protected

STEPS = Path(__file__).resolve().parents[2] / "workflow_steps"

# Canvas decorations: nothing runs, so nothing is required.
DECORATIONS = frozenset({"background", "funnel", "label", "note", "step-group"})

# What depends on a step's configuration (``conditional_permissions`` in registry.yaml), pinned by
# (config key, permission) so a rule cannot be dropped or retargeted unnoticed. Two-sided: a step
# with rules must be listed here, and a listed step must have exactly these rules.
CONDITIONAL: dict[str, frozenset[tuple[str, str]]] = {
    "read-from-file": frozenset({("source", "export_files:read"), ("source", "git.files:read")}),
    "read-config": frozenset({("source", "export_files:read"), ("source", "git.files:read")}),
    "enrich-attributes": frozenset({("source", "export_files:read"), ("source", "git.files:read")}),
    "store-artifact": frozenset(
        {
            ("destination", "export_files:write"),
            ("destination", "git.files:write"),
            ("push_after_write", "git.operations:execute"),
        }
    ),
    "encrypt-attribute": frozenset({("algorithm", "credentials:read")}),
    "update-nautobot-cable": frozenset({("mode", "nautobot.data:delete")}),
    "decrypt-attribute": frozenset({("algorithm", "credentials:reveal")}),
    "get-ise-devices": frozenset({("nautobot_source_id", "sources.nautobot:read")}),
    "discover-network": frozenset({("nautobot_source_id", "sources.nautobot:read")}),
    "backup-aci-config": frozenset({("push", "git.operations:execute")}),
    "batfish-init-snapshot": frozenset({("config_source", "git.files:read")}),
    "batfish-validate-facts": frozenset({("facts_source", "git.files:read")}),
    "compare-data": frozenset(
        {("reference_location", "export_files:read"), ("reference_location", "git.files:read")}
    ),
    "set-default-attributes": frozenset({("mode", "git.files:read")}),
    "compare-pyats-snapshot": frozenset(
        {("reference_location", "export_files:read"), ("reference_location", "git.files:read")}
    ),
}

NEW_PERMISSIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("nautobot.data", "write"),
        ("nautobot.data", "delete"),
        ("nautobot.jobs", "execute"),
        ("sources.ise", "reveal_secret"),
        ("sources.catalyst_center", "execute"),
        ("sources.pyats", "execute"),
        ("devices.config", "replace"),
        ("client_data", "write"),
        ("device_data", "read"),
        ("device_data", "write"),
        ("secret_manager.secrets", "read"),
        ("secret_manager.secrets", "write"),
        ("webhooks", "send"),
        ("mail", "send"),
        ("change_requests", "create"),
        ("export_files", "read"),
        ("export_files", "write"),
    }
)

# Admin-granted only (P3): they move secrets, push config to devices, or send data out of the host.
NEWLY_PROTECTED: frozenset[tuple[str, str]] = frozenset(
    {
        ("secret_manager.secrets", "read"),
        ("secret_manager.secrets", "write"),
        ("sources.ise", "reveal_secret"),
        ("devices.config", "replace"),
        ("export_files", "write"),
        ("webhooks", "send"),
    }
)

# The guarded capability of the steps with the biggest blast radius. Each of these pairs also
# guards the same capability on a REST route or in Ask the Net.
PINNED: dict[str, frozenset[str]] = {
    "run-command": frozenset({"netmiko:execute"}),
    "deploy-rendered-template": frozenset({"netmiko:execute"}),
    "configure-replace-config": frozenset(
        {"sources.pyats:read", "sources.pyats:execute", "devices.config:replace"}
    ),
    "git-push": frozenset({"git.operations:execute", "git.files:write"}),
    "git-status": frozenset({"git.files:read"}),
    "open-change-request": frozenset({"git.files:write", "change_requests:create"}),
    "remove-from-nautobot": frozenset({"sources.nautobot:read", "nautobot.data:delete"}),
    "start-nautobot-job": frozenset({"sources.nautobot:read", "nautobot.jobs:execute"}),
    "update-nautobot-device": frozenset({"sources.nautobot:read", "nautobot.data:write"}),
    "get-ise-tacacs-key": frozenset({"sources.ise:read", "sources.ise:reveal_secret"}),
    "update-ise-tacacs-key": frozenset({"sources.ise:write"}),
    "run-catalyst-center-command": frozenset(
        {"sources.catalyst_center:read", "sources.catalyst_center:execute"}
    ),
    "collect-client-data": frozenset({"netmiko:execute", "client_data:write"}),
    "secret-get": frozenset({"secret_manager.secrets:read"}),
    "secret-set": frozenset({"secret_manager.secrets:write"}),
    "send-webhook": frozenset({"webhooks:send"}),
    "send-mail": frozenset({"mail:send"}),
    "generate-report": frozenset({"reports:write"}),
    "store-in-db": frozenset({"device_data:write"}),
    "get-from-db": frozenset({"device_data:read"}),
    "contact-the-ai": frozenset({"ai_assistant:use"}),
    "batfish-routing-table": frozenset({"sources.batfish:query"}),
    "undefined-and-unused": frozenset({"sources.batfish:query"}),
    "render-jinja-template": frozenset({"templates:read"}),
    "update-config-context": frozenset(
        {"sources.nautobot:read", "nautobot.data:write", "templates:read"}
    ),
}

# Steps that touch nothing outside the run: only ``workflows:execute`` (checked at run level).
NO_EXTRA_PERMISSION = frozenset(
    {
        "get-from-list",
        "get-from-user",
        "config-to-attributes",
        "parse-cisco-config",
        "update-attribute",
        "update-content",
        "merge-content",
        "filter-output",
        "list-contains",
        "route-on-attribute",
        "route-on-content",
        "show-summary",
        "log-attributes",
        "log-message",
        "stop-here",
        "fan-in",
        "generate-password",
        "notify",
        "collect-statistics",
        "split-virtual-chassis",
        "start-workflow",
    }
)


def _plugins() -> list[dict[str, Any]]:
    return yaml.safe_load((STEPS / "registry.yaml").read_text())["plugins"]


def _declared(plugin: dict[str, Any]) -> list[str]:
    return plugin["required_permissions"]


def _catalogue() -> set[str]:
    return {f"{resource}:{action}" for resource, action, _ in DEFAULT_PERMISSIONS}


def _plugin(plugin_id: str) -> dict[str, Any]:
    return next(p for p in _plugins() if p["id"] == plugin_id)


def test_every_step_declares_required_permissions() -> None:
    missing = [p["id"] for p in _plugins() if "required_permissions" not in p]
    assert missing == []


def test_declared_permissions_exist_in_the_catalogue() -> None:
    unknown = {
        (p["id"], permission)
        for p in _plugins()
        for permission in p.get("required_permissions", [])
        if permission not in _catalogue()
    }
    assert unknown == set()


def test_a_step_declares_each_permission_once() -> None:
    duplicated = [
        p["id"]
        for p in _plugins()
        if len(p.get("required_permissions", [])) != len(set(p.get("required_permissions", [])))
    ]
    assert duplicated == []


def test_decorations_require_nothing() -> None:
    assert {p["id"] for p in _plugins() if p.get("executable") is False} == DECORATIONS
    assert [p["id"] for p in _plugins() if p["id"] in DECORATIONS and _declared(p)] == []


@pytest.mark.parametrize(("step_id", "expected"), sorted(PINNED.items()))
def test_high_impact_steps_keep_their_permissions(step_id: str, expected: frozenset[str]) -> None:
    assert set(_declared(_plugin(step_id))) == expected


@pytest.mark.parametrize("step_id", sorted(NO_EXTRA_PERMISSION))
def test_pure_steps_require_nothing_extra(step_id: str) -> None:
    assert _declared(_plugin(step_id)) == []
    assert _plugin(step_id).get("conditional_permissions", []) == []


def test_every_executable_step_outside_the_pure_list_requires_something() -> None:
    """An executable step that declares nothing must be a decision recorded in this file."""
    undeclared = [
        p["id"]
        for p in _plugins()
        if p["id"] not in DECORATIONS
        and p["id"] not in NO_EXTRA_PERMISSION
        and not _declared(p)
        and not p.get("conditional_permissions")
    ]
    assert undeclared == []


def _rules(plugin: dict[str, Any]) -> list[dict[str, Any]]:
    return plugin.get("conditional_permissions", [])


def test_conditional_rules_are_exactly_the_pinned_ones() -> None:
    found = {
        p["id"]: frozenset((r["config_key"], perm) for r in _rules(p) for perm in r["require"])
        for p in _plugins()
        if _rules(p)
    }
    assert found == CONDITIONAL


def test_conditional_rules_require_catalogue_permissions() -> None:
    unknown = {
        (p["id"], perm)
        for p in _plugins()
        for rule in _rules(p)
        for perm in rule["require"]
        if perm not in _catalogue()
    }
    assert unknown == set()


def _step_config(plugin: dict[str, Any]) -> dict[str, Any]:
    module = importlib.import_module(f"workflow_steps.{plugin['directory']}.config")
    return module.get_config()


def test_conditional_rules_name_a_real_config_key_with_the_steps_own_default() -> None:
    """A typo in ``config_key`` would make the rule never fire; a drifted default would make it
    fire (or not) for a step left unconfigured."""
    problems: list[str] = []
    for plugin in _plugins():
        if not _rules(plugin):
            continue
        config = _step_config(plugin)
        for rule in _rules(plugin):
            key = rule["config_key"]
            if key not in config:
                problems.append(f"{plugin['id']}: {key} is not in get_config()")
                continue
            own = config[key]
            # A blank text and an off flag are what "no default" already means.
            expected = None if own is False or own in (None, "") else own
            if rule.get("default") != expected:
                problems.append(
                    f"{plugin['id']}: {key} default {rule.get('default')!r} != {expected!r}"
                )
    assert problems == []


def test_the_catalogue_gains_the_new_permissions() -> None:
    catalogue = {(resource, action) for resource, action, _ in DEFAULT_PERMISSIONS}
    assert NEW_PERMISSIONS <= catalogue


def test_catalogue_has_no_duplicate_pairs() -> None:
    pairs = [(resource, action) for resource, action, _ in DEFAULT_PERMISSIONS]
    assert len(pairs) == len(set(pairs))


def test_new_permissions_are_given_to_no_seeded_role_but_admin() -> None:
    assert NEW_PERMISSIONS.isdisjoint(VIEWER_PERMISSIONS)
    assert NEW_PERMISSIONS.isdisjoint(AI_ASSISTANT_PERMISSIONS)


@pytest.mark.parametrize(("resource", "action"), sorted(NEWLY_PROTECTED))
def test_high_impact_permissions_are_admin_granted_only(resource: str, action: str) -> None:
    assert _is_protected(Permission(resource=resource, action=action))


@pytest.mark.parametrize(("resource", "action"), sorted(NEW_PERMISSIONS - NEWLY_PROTECTED))
def test_the_other_new_permissions_stay_delegable(resource: str, action: str) -> None:
    assert not _is_protected(Permission(resource=resource, action=action))


def test_plugin_definition_defaults_to_no_permission() -> None:
    plugin = PluginDefinition(
        id="x", name="X", overview="o", description="d", artifact_type="t", directory="x"
    )
    assert plugin.required_permissions == []


def test_plugin_definition_accepts_a_resource_action_pair() -> None:
    plugin = PluginDefinition(
        id="x",
        name="X",
        overview="o",
        description="d",
        artifact_type="t",
        directory="x",
        required_permissions=["sources.catalyst_center:execute"],
    )
    assert plugin.required_permissions == ["sources.catalyst_center:execute"]


@pytest.mark.parametrize("bad", ["netmiko", "netmiko:", ":execute", "Netmiko:execute", "a:b:c", ""])
def test_plugin_definition_rejects_a_malformed_permission(bad: str) -> None:
    with pytest.raises(ValidationError):
        PluginDefinition(
            id="x",
            name="X",
            overview="o",
            description="d",
            artifact_type="t",
            directory="x",
            required_permissions=[bad],
        )


def test_plugin_definition_rejects_a_repeated_permission() -> None:
    with pytest.raises(ValidationError):
        PluginDefinition(
            id="x",
            name="X",
            overview="o",
            description="d",
            artifact_type="t",
            directory="x",
            required_permissions=["netmiko:execute", "netmiko:execute"],
        )
