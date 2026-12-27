"""Executor for the store-in-db step.

Rows are keyed by (device_name, storage_key), so fan-out children and
independent sibling branches within one run never collide (each processes a
disjoint device set). A same-device/same-key race across concurrent runs is
resolved by DeviceDataRecordRepository.upsert's IntegrityError retry — no
Fan-In node is required here, unlike store-artifact's git/filesystem sinks.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from core.database import get_db_session
from core.models.runs import WorkflowRun
from models.failure import FailureInfo
from models.workflow_context import (
    DeviceContext,
    DeviceStatus,
    StepOutcome,
    WorkflowContext,
)
from services.artifacts import ArtifactService
from services.device_data.device_data_service import DeviceDataService
from services.workflow_context.attribute_path import resolve_device_value
from services.workflow_context.placeholder_template import render_placeholder_template
from services.workflow_context.secret_fields import (
    SECRET_BAG_SUBTREES,
    contains_sealed_secret,
    is_sealed_secret,
    is_secret_key_name,
    known_secret_values,
    path_is_known_secret,
    redact_secrets_in_data,
    unwrap_all_secrets,
    unwrap_secret,
)
from workflow_steps.common.content_resolver import list_exportable_content, parse_content_source
from workflow_steps.common.device_outcomes import build_outcomes, mark_device_failed
from workflow_steps.common.device_runner import run_per_device
from workflow_steps.common.duplicate_keys import (
    DUPLICATE_KEY_CODE,
    DUPLICATE_KEY_FAILURE,
    find_duplicate_keys,
)
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag, require_text

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "store-in-db"
_MAX_DESCRIPTION_CHARS = 500

_CONTENT_SOURCES = frozenset(
    {"device_data", "attribute_bags", "single_attribute", "rendered_template"}
)


async def _resolve_rendered_template(
    device: DeviceContext,
    *,
    config: dict[str, Any],
    artifact_service: ArtifactService,
) -> Any:
    source_step_node_id = str(config.get("source_step_node_id") or "").strip()
    if not source_step_node_id:
        raise ValueError(
            "store-in-db: source_step_node_id is required when content_source=rendered_template"
        )
    parsed_output_key = str(config.get("parsed_output_key") or "").strip() or None

    items = list_exportable_content(
        device,
        content_source="rendered_template",
        source_step_node_id=source_step_node_id,
        parsed_output_key=parsed_output_key,
        step_id=_STEP_ID,
    )
    if not items:
        return None

    rendered: dict[str, str] = {}
    for item in items:
        content = await artifact_service.resolve(item.artifact_ref)
        rendered[str(item.extra.get("output_key") or item.kind)] = content

    if parsed_output_key and len(rendered) == 1:
        return next(iter(rendered.values()))
    return rendered


def _guard_secrets(data: Any, *, allow_secret_storage: bool) -> Any:
    """The database is not a protected secret store: sealed envelopes and known secret leaves
    are stored as ``***REDACTED***`` unless the operator explicitly accepted cleartext storage."""
    if allow_secret_storage:
        return unwrap_all_secrets(data)
    return redact_secrets_in_data(data)


def _device_holds_sealed_secret(device: DeviceContext) -> bool:
    return contains_sealed_secret(device.attribute_bags) or contains_sealed_secret(device.parsed)


async def _resolve_device_data(
    device: DeviceContext,
    *,
    content_source: str,
    config: dict[str, Any],
    artifact_service: ArtifactService,
) -> Any:
    allow_secret_storage = parse_bool_flag(config, "allow_secret_storage")

    if content_source == "device_data":
        return _guard_secrets(
            {"attribute_bags": device.attribute_bags, "parsed": device.parsed},
            allow_secret_storage=allow_secret_storage,
        )

    if content_source == "attribute_bags":
        guarded = _guard_secrets(
            {"attribute_bags": dict(device.attribute_bags)},
            allow_secret_storage=allow_secret_storage,
        )
        return guarded["attribute_bags"]

    if content_source == "single_attribute":
        attribute_path = str(config.get("attribute_path") or "").strip()
        if not attribute_path:
            raise ValueError(
                "store-in-db: attribute_path is required when content_source=single_attribute"
            )
        value = resolve_device_value(device, attribute_path)
        if is_sealed_secret(value):
            if not allow_secret_storage:
                raise ValueError(
                    f"store-in-db: attribute_path {attribute_path!r} resolves to a "
                    "secret-valued attribute, which cannot be stored in the database "
                    "unless allow_secret_storage is enabled"
                )
            # Operator explicitly accepted the risk (allow_secret_storage) — decrypt
            # and store the cleartext value, per doc/WORKFLOW-STEPS.md's "Secret-valued
            # attributes": this is only ever an explicit, documented operator choice.
            return unwrap_secret(value)
        return value

    if content_source == "rendered_template":
        if not allow_secret_storage and _device_holds_sealed_secret(device):
            raise ValueError(
                "store-in-db: this device holds sealed secrets and the rendered template may "
                "embed them in clear text; enable allow_secret_storage to store it anyway, or "
                "drop the secret attributes before this step"
            )
        return await _resolve_rendered_template(
            device, config=config, artifact_service=artifact_service
        )

    raise ValueError(f"store-in-db: unsupported content_source {content_source!r}")


def _secret_path(path: str) -> bool:
    """Whether an attribute path reads a secret or a document that routinely holds secrets."""
    parts = tuple(part.split("[", 1)[0] for part in path.split(".") if part)
    return (
        path_is_known_secret(path)
        or any(is_secret_key_name(part) for part in parts)
        or any(parts[: len(subtree)] == subtree for subtree in SECRET_BAG_SUBTREES)
    )


def _secret_free(
    device: DeviceContext, *, content_source: str, config: dict[str, Any], data: Any
) -> bool:
    """Whether what gets stored is known to hold no secret. When in doubt, it is not."""
    if content_source == "single_attribute":
        path = str(config.get("attribute_path") or "").strip()
        if _secret_path(path) or contains_sealed_secret(resolve_device_value(device, path)):
            return False
    elif parse_bool_flag(config, "allow_secret_storage") and _device_holds_sealed_secret(device):
        return False
    if redact_secrets_in_data({"data": data})["data"] != data:  # secret-named keys, run secrets
        return False
    try:
        secrets = known_secret_values(dict(device.attribute_bags))
    except ValueError:  # an envelope that cannot be opened: nothing can be compared
        return False
    text = json.dumps(data, default=str, ensure_ascii=False)
    return not any(secret in text for secret in secrets)


def _description(config: dict[str, Any]) -> str | None:
    """One line of plain text; braces are kept as written (no placeholders are rendered)."""
    text = " ".join(str(config.get("description") or "").split())
    if len(text) > _MAX_DESCRIPTION_CHARS:
        raise ValueError(
            f"store-in-db: description is longer than {_MAX_DESCRIPTION_CHARS} characters"
        )
    return text or None


def _unresolved_key_failure(*, device: DeviceContext, node_id: str) -> DeviceContext:
    return mark_device_failed(
        device,
        node_id=node_id,
        step_id=_STEP_ID,
        code="storage_key_unresolved",
        message=(
            f"storage_key renders empty for {device.name!r} (a placeholder has no value on this "
            "device); an empty key would collide with every other device of that name"
        ),
        failure=FailureInfo(phase="config", kind="bad_request"),
    )


def _duplicate_key_failure(
    *, device: DeviceContext, node_id: str, rendered_key: str
) -> DeviceContext:
    return mark_device_failed(
        device,
        node_id=node_id,
        step_id=_STEP_ID,
        code=DUPLICATE_KEY_CODE,
        message=(
            f"another device in this step has the same name and storage key as "
            f"{device.name!r} ({rendered_key!r}); records are keyed by device name, so add a "
            "placeholder such as {nautobot.location.name} to storage_key"
        ),
        failure=DUPLICATE_KEY_FAILURE,
    )


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del device_sessions

    storage_key = require_text(config, "storage_key", step_id=_STEP_ID)
    content_source = parse_content_source(config, step_id=_STEP_ID, allowed=_CONTENT_SOURCES)
    description = _description(config)

    if not context.devices:
        return [StepOutcome(name="success", context=context)]

    logger.info(
        "store-in-db started run_id=%s node_id=%s devices=%d storage_key=%s content_source=%s",
        log_run_id(run),
        node_id,
        len(context.devices),
        storage_key,
        content_source,
    )

    # storage_key is a per-device template; the record key is (device name, rendered key),
    # so two devices of one step may not share both (the second would silently overwrite).
    rendered_keys = {
        device_id: render_placeholder_template(storage_key, device)
        for device_id, device in context.devices.items()
    }
    duplicates = find_duplicate_keys(
        (device_id, f"{device.name}\x00{rendered_keys[device_id]}")
        for device_id, device in context.devices.items()
    )
    refused: dict[str, DeviceContext] = {}
    for device_id, device in context.devices.items():
        if not rendered_keys[device_id].strip():
            refused[device_id] = _unresolved_key_failure(device=device, node_id=node_id)
        elif device_id in duplicates:
            refused[device_id] = _duplicate_key_failure(
                device=device, node_id=node_id, rendered_key=rendered_keys[device_id]
            )

    db = get_db_session()
    try:
        service = DeviceDataService(db)

        async def store_device(device_id: str, device: DeviceContext) -> DeviceContext:
            try:
                data = await _resolve_device_data(
                    device,
                    content_source=content_source,
                    config=config,
                    artifact_service=artifact_service,
                )
                if data is None:
                    raise ValueError(
                        f"No {content_source!r} content available for device {device.name}. "
                        "Ensure an upstream step produced the selected data."
                    )
                # A commit and a refresh per device: off the event loop, like get-from-db.
                await asyncio.to_thread(
                    service.store_device_data,
                    device_name=device.name,
                    storage_key=rendered_keys[device_id],
                    data=data,
                    description=description,
                    secret_free=_secret_free(
                        device, content_source=content_source, config=config, data=data
                    ),
                )
            except Exception:
                # A failed flush leaves the shared session unusable until it is rolled back;
                # without this every later device failed with PendingRollbackError (W9-04).
                await asyncio.to_thread(db.rollback)
                raise
            return device.model_copy(update={"status": DeviceStatus.OK})

        # One session, one device after the other (concurrency=1). A ValueError sentence is
        # written here (or by the renderer) and kept; anything else, above all a SQLAlchemy
        # error, is reduced to its class name by the runner: its text is the SQL statement and
        # its parameters, i.e. the stored data itself (W9-04).
        batch = await run_per_device(
            context,
            store_device,
            node_id=node_id,
            step_id=_STEP_ID,
            concurrency=1,
            only=set(context.devices) - set(refused),
        )
    finally:
        db.close()
    success_devices = batch.ok
    failed_devices = {**refused, **batch.failed}

    logger.info(
        "store-in-db finished success=%d failure=%d run_id=%s",
        len(success_devices),
        len(failed_devices),
        log_run_id(run),
    )

    return build_outcomes(context, success_devices, failed_devices)
