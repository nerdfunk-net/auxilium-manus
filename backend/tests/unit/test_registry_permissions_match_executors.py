"""ENFORCE_RBAC: the permissions a step declares match what its code reaches.

``test_registry_required_permissions.py`` pins the declarations; this guard checks them against the
steps' own source, so the map cannot quietly stay narrower than what an executor does. A step
that imports a helper which reads a stored template, a git repository, the export directory, a
configured source, a secret store or a credential must declare a permission that guards the same
capability (any one of the listed ones, required or conditional), and a step that declares nothing
must import none of the helpers that reach outside the run.

The check is by import, so it sees a step package's own modules, not what a ``common/`` helper calls
in turn; an import it cannot map needs an entry in ``REVIEWED`` with the reason.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
import yaml

STEPS = Path(__file__).resolve().parents[2] / "workflow_steps"

# A helper module -> the permissions that guard what it reaches (the step needs one of them,
# declared as required or in a conditional rule).
GUARDED_BY: dict[str, frozenset[str]] = {
    "workflow_steps.common.template_content": frozenset({"templates:read"}),
    "workflow_steps.common.file_source_root": frozenset({"export_files:read", "git.files:read"}),
    "workflow_steps.common.reference_reader": frozenset({"export_files:read", "git.files:read"}),
    "workflow_steps.common.git_repository_loader": frozenset(
        {"git.files:read", "git.files:write", "git.operations:execute"}
    ),
    "workflow_steps.common.git_workflow_step": frozenset(
        {"git.files:read", "git.files:write", "git.operations:execute"}
    ),
    "workflow_steps.common.nautobot_source": frozenset({"sources.nautobot:read"}),
    "workflow_steps.common.nautobot_step": frozenset({"sources.nautobot:read"}),
    "workflow_steps.common.batfish_context": frozenset(
        {"sources.batfish:query", "sources.batfish:write"}
    ),
    "workflow_steps.common.pyats_batch": frozenset({"sources.pyats:read"}),
    "workflow_steps.common.ise_step": frozenset({"sources.ise:read", "sources.ise:write"}),
    "workflow_steps.common.controller_sources": frozenset(
        {"sources.aci:read", "sources.catalyst_center:read"}
    ),
    "workflow_steps.common.secret_manager_step": frozenset(
        {"secret_manager.secrets:read", "secret_manager.secrets:write"}
    ),
    "workflow_steps.common.agent_source": frozenset({"sources.agent:read"}),
    "workflow_steps.common.mattermost_source": frozenset({"sources.mattermost:read"}),
    "workflow_steps.common.device_file_upload": frozenset({"netmiko:execute"}),
    "services.git.sync": frozenset({"git.files:read", "git.files:write", "git.operations:execute"}),
}

# Imports that reach outside the run at all: a step that declares nothing may use none of them.
OUTSIDE_THE_RUN = (
    "httpx",
    "requests",
    "smtplib",
    "socket",
    "subprocess",
    "services.credentials",
    "services.templates",
    "services.secret_manager",
    "services.mail",
    "services.network.netmiko.connection",
    "services.network.netmiko.service",
    "workflow_steps.common.credential_resolver",
    "service_factory",
)

# (step id, imported module) -> why the step may import it without a matching declaration.
REVIEWED: dict[tuple[str, str], str] = {
    ("get-from-user", "workflow_steps.common.nautobot_source"): (
        "reads a saved inventory only when a run parameter is an inventory reference, which is "
        "decided by the run's inputs and not by the step's configuration, so no rule can name it; "
        "recorded in doc/SECURITY-NOTES.md"
    ),
    ("get-from-user", "service_factory"): "builds the Nautobot service for the same inventory read",
    ("configure-replace-config", "workflow_steps.common.device_file_upload"): (
        "imports only parse_device_token, a pure parser; the step talks to the pyATS shim and does "
        "not open an SSH or SCP session itself"
    ),
}


def _plugins() -> list[dict[str, Any]]:
    return yaml.safe_load((STEPS / "registry.yaml").read_text())["plugins"]


def _imports(directory: str) -> set[str]:
    found: set[str] = set()
    for path in sorted((STEPS / directory).rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                found.add(node.module)
                found.update(f"{node.module}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
    return found


def _declared(plugin: dict[str, Any]) -> set[str]:
    declared = set(plugin.get("required_permissions", []))
    for rule in plugin.get("conditional_permissions", []):
        declared.update(rule["require"])
    return declared


def _executable() -> list[dict[str, Any]]:
    return [p for p in _plugins() if p.get("executable", True) is not False]


def _uses(imports: set[str], module: str) -> bool:
    return any(item == module or item.startswith(module + ".") for item in imports)


def _problems_guarded() -> list[str]:
    problems = []
    for plugin in _executable():
        imports = _imports(plugin["directory"])
        declared = _declared(plugin)
        for module, guards in GUARDED_BY.items():
            if _uses(imports, module) and not declared & guards:
                if (plugin["id"], module) in REVIEWED:
                    continue
                problems.append(
                    f"{plugin['id']} imports {module} but declares none of {sorted(guards)}"
                )
    return problems


def _problems_undeclared() -> list[str]:
    problems = []
    for plugin in _executable():
        if _declared(plugin) or plugin.get("writes_git_repository"):
            continue
        imports = _imports(plugin["directory"])
        for module in OUTSIDE_THE_RUN:
            if _uses(imports, module) and (plugin["id"], module) not in REVIEWED:
                problems.append(f"{plugin['id']} declares no permission but imports {module}")
    return problems


def test_a_step_that_reaches_a_guarded_capability_declares_its_permission() -> None:
    assert _problems_guarded() == []


def test_a_step_that_declares_nothing_reaches_nothing_outside_the_run() -> None:
    assert _problems_undeclared() == []


def test_every_reviewed_exception_is_still_needed() -> None:
    """Two-sided: an entry whose step no longer imports the module must go."""
    ids = {p["id"]: p for p in _executable()}
    stale = [
        (step, module)
        for (step, module) in REVIEWED
        if step not in ids or not _uses(_imports(ids[step]["directory"]), module)
    ]
    assert stale == []


def test_every_guarded_helper_module_exists() -> None:
    """A renamed helper would silently stop being checked."""
    missing = [
        module
        for module in list(GUARDED_BY) + list(OUTSIDE_THE_RUN)
        if module.startswith("workflow_steps.")
        and not (STEPS.parent / (module.replace(".", "/") + ".py")).exists()
        and not (STEPS.parent / module.replace(".", "/")).is_dir()
    ]
    assert missing == []


@pytest.mark.parametrize(
    ("step_id", "module"),
    [
        ("render-jinja-template", "workflow_steps.common.template_content"),
        ("update-config-context", "workflow_steps.common.template_content"),
        ("compare-data", "workflow_steps.common.reference_reader"),
        ("set-default-attributes", "workflow_steps.common.git_repository_loader"),
        ("undefined-and-unused", "workflow_steps.common.batfish_context"),
    ],
)
def test_the_steps_the_review_found_really_import_the_helper(step_id: str, module: str) -> None:
    """If this fails the scan no longer sees what it was written to catch."""
    plugin = next(p for p in _executable() if p["id"] == step_id)
    assert _uses(_imports(plugin["directory"]), module)
