"""The device's reply to each command of the step, kept as command output.

Run Command stores one ``CommandResult`` per command, with the reply in an artifact, and the
run viewer shows them under "Show command output". This step does the same for
``configure replace`` and ``configure confirm``, so the operator can read what the device said.
"""

from __future__ import annotations

from typing import Any

from models.workflow_context import CommandResult, DeviceContext
from services.artifacts import ArtifactService
from services.pyats.batch import cap_shim_text

_NO_PENDING_ROLLBACK_MARKER = "no rollback confirmed change pending"


def has_no_pending_rollback(raw_output: Any) -> bool:
    """True when the device answered that no timed replace is waiting for confirmation.

    The device prints this as a normal reply (no exception), so the step checks the text
    itself: it means the ``configure confirm`` confirmed nothing.
    """
    return _NO_PENDING_ROLLBACK_MARKER in str(raw_output or "").lower()


def _entry_failed(entry: dict[str, Any]) -> bool:
    return bool(entry.get("error")) or has_no_pending_rollback(entry.get("raw"))


async def store_command_rows(
    entries: dict[str, dict[str, Any]],
    commands: list[str],
    *,
    device_id: str,
    node_id: str,
    context_run_id: str,
    artifact_service: ArtifactService,
) -> list[CommandResult]:
    """One row per command the shim answered, in the order of ``commands``.

    The artifact holds the device's reply, or the capped error text when the command failed
    (a per-command error is the device's exception chain, R4-01). A command without a reply
    has an empty row without an artifact. The artifact service redacts what it stores.
    """
    rows: list[CommandResult] = []
    for command in commands:
        entry = entries.get(command)
        if entry is None:
            continue
        error = entry.get("error")
        text = cap_shim_text(str(error)) if error else str(entry.get("raw") or "")
        output_ref = (
            await artifact_service.store(
                content=text,
                kind="command_output",
                device_id=device_id,
                run_id=context_run_id,
            )
            if text.strip()
            else None
        )
        failed = _entry_failed(entry)
        rows.append(
            CommandResult(
                node_id=node_id,
                command=command,
                success=not failed,
                output_ref=output_ref,
                summary="command failed" if failed else None,
            )
        )
    return rows


def device_with_command_rows(
    device: DeviceContext, node_id: str, rows: list[CommandResult]
) -> DeviceContext:
    """The device with ``rows`` as this node's command results (unchanged without rows)."""
    if not rows:
        return device
    return device.model_copy(update={"command_results": {**device.command_results, node_id: rows}})
