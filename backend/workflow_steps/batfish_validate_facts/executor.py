"""Executor for the batfish-validate-facts step.

Wraps Batfish's ``validate_facts`` question -- checks expected configuration
facts (hostname, NTP/TACACS/DNS servers, interfaces, BGP/OSPF settings, etc.)
against what Batfish actually parsed from each device's config in an
already-initialized snapshot. See doc/BATFISH_INTEGRATION.md "Batfish
Validate Facts" for the full design and the gotchas below, confirmed by
reading the installed ``pybatfish`` source directly rather than assumed:

- ``Session.validate_facts(expected_facts, snapshot=None)`` takes a
  **directory path**, not YAML text -- it reads every file in that directory
  and merges their ``nodes:`` maps (``pybatfish.client._facts.load_facts``).
  We build that directory ourselves in a ``tempfile.TemporaryDirectory()``,
  same pattern as ``batfish-init-snapshot``'s config upload.
- Node-name lookup in the diff is a **plain dict key**, not a
  case-insensitive nodeSpec match like the other Batfish query steps use --
  Batfish canonicalizes hostnames to lowercase and never appends the domain, so every node
  key we write is ``batfish_node_name(device.name)``: lowercased and, with
  ``use_short_hostname`` (default on, as in ``batfish-extract-facts``), cut at the first dot
  (inventory ``lab.local.zz`` -> node ``lab``). A node Batfish does not know is not an error
  there: validate_facts reports every expected key as ``key_present: false``.
- Batfish's own actual-facts encapsulation always stamps
  ``version: "batfish_v0"`` (``pybatfish.client._facts.BATFISH_FACT_VERSION``).
  If our expected-facts file carried any other literal version string (e.g.
  the "1.0" convention from Batfish's own public docs), *every* node would
  report as mismatched purely on the version field, masking real results.
  We drop any ``version`` key before writing, letting pybatfish's own
  ``load_facts()`` default it correctly.

Unlike a compare-pyats-snapshot-style per-feature diff, this step evaluates
one Batfish call for the whole device batch (calling validate_facts once per
device would be wasteful -- it internally re-fetches facts for every node in
the snapshot on every call, not just the ones being checked), then
partitions devices by the returned per-node result.

``facts_source: "git"`` reads expected-facts YAML files from a
``GitRepository`` (``git_repository_id``/``base_path``/``glob_pattern``,
reusing ``services.git.source_files.collect_git_source_files`` as-is)
instead of an upstream render step or an inline field. Unlike that step's
git mode, which copies raw config files into a snapshot upload, this one
*parses* every matched file as YAML (same top-level ``nodes:`` mapping shape
as ``rendered_yaml``) and merges them once, up front, into one
node-name-to-fields corpus before the per-device loop -- later files (in
``collect_git_source_files``'s own sorted-path order) win on a node-key
collision. A file that fails to parse, or lacks a top-level ``nodes:``
mapping, is a hard step failure, not a skip -- see ``_build_git_facts_corpus``.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

import service_factory
from core.models.runs import WorkflowRun
from models.failure import FailureInfo
from models.workflow_context import (
    Capability,
    DeviceContext,
    DeviceError,
    DeviceStatus,
    StepOutcome,
    WorkflowContext,
)
from services.artifacts import ArtifactService
from services.git.source_files import collect_git_source_files
from services.git.sync import agit_checkout
from services.workflow_context.node_result import set_node_result
from workflow_steps.batfish_validate_facts.config import get_config
from workflow_steps.common.batfish_context import resolve_batfish_snapshot_ref
from workflow_steps.common.batfish_node_names import batfish_node_name
from workflow_steps.common.batfish_results import store_batfish_result
from workflow_steps.common.content_resolver import list_exportable_content
from workflow_steps.common.device_outcomes import fail_device_with_error
from workflow_steps.common.fact_entries import parse_output_key_config
from workflow_steps.common.failure_records import MISSING_DATA
from workflow_steps.common.git_repository_loader import load_git_repository, require_repository_id
from workflow_steps.common.jinja_render import (
    JinjaTemplateError,
    build_jinja_context,
    render_jinja_template,
)
from workflow_steps.common.partial_outcomes import device_error_from_exception, mark_device_failed
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "batfish-validate-facts"

# What the assistant may see without the content opt-in: a closed vocabulary (models/failure.py).
_NOT_USABLE = FailureInfo(phase="config", kind="bad_request")  # the device cannot be matched
_NO_MATCH = FailureInfo(phase="config", kind="not_found")  # no expected facts for this device
_OUTCOME_NAMES = ("match", "mismatch", "failure")
_FACTS_SOURCES = frozenset({"rendered_yaml", "field", "git"})


_MAX_CANDIDATE_NAMES = 10


def _candidate_names(keys: Any) -> str:
    """The first few node keys of a facts corpus for a mismatch message: a corpus of thousands of
    nodes must not be stored in the error of every device that fails to match (W7-10)."""
    names = sorted(str(key) for key in keys)
    shown = ", ".join(repr(name) for name in names[:_MAX_CANDIDATE_NAMES])
    extra = len(names) - _MAX_CANDIDATE_NAMES
    return f"[{shown}]" if extra <= 0 else f"[{shown}] and {extra} more"


def _parse_nodes_yaml(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Returns (nodes_fragment, error_message) -- exactly one is non-None.

    Shared by the rendered_yaml (one artifact) and git (one-or-more files)
    facts sources -- both expect the same top-level ``nodes:`` mapping shape.
    """
    try:
        parsed_yaml = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return None, f"not valid YAML: {exc}"
    if not isinstance(parsed_yaml, dict) or not isinstance(parsed_yaml.get("nodes"), dict):
        return None, "must have a top-level 'nodes' mapping"
    return parsed_yaml["nodes"], None


async def _resolve_rendered_yaml_fragment(
    *,
    device: DeviceContext,
    source_step_node_id: str,
    parsed_output_key: str | None,
    artifact_service: ArtifactService,
) -> tuple[dict[str, Any] | None, str | None]:
    """Returns (nodes_fragment, error_message) -- exactly one is non-None."""
    items = list_exportable_content(
        device,
        content_source="rendered_template",
        source_step_node_id=source_step_node_id,
        parsed_output_key=parsed_output_key,
        step_id=_STEP_ID,
    )
    if not items:
        return None, (
            "No rendered facts YAML found for this device -- add an upstream "
            "Render Jinja Template step producing the expected-facts content."
        )
    text = await artifact_service.resolve(items[0].artifact_ref)
    nodes, error = await asyncio.to_thread(_parse_nodes_yaml, text)
    if error is not None:
        return None, f"Rendered content {error}"
    return nodes, None


def _repo_relative(path: Path, repo_root: Path) -> str:
    """The path inside the checkout: an error text must not name the server's directories."""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.name


async def _build_git_facts_corpus(*, merged_config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Resolve git_repository_id/base_path/glob_pattern into a node-name(lower)
    -> fields corpus, merging every matched file's own 'nodes:' map.

    Called once per step execution (not per device), mirroring the step's
    existing "one Batfish call per batch" philosophy. Later files, in
    collect_git_source_files's own sorted-path order, win on a node-key
    collision -- no extra sort needed, it falls out of the merge loop below.

    Raises ValueError if git_repository_id/glob_pattern are missing, or if
    any matched file isn't valid expected-facts YAML -- a hard, whole-step
    failure rather than skipping the bad file, matching the "loud failure
    over silent partial data" posture collect_git_source_files already
    established for its own zero-match/cap-exceeded cases (see
    doc/BATFISH_INTEGRATION.md "Validate Facts" / "Open items").
    """
    git_repository_id = require_repository_id(
        merged_config.get("git_repository_id"), step_id=_STEP_ID
    )
    base_path = str(merged_config.get("base_path") or "")
    glob_pattern = str(merged_config.get("glob_pattern") or "").strip()

    repository = await asyncio.to_thread(load_git_repository, git_repository_id)
    corpus: dict[str, dict[str, Any]] = {}
    # The lease is held while the files are read (C2-06).
    async with agit_checkout(
        repository, allow_stale=parse_bool_flag(merged_config, "allow_stale_repository")
    ) as repo_dir:
        matched_files = await asyncio.to_thread(
            collect_git_source_files,
            repo_root=repo_dir,
            base_path=base_path,
            glob_pattern=glob_pattern,
            step_id=_STEP_ID,
        )
        for path in matched_files:
            text = await asyncio.to_thread(path.read_text, "utf-8")
            nodes, error = await asyncio.to_thread(_parse_nodes_yaml, text)
            if error is not None or nodes is None:
                raise ValueError(f"{_STEP_ID}: {_repo_relative(path, repo_dir)} -- {error}")
            for key, value in nodes.items():
                corpus[str(key).strip().lower()] = value
    return corpus


def _resolve_field_fragment(rendered_value: str, fact_key: str) -> dict[str, Any]:
    """Lets one Jinja-rendered text field represent a scalar or a
    YAML/JSON-parseable list, e.g. ``10.0.0.1`` or ``[10.0.0.1, 10.0.0.2]``."""
    try:
        parsed_value = yaml.safe_load(rendered_value)
    except yaml.YAMLError:
        parsed_value = rendered_value
    if parsed_value is None:
        parsed_value = rendered_value
    return {fact_key: parsed_value}


async def _prepare_contribution(
    *,
    device: DeviceContext,
    node_id: str,
    facts_source: str,
    merged_config: dict[str, Any],
    context: WorkflowContext,
    artifact_service: ArtifactService,
    git_facts_corpus: dict[str, dict[str, Any]] | None,
    short_hostname: bool,
) -> tuple[str, dict[str, Any]] | DeviceError:
    """Resolve this device's one-node expected-facts fragment.

    Returns (node_name, fact_fields) on success -- node_name is the name Batfish knows
    the device by (``batfish_node_name``: lowercased, cut at the first dot with
    ``short_hostname``) -- or a DeviceError describing why this device couldn't contribute.
    A facts YAML may key the node by that name or by the full lowercased device name.
    """
    node_name = batfish_node_name(device.name, short_hostname=short_hostname)
    lookup_names = tuple(dict.fromkeys((device.name.strip().lower(), node_name)))
    if not node_name:
        return DeviceError(
            node_id=node_id,
            step_id=_STEP_ID,
            code="missing_name",
            message="Device has no name to use as a Batfish node key",
            failure=_NOT_USABLE,
        )

    if facts_source == "field":
        fact_key = str(merged_config.get("fact_key") or "").strip()
        fact_template = str(merged_config.get("fact_value") or "")
        try:
            rendered_value = await render_jinja_template(
                fact_template,
                build_jinja_context(device, run_id=context.run_id, workflow_id=context.workflow_id),
                allow_multiline_values=True,  # a fact value, not a device command line
            )
        except JinjaTemplateError as exc:
            return DeviceError(
                node_id=node_id,
                step_id=_STEP_ID,
                code="render_error",
                message=str(exc),
                failure=exc.failure,
            )
        return node_name, _resolve_field_fragment(rendered_value, fact_key)

    if facts_source == "git":
        if git_facts_corpus is None:
            raise RuntimeError(
                f"{_STEP_ID}: git_facts_corpus was not built before _prepare_contribution "
                "-- execute() must build it when facts_source is 'git'"
            )
        found = next((name for name in lookup_names if name in git_facts_corpus), None)
        if found is None:
            return DeviceError(
                node_id=node_id,
                step_id=_STEP_ID,
                code="node_key_mismatch",
                message=(
                    f"Git-sourced expected-facts corpus has no node key matching this "
                    f"device's name ({device.name!r}, case-insensitive); found: "
                    f"{_candidate_names(git_facts_corpus)}"
                ),
                failure=_NO_MATCH,
            )
        return node_name, git_facts_corpus[found]

    # facts_source == "rendered_yaml"
    source_step_node_id = str(merged_config.get("source_step_node_id") or "").strip()
    parsed_output_key = str(merged_config.get("parsed_output_key") or "").strip() or None
    nodes_fragment, error = await _resolve_rendered_yaml_fragment(
        device=device,
        source_step_node_id=source_step_node_id,
        parsed_output_key=parsed_output_key,
        artifact_service=artifact_service,
    )
    if error is not None or nodes_fragment is None:
        return DeviceError(
            node_id=node_id,
            step_id=_STEP_ID,
            code="missing_content",
            message=error or "No expected-facts content resolved",
            failure=_NO_MATCH,
        )
    lowered = {str(key).strip().lower(): value for key, value in nodes_fragment.items()}
    found = next((name for name in lookup_names if name in lowered), None)
    if found is None:
        return DeviceError(
            node_id=node_id,
            step_id=_STEP_ID,
            code="node_key_mismatch",
            message=(
                f"Rendered facts YAML has no node key matching this device's name "
                f"({device.name!r}, case-insensitive); found: {_candidate_names(nodes_fragment)}"
            ),
            failure=_NO_MATCH,
        )
    return node_name, lowered[found]


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del device_sessions  # unused: Batfish is reached via pybatfish, not Netmiko

    merged_config = {**get_config(), **config}
    output_key = parse_output_key_config(
        merged_config.get("output_key"),
        step_id=_STEP_ID,
        default="batfish_validate_facts",
        key_name="output_key",
    )
    short_hostname = parse_bool_flag(merged_config, "use_short_hostname", default=True)
    facts_source = (
        str(merged_config.get("facts_source") or get_config()["facts_source"]).strip().lower()
    )
    if facts_source not in _FACTS_SOURCES:
        raise ValueError(f"{_STEP_ID}: facts_source must be one of {sorted(_FACTS_SOURCES)}")
    if facts_source == "rendered_yaml":
        if not str(merged_config.get("source_step_node_id") or "").strip():
            raise ValueError(
                f"{_STEP_ID}: source_step_node_id is required when facts_source is 'rendered_yaml'"
            )
    elif facts_source == "field":
        if not str(merged_config.get("fact_key") or "").strip():
            raise ValueError(f"{_STEP_ID}: fact_key is required when facts_source is 'field'")
    else:  # facts_source == "git"
        if merged_config.get("git_repository_id") in (None, ""):
            raise ValueError(
                f"{_STEP_ID}: git_repository_id is required when facts_source is 'git'"
            )
        if not str(merged_config.get("glob_pattern") or "").strip():
            raise ValueError(f"{_STEP_ID}: glob_pattern is required when facts_source is 'git'")

    if not context.devices:
        return [StepOutcome(name=outcome_name, context=context) for outcome_name in _OUTCOME_NAMES]

    batfish = service_factory.get_batfish_app_service()
    snap = await resolve_batfish_snapshot_ref(
        context=context, config=merged_config, run=run, batfish=batfish
    )

    logger.info(
        "%s started run_id=%s node_id=%s devices=%d facts_source=%s network=%s snapshot=%s",
        _STEP_ID,
        log_run_id(run),
        node_id,
        len(context.devices),
        facts_source,
        snap.network,
        snap.snapshot,
    )

    git_facts_corpus: dict[str, dict[str, Any]] | None = None
    if facts_source == "git":
        git_facts_corpus = await _build_git_facts_corpus(merged_config=merged_config)

    buckets: dict[str, dict[str, DeviceContext]] = {"match": {}, "mismatch": {}, "failure": {}}
    contributions: dict[str, str] = {}  # device_id -> node_name
    node_fragments: dict[str, dict[str, Any]] = {}  # node_name -> fact fields

    for device_id, device in context.devices.items():
        try:
            result = await _prepare_contribution(
                device=device,
                node_id=node_id,
                facts_source=facts_source,
                merged_config=merged_config,
                context=context,
                artifact_service=artifact_service,
                git_facts_corpus=git_facts_corpus,
                short_hostname=short_hostname,
            )
        except Exception as exc:
            # An artifact that cannot be read or a template that fails fails this device only
            # (W7-03): only the text of an error this step wrote itself is kept.
            result = device_error_from_exception(exc, node_id=node_id, step_id=_STEP_ID)
        if isinstance(result, DeviceError):
            failed = fail_device_with_error(device, result)
            buckets["failure"][device_id] = failed
            continue
        node_name, fields = result
        if not fields:
            # Empty expected facts are a subset of anything, so a node Batfish never saw would
            # "match" (C4-07): fail the device instead of validating nothing.
            buckets["failure"][device_id] = mark_device_failed(
                device,
                node_id=node_id,
                step_id=_STEP_ID,
                code="expected_facts_empty",
                failure=MISSING_DATA,
                message="The expected facts for this device are empty; nothing to validate",
            )
            continue
        contributions[device_id] = node_name
        node_fragments[node_name] = fields

    mismatches: dict[str, Any] = {}
    if node_fragments:
        with tempfile.TemporaryDirectory(prefix="batfish-facts-") as tmpdir:
            expected_dir = Path(tmpdir) / "expected"
            expected_dir.mkdir()
            # Deliberately no "version" key -- see module docstring's
            # version gotcha; pybatfish's own load_facts() defaults it.
            (expected_dir / "nodes.yaml").write_text(
                yaml.safe_dump({"nodes": node_fragments}, sort_keys=False),
                encoding="utf-8",
            )
            mismatches = await batfish.validate_facts(
                snap.connection,
                batfish_network=snap.network,
                expected_facts_dir=str(expected_dir),
                snapshot=snap.snapshot,
            )

    for device_id, node_name in contributions.items():
        device = context.devices[device_id]
        node_mismatch = mismatches.get(node_name)
        parsed = set_node_result(
            device.parsed, node_id, output_key, {"parsed": node_mismatch or {}, "error": None}
        )
        enriched = device.model_copy(
            update={
                "parsed": parsed,
                "capabilities": device.capabilities | {Capability.PARSED},
                "status": DeviceStatus.OK,
            }
        )
        if node_mismatch:
            buckets["mismatch"][device_id] = enriched
        else:
            buckets["match"][device_id] = enriched

    metadata = dict(context.metadata)
    metadata[f"{node_id}.{output_key}"] = await store_batfish_result(
        artifact_service,
        mismatches,
        context=context,
        node_id=node_id,
        question="validateFacts",
        row_count=len(mismatches),
        node_count=len(node_fragments),
    )

    counts = {name: len(buckets[name]) for name in _OUTCOME_NAMES}
    logger.info(
        "%s finished run_id=%s counts=%s mismatched_nodes=%d",
        _STEP_ID,
        log_run_id(run),
        counts,
        len(mismatches),
    )

    return [
        StepOutcome(
            name=outcome_name,
            context=context.model_copy(
                update={"devices": dict(buckets[outcome_name]), "metadata": metadata}
            ),
        )
        for outcome_name in _OUTCOME_NAMES
    ]
