"""``render_port_panel``: the front panel of a device with the state of its ports (§67).

A pure read of the parsed rows of ``show interfaces`` that a confirmed device run left behind.
The model receives counts and the names of the ports that are down or disabled; the panel itself
is stored behind a handle (``model_hidden``) that the card reads with
``GET /ai/results/{handle}/ports``.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from pydantic import BaseModel, ConfigDict

from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.device_access import DeviceAccessError
from services.ai_assistant.results.access import (
    HANDLE_FIELD,
    RESULT_STORE_KEY,
    load_stored_result,
)
from services.ai_assistant.results.permissions import DEVICE_OUTPUT
from services.ai_assistant.results.store import (
    ResultStore,
    ResultStoreUnavailableError,
    StoredResult,
)
from services.ai_assistant.switch_panel.panel import (
    DISABLED,
    DOWN,
    MAX_PORTS,
    UP,
    build_layout,
    ports_from_rows,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.device_tools import DEVICE_RESOLVER_KEY
from services.ai_assistant.tools.parsed_interface_rows import load_interface_rows

PANEL_KIND = "port_panel"
MAX_NAMES_FOR_MODEL = 40
_NO_PORTS = (
    "The parsed rows hold no physical ports with a link status, so there is no panel to draw. "
    "Run 'show interfaces' with parser 'textfsm'."
)
_NOTE = (
    "The panel is shown to the user as a drawing. Do not draw it again in text: give the counts "
    "and name anything notable (for example err-disabled ports). The states are from the moment "
    "of the run, not live updates."
)
_PARTIAL = "The output was cut for size, so ports may be missing. Say so."
_NAMES_CUT = "The lists of names are cut short; the counts are complete. Say so if you list them."


_NO_STORE = "The panel cannot be shown: stored results are not available here."


class RenderPortPanelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: str = HANDLE_FIELD


async def _captured_from(ctx: ToolContext, handle: str) -> dict[str, Any]:
    """The capture facts (device name and id) of the output the parsed rows came from."""
    parsed = await load_stored_result(ctx, handle)
    if isinstance(parsed, ToolOutput):
        return {}
    source = (parsed.meta or {}).get("source_handle")
    if not source:
        return {}
    raw = await load_stored_result(ctx, str(source))
    return {} if isinstance(raw, ToolOutput) else dict(raw.meta or {})


async def _device_model(ctx: ToolContext, captured: dict[str, Any]) -> str | None:
    """The Nautobot device type of the captured device, only for that same device."""
    name = captured.get("device_name")
    resolver = ctx.extras.get(DEVICE_RESOLVER_KEY)
    if not name or resolver is None:
        return None
    try:
        device = await resolver.resolve(str(name))
    except DeviceAccessError:
        return None
    same = (device.source_id, device.device_id) == (
        captured.get("source_id"),
        captured.get("device_id"),
    )
    return device.device_type if same else None


def _names(ports: list[dict[str, str]], state: str) -> list[str]:
    return [p["name"] for p in ports if p["state"] == state]


async def _store_panel(
    ctx: ToolContext,
    store: ResultStore,
    handle: str,
    ports: list[dict[str, str]],
    *,
    partial: bool,
) -> tuple[str, str]:
    """Lay the ports out and keep the panel for the card: ``(panel handle, device name)``."""
    captured = await _captured_from(ctx, handle)
    layout, origin = build_layout(await _device_model(ctx, captured), [p["name"] for p in ports])
    device = str(captured.get("device_name") or "")
    panel = StoredResult(
        kind=PANEL_KIND,
        data_classes=frozenset({DataClass.CONTENT}),
        permissions=DEVICE_OUTPUT,
        rows=ports,
        partial=partial,
        meta={
            "model_hidden": True,
            "device": device,
            "layout": layout.model_dump(),
            "layout_origin": origin,
        },
    )
    return await store.put(ctx.user_id, panel), device


def _answer(
    ports: list[dict[str, str]], summary: dict[str, int], *, partial: bool
) -> dict[str, Any]:
    """What the model gets: counts and the names of the ports that are not up."""
    down, disabled = _names(ports, DOWN), _names(ports, DISABLED)
    names_truncated = max(len(down), len(disabled)) > MAX_NAMES_FOR_MODEL
    notes = [_NOTE]
    if partial:
        notes.append(_PARTIAL)
    if names_truncated:
        notes.append(_NAMES_CUT)
    return {
        "ports": len(ports),
        "counts": summary,
        "down": down[:MAX_NAMES_FOR_MODEL],
        "disabled": disabled[:MAX_NAMES_FOR_MODEL],
        "names_truncated": names_truncated,
        "partial": partial,
        "note": " ".join(notes),
    }


async def _render_port_panel(ctx: ToolContext, args: RenderPortPanelInput) -> ToolOutput:
    loaded = await load_interface_rows(ctx, args.handle)
    if isinstance(loaded, ToolOutput):
        return loaded
    ports = ports_from_rows(loaded.rows)
    if not ports:
        return ToolOutput(_NO_PORTS, is_error=True)
    store = ctx.extras.get(RESULT_STORE_KEY)
    if not isinstance(store, ResultStore):
        return ToolOutput(_NO_STORE, is_error=True)
    partial = loaded.partial or len(ports) > MAX_PORTS
    ports = ports[:MAX_PORTS]
    try:
        handle, device = await _store_panel(ctx, store, args.handle, ports, partial=partial)
    except ResultStoreUnavailableError, ValueError:
        return ToolOutput("The panel could not be stored; try again.", is_error=True)
    ctx.audit_refs.add(f"result:{handle}")
    counts = Counter(p["state"] for p in ports)
    summary = {state: counts.get(state, 0) for state in (UP, DOWN, DISABLED)}
    proposal = {"kind": PANEL_KIND, "handle": handle, "device": device, "counts": summary}
    return ToolOutput(json.dumps(_answer(ports, summary, partial=partial)), proposal=proposal)


_DESCRIPTION = (
    "Draw the front panel of a switch or router with every physical port coloured by state (up, "
    "down, disabled), from the parsed rows of 'show interfaces' (the parsed handle of a confirmed "
    "propose_device_command run with parser 'textfsm'). Use it for \"show me the ports of X\", "
    '"port status of X" and "which ports are up". Nothing is run on the device. Needs the '
    "content switch."
)


def build_port_panel_tools() -> list[Tool]:
    return [Tool("render_port_panel", _DESCRIPTION, RenderPortPanelInput, _render_port_panel)]
