"""Executor for the update-attribute workflow step."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from core.models.runs import WorkflowRun
from models.workflow_context import DeviceContext, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.workflow_context.attribute_date import (
    convert_now,
    convert_timestamp,
    is_now_expression,
    validate_input_formats,
    validate_output_format,
)
from services.workflow_context.attribute_path import (
    expand_path_placeholders,
    resolve_device_attribute,
)
from services.workflow_context.attribute_regex import RegexFlagsConfig, apply_regex_transform
from services.workflow_context.placeholder_scan import next_placeholder
from services.workflow_context.secret_fields import (
    REDACTED_PLACEHOLDER,
    path_is_known_secret,
    seal_secret,
)
from workflow_steps.common.attribute_write import set_device_attribute
from workflow_steps.common.device_outcomes import fail_device_with_error
from workflow_steps.common.failure_records import INVALID_INPUT
from workflow_steps.common.partial_outcomes import (
    device_error_from_exception,
    mark_device_failed,
)
from workflow_steps.common.step_flags import parse_bool_flag
from workflow_steps.update_attribute.config import get_default_attribute

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "update-attribute"


class SourceValueError(ValueError):
    """The source value of one device cannot be used: that device fails, the step carries on."""

    code = "invalid_source_value"


class SealedSourceError(SourceValueError):
    """A device's source value is a sealed secret."""

    code = "source_is_secret"


class UnparseableTimestampError(SourceValueError):
    """A device's source value is not a timestamp and the entry asks to fail on that."""

    code = "unparseable_timestamp"


_VALID_MODES = frozenset({"fixed", "regex", "template", "timestamp"})
_UNPARSEABLE_ACTIONS = frozenset({"skip", "fail"})


def _parse_mode(raw: Any) -> str:
    mode = str(raw or get_default_attribute()["mode"]).strip().lower()
    if mode not in _VALID_MODES:
        raise ValueError(f"{_STEP_ID}: mode must be 'fixed', 'regex', 'template' or 'timestamp'")
    return mode


def _parse_destination_path(raw: Any) -> str:
    destination_path = str(raw or get_default_attribute()["destination_path"]).strip()
    if not destination_path:
        raise ValueError(f"{_STEP_ID}: destination_path is required")
    return destination_path


def _parse_regex_flags(raw: Any) -> RegexFlagsConfig:
    return RegexFlagsConfig.from_mapping(
        raw if raw is not None else get_default_attribute()["regex_flags"]
    )


def _normalize_attribute_entry(raw: Any, *, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{_STEP_ID}: attributes[{index}] must be an object")

    defaults = get_default_attribute()
    mode = _parse_mode(raw.get("mode", defaults["mode"]))
    destination_path = _parse_destination_path(
        raw.get("destination_path", defaults["destination_path"])
    )
    entry = {
        "mode": mode,
        "destination_path": destination_path,
        "fixed_value": str(raw.get("fixed_value", defaults["fixed_value"])),
        "source_path": str(raw.get("source_path", defaults["source_path"])),
        "pattern": str(raw.get("pattern", defaults["pattern"])),
        "template": str(raw.get("template", defaults["template"])),
        "destination_template": str(
            raw.get("destination_template", defaults["destination_template"])
        ),
        "regex_flags": _parse_regex_flags(raw.get("regex_flags", defaults["regex_flags"])),
    }
    if mode == "timestamp":
        entry.update(_parse_timestamp_fields(raw, defaults))
    _require_mode_fields(entry)
    return entry


def _parse_timestamp_fields(raw: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """The options of a ``timestamp`` entry, checked once so no device meets a bad one."""
    try:
        # A typo such as "now() + 5x" is a configuration error, not a path that resolves to nothing.
        is_now_expression(str(raw.get("source_path", defaults["source_path"])))
        output_format = validate_output_format(raw.get("output_format", defaults["output_format"]))
        raw_formats = raw.get("input_formats", defaults["input_formats"])
        if not isinstance(raw_formats, list):
            raise ValueError("input_formats must be a list of strptime formats")
        input_formats = validate_input_formats(raw_formats)
    except ValueError as exc:
        raise ValueError(f"{_STEP_ID}: {exc}") from exc
    on_unparseable = str(raw.get("on_unparseable") or defaults["on_unparseable"]).strip().lower()
    if on_unparseable not in _UNPARSEABLE_ACTIONS:
        raise ValueError(f"{_STEP_ID}: on_unparseable must be 'skip' or 'fail'")
    return {
        "output_format": output_format,
        "input_formats": input_formats,
        "dayfirst": parse_bool_flag(
            raw, "dayfirst", default=defaults["dayfirst"], step_id=_STEP_ID
        ),
        "yearfirst": parse_bool_flag(
            raw, "yearfirst", default=defaults["yearfirst"], step_id=_STEP_ID
        ),
        "on_unparseable": on_unparseable,
    }


# Required text per mode: a property of the configuration, so it is checked once here and a
# missing one never reaches a device (W4-01).
_REQUIRED_FIELDS = {
    "fixed": ("fixed_value",),
    "regex": ("source_path", "pattern", "destination_template"),
    "template": ("template",),
    "timestamp": ("source_path", "output_format"),
}


def _require_mode_fields(entry: dict[str, Any]) -> None:
    for field in _REQUIRED_FIELDS[entry["mode"]]:
        if not str(entry[field]).strip():
            raise ValueError(f"{_STEP_ID}: {field} is required in {entry['mode']} mode")


def _parse_attributes(config: dict[str, Any]) -> list[dict[str, Any]]:
    raw_attributes = config.get("attributes")
    if isinstance(raw_attributes, list):
        return [
            _normalize_attribute_entry(item, index=index)
            for index, item in enumerate(raw_attributes)
        ]

    # Empty default from get_config() — no updates configured.
    if "attributes" in config or not config:
        return []

    raise ValueError(f"{_STEP_ID}: attributes must be a list")


def _apply_fixed_update(
    *,
    device: DeviceContext,
    destination_path: str,
    fixed_value: str,
) -> DeviceContext:
    value = str(fixed_value)
    stored_value: Any = seal_secret(value) if path_is_known_secret(destination_path) else value
    return set_device_attribute(device, destination_path, stored_value)


def _apply_regex_update(
    *,
    device: DeviceContext,
    source_path: str,
    destination_path: str,
    pattern: str,
    destination_template: str,
    regex_flags: RegexFlagsConfig,
) -> DeviceContext | None:
    source_path = source_path.strip()
    pattern = pattern.strip()
    destination_template = str(destination_template)

    # update-attribute is a generic power-user step, not a trusted secret
    # consumer (unlike render-jinja-template / update-ise-tacacs-key) — never
    # rehydrate a sealed value here, so it can't be regex-copied into a new
    # plaintext bag path that the redaction boundary doesn't know about.
    source_value = resolve_device_attribute(device, source_path, reveal_secrets=False)
    if source_value == REDACTED_PLACEHOLDER:
        raise SealedSourceError(
            f"{_STEP_ID}: source_path '{source_path}' resolves to a sealed secret; "
            "update-attribute cannot read or copy secret values. Use "
            "render-jinja-template or the ISE-specific steps instead."
        )
    if source_value is None:
        return None

    transformed = apply_regex_transform(
        source_text=source_value,
        pattern=pattern,
        destination_template=destination_template,
        flags=regex_flags,
    )
    if transformed is None:
        return None

    stored_value: Any = (
        seal_secret(transformed) if path_is_known_secret(destination_path) else transformed
    )
    return set_device_attribute(device, destination_path, stored_value)


def _apply_timestamp_update(
    *,
    device: DeviceContext,
    attribute: dict[str, Any],
) -> DeviceContext | None:
    source_path = attribute["source_path"].strip()
    if is_now_expression(source_path):
        # The current time is the source: nothing to read, nothing that can be unparseable.
        return _store_converted(
            device,
            attribute["destination_path"],
            convert_now(output_format=attribute["output_format"], expression=source_path),
        )
    # Same redaction boundary as regex mode: a sealed secret is never read or copied.
    source_value = resolve_device_attribute(device, source_path, reveal_secrets=False)
    if source_value == REDACTED_PLACEHOLDER:
        raise SealedSourceError(
            f"{_STEP_ID}: source_path '{source_path}' resolves to a sealed secret; "
            "update-attribute cannot read or copy secret values. Use "
            "render-jinja-template or the ISE-specific steps instead."
        )
    if source_value is None:
        return None

    converted = convert_timestamp(
        source_value,
        output_format=attribute["output_format"],
        dayfirst=attribute["dayfirst"],
        yearfirst=attribute["yearfirst"],
        input_formats=attribute["input_formats"],
    )
    if converted is None:
        if attribute["on_unparseable"] == "fail":
            raise UnparseableTimestampError(
                f"{_STEP_ID}: the value of '{source_path}' is not a timestamp"
            )
        return None

    return _store_converted(device, attribute["destination_path"], converted)


def _store_converted(device: DeviceContext, destination_path: str, value: str) -> DeviceContext:
    stored_value: Any = seal_secret(value) if path_is_known_secret(destination_path) else value
    return set_device_attribute(device, destination_path, stored_value)


def _render_attribute_template(device: DeviceContext, template: str) -> str | None:
    """Expand ``{path}`` placeholders from the device; ``None`` if any is unresolved."""
    pieces: list[str] = []
    unresolved = False
    cursor = 0
    while (span := next_placeholder(template, cursor)) is not None:
        opening, closing = span
        path = template[opening + 1 : closing].strip()
        # Same redaction boundary as regex mode: never rehydrate a sealed secret.
        value = resolve_device_attribute(device, path, reveal_secrets=False)
        if value == REDACTED_PLACEHOLDER:
            raise SealedSourceError(
                f"{_STEP_ID}: template placeholder '{path}' resolves to a sealed secret; "
                "update-attribute cannot read or copy secret values. Use "
                "render-jinja-template or the ISE-specific steps instead."
            )
        # Keep scanning after a miss so a later sealed secret still raises.
        unresolved = unresolved or value is None
        pieces.append(template[cursor:opening])
        pieces.append(value or "")
        cursor = closing + 1
    pieces.append(template[cursor:])
    return None if unresolved else "".join(pieces)


def _apply_template_update(
    *,
    device: DeviceContext,
    destination_path: str,
    template: str,
) -> DeviceContext | None:
    rendered = _render_attribute_template(device, template)
    if rendered is None:
        return None

    stored_value: Any = (
        seal_secret(rendered) if path_is_known_secret(destination_path) else rendered
    )
    return set_device_attribute(device, destination_path, stored_value)


def _apply_attribute_update(
    *,
    device: DeviceContext,
    attribute: dict[str, Any],
) -> tuple[DeviceContext, bool]:
    """Apply one attribute update. Returns (device, wrote)."""
    mode = attribute["mode"]
    # The destination may hold {placeholders} inside a [...] selector, e.g.
    # nautobot.interfaces[name={parsed.x.parsed[0].interface}].mac_address; one that cannot be
    # resolved skips the update for this device, like an unresolved source or template.
    destination_path = expand_path_placeholders(device, attribute["destination_path"])
    if destination_path is None:
        return device, False
    attribute = {**attribute, "destination_path": destination_path}

    if mode == "fixed":
        updated = _apply_fixed_update(
            device=device,
            destination_path=destination_path,
            fixed_value=attribute["fixed_value"],
        )
        return updated, True

    if mode == "template":
        updated = _apply_template_update(
            device=device,
            destination_path=destination_path,
            template=attribute["template"],
        )
    elif mode == "timestamp":
        updated = _apply_timestamp_update(device=device, attribute=attribute)
    else:
        updated = _apply_regex_update(
            device=device,
            source_path=attribute["source_path"],
            destination_path=destination_path,
            pattern=attribute["pattern"],
            destination_template=attribute["destination_template"],
            regex_flags=attribute["regex_flags"],
        )
    return (device, False) if updated is None else (updated, True)


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del run, artifact_service

    attributes = _parse_attributes(config)

    if not context.devices:
        return [StepOutcome(name="success", context=context)]

    logger.info(
        "%s started run_id=%s node_id=%s attribute_count=%d",
        _STEP_ID,
        context.run_id,
        node_id,
        len(attributes),
    )

    updated_devices: dict[str, DeviceContext] = {}
    failed_devices: dict[str, DeviceContext] = {}
    skipped_count = 0
    updated_count = 0
    write_count = 0

    for device_id, device in context.devices.items():
        current = device
        device_writes = 0
        try:
            for attribute in attributes:
                current, wrote = _apply_attribute_update(device=current, attribute=attribute)
                if wrote:
                    device_writes += 1
        except SourceValueError as exc:
            # Data of this one device (DN-A): it leaves through 'failure', the others go on.
            failed_devices[device_id] = mark_device_failed(
                device,
                node_id=node_id,
                step_id=_STEP_ID,
                code=exc.code,
                failure=INVALID_INPUT,
                message=str(exc),
            )
            continue
        except Exception as exc:
            # A selector into a bag of another shape, a regex that cannot run on this value, an
            # unexpected error: this device fails with the closed record, the others go on.
            failed_devices[device_id] = fail_device_with_error(
                device, device_error_from_exception(exc, node_id=node_id, step_id=_STEP_ID)
            )
            continue

        updated_devices[device_id] = current
        write_count += device_writes
        if device_writes > 0:
            updated_count += 1
        elif attributes:
            skipped_count += 1

    destination_paths = [attr["destination_path"] for attr in attributes]
    metadata = {
        **context.metadata,
        f"{node_id}.attribute_count": len(attributes),
        f"{node_id}.destination_paths": destination_paths,
        f"{node_id}.updated_count": updated_count,
        f"{node_id}.skipped_count": skipped_count,
        f"{node_id}.write_count": write_count,
    }

    logger.info(
        "%s finished node_id=%s attributes=%d updated=%d skipped=%d writes=%d devices=%d",
        _STEP_ID,
        node_id,
        len(attributes),
        updated_count,
        skipped_count,
        write_count,
        len(context.devices),
    )

    outcomes = [
        StepOutcome(
            name="success",
            context=context.model_copy(
                update={
                    "devices": updated_devices,
                    "metadata": metadata,
                }
            ),
        )
    ]
    if failed_devices:
        outcomes.append(
            StepOutcome(
                name="failure",
                context=context.model_copy(
                    update={"devices": failed_devices, "metadata": metadata}
                ),
                summary=f"{len(failed_devices)} device(s) have a source value that cannot be used",
            )
        )
    return outcomes
