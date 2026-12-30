"""``render_topology`` and ``render_walk_topology``: who is connected to whom, as a drawing (§69).

Pure reads. The first builds on confirmed CDP / LLDP runs, the second on the record a Discover
Network step wrote. The server writes the Mermaid source and keeps it behind a handle
(``model_hidden``) that the card reads with ``GET /ai/results/{handle}/topology``; the model gets
counts and notes only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.results.access import RESULT_STORE_KEY
from services.ai_assistant.results.permissions import DEVICE_OUTPUT, RUN_RESULT
from services.ai_assistant.results.store import (
    ResultStore,
    ResultStoreUnavailableError,
    StoredResult,
)
from services.ai_assistant.run_reader import RunAccessError
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.neighbor_tools import NeighborRead, load_neighbor_records
from services.ai_assistant.tools.run_tools import discovery_record, load_run
from services.ai_assistant.topology.graph import (
    Graph,
    Link,
    Node,
    build_graph,
    limit_graph,
    select_nodes,
)
from services.ai_assistant.topology.mermaid import to_mermaid

TOPOLOGY_KIND = "topology"
MAX_HANDLES = 20
MAX_NODES = 100
MAX_EDGES = 200
MAX_PORT_CHARS = 100
_NOT_INFRASTRUCTURE = "not_infrastructure"

_SOURCE_NOTE = "Drawn from what CDP/LLDP reported: devices with it switched off may be missing."
_PARTIAL_NOTE = "Some output was cut for size, so links may be missing."
_MODEL_NOTE = (
    "The diagram is shown to the user in a card below your answer. Do not draw it again in text."
)
_NO_LINKS = "No neighbour links were found, so there is nothing to draw."
_NO_STORE = "The diagram cannot be shown: stored results are not available here."

Handle = Annotated[str, Field(min_length=1, max_length=64)]


class RenderTopologyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handles: list[Handle] = Field(
        min_length=1,
        max_length=MAX_HANDLES,
        description="Result handles (raw or parsed) of confirmed runs of 'show cdp neighbors "
        "detail' / 'show lldp neighbors detail', proposed with propose_neighbor_discovery or "
        "propose_device_command; one per device, several are joined into one diagram",
    )


class RenderWalkTopologyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: int = Field(ge=1, description="A run with a Discover Network step")
    max_depth: int | None = Field(
        default=None, ge=0, le=20, description="Only devices up to this many hops from a seed"
    )
    infrastructure_only: bool = Field(
        default=False, description="Leave out phones, access points and hosts the walk skipped"
    )


def _withheld(ctx: ToolContext, classes: tuple[DataClass, ...]) -> ToolOutput | None:
    for data_class in classes:
        if not ctx.sharing.allows(data_class):
            return ToolOutput(json.dumps(not_shared_marker(data_class)))
    return None


# -- the card ----------------------------------------------------------------------------------


def _notes(graph: Graph, partial: bool) -> list[str]:
    notes = [_SOURCE_NOTE]
    if graph.omitted_nodes or graph.omitted_edges:
        notes.append(
            f"Too large to draw in full: {graph.omitted_nodes} device(s) and "
            f"{graph.omitted_edges} link(s) are left out."
        )
    if partial:
        notes.append(_PARTIAL_NOTE)
    return notes


async def _publish(
    ctx: ToolContext,
    graph: Graph,
    *,
    title: str,
    classes: tuple[DataClass, ...],
    permissions: frozenset[str],
    partial: bool,
    extra_notes: tuple[str, ...] = (),
    run_id: int | None = None,
) -> ToolOutput:
    store = ctx.extras.get(RESULT_STORE_KEY)
    if not isinstance(store, ResultStore):
        return ToolOutput(_NO_STORE, is_error=True)
    drawn = limit_graph(graph, max_nodes=MAX_NODES, max_edges=MAX_EDGES)
    notes = [*_notes(drawn, partial), *extra_notes]
    meta: dict[str, Any] = {"model_hidden": True, "title": title, "notes": notes}
    if run_id is not None:
        meta["run_id"] = run_id  # the card route checks the run is still visible
    result = StoredResult(
        kind=TOPOLOGY_KIND,
        data_classes=frozenset(classes),
        permissions=permissions,
        text=to_mermaid(drawn),
        partial=partial,
        meta=meta,
    )
    try:
        handle = await store.put(ctx.user_id, result)
    except ResultStoreUnavailableError, ValueError:
        return ToolOutput("The diagram could not be stored; try again.", is_error=True)
    ctx.audit_refs.add(f"result:{handle}")
    counts = {"devices": len(drawn.nodes), "links": len(drawn.edges)}
    proposal = {"kind": TOPOLOGY_KIND, "handle": handle, "title": title, "counts": counts}
    answer = {**counts, "notes": notes, "note": _MODEL_NOTE}
    return ToolOutput(json.dumps(answer), proposal=proposal)


# -- confirmed device runs ---------------------------------------------------------------------


def _text(value: Any) -> str:
    return str(value or "")[:MAX_PORT_CHARS]


def _links_of(device: str, records: list[dict[str, Any]]) -> tuple[list[Link], int]:
    """The layer 2 links of one run, and how many rows name no neighbour at all."""
    links: list[Link] = []
    unidentified = 0
    for record in records:
        if record.get("layer") != "l2":
            continue
        # A row without a name is still a neighbour when it has an address (drawn unnamed).
        neighbor = _text(record.get("neighbor_name")) or _text(record.get("neighbor_ip"))
        if not neighbor:
            unidentified += 1
            continue
        links.append(
            Link(
                device=device,
                port=_text(record.get("local_interface")),
                neighbor=neighbor,
                neighbor_port=_text(record.get("neighbor_interface")),
                neighbor_ip=record.get("neighbor_ip"),
            )
        )
    return links, unidentified


@dataclass
class _Runs:
    """What the handles of one diagram add up to."""

    devices: list[Node] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    partial: bool = False
    unidentified: int = 0


def _device_of(handle: str, read: NeighborRead) -> Node | ToolOutput:
    """The device a run was read from, or why the run cannot be drawn."""
    if "l2" not in read.layers:
        return ToolOutput(
            f"The output of {handle} is a layer 3 read (routing neighbours). A diagram needs a "
            "CDP or LLDP run.",
            is_error=True,
        )
    name = str(read.output.meta.get("device_name") or "")
    if not name:
        return ToolOutput(
            f"The output of {handle} was stored without its device, so it cannot be drawn. "
            "Run the discovery again.",
            is_error=True,
        )
    host = read.output.meta.get("device_host")
    return Node(name, read=True, ip=host if isinstance(host, str) and host else None)


async def _read_runs(ctx: ToolContext, handles: list[str]) -> _Runs | ToolOutput:
    runs = _Runs()
    for handle in dict.fromkeys(handles):
        read = await load_neighbor_records(ctx, handle)
        if isinstance(read, ToolOutput):
            return read
        device = _device_of(handle, read)
        if isinstance(device, ToolOutput):
            return device
        links, unidentified = _links_of(device.name, read.records)
        runs.devices.append(device)
        runs.links += links
        runs.unidentified += unidentified
        runs.partial = runs.partial or read.output.partial
    return runs


async def _render_topology(ctx: ToolContext, args: RenderTopologyInput) -> ToolOutput:
    classes = (DataClass.CONTENT, DataClass.INVENTORY)
    if (refused := _withheld(ctx, classes)) is not None:
        return refused
    runs = await _read_runs(ctx, args.handles)
    if isinstance(runs, ToolOutput):
        return runs
    graph = build_graph(runs.devices, runs.links)
    if not graph.edges:
        return ToolOutput(_NO_LINKS)
    title = "Neighbours of " + ", ".join(dict.fromkeys(n.name for n in runs.devices))
    skipped = (
        (f"{runs.unidentified} neighbour row(s) without a name or address are not drawn.",)
        if runs.unidentified
        else ()
    )
    return await _publish(
        ctx,
        graph,
        title=title[:200],
        classes=classes,
        permissions=DEVICE_OUTPUT,
        partial=runs.partial,
        extra_notes=skipped,
    )


# -- a network walk ----------------------------------------------------------------------------


def _records_of(run: dict[str, Any]) -> list[dict[str, Any]]:
    steps = run.get("step_results", [])
    return [r for step in steps if (r := discovery_record(step)) is not None]


def _rows(record: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = record.get(key)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _walk_node(row: dict[str, Any], *, read: bool) -> Node:
    depth, ip = row.get("depth"), row.get("ip")
    return Node(
        name=_text(row.get("name")),
        read=read,
        ip=ip if isinstance(ip, str) else None,
        depth=depth if isinstance(depth, int) else None,
        note=None if read else _text(row.get("reason")) or None,
    )


def _walk_parts(records: list[dict[str, Any]]) -> tuple[list[Node], list[Link]]:
    known: list[Node] = []
    links: list[Link] = []
    for record in records:
        known += [_walk_node(r, read=True) for r in _rows(record, "visited") if r.get("name")]
        known += [
            _walk_node(r, read=False) for r in _rows(record, "seen_not_visited") if r.get("name")
        ]
        links += [
            Link(
                device=_text(e.get("from")),
                port=_text(e.get("local_port")),
                neighbor=_text(e.get("to")),
                neighbor_port=_text(e.get("remote_port")),
                neighbor_ip=e.get("to_ip") if isinstance(e.get("to_ip"), str) else None,
            )
            for e in _rows(record, "edges")
        ]
    return known, links


def _filtered(graph: Graph, args: RenderWalkTopologyInput) -> Graph:
    """Without the devices the user asked to leave out (not counted as cut for size)."""

    def keep(node: Node) -> bool:
        if args.infrastructure_only and node.note == _NOT_INFRASTRUCTURE:
            return False
        # A device the walk only mentions in a link has no depth, so it stays.
        return args.max_depth is None or node.depth is None or node.depth <= args.max_depth

    part = select_nodes(graph, [i for i, node in enumerate(graph.nodes) if keep(node)])
    linked = {i for e in part.edges for i in (e.a, e.b)}
    # A device only a link mentions has nothing to show once that link is filtered away.
    return select_nodes(
        part,
        [i for i, n in enumerate(part.nodes) if n.read or n.depth is not None or i in linked],
    )


async def _render_walk_topology(ctx: ToolContext, args: RenderWalkTopologyInput) -> ToolOutput:
    # The same three switches as reading the record with get_step_result (§52).
    classes = (DataClass.INVENTORY, DataClass.ADDRESSES, DataClass.CONTENT)
    if (refused := _withheld(ctx, classes)) is not None:
        return refused
    try:
        run = await load_run(ctx, args.run_id)
    except RunAccessError:
        return ToolOutput("That run does not exist or you cannot access it.", is_error=True)
    ctx.audit_refs.add(f"run:{args.run_id}")
    records = _records_of(run)
    if not records:
        return ToolOutput(
            f"Run {args.run_id} has no Discover Network record, so there is no walk to draw.",
            is_error=True,
        )
    walked = build_graph(*_walk_parts(records))
    graph = _filtered(walked, args)
    if not walked.edges or not graph.nodes:
        return ToolOutput(_NO_LINKS)
    return await _publish(
        ctx,
        graph,
        title=f"Network walk of run {args.run_id}",
        classes=classes,
        permissions=RUN_RESULT,
        partial=any(r.get("truncated") is True for r in records),
        run_id=args.run_id,
    )


_DESCRIPTION = (
    "Draw which devices are connected to which, from any confirmed run of 'show cdp neighbors "
    "detail' or 'show lldp neighbors detail', whether propose_neighbor_discovery or "
    "propose_device_command proposed it. If you already have such a handle, call this with it; do "
    "not ask for a new run. A command that is not enabled (LLDP off) does not matter. Nothing is "
    'run. Use it for "draw the topology", "show me the neighbours as a diagram". Needs the content '
    "and inventory switches."
)
_WALK_DESCRIPTION = (
    "Draw the network a Discover Network run walked: devices, links and the neighbours it did not "
    "visit. Needs the inventory, addresses and content switches."
)


def build_topology_tools() -> list[Tool]:
    return [Tool("render_topology", _DESCRIPTION, RenderTopologyInput, _render_topology)]


def build_walk_topology_tools() -> list[Tool]:
    return [
        Tool(
            "render_walk_topology",
            _WALK_DESCRIPTION,
            RenderWalkTopologyInput,
            _render_walk_topology,
        )
    ]
