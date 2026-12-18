"""Executor for the update-content step.

Reads a device's running or startup config, applies an ordered list of regex
search/replace rules to the text (bulk `re.sub`-style, not single-match extraction),
and stores the result as a new `updated_content` artifact so downstream steps
(store-artifact, and future upload/verify steps) can consume it via
`workflow_steps/common/content_resolver.py`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.models.runs import WorkflowRun
from models.workflow_context import (
    ArtifactRef,
    DeviceContext,
    StepOutcome,
    WorkflowContext,
)
from services.artifacts import ArtifactService
from services.workflow_context.attribute_regex import RegexFlagsConfig, compile_pattern
from workflow_steps.common.content_resolver import (
    AMBIGUOUS_CONTENT_CODE,
    AMBIGUOUS_CONTENT_FAILURE,
    list_exportable_content,
    parse_content_source,
)
from workflow_steps.common.content_step import StoredContent, run_content_step
from workflow_steps.common.device_runner import Fail
from workflow_steps.common.failure_records import MISSING_DATA
from workflow_steps.common.regex_search import ReplaceRule, ReplaceStoppedError, replace_many
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "update-content"
_SUPPORTED_SOURCES = frozenset({"running_config", "startup_config"})
_MODE_TEXT = "text"
_MODE_RENDERED = "rendered_template"
_REPLACEMENT_MODES = frozenset({_MODE_TEXT, _MODE_RENDERED})


@dataclass(frozen=True)
class _RuleSpec(ReplaceRule):
    """A configured rule. ``source_step_node_id`` set: the replacement is the output of that
    Render Jinja Template step on each device (read per device, inserted literally)."""

    source_step_node_id: str | None = None
    parsed_output_key: str | None = None


@dataclass(frozen=True)
class _ParsedUpdateContentConfig:
    content_source: str
    rules: list[_RuleSpec]
    fail_if_no_match: bool = False


class _NoRuleMatched(ValueError):  # noqa: N818 - internal signal, mapped to a device error code
    """Every rule matched zero times on this device."""


def _parse_replacement_mode(item: dict[str, Any], index: int) -> str:
    mode = str(item.get("replacement_mode") or _MODE_TEXT).strip().lower()
    if mode not in _REPLACEMENT_MODES:
        raise ValueError(
            f"update-content: replace_rules[{index}].replacement_mode must be one of "
            f"{sorted(_REPLACEMENT_MODES)}"
        )
    return mode


def _parse_rules(config: dict[str, Any]) -> list[_RuleSpec]:
    raw = config.get("replace_rules")
    if not raw:
        raise ValueError("update-content: at least one rule in replace_rules is required")
    if not isinstance(raw, list):
        raise ValueError("update-content: replace_rules must be a list")

    rules: list[_RuleSpec] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"update-content: replace_rules[{i}] must be a dict")
        pattern = str(item.get("pattern") or "").strip()
        if not pattern:
            raise ValueError(f"update-content: replace_rules[{i}].pattern is required")
        regex_flags = RegexFlagsConfig.from_mapping(item.get("regex_flags"))
        try:
            compile_pattern(pattern, regex_flags)
        except ValueError as exc:
            raise ValueError(f"update-content: replace_rules[{i}].{exc}") from exc
        mode = _parse_replacement_mode(item, i)
        source_node = str(item.get("source_step_node_id") or "").strip()
        if mode == _MODE_RENDERED and not source_node:
            raise ValueError(
                f"update-content: replace_rules[{i}].source_step_node_id is required "
                f"for replacement_mode {_MODE_RENDERED}"
            )
        rendered = mode == _MODE_RENDERED
        rules.append(
            _RuleSpec(
                pattern=pattern,
                replacement="" if rendered else str(item.get("replacement") or ""),
                flags=regex_flags,
                replace_all=parse_bool_flag(
                    item, "replace_all", default=True, step_id=f"{_STEP_ID} replace_rules[{i}]"
                ),
                literal=rendered,
                source_step_node_id=source_node if rendered else None,
                parsed_output_key=(str(item.get("parsed_output_key") or "").strip() or None)
                if rendered
                else None,
            )
        )
    return rules


def _parse_update_content_config(config: dict[str, Any]) -> _ParsedUpdateContentConfig:
    return _ParsedUpdateContentConfig(
        content_source=parse_content_source(
            config, step_id=_STEP_ID, default="running_config", allowed=_SUPPORTED_SOURCES
        ),
        rules=_parse_rules(config),
        fail_if_no_match=parse_bool_flag(config, "fail_if_no_match", default=False),
    )


def _source_ref(device: DeviceContext, content_source: str) -> ArtifactRef | None:
    if content_source == "running_config":
        return device.running_config_ref
    return device.startup_config_ref


async def _rendered_text(
    device: DeviceContext, spec: _RuleSpec, artifact_service: ArtifactService
) -> str | Fail:
    """The text the upstream render step produced for this device, exactly as rendered."""
    items = list_exportable_content(
        device,
        content_source="rendered_template",
        step_id=_STEP_ID,
        source_step_node_id=spec.source_step_node_id,
        parsed_output_key=spec.parsed_output_key,
    )
    if not items:
        return Fail(
            "rendered_template_missing",
            "No rendered template found for the configured source step",
            failure=MISSING_DATA,
        )
    if len(items) > 1:
        return Fail(
            AMBIGUOUS_CONTENT_CODE,
            f"{len(items)} rendered templates found for the source step; set parsed_output_key "
            "to the output_key of the one this rule should use",
            failure=AMBIGUOUS_CONTENT_FAILURE,
        )
    text = await artifact_service.resolve(items[0].artifact_ref)
    if not text.strip():
        # An empty render would delete the matched block: refuse it, never guess.
        return Fail("empty_rendered_template", "Rendered template is empty", failure=MISSING_DATA)
    return text


async def _resolve_rules(
    device: DeviceContext, specs: list[_RuleSpec], artifact_service: ArtifactService
) -> list[ReplaceRule] | Fail:
    """The rules of this device: a rendered-template rule gets its replacement text."""
    resolved: list[ReplaceRule] = []
    for spec in specs:
        if spec.source_step_node_id is None:
            resolved.append(spec)
            continue
        text = await _rendered_text(device, spec, artifact_service)
        if isinstance(text, Fail):
            return text
        resolved.append(
            ReplaceRule(
                pattern=spec.pattern,
                replacement=text,
                flags=spec.flags,
                replace_all=spec.replace_all,
                literal=True,
            )
        )
    return resolved


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    parsed = _parse_update_content_config(config)
    if not context.devices:
        return [StepOutcome(name="success", context=context)]

    logger.info(
        "update-content started run_id=%s node_id=%s devices=%d content_source=%s rules=%d",
        log_run_id(run),
        node_id,
        len(context.devices),
        parsed.content_source,
        len(parsed.rules),
    )

    async def transform(device_id: str, device: DeviceContext) -> StoredContent | Fail:
        source_ref = _source_ref(device, parsed.content_source)
        if source_ref is None:
            raise ValueError(
                f"{parsed.content_source} is not available on this device — add a "
                "Get Configs step upstream of update-content"
            )
        rules = await _resolve_rules(device, parsed.rules, artifact_service)
        if isinstance(rules, Fail):
            return rules
        raw_content = await artifact_service.resolve(source_ref)
        # In the isolated worker (S4-07): a catastrophic pattern stops this device, not the worker.
        updated_text, match_counts = await replace_many(raw_content, rules)
        if parsed.fail_if_no_match and not any(match_counts):
            # A typo'd pattern would otherwise let a later upload step push the unchanged config.
            raise _NoRuleMatched("no replace rule matched anything in this device's content")
        return StoredContent(
            text=updated_text,
            media_type=source_ref.media_type,
            entry={"match_counts": match_counts},
        )

    return await run_content_step(
        context,
        step_id=_STEP_ID,
        node_id=node_id,
        kind="updated_content",
        transform=transform,
        artifact_service=artifact_service,
        metadata_prefix="update_content",
        code_overrides={_NoRuleMatched: "no_rule_matched", ReplaceStoppedError: "regex_stopped"},
    )
