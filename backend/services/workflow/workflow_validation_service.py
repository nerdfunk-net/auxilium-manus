"""Validates a workflow's canvas beyond the structural checks WorkflowService
already runs (cycle detection, stop-here placement, static attributes) — see
doc/ai_collaboration/VALIDATION_PLAN.md. Tiers 1-4 in this pass:

- Tier 1 (schema conformance): a step's pluginConfig has every field its registry
  entry marks required — unless that field has a real default (registry
  `default:`, or the step's own `config.py::get_config()`), in which case
  leaving it blank is not an error: the step falls back to that default at
  save/run time. Never re-declares those defaults a third time here.
- Tier 2 (reference existence): credential_reference/git_repository_id/*_source_id/
  inventory_id values resolve for the acting user. Existing resolvers are reused,
  never re-implemented — CredentialsService, git_repository_loader,
  SettingsRepository, reference_resolver's inventory resolver.
  The same tier reports ``missing_step_permission``: a permission the step needs
  (``required_permissions`` / ``conditional_permissions`` in the registry) that the acting user
  does not hold (doc/plans/ENFORCE_RBAC.md). With no user at all nobody holds anything, so every
  step that needs a permission is reported: a run is always for a user (the signed-webhook deploy
  runs as the user who staged the change request). ``git_write_not_permitted`` is the same kind
  of finding for a step that pushes to the configured branch of a repository of a sensitive
  category (templates, workflows, ...) when the user is not an administrator.
- Tier 3 (capability flow): a static DAG walk checking every step's declared
  `requires`/`requires_parsed` is satisfiable from some upstream path, reusing
  the same rules the runtime guards enforce (services/workflow_context/guards.py)
  — `effective_produces` (config-aware, e.g. get-device-configs' produces
  depends on `config_format`), `consumes`, and graph resolution
  (services/execution/step_runner/graph_resolution.py: funnels, author-disabled
  steps, stop-here truncation, canvas-decoration filtering) so the walked graph
  matches exactly what StepRunner would execute.
- Tier 4 (named attribute-path wiring, advisory): a best-effort scan for
  `parsed.<node-id>...` references (services/workflow_context/node_result.py's
  addressing scheme) whose `<node-id>` is a real canvas node that is NOT
  upstream of the referencing step — the flat-key/stale-reference class of bug
  described in that module's docstring. Warnings only, never errors: dynamic
  keys and a coincidental output_key match make this provably incomplete.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from typing import Any

from sqlalchemy.orm import Session

from core.cisco_secret import is_cisco_algorithm
from models.plugins import PluginDefinition
from models.workflow_context import Capability
from models.workflow_validation import ValidationFinding, WorkflowValidationResult
from repositories.settings_repository import SettingsRepository
from services.auth.step_permission_service import StepPermissionService, required_permissions
from services.credentials.credentials_service import CredentialsService
from services.execution.fan_out_topology import validate_fan_out_topology
from services.execution.graph import GraphCycleError, downstream_node_ids, topological_order
from services.execution.reference_resolver import REF_RESOLVERS, ReferenceValidationError
from services.execution.step_runner import graph_resolution as _gr
from services.git.repository_service import GitRepositoryService
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.device_filter import selects_every_device
from services.workflow.network_param_validation import network_param_findings
from services.workflow_context.attribute_expression.route_values import (
    classify_values,
    outcome_problem,
    raw_values_to_list,
)
from services.workflow_context.guards import StepCapabilitySpec, effective_produces
from services.workflow_context.registry import capability_spec_from_plugin
from services.workflow_context.secret_expression import secret_expression_problem

# Outcome names whose branch only ever carries devices a step could NOT
# process — mirrors frontend/.../utils/capability-graph.ts's
# FAILURE_CLASS_OUTCOMES exactly (same reasoning: "mismatch" is deliberately
# excluded, it's a normal successful result like compare-data's
# comparison_diff, not a per-device failure). A finding on such an outcome's
# downstream path must not be silenced by capabilities the step only
# guarantees on its success path.
_FAILURE_CLASS_OUTCOMES = frozenset({"failure", "fail", "error"})


@dataclass(frozen=True)
class _CapabilityState:
    capabilities: frozenset[Capability]
    parsed_keys: frozenset[str]


_EMPTY_CAPABILITY_STATE = _CapabilityState(frozenset(), frozenset())


def _is_failure_class_outcome(name: str) -> bool:
    return name.strip().lower() in _FAILURE_CLASS_OUTCOMES


def _intersect_capability_states(states: list[_CapabilityState]) -> _CapabilityState:
    """Meet operation at a join (multiple parents): only what EVERY incoming
    branch guarantees survives. Deliberately conservative — a capability
    produced on only one branch of an unresolved fork isn't guaranteed for a
    device that could have arrived via the other one. See
    doc/ai_collaboration/VALIDATION_PLAN.md's Tier 3 section."""
    if not states:
        return _EMPTY_CAPABILITY_STATE
    capabilities = states[0].capabilities
    parsed_keys = states[0].parsed_keys
    for state in states[1:]:
        capabilities = capabilities & state.capabilities
        parsed_keys = parsed_keys & state.parsed_keys
    return _CapabilityState(capabilities, parsed_keys)


# Matches "parsed.<candidate>" wherever it appears in a config string —
# standalone (route-on-attribute's attribute_path, update-attribute's
# source_path/destination_path, list-contains, ...) or inside a Jinja
# placeholder (render-jinja-template, and any step whose config is a placeholder template):
# both expose "parsed" as a top-level namespace — see
# services/workflow_context/device_template.py::build_template_context and
# workflow_steps/common/jinja_render.py::build_jinja_context, neither of
# which nests it under "device."). `\b` matches equally after a space, "{",
# or "." (e.g. inside "device.parsed.x", if that spelling is ever used), so
# this needs no separate Jinja-aware branch.
_PARSED_PATH_CANDIDATE_RE = re.compile(r"\bparsed\.([A-Za-z0-9_-]+)")

# Step kinds whose executor nests its own per-run result under its own canvas
# node id via services.workflow_context.node_result.set_node_result — i.e.
# `parsed.<node_id>.<key>` only resolves to something real when `<node_id>`
# is THAT step's own id. Built from `grep -rl set_node_result
# workflow_steps/*/executor.py`, not the registry (registry.yaml's
# `output_key` field is reused, ambiguously, for both this node-id-keyed
# convention and a plain user-chosen `parsed.<output_key>` namespace with no
# node-id prefix — e.g. parse-cisco-config — so it can't tell the two apart;
# the executor import is the one unambiguous, current signal). Keep this in
# sync if a new step starts/stops calling set_node_result.
_NODE_SCOPED_PARSED_STEP_KINDS = frozenset(
    {
        "batfish-validate-facts",
        "compare-data",
        "compare-pyats-snapshot",
        "configure-replace-config",
        "filter-output",
        "list-contains",
        "login-successful",
        "merge-content",
        "reachable",
        "route-on-content",
        "update-content",
    }
)


def _iter_config_strings(value: Any) -> Iterator[str]:
    """Recursively yield every string leaf in a pluginConfig-shaped value
    (dicts, lists, and nested combinations thereof — e.g. update-attribute's
    `attributes: [{...}, {...}]`)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_config_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_config_strings(item)


# Mirrors frontend/.../workflow-import.ts's SHARED_SECRET_STEP_KINDS/GENERIC_STEP_KINDS —
# which Credential.type a step's credential_reference resolves against. Unlisted
# kinds default to "ssh", matching that module's documented default.
_SHARED_SECRET_STEP_KINDS = frozenset({"encrypt-attribute", "decrypt-attribute"})
_GENERIC_STEP_KINDS = frozenset({"add-pyats-testbed"})
# Steps that send the password to a host named in their own config: `generic` only,
# never a device `ssh` credential (mirrors CredentialManager.generic_only). None today:
# send-mail uses the server configured under Settings -> Mail and ignores any credential here.
_GENERIC_ONLY_STEP_KINDS: frozenset[str] = frozenset()
# Steps that no longer read `credential_reference`; a legacy value is ignored, not validated.
_CREDENTIAL_IGNORED_STEP_KINDS = frozenset({"send-mail"})
# send-webhook sends its credential to a URL the author chose, so the type follows ``auth_type``:
# basic -> `generic` only, bearer / header -> `token`, none -> the reference is ignored
# (mirrors CredentialManager.generic_only / .token and workflow-import.ts).
_WEBHOOK_STEP_KIND = "send-webhook"
_WEBHOOK_AUTH_CREDENTIAL_TYPES = {"basic": "generic_only", "bearer": "token", "header": "token"}
# Config field that names another canvas step (the rendered template a deploy step sends, ...).
_SOURCE_STEP_FIELD = "source_step_node_id"
# ``update-content`` keeps that reference inside each rendered-template rule of ``replace_rules``.
_UPDATE_CONTENT_KIND = "update-content"
# Config fields that carry a secret and therefore must be {path} references, never literals
# (see services/workflow_context/secret_expression.py).
_EXPRESSION_ONLY_SECRET_FIELDS: dict[str, tuple[str, ...]] = {
    "add-to-ise": ("new_key",),
    "update-ise-tacacs-key": ("new_key",),
}

# Credential.type values each inferred credential_type accepts — mirrors
# services/credentials/manager.py's _SSH_TYPES/_GENERIC_TYPES/_SHARED_SECRET_TYPES.
_ACCEPTED_CREDENTIAL_TYPES: dict[str, frozenset[str]] = {
    "ssh": frozenset({"ssh"}),
    "generic": frozenset({"ssh", "generic"}),
    "generic_only": frozenset({"generic"}),
    "shared_secret": frozenset({"shared_secret"}),
    "token": frozenset({"token"}),
}

# pluginConfig key -> Settings row prefix, for the four `*_source_id` fields.
_SOURCE_ID_FIELDS: dict[str, str] = {
    "nautobot_source_id": "nautobot",
    "mattermost_source_id": "mattermost",
    "batfish_source_id": "batfish",
    "pyats_source_id": "pyats",
    "ttp_source_id": "ttp",
}

# On a step that has a ``parser`` field, these source ids are only used (and required) for the
# parser named here. A leftover id for another parser (``ttp_source_id`` with ``textfsm``) must not
# fail validation when that source is not configured: many installations run neither TTP nor pyATS.
_PARSER_GATED_SOURCES: dict[str, str] = {"ttp_source_id": "ttp", "pyats_source_id": "genie"}


def _source_id_in_use(config_key: str, plugin_config: dict[str, Any]) -> bool:
    needed_for = _PARSER_GATED_SOURCES.get(config_key)
    parser = plugin_config.get("parser")
    if needed_for is None or not isinstance(parser, str):
        return True
    return parser.strip().lower() == needed_for


def _infer_credential_type(step_kind: str, plugin_config: dict[str, Any] | None = None) -> str:
    if step_kind == _WEBHOOK_STEP_KIND:
        auth_type = str((plugin_config or {}).get("auth_type") or "none").strip().lower()
        return _WEBHOOK_AUTH_CREDENTIAL_TYPES.get(auth_type, "ssh")
    if step_kind in _SHARED_SECRET_STEP_KINDS:
        return "shared_secret"
    if step_kind in _GENERIC_ONLY_STEP_KINDS:
        return "generic_only"
    if step_kind in _GENERIC_STEP_KINDS:
        return "generic"
    return "ssh"


def _step_references(
    plugin: PluginDefinition, plugin_config: dict[str, Any]
) -> list[tuple[str, str]]:
    """``(label, node id)`` of every non-blank canvas step the config names: the top-level
    ``source_step_node_id`` and, for ``update-content``, the one of each rendered-template rule."""
    found: list[tuple[str, str]] = []
    if any(field.name == _SOURCE_STEP_FIELD for field in plugin.metadata.configuration_input):
        raw = plugin_config.get(_SOURCE_STEP_FIELD)
        if isinstance(raw, str) and raw.strip():
            found.append((_SOURCE_STEP_FIELD, raw.strip()))
    rules = plugin_config.get("replace_rules")
    if plugin.id == _UPDATE_CONTENT_KIND and isinstance(rules, list):
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict) or rule.get("replacement_mode") != "rendered_template":
                continue
            raw = rule.get(_SOURCE_STEP_FIELD)
            if isinstance(raw, str) and raw.strip():
                found.append((f"replace_rules[{index}].{_SOURCE_STEP_FIELD}", raw.strip()))
    return found


def _credential_reference_in_use(step_kind: str, plugin_config: dict[str, Any]) -> bool:
    """Whether the step reads ``credential_reference`` at all (a stale value is not validated)."""
    if step_kind in _CREDENTIAL_IGNORED_STEP_KINDS:
        return False
    if step_kind == _WEBHOOK_STEP_KIND:
        auth_type = str(plugin_config.get("auth_type") or "none").strip().lower()
        return auth_type in _WEBHOOK_AUTH_CREDENTIAL_TYPES
    return True


class _ActingUser:
    """Marks ``permissions_user_id`` as not given: the acting user's permissions are checked.

    An explicit ``None`` is different: it means nobody (an AI session whose human is gone), so the
    ``ai-assistant`` account that happens to be the acting user must not stand in for them.
    """


_ACTING_USER = _ActingUser()


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    return False


def _missing_permission_findings(
    node_id: str | None,
    plugin: PluginDefinition,
    plugin_config: dict[str, Any],
    held_permissions: Callable[[], frozenset[str]],
) -> list[ValidationFinding]:
    """One error per permission the step needs and the acting user does not hold."""
    needed = required_permissions(plugin, plugin_config)
    if not needed:
        return []
    held = held_permissions()
    return [
        ValidationFinding(
            node_id=node_id,
            tier=2,
            severity="error",
            code="missing_step_permission",
            message=(
                f"Step '{plugin.name}' needs the permission '{permission}', which you do not hold."
            ),
        )
        for permission in needed
        if permission not in held
    ]


def _graph_reshaping_warnings(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[ValidationFinding]:
    """Warn about the two silent reshapings the engine applies (C1-14).

    * a disabled step without parents turns its successors into start steps;
    * a stop-here truncates a node that another path still feeds.
    """
    findings: list[ValidationFinding] = []
    node_ids = {n["id"] for n in nodes if "id" in n}
    has_parent = {e.get("target") for e in edges if e.get("source") in node_ids}
    has_child = {e.get("source") for e in edges if e.get("target") in node_ids}
    for node in nodes:
        node_id = node.get("id")
        if node_id is None or not _gr._is_author_disabled(node):
            continue
        if node_id not in has_parent and node_id in has_child:
            findings.append(
                ValidationFinding(
                    node_id=node_id,
                    tier=1,
                    severity="warning",
                    code="disabled_root_step",
                    message=(
                        "This disabled step has no input, so the steps below it become start "
                        "steps and run with no devices."
                    ),
                )
            )

    stop_ids = {
        n["id"] for n in nodes if "id" in n and (n.get("data") or {}).get("kind") == "stop-here"
    }
    if stop_ids:
        truncated: set[str] = set()
        for stop_id in stop_ids:
            truncated |= downstream_node_ids(stop_id, nodes, edges)
        for node_id in sorted(truncated):
            fed_elsewhere = any(
                e.get("target") == node_id
                and e.get("source") in node_ids
                and e.get("source") not in truncated
                and e.get("source") not in stop_ids
                for e in edges
            )
            if fed_elsewhere:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=1,
                        severity="warning",
                        code="stop_here_cuts_shared_node",
                        message=(
                            "A Stop Here step above this one truncates it although another "
                            "path also feeds it; it will not run."
                        ),
                    )
                )
    return findings


class WorkflowValidationService:
    def __init__(self, db: Session, plugin_registry_service: PluginRegistryService) -> None:
        self.db = db
        self._plugin_registry_service = plugin_registry_service
        self._plugins_by_id: dict[str, PluginDefinition] = {
            plugin.id: plugin for plugin in plugin_registry_service.get_registry().plugins
        }
        self._settings_repo = SettingsRepository(db)
        # get_plugin_config() dynamically imports each step's config.py on
        # every call — memoize per plugin id so a workflow with many nodes of
        # the same kind (e.g. several run-command steps) only pays that cost
        # once per validate() call, not once per node.
        self._config_defaults_cache: dict[str, dict[str, Any]] = {}

    def _config_default(self, plugin_id: str, field_name: str) -> Any:
        if plugin_id not in self._config_defaults_cache:
            # None means "unknown plugin id" (never true here — the caller
            # already resolved `plugin` from the same registry); {} means "no
            # config.py / no get_config() default", equally fine to cache.
            self._config_defaults_cache[plugin_id] = (
                self._plugin_registry_service.get_plugin_config(plugin_id) or {}
            )
        return self._config_defaults_cache[plugin_id].get(field_name)

    def _duplicate_render_key_warnings(
        self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> list[ValidationFinding]:
        """Warn when a render step below another one on its path writes the same ``output_key``.

        The second render overwrites the first on every device, so a deploy of the first one
        fails late with "No rendered template found" (W3a-15).
        """
        keyed: dict[str, str] = {}
        default_key: str | None = None  # read lazily: most workflows have no render step
        for node in nodes:
            data = node.get("data")
            if (
                node.get("id") is None
                or not isinstance(data, dict)
                or data.get("kind") != "render-jinja-template"
                or _gr._is_author_disabled(node)
            ):
                continue
            config = data.get("pluginConfig")
            raw = config.get("output_key") if isinstance(config, dict) else None
            if not raw and default_key is None:
                default_key = str(self._config_default("render-jinja-template", "output_key") or "")
            keyed[node["id"]] = str(raw or default_key).strip()

        findings: list[ValidationFinding] = []
        for node_id in keyed:
            below = downstream_node_ids(node_id, nodes, edges)
            for other_id in sorted(below & keyed.keys()):
                if keyed[other_id] != keyed[node_id]:
                    continue
                findings.append(
                    ValidationFinding(
                        node_id=other_id,
                        tier=1,
                        severity="warning",
                        code="duplicate_render_output_key",
                        message=(
                            f"This render step writes output_key '{keyed[other_id]}', which a "
                            "render step above it already writes: it overwrites that result on "
                            "every device."
                        ),
                    )
                )
        return findings

    def validate(
        self,
        canvas_nodes: list[dict[str, Any]],
        canvas_edges: list[dict[str, Any]] | None = None,
        *,
        acting_user_id: int | None,
        permissions_user_id: int | None | _ActingUser = _ACTING_USER,
        static_attributes: list[dict[str, Any]] | None = None,
    ) -> WorkflowValidationResult:
        findings: list[ValidationFinding] = []

        # Fan-out topology rules R1-R4: nodes that would never run, or would delete too much (R4).
        for violation in validate_fan_out_topology(canvas_nodes, canvas_edges or []):
            findings.append(
                ValidationFinding(
                    node_id=violation.node_id,
                    tier=1,
                    severity="error",
                    code=f"fan_out_topology_{violation.rule.lower()}",
                    message=violation.message,
                )
            )
        findings.extend(_graph_reshaping_warnings(canvas_nodes, canvas_edges or []))
        findings.extend(self._duplicate_render_key_warnings(canvas_nodes, canvas_edges or []))

        # Loaded on the first step that needs a permission, so a canvas of steps that need none
        # (and a validation without an acting user) never reads the user's permissions.
        # ``permissions_user_id``: whose permissions the steps are held against when that is not
        # the user the references resolve for (AI-assisted edits, written on behalf of a human).
        if isinstance(permissions_user_id, _ActingUser):
            permissions_user_id = acting_user_id
        held_permissions = self._held_permissions(permissions_user_id)

        canvas_node_ids = {node.get("id") for node in canvas_nodes}
        for node in canvas_nodes:
            node_id = node.get("id")
            data = node.get("data")
            if not isinstance(data, dict):
                continue
            kind = data.get("kind")
            if not isinstance(kind, str):
                continue

            plugin = self._plugins_by_id.get(kind)
            if plugin is None:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=1,
                        severity="error",
                        code="unknown_step_kind",
                        message=f"Step kind '{kind}' is not in the registry.",
                    )
                )
                continue

            plugin_config = data.get("pluginConfig")
            plugin_config = plugin_config if isinstance(plugin_config, dict) else {}

            findings.extend(self._tier1_schema(node_id, plugin, plugin_config))
            findings.extend(network_param_findings(node_id, kind, plugin_config, static_attributes))
            findings.extend(self._tier2_references(node_id, kind, plugin_config, acting_user_id))
            findings.extend(
                _missing_permission_findings(node_id, plugin, plugin_config, held_permissions)
            )
            findings.extend(
                self._git_write_findings(node_id, plugin, plugin_config, permissions_user_id)
            )
            findings.extend(
                self._dangling_step_reference(node_id, plugin, plugin_config, canvas_node_ids)
            )

        findings.extend(self._tier3_capability_flow(canvas_nodes, canvas_edges or []))
        findings.extend(self._tier4_attribute_path_wiring(canvas_nodes, canvas_edges or []))

        return WorkflowValidationResult(
            findings=findings, has_errors=any(f.severity == "error" for f in findings)
        )

    def _git_write_findings(
        self,
        node_id: str | None,
        plugin: PluginDefinition,
        plugin_config: dict[str, Any],
        user_id: int | None,
    ) -> list[ValidationFinding]:
        """A step that pushes to a sensitive repository's branch, for a user who is not an admin."""
        denial = StepPermissionService(self.db, self._plugins_by_id).git_write_denial(
            user_id, plugin, plugin_config
        )
        if denial is None:
            return []
        return [
            ValidationFinding(
                node_id=node_id,
                tier=2,
                severity="error",
                code="git_write_not_permitted",
                message=denial,
            )
        ]

    def _held_permissions(self, acting_user_id: int | None) -> Callable[[], frozenset[str]]:
        """The acting user's permissions, read once and only if asked for."""

        @cache
        def held() -> frozenset[str]:
            return StepPermissionService(self.db, self._plugins_by_id).held_permissions(
                acting_user_id
            )

        return held

    def _tier1_schema(
        self, node_id: str | None, plugin: PluginDefinition, plugin_config: dict[str, Any]
    ) -> list[ValidationFinding]:
        findings: list[ValidationFinding] = []
        for field in plugin.metadata.configuration_input:
            if not field.required:
                continue
            if not _is_blank(plugin_config.get(field.name)):
                continue
            if not _is_blank(field.default):
                continue  # registry-declared default — the step falls back to it
            if not _is_blank(self._config_default(plugin.id, field.name)):
                continue  # config.py's get_config() default — same reasoning
            findings.append(
                ValidationFinding(
                    node_id=node_id,
                    tier=1,
                    severity="error",
                    code="missing_required_field",
                    message=(
                        f"'{field.name}' is required for step '{plugin.name}' "
                        f"but is missing or empty."
                    ),
                )
            )
        findings.extend(self._shared_secret_credential_required(node_id, plugin, plugin_config))
        findings.extend(self._expression_only_secret_fields(node_id, plugin, plugin_config))
        return findings

    @staticmethod
    def _expression_only_secret_fields(
        node_id: str | None, plugin: PluginDefinition, plugin_config: dict[str, Any]
    ) -> list[ValidationFinding]:
        """A literal secret in step config would be persisted in cleartext, and mirrored to git."""
        findings: list[ValidationFinding] = []
        for field_name in _EXPRESSION_ONLY_SECRET_FIELDS.get(plugin.id, ()):
            raw = plugin_config.get(field_name)
            if _is_blank(raw):
                continue  # a missing required field is reported by the required-field check
            problem = secret_expression_problem(str(raw))
            if problem is None:
                continue
            findings.append(
                ValidationFinding(
                    node_id=node_id,
                    tier=1,
                    severity="error",
                    code="literal_secret_not_allowed",
                    message=(
                        f"'{field_name}' of step '{plugin.name}' {problem}. Reference an attribute "
                        "filled by Secret Get / Secret Generate / Generate Password instead."
                    ),
                )
            )
        return findings

    @staticmethod
    def _shared_secret_credential_required(
        node_id: str | None, plugin: PluginDefinition, plugin_config: dict[str, Any]
    ) -> list[ValidationFinding]:
        """encrypt/decrypt-attribute: ``credential_reference`` is optional in the
        registry because the Cisco formats are keyless, but AES-GCM needs it."""
        if plugin.id not in _SHARED_SECRET_STEP_KINDS:
            return []
        if not _is_blank(plugin_config.get("credential_reference")):
            return []
        if is_cisco_algorithm(plugin_config.get("algorithm")):
            return []
        return [
            ValidationFinding(
                node_id=node_id,
                tier=1,
                severity="error",
                code="missing_required_field",
                message=(
                    f"'credential_reference' is required for step '{plugin.name}' "
                    "unless a keyless Cisco algorithm (cisco-type7/8/9) is selected."
                ),
            )
        ]

    @staticmethod
    def _dangling_step_reference(
        node_id: str | None,
        plugin: PluginDefinition,
        plugin_config: dict[str, Any],
        canvas_node_ids: set[Any],
    ) -> list[ValidationFinding]:
        """``source_step_node_id`` names a step that is no longer on the canvas (deleted or
        replaced): the step would have nothing to read. A blank value is the required-field
        check's business (tier 1)."""
        return [
            ValidationFinding(
                node_id=node_id,
                tier=2,
                severity="error",
                code="dangling_step_reference",
                message=(
                    f"'{label}' of step '{plugin.name}' points at step "
                    f"'{referenced}', which is not on the canvas (deleted or replaced?). "
                    "Select the step again."
                ),
            )
            for label, referenced in _step_references(plugin, plugin_config)
            if referenced not in canvas_node_ids
        ]

    def _tier2_references(
        self,
        node_id: str | None,
        step_kind: str,
        plugin_config: dict[str, Any],
        acting_user_id: int | None,
    ) -> list[ValidationFinding]:
        findings: list[ValidationFinding] = []

        credential_reference = plugin_config.get("credential_reference")
        if (
            isinstance(credential_reference, str)
            and credential_reference.strip()
            and _credential_reference_in_use(step_kind, plugin_config)
        ):
            findings.extend(
                self._check_credential_reference(
                    node_id, step_kind, credential_reference, acting_user_id, plugin_config
                )
            )

        git_repository_id = plugin_config.get("git_repository_id")
        if git_repository_id not in (None, ""):
            findings.extend(self._check_git_repository(node_id, git_repository_id))

        for config_key, source_type in _SOURCE_ID_FIELDS.items():
            source_id = plugin_config.get(config_key)
            if (
                isinstance(source_id, str)
                and source_id.strip()
                and _source_id_in_use(config_key, plugin_config)
            ):
                findings.extend(self._check_source_id(node_id, source_type, source_id))

        # A step that links a saved inventory resolves it live on every run, so a
        # deleted / inactive / inaccessible inventory must fail here, not mid-run.
        # In run_param mode the literal id is unused (the run parameter is), and a
        # blank/0 id means "no inventory selected" — same as the executor.
        inventory_id = plugin_config.get("inventory_id")
        if plugin_config.get("inventory_source") != "run_param" and inventory_id not in (
            None,
            "",
            0,
        ):
            findings.extend(
                self._check_inventory(
                    node_id, inventory_id, plugin_config.get("inventory_name"), acting_user_id
                )
            )

        if step_kind == "get-nautobot-devices" and selects_every_device(plugin_config):
            findings.append(
                ValidationFinding(
                    node_id=node_id,
                    tier=2,
                    severity="error",
                    code="no_inventory_selected",
                    message=(
                        "No inventory is selected and the device filter has no condition, which "
                        "would select every device in Nautobot. Select an inventory or add a "
                        "filter condition (use the all_devices field to select all devices on "
                        "purpose)."
                    ),
                )
            )

        if step_kind == "route-on-attribute":
            findings.extend(self._check_route_expressions(node_id, plugin_config))

        return findings

    def _check_route_expressions(
        self, node_id: str | None, plugin_config: dict[str, Any]
    ) -> list[ValidationFinding]:
        """A bad route name or ``{key:function()}`` value fails here, not in the middle of a run."""
        routes = plugin_config.get("routes")
        if not isinstance(routes, list):
            return []
        findings: list[ValidationFinding] = []
        seen_outcomes: set[str] = set()
        for index, route in enumerate(routes):
            if not isinstance(route, dict):
                continue
            # The same name rules as the executor, so a saved workflow cannot fail on them.
            outcome = str(route.get("outcome") or "").strip()
            problem = outcome_problem(outcome, seen_outcomes)
            if problem:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=2,
                        severity="error",
                        code="invalid_route_outcome",
                        message=f"Route {index + 1}: outcome {problem}.",
                    )
                )
            else:
                seen_outcomes.add(outcome)
            try:
                classify_values(raw_values_to_list(route.get("values")))
            except ValueError as exc:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=2,
                        severity="error",
                        code="invalid_route_expression",
                        message=f"Route {index + 1}: {exc}",
                    )
                )
        return findings

    def _check_inventory(
        self,
        node_id: str | None,
        inventory_id: Any,
        inventory_name: Any,
        acting_user_id: int | None,
    ) -> list[ValidationFinding]:
        # Reuses the same resolver that validates run-parameter inventories
        # (services/execution/reference_resolver.py), so both agree on what
        # "exists / is accessible / is active" means.
        try:
            REF_RESOLVERS["inventory"].validate(
                inventory_id, db=self.db, acting_user_id=acting_user_id
            )
        except ReferenceValidationError as exc:
            name = inventory_name.strip() if isinstance(inventory_name, str) else ""
            selected = f" (selected as '{name}')" if name else ""
            return [
                ValidationFinding(
                    node_id=node_id,
                    tier=2,
                    severity="error",
                    code=f"inventory_{'id_invalid' if exc.code == 'invalid_id' else exc.code}",
                    message=(
                        f"Saved inventory{selected}: {exc}. Select an inventory again in the step."
                    ),
                )
            ]
        return []

    def _check_credential_reference(
        self,
        node_id: str | None,
        step_kind: str,
        name: str,
        acting_user_id: int | None,
        plugin_config: dict[str, Any] | None = None,
    ) -> list[ValidationFinding]:
        # Metadata existence check only — never decrypts. CredentialManager's
        # .ssh()/.generic()/.shared_secret() decrypt the secret as a side
        # effect of resolving it, which POST /workflows/{id}/validate must not
        # trigger: that endpoint is gated on workflows:read, not
        # credentials:read/credentials:reveal. Mirrors
        # services/execution/reference_resolver.py's
        # _CredentialReferenceResolver (existence/type/status via
        # CredentialsService.list_credentials, private-over-global
        # precedence), generalized from "ssh only" to the three credential
        # types a step kind can require.
        def _finding(code: str, message: str) -> list[ValidationFinding]:
            return [
                ValidationFinding(
                    node_id=node_id, tier=2, severity="error", code=code, message=message
                )
            ]

        credential_type = _infer_credential_type(step_kind, plugin_config)
        accepted_types = _ACCEPTED_CREDENTIAL_TYPES[credential_type]

        credentials = CredentialsService(self.db).list_credentials(
            include_expired=True, source="general", acting_user_id=acting_user_id
        )
        matches = [item for item in credentials if item["name"] == name]
        if not matches:
            return _finding(
                "credential_reference_not_found",
                f"No credential named '{name}' is visible to you.",
            )

        match = next((c for c in matches if c.get("visibility") == "private"), matches[0])
        if match["type"] not in accepted_types:
            return _finding(
                "credential_reference_wrong_type",
                f"Credential '{name}' is type '{match['type']}', "
                f"expected one of {sorted(accepted_types)}.",
            )
        if match["status"] == "expired":
            return _finding("credential_reference_expired", f"Credential '{name}' is expired.")
        return []

    def _check_git_repository(
        self, node_id: str | None, git_repository_id: Any
    ) -> list[ValidationFinding]:
        # Deliberately calls GitRepositoryService directly rather than
        # workflow_steps.common.git_repository_loader.load_git_repository — R9
        # forbids services/* from importing workflow_steps.* (see
        # tests/unit/test_production_hardening.py::TestR9StepBoundary), so this
        # replicates that helper's three existence checks against the same
        # underlying service instead of importing it.
        def _finding(message: str) -> list[ValidationFinding]:
            return [
                ValidationFinding(
                    node_id=node_id,
                    tier=2,
                    severity="error",
                    code="git_repository_not_found",
                    message=message,
                )
            ]

        try:
            repository_id = int(git_repository_id)
        except TypeError, ValueError:
            return _finding(f"Git repository id {git_repository_id!r} is not a valid integer.")

        repository = GitRepositoryService(self.db).get_repository(repository_id)
        if repository is None:
            return _finding(f"Git repository {repository_id} not found.")
        if not repository.get("is_active", True):
            return _finding(f"Git repository '{repository['name']}' is not active.")
        if not str(repository.get("url") or "").strip():
            return _finding(f"Git repository '{repository['name']}' has no URL configured.")
        return []

    def _check_source_id(
        self, node_id: str | None, source_type: str, source_id: str
    ) -> list[ValidationFinding]:
        key = f"sources.{source_type}.{source_id}"
        if self._settings_repo.get_by_key(key) is None:
            return [
                ValidationFinding(
                    node_id=node_id,
                    tier=2,
                    severity="error",
                    code="source_not_found",
                    message=f"{source_type} source '{source_id}' is not configured.",
                )
            ]
        return []

    def _is_executable_node(self, node: dict[str, Any]) -> bool:
        """Mirrors graph_resolution.is_executable_node without constructing a
        PluginRegistryService — this class already indexes plugins by id.
        Unknown kinds stay executable (Tier 1 already flags them separately;
        dropping them here would just hide the node from the Tier 3 walk)."""
        data = node.get("data") or {}
        kind = data.get("kind")
        if not isinstance(kind, str) or not kind:
            return True
        plugin = self._plugins_by_id.get(kind)
        if plugin is None:
            return True
        return plugin.executable

    def _tier3_capability_flow(
        self, canvas_nodes: list[dict[str, Any]], canvas_edges: list[dict[str, Any]]
    ) -> list[ValidationFinding]:
        try:
            nodes, edges = _gr.resolve_funnels(canvas_nodes, canvas_edges)
            nodes, edges = _gr.resolve_disabled_steps(nodes, edges)
            nodes, edges = _gr.resolve_stop_here(nodes, edges)
        except ValueError as exc:
            # Malformed funnel wiring (wrong outgoing-edge count, funnel
            # chaining) — a real problem, but structural, not a capability
            # one; report it rather than silently dropping Tier 3 entirely.
            return [
                ValidationFinding(
                    node_id=None,
                    tier=3,
                    severity="error",
                    code="graph_resolution_failed",
                    message=str(exc),
                )
            ]

        executable_nodes = [n for n in nodes if self._is_executable_node(n)]
        executable_ids = {n["id"] for n in executable_nodes if "id" in n}
        executable_edges = [
            e
            for e in edges
            if e.get("source") in executable_ids and e.get("target") in executable_ids
        ]

        try:
            order = topological_order(executable_nodes, executable_edges)
        except GraphCycleError:
            # Cycles are a save-time hard error (WorkflowService._validate_no_cycle)
            # for anything actually saved; an unsaved draft sent straight to
            # this endpoint could still contain one. Capability flow is
            # undefined over a cycle, so report it plainly instead of
            # attempting a walk that can't terminate meaningfully.
            return [
                ValidationFinding(
                    node_id=None,
                    tier=3,
                    severity="error",
                    code="graph_cycle",
                    message="Workflow graph contains a cycle — capability-flow validation skipped.",
                )
            ]

        incoming_by_target: dict[str, list[dict[str, Any]]] = {}
        for edge in executable_edges:
            incoming_by_target.setdefault(edge.get("target", ""), []).append(edge)

        # (node_id, outcome_handle) -> capability state guaranteed on that
        # outgoing edge, filled in as the walk proceeds in dependency order.
        outcome_state: dict[tuple[str, str], _CapabilityState] = {}
        findings: list[ValidationFinding] = []

        for node in order:
            node_id = node.get("id", "")
            data = node.get("data") or {}
            kind = data.get("kind")
            plugin = self._plugins_by_id.get(kind) if isinstance(kind, str) else None
            if plugin is None:
                continue  # unknown kind — Tier 1 already flags this node

            parent_edges = incoming_by_target.get(node_id, [])
            if parent_edges:
                parent_states = [
                    outcome_state.get(
                        (edge.get("source", ""), edge.get("sourceHandle") or "success"),
                        _EMPTY_CAPABILITY_STATE,
                    )
                    for edge in parent_edges
                ]
                input_state = _intersect_capability_states(parent_states)
            else:
                input_state = _EMPTY_CAPABILITY_STATE

            spec: StepCapabilitySpec = capability_spec_from_plugin(plugin)
            plugin_config = data.get("pluginConfig")
            plugin_config = plugin_config if isinstance(plugin_config, dict) else {}

            missing_capabilities = set(spec.requires) - input_state.capabilities
            if missing_capabilities:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=3,
                        severity="error",
                        code="missing_capability",
                        message=(
                            f"Step '{plugin.name}' requires "
                            f"{sorted(c.value for c in missing_capabilities)}, but no upstream "
                            f"step on every path reaching it guarantees that."
                        ),
                    )
                )
            missing_parsed = set(spec.requires_parsed) - input_state.parsed_keys
            if missing_parsed:
                findings.append(
                    ValidationFinding(
                        node_id=node_id,
                        tier=3,
                        severity="error",
                        code="missing_parsed_key",
                        message=(
                            f"Step '{plugin.name}' requires parsed key(s) "
                            f"{sorted(missing_parsed)}, but no upstream step on every path "
                            f"reaching it guarantees producing them."
                        ),
                    )
                )

            produces = effective_produces(spec=spec, step_type=plugin.id, config=plugin_config)
            success_state = _CapabilityState(
                (input_state.capabilities - spec.consumes) | produces,
                input_state.parsed_keys | frozenset(plugin.produces_parsed),
            )

            outgoing_handles = {
                edge.get("sourceHandle") or "success"
                for edge in executable_edges
                if edge.get("source") == node_id
            }
            handle_names = {outcome.name for outcome in plugin.outcomes} | outgoing_handles
            if not handle_names:
                handle_names = {"success"}
            for handle in handle_names:
                outcome_state[(node_id, handle)] = (
                    input_state if _is_failure_class_outcome(handle) else success_state
                )

        return findings

    def _tier4_attribute_path_wiring(
        self, canvas_nodes: list[dict[str, Any]], canvas_edges: list[dict[str, Any]]
    ) -> list[ValidationFinding]:
        """Best-effort, advisory only (see module docstring). Deliberately
        does NOT resolve funnels/disabled-steps/stop-here first, unlike Tier
        3 — a reference from inside a currently-disabled step is still worth
        flagging, and "ancestor on the raw canvas" is what a human editing by
        hand actually sees. Only checks `parsed.<node-id>` references (the
        node_result.py addressing scheme); attribute_bags bag names are
        free-form user strings unrelated to node ids, so there is no
        equivalent structural check for those — see the module docstring's
        Tier 4 scoping note."""
        node_kind_by_id: dict[str, str] = {}
        for node in canvas_nodes:
            node_id = node.get("id")
            kind = (node.get("data") or {}).get("kind")
            if isinstance(node_id, str) and isinstance(kind, str):
                node_kind_by_id[node_id] = kind

        findings: list[ValidationFinding] = []
        for node in canvas_nodes:
            node_id = node.get("id")
            if not isinstance(node_id, str):
                continue
            plugin_config = (node.get("data") or {}).get("pluginConfig")
            if not isinstance(plugin_config, dict):
                continue

            candidates: set[str] = set()
            for text in _iter_config_strings(plugin_config):
                candidates.update(_PARSED_PATH_CANDIDATE_RE.findall(text))

            for candidate in sorted(candidates):
                if candidate == node_id:
                    continue  # a step reading its own node-scoped result is fine
                referenced_kind = node_kind_by_id.get(candidate)
                if referenced_kind is None or referenced_kind not in _NODE_SCOPED_PARSED_STEP_KINDS:
                    # Not a node-id reference at all (an ordinary output_key
                    # namespace, e.g. parse-cisco-config) — never guess.
                    continue

                if node_id not in downstream_node_ids(candidate, canvas_nodes, canvas_edges):
                    findings.append(
                        ValidationFinding(
                            node_id=node_id,
                            tier=4,
                            severity="warning",
                            code="stale_node_output_reference",
                            message=(
                                f"References 'parsed.{candidate}…', which is step "
                                f"'{candidate}''s own result, but that step is not "
                                f"upstream of this one on any path — this reference "
                                f"will resolve to nothing at run time."
                            ),
                        )
                    )

        return findings
