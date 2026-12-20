"""What a workflow step needs, and what a user is missing for it (doc/plans/ENFORCE_RBAC.md).

The single resolver behind every enforcement point: saving a workflow, starting a run, creating or
firing a schedule, and executing a step. It reads the declaration in
``workflow_steps/registry.yaml``:

* ``required_permissions``: always needed by the step;
* ``conditional_permissions``: needed only when the step's configuration says so (a git source
  instead of the export directory, a push flag, a keyed crypto algorithm, ...).

Evaluation is pure: it looks at the node's saved configuration and nothing else, so it can run at
save time without touching a device, a repository or a credential. A user's permissions are loaded
once (``RBACService.get_user_permission_strings``: role grants merged with per-user overrides, the
same precedence as ``RBACService.has_permission``) and compared as ``resource:action`` strings.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from models.plugins import PluginCondition, PluginDefinition
from repositories.user_repository import UserRepository
from services.auth.rbac_service import RBACService
from services.git.repository_service import GitRepositoryService
from services.git.write_policy import write_denial
from services.workflow_context.flags import parse_bool_flag


@dataclass(frozen=True)
class MissingPermission:
    """One permission a user lacks for one step of a canvas."""

    node_id: str | None
    step_id: str
    permission: str


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _effective_value(rule: PluginCondition, config: Mapping[str, Any]) -> Any:
    """The configured value, or the rule's default when the key is missing or blank."""
    value = config.get(rule.config_key)
    return rule.default if _is_blank(value) else value


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip().lower()


def _flag_is_on(value: Any) -> bool:
    """The step's own boolean parsing; a value it would reject still counts as on, so a typo
    never turns a required permission off (the step fails on it later anyway)."""
    try:
        return parse_bool_flag({"flag": value}, "flag", default=False)
    except ValueError:
        return True


def _rule_applies(rule: PluginCondition, config: Mapping[str, Any]) -> bool:
    value = _effective_value(rule, config)
    if rule.equals is not None:
        return _text(value) == rule.equals.strip().lower()
    if rule.none_of is not None:
        return _text(value) not in {item.strip().lower() for item in rule.none_of}
    if rule.is_true:
        return _flag_is_on(value)
    if rule.is_set:
        return not _is_blank(value)
    return False


def git_write_repository_id(plugin: PluginDefinition, config: Mapping[str, Any]) -> int | None:
    """The repository this step would push to with this configuration, if it pushes to one.

    Read the way the steps read ``git_repository_id`` (``workflow_steps/common/
    git_repository_loader`` cannot be imported from here): a whole number or its text; a bool, a
    fractional number or text that is not a number is no repository, and the step refuses it on
    its own.
    """
    declaration = plugin.writes_git_repository
    if declaration is None:
        return None
    if declaration.when is not None and not _rule_applies(declaration.when, config):
        return None
    raw = config.get(declaration.repository_key)
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    if isinstance(raw, float) and not raw.is_integer():
        return None
    try:
        return int(raw)
    except TypeError, ValueError:
        return None


def required_permissions(plugin: PluginDefinition, config: Mapping[str, Any]) -> list[str]:
    """Declared permissions first, then those of every matching rule; no repeats, stable order."""
    needed = list(plugin.required_permissions)
    for rule in plugin.conditional_permissions:
        if _rule_applies(rule, config):
            needed.extend(rule.require)
    return list(dict.fromkeys(needed))


def missing_for_node(
    held: frozenset[str], plugin: PluginDefinition, config: Mapping[str, Any]
) -> list[str]:
    return [item for item in required_permissions(plugin, config) if item not in held]


def _executable_steps(
    nodes: Iterable[Mapping[str, Any]], plugins_by_id: Mapping[str, PluginDefinition]
) -> Iterator[tuple[str | None, PluginDefinition, Mapping[str, Any]]]:
    """``(node id, step, its configuration)`` of every executable step on a canvas.

    Decorations, unknown step kinds and malformed nodes are skipped: the validation service already
    reports the last two, and a decoration runs nothing.
    """
    for node in nodes:
        data = node.get("data")
        kind = data.get("kind") if isinstance(data, dict) else None
        plugin = plugins_by_id.get(kind) if isinstance(kind, str) else None
        if plugin is None or not plugin.executable or not isinstance(data, dict):
            continue
        config = data.get("pluginConfig")
        yield node.get("id"), plugin, config if isinstance(config, dict) else {}


def _needed_for_canvas(
    nodes: Iterable[Mapping[str, Any]], plugins_by_id: Mapping[str, PluginDefinition]
) -> list[MissingPermission]:
    """Every permission the executable steps on a canvas need (held or not)."""
    return [
        MissingPermission(node_id, plugin.id, permission)
        for node_id, plugin, config in _executable_steps(nodes, plugins_by_id)
        for permission in required_permissions(plugin, config)
    ]


def missing_for_canvas(
    held: frozenset[str],
    nodes: Iterable[Mapping[str, Any]],
    plugins_by_id: Mapping[str, PluginDefinition],
) -> list[MissingPermission]:
    """Every permission ``held`` lacks for the executable steps on a canvas."""
    needed = _needed_for_canvas(nodes, plugins_by_id)
    return [item for item in needed if item.permission not in held]


def _signature(node: Mapping[str, Any]) -> tuple[Any, Any]:
    """What a node does: its step kind and configuration (not its position or label)."""
    data = node.get("data")
    data = data if isinstance(data, dict) else {}
    config = data.get("pluginConfig")
    return data.get("kind"), config if isinstance(config, dict) else {}


def changed_nodes(
    old_nodes: Iterable[Mapping[str, Any]], new_nodes: Iterable[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """The nodes a save introduces: new ones, and ones whose step kind or configuration changed.

    A node that was moved, relabelled or left alone is not the saver's doing, and a removed one
    needs nothing, so only these are held against the saver's permissions.
    """
    # Old nodes without an id are not recorded, so a new node without one never matches: it counts
    # as new.
    before = {node.get("id"): _signature(node) for node in old_nodes if node.get("id") is not None}
    return [node for node in new_nodes if before.get(node.get("id")) != _signature(node)]


def describe_missing(
    missing: Iterable[MissingPermission], plugins_by_id: Mapping[str, PluginDefinition]
) -> str:
    """``Run Command: netmiko:execute; Send Webhook: webhooks:send``, one entry per step kind."""
    by_step: dict[str, list[str]] = {}
    for item in missing:
        permissions = by_step.setdefault(item.step_id, [])
        if item.permission not in permissions:
            permissions.append(item.permission)
    return "; ".join(
        f"{plugins_by_id[step].name if step in plugins_by_id else step}: {', '.join(permissions)}"
        for step, permissions in by_step.items()
    )


class StepPermissionService:
    """The resolver bound to a session and the registry's steps."""

    def __init__(
        self, db: Session, plugins_by_id: Mapping[str, PluginDefinition] | None = None
    ) -> None:
        self._db = db
        self._plugins_by_id: Mapping[str, PluginDefinition] = plugins_by_id or {}

    def held_permissions(self, user_id: int | None) -> frozenset[str]:
        """The user's effective permissions; nothing for no user, an unknown or inactive one."""
        if user_id is None or not UserRepository(self._db).is_active(user_id):
            return frozenset()
        return self._effective_permissions(user_id)

    def _effective_permissions(self, user_id: int) -> frozenset[str]:
        return frozenset(RBACService(self._db).get_user_permission_strings(user_id))

    def denial_for_step(
        self, user_id: int | None, plugin: PluginDefinition, config: Mapping[str, Any]
    ) -> str | None:
        """Why this user may not execute this step right now, or ``None`` if they may.

        Called just before an executor runs: the user must still be active (even for a step that
        needs nothing), and, for a step that needs permissions, still hold every one. A step that
        pushes to a repository's configured branch is also held to the repository rule
        (``git_write_denial``). A run for no user (its user was deleted) executes nothing. Nothing
        is cached, so a change made while the run was in progress takes effect at the next step. A
        step that needs nothing never reads the permissions.
        """
        if user_id is None:
            return "This run acts for no user, so no step may execute."
        if not UserRepository(self._db).is_active(user_id):
            return "The user this run acts for is no longer active."
        needed = required_permissions(plugin, config)
        if not needed:
            return self.git_write_denial(user_id, plugin, config)
        held = self._effective_permissions(user_id)
        missing = [item for item in needed if item not in held]
        if not missing:
            return self.git_write_denial(user_id, plugin, config)
        names = ", ".join(f"'{item}'" for item in missing)
        noun = "permission" if len(missing) == 1 else "permissions"
        return (
            f"Step '{plugin.name}' needs the {noun} {names}, "
            "which the user this run acts for does not hold."
        )

    def git_write_denial(
        self, user_id: int | None, plugin: PluginDefinition, config: Mapping[str, Any]
    ) -> str | None:
        """Why this step may not push to the repository it is configured for, or ``None``.

        A step that pushes to a repository's configured branch (``writes_git_repository``) is held
        to the rule of a direct edit in the Git Files editor: a repository of a sensitive category
        needs the admin role (``services/git/write_policy.py``). A repository that does not exist
        is left to the step to report; a step that writes none never reads the repositories.
        """
        repository_id = git_write_repository_id(plugin, config)
        if repository_id is None:
            return None
        repository = GitRepositoryService(self._db).get_repository(repository_id)
        if repository is None:
            return None
        denial = write_denial(self._db, user_id, repository)
        return None if denial is None else f"Step '{plugin.name}': {denial}"

    def git_write_denials_for_canvas(
        self, user_id: int | None, nodes: Iterable[Mapping[str, Any]]
    ) -> list[str]:
        """Why the user may not push to the repository each step is configured for (see
        ``git_write_denial``); a canvas that pushes nothing never reads the repositories."""
        denials = (
            self.git_write_denial(user_id, plugin, config)
            for _node_id, plugin, config in _executable_steps(nodes, self._plugins_by_id)
        )
        return [denial for denial in denials if denial is not None]

    def git_write_denials_for_changed(
        self,
        user_id: int | None,
        old_nodes: Iterable[Mapping[str, Any]],
        new_nodes: Iterable[Mapping[str, Any]],
    ) -> list[str]:
        """``git_write_denials_for_canvas`` for the steps a save adds or changes."""
        return self.git_write_denials_for_canvas(user_id, changed_nodes(old_nodes, new_nodes))

    def missing_for_canvas(
        self, user_id: int | None, nodes: Iterable[Mapping[str, Any]]
    ) -> list[MissingPermission]:
        """The permissions the user lacks; a canvas that needs none never reads them."""
        return self._missing(user_id, _needed_for_canvas(nodes, self._plugins_by_id))

    def missing_for_changed(
        self,
        user_id: int | None,
        old_nodes: Iterable[Mapping[str, Any]],
        new_nodes: Iterable[Mapping[str, Any]],
    ) -> list[MissingPermission]:
        """The permissions the user lacks for the steps a save adds or changes."""
        changed = changed_nodes(old_nodes, new_nodes)
        return self._missing(user_id, _needed_for_canvas(changed, self._plugins_by_id))

    def _missing(
        self, user_id: int | None, needed: list[MissingPermission]
    ) -> list[MissingPermission]:
        if not needed:  # nothing needed: the permissions are never read
            return []
        held = self.held_permissions(user_id)
        return [item for item in needed if item.permission not in held]
