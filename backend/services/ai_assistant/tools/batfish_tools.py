"""Batfish read tools for Ask the Net (doc/AI_TOOL_CHAIN.md §10a, phase 1).

Pure reads of the Batfish *model*: no device is contacted and nothing is written. The tools are
thin adapters (§17.1): validate the input, check the user's opt-in, ask a ``BatfishReader``,
shape the rows, and publish them as the standard envelope plus a handle (``publish_table``).
The reader (``services/ai_assistant/batfish_reader.py``) wraps ``BatfishPreviewService`` and owns
the permission, the rate limit and the source lookup.

Decisions (answered 2026-11-01):

* The model picks the network and snapshot from lists (``list_batfish_networks`` /
  ``list_batfish_snapshots``); the snapshot defaults to the newest. The model never supplies a
  host, port or path: the source is an admin-configured id, and the reader checks the network
  against what the coordinator lists.
* Data classes per tool: discovery needs the inventory opt-in, the query tools need the
  addresses opt-in (IPs and topology). ``analyze_acl`` adds the content opt-in for the matched
  config line only (§27.0a); ``check_reachability`` is addresses-class.

Every value that reaches Batfish is bounded and validated by the input models
(``batfish_inputs.py``); the reader contract is ``services/ai_assistant/batfish_contract.py``.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import (
    BaseModel,
)

from services.ai_assistant.batfish_contract import (
    BatfishAccessError,
    BatfishAnswer,
    BatfishInputError,
    BatfishReader,
    BatfishUnavailableError,
    DeviceListing,
    QueryKind,
    SnapshotDiagnostics,
)
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.batfish_inputs import (
    AclInput,
    BgpInput,
    CompareFiltersInput,
    DevicesInput,
    DifferentialReachabilityInput,
    FactsInput,
    FlowInput,
    InterfacesInput,
    IpOwnersInput,
    NetworksInput,
    ParseIssuesInput,
    ReachabilityInput,
    RoutesInput,
    SnapshotsInput,
    Target,
    TracerouteInput,
)
from services.ai_assistant.tools.batfish_shaping import (
    MAX_IPS_PER_DEVICE,
    fact_keys_seen,
    filter_interfaces,
    shape_bgp_sessions,
    shape_facts,
    shape_filter_comparison,
    shape_filter_results,
    shape_interfaces,
    shape_ip_owners,
    shape_parse_issues,
    shape_routes,
    shape_snapshot_devices,
    summarize_bgp_sessions,
    summarize_differential_traces,
    summarize_facts,
    summarize_interfaces,
    summarize_traces,
)
from services.ai_assistant.tools.output import gate
from services.ai_assistant.tools.result_publish import publish_table

# A table that shows config text still names devices and holds addresses (AT4-01): it is stored
# with both classes, so turning addresses (or inventory) off closes its handle as well as content.
_ADDRESSES_AND_CONTENT = frozenset({DataClass.ADDRESSES, DataClass.CONTENT})
# Key of the ``BatfishReader`` in ``ToolContext.extras``; the surface builder puts it there.
BATFISH_READER_KEY = "batfish"
MAX_SNAPSHOTS_LISTED = 10


def _flow_params(args: FlowInput | TracerouteInput) -> tuple[list[str] | None, str | None]:
    """Batfish ``applications`` (protocol and port) and ``ipProtocols`` for the flow."""
    applications = [f"{args.ip_protocol}/{args.dst_port}"] if args.dst_port else None
    protocol = args.ip_protocol.upper() if args.ip_protocol and not args.dst_port else None
    return applications, protocol


# -- helpers ----------------------------------------------------------------------------------


def _reader(ctx: ToolContext) -> BatfishReader:
    return ctx.extras[BATFISH_READER_KEY]


def _error(exc: Exception) -> ToolOutput:
    if isinstance(exc, BatfishInputError):
        return ToolOutput(str(exc), is_error=True)
    if isinstance(exc, BatfishAccessError):
        return ToolOutput("Batfish queries are not available to this user.", is_error=True)
    return ToolOutput(
        "Batfish is not reachable right now. Tell the user and try again later.", is_error=True
    )


_READER_ERRORS = (BatfishAccessError, BatfishInputError, BatfishUnavailableError)


def single_source(sources: list[str]) -> str | dict[str, Any]:
    """The one configured Batfish source, or why there is none to take: ``no_source``, or
    ``source_required`` with the sorted ids. Shared with the device-name tool, which reports the
    status; the Batfish tools turn it into an error sentence."""
    if not sources:
        return {"status": "no_source"}
    if len(sources) > 1:
        return {"status": "source_required", "sources": sorted(sources)}
    return sources[0]


async def _source(ctx: ToolContext, requested: str | None) -> str | ToolOutput:
    if requested:
        return requested
    try:
        chosen = single_source(await _reader(ctx).list_sources())
    except _READER_ERRORS as exc:
        return _error(exc)
    if isinstance(chosen, str):
        return chosen
    if chosen["status"] == "no_source":
        return ToolOutput("No Batfish source is configured.", is_error=True)
    return ToolOutput(
        f"Several Batfish sources are configured ({', '.join(chosen['sources'])}); "
        "pass source_id to choose one.",
        is_error=True,
    )


def _csv(values: list[str]) -> str | None:
    return ",".join(values) if values else None


async def _list_networks(ctx: ToolContext, args: NetworksInput) -> ToolOutput:
    if (blocked := gate(ctx, DataClass.INVENTORY)) is not None:
        return blocked
    source = await _source(ctx, args.source_id)
    if isinstance(source, ToolOutput):
        return source
    try:
        networks = await _reader(ctx).list_networks(source)
    except _READER_ERRORS as exc:
        return _error(exc)
    ctx.audit_refs.add(f"batfish:{source}")
    return ToolOutput(json.dumps({"source_id": source, "networks": sorted(networks)}, indent=1))


async def _list_snapshots(ctx: ToolContext, args: SnapshotsInput) -> ToolOutput:
    if (blocked := gate(ctx, DataClass.INVENTORY)) is not None:
        return blocked
    source = await _source(ctx, args.source_id)
    if isinstance(source, ToolOutput):
        return source
    try:
        snapshots = await _reader(ctx).list_snapshots(source, args.network)
    except _READER_ERRORS as exc:
        return _error(exc)
    ctx.audit_refs.add(f"batfish:{source}/{args.network}")
    newest_first = sorted(
        snapshots, key=lambda s: (s.get("created", ""), s.get("name", "")), reverse=True
    )
    shown = newest_first[:MAX_SNAPSHOTS_LISTED]
    payload = {
        "source_id": source,
        "network": args.network,
        "total": len(snapshots),
        "snapshots": shown,
        "note": "Newest first. Omit 'snapshot' in a query to use the newest.",
    }
    return ToolOutput(json.dumps(payload, indent=1), truncated=len(shown) < len(snapshots))


async def _call[T](
    ctx: ToolContext,
    args: Target,
    data_class: DataClass,
    read: Callable[[BatfishReader, str], Awaitable[T]],
) -> tuple[str, T] | ToolOutput:
    """The preamble every snapshot read shares: the data-class gate, the source, the audit ref,
    then ``read(reader, source)`` with the reader's errors turned into tool answers."""
    if (blocked := gate(ctx, data_class)) is not None:
        return blocked
    source = await _source(ctx, args.source_id)
    if isinstance(source, ToolOutput):
        return source
    ctx.audit_refs.add(f"batfish:{source}/{args.network}")
    try:
        result = await read(_reader(ctx), source)
    except _READER_ERRORS as exc:
        return _error(exc)
    return source, result


async def _run(
    ctx: ToolContext,
    args: Target,
    kind: QueryKind,
    params: dict[str, Any],
) -> tuple[str, BatfishAnswer] | ToolOutput:
    return await _call(
        ctx,
        args,
        DataClass.ADDRESSES,
        lambda reader, source: reader.query(kind, source, args.network, args.snapshot, params),
    )


def _snapshot_context(
    source: str, network: str, snapshot: str, created: str | None
) -> dict[str, Any]:
    """Which snapshot an answer rests on; the model must say which one it used and how old."""
    return {
        "source_id": source,
        "network": network,
        "snapshot": snapshot,
        "snapshot_created": created,
    }


def _context(source: str, args: Target, answer: BatfishAnswer) -> dict[str, Any]:
    """What the answer rests on. The model must say which snapshot it used and how old it is."""
    context = _snapshot_context(source, args.network, answer.snapshot, answer.snapshot_created)
    if answer.nodes_resolved:
        # The rows use the Batfish names; this says which device the user's name meant.
        context["nodes_resolved"] = dict(answer.nodes_resolved)
    return context


# Public names for the neighbour tools (tools/neighbor_tools.py), which read the model the same way.
run_target_query = _run
answer_context = _context


def _differential_context(source: str, args: Target, answer: BatfishAnswer) -> dict[str, Any]:
    """Both snapshots a comparison rests on, with their ages."""
    return {
        **_context(source, args, answer),
        "reference_snapshot": answer.reference_snapshot,
        "reference_snapshot_created": answer.reference_created,
    }


async def _get_routes(ctx: ToolContext, args: RoutesInput) -> ToolOutput:
    params = {
        "nodes": _csv(args.nodes),
        "network_prefix": args.prefix,
        "prefix_match_type": args.prefix_match_type.upper() if args.prefix else None,
        "protocols": _csv(list(args.protocols)),
        "vrfs": args.vrf,
    }
    ran = await _run(ctx, args, "routes", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    return await publish_table(
        ctx,
        shape_routes(answer.rows),
        kind="routes",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        extra=_context(source, args, answer),
    )


_UNRECOGNISED_TRACES = (
    "The traces could not be summarised (unexpected shape), so the raw rows are shown. "
    "Say so and do not infer a path from them."
)


def _summarised_traces(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    """Trace rows condensed to paths; the raw rows and a note when the shape is not understood."""
    summary, recognised = summarize_traces(rows)
    if recognised:
        return summary, None
    return rows, _UNRECOGNISED_TRACES


async def _get_traceroute(ctx: ToolContext, args: TracerouteInput) -> ToolOutput:
    applications, protocol = _flow_params(args)
    params = {
        "start_node": args.node,
        "dst_ips": args.dst_ip,
        "src_ips": args.src_ip,
        "applications": applications,
        "ip_protocols": protocol,
        "max_traces": args.max_traces,
    }
    ran = await _run(ctx, args, "traceroute", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    rows, note = (
        _summarised_traces(answer.rows) if args.trace_format == "summary" else (answer.rows, None)
    )
    return await publish_table(
        ctx,
        rows,
        kind="traceroute",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra=_context(source, args, answer),
    )


async def _get_bgp(ctx: ToolContext, args: BgpInput) -> ToolOutput:
    ran = await _run(ctx, args, "bgp_sessions", {"nodes": _csv(args.nodes)})
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    extra = {
        **_context(source, args, answer),
        "status_counts": summarize_bgp_sessions(answer.rows),
        "status_counts_complete": not answer.truncated,
    }
    note = (
        "The coordinator answer was cut, so status_counts and only_problems cover only the first "
        f"{len(answer.rows)} sessions. Do not report a healthy network from this; narrow the "
        "request with nodes and ask again."
        if answer.truncated
        else None
    )
    return await publish_table(
        ctx,
        shape_bgp_sessions(answer.rows, only_problems=args.only_problems),
        kind="bgp_sessions",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra=extra,
    )


async def _get_interfaces(ctx: ToolContext, args: InterfacesInput) -> ToolOutput:
    params = {"nodes": _csv(args.nodes), "interfaces": args.interface}
    ran = await _run(ctx, args, "interfaces", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    # The summary counts every interface; the status filter only narrows the rows listed. A
    # device with hundreds of ports is answered from the summary and the filter, not by paging.
    selected = filter_interfaces(answer.rows, args.status)
    note = (
        None
        if args.status == "all"
        else f"Only '{args.status}' interfaces: {len(selected)} of {len(answer.rows)}."
    )
    # Descriptions are free text from the config: only with the content opt-in, and then the table
    # (and its handle) is content-class on top of addresses, so switching either off closes it.
    with_description = ctx.sharing.allows(DataClass.CONTENT)
    return await publish_table(
        ctx,
        shape_interfaces(selected, include_description=with_description),
        kind="interfaces",
        data_class=_ADDRESSES_AND_CONTENT if with_description else DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra={
            **_context(source, args, answer),
            "summary": summarize_interfaces(answer.rows),
            "summary_complete": not answer.truncated,
        },
    )


async def _analyze_acl(ctx: ToolContext, args: AclInput) -> ToolOutput:
    applications, protocol = _flow_params(args)
    params = {
        "node": args.node,
        "filter_name": args.filter_name,
        "dst_ips": args.dst_ip,
        "src_ips": args.src_ip,
        "applications": applications,
        "ip_protocols": protocol,
    }
    ran = await _run(ctx, args, "acl", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    # The matching line is config text: only with the content opt-in, and then the table (and its
    # handle) needs content on top of addresses, like interface descriptions.
    with_line = ctx.sharing.allows(DataClass.CONTENT)
    note = (
        None
        if with_line
        else (
            "The matching ACL line is not shown: the user has not allowed config content to be "
            "shared. The verdict (Action) is still valid."
        )
    )
    return await publish_table(
        ctx,
        shape_filter_results(answer.rows, include_line=with_line),
        kind="acl",
        data_class=_ADDRESSES_AND_CONTENT if with_line else DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra=_context(source, args, answer),
    )


async def _check_reachability(ctx: ToolContext, args: ReachabilityInput) -> ToolOutput:
    applications, protocol = _flow_params(args)
    params = {
        "start_node": args.node,
        "end_node": args.end_node,
        "dst_ips": args.dst_ip,
        "src_ips": args.src_ip,
        "applications": applications,
        "ip_protocols": protocol,
        "max_traces": args.max_traces,
        "ignore_filters": args.ignore_filters,
    }
    ran = await _run(ctx, args, "reachability", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    rows, note = _summarised_traces(answer.rows)
    reachable = bool(answer.rows)
    if not reachable:
        note = (
            "No flow matching this description succeeds in the model. Use get_traceroute to see "
            "where the packet stops, and try ignore_filters=true to test whether a filter is the "
            "cause."
        )
    return await publish_table(
        ctx,
        rows,
        kind="reachability",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra={**_context(source, args, answer), "reachable": reachable},
    )


def _filter_comparison_note(rows: list[dict[str, Any]], *, with_lines: bool) -> str:
    if not rows:
        return (
            "No differing filter line was returned. This does not prove the ACLs are the same: a "
            "filter name that matches nothing, and a filter that exists in only one snapshot, "
            "also return nothing. If a filter name was given, confirm it exists "
            "(get_interface_properties lists Incoming_Filter_Name / Outgoing_Filter_Name) before "
            "saying nothing changed."
        )
    parts = [
        "Reference_Line_Action is derived: compareFilters lists only lines whose actions differ, "
        "so it is the opposite of Line_Action."
    ]
    if any(row.get("Reference_Line_Index") == "End of ACL" for row in rows):
        parts.append(
            "Reference_Line_Index 'End of ACL' means no line of the reference ACL matched the "
            "flow: its implicit deny at the end applied."
        )
    if not with_lines:
        parts.append(
            "The filter lines are not shown: the user has not allowed config content to be shared."
        )
    return " ".join(parts)


async def _compare_filters(ctx: ToolContext, args: CompareFiltersInput) -> ToolOutput:
    params = {
        "reference_snapshot": args.reference_snapshot,
        "nodes": _csv(args.nodes),
        "filters": args.filters,
    }
    ran = await _run(ctx, args, "compare_filters", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    # The filter lines are config text: only with the content opt-in, and then the table (and its
    # handle) needs content on top of addresses, like analyze_acl.
    with_lines = ctx.sharing.allows(DataClass.CONTENT)
    differences = bool(answer.rows)
    note = _filter_comparison_note(answer.rows, with_lines=with_lines)
    return await publish_table(
        ctx,
        shape_filter_comparison(answer.rows, include_lines=with_lines),
        kind="compare_filters",
        data_class=_ADDRESSES_AND_CONTENT if with_lines else DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra={**_differential_context(source, args, answer), "differences_found": differences},
    )


async def _differential_reachability(
    ctx: ToolContext, args: DifferentialReachabilityInput
) -> ToolOutput:
    applications, protocol = _flow_params(args)
    params = {
        "reference_snapshot": args.reference_snapshot,
        "start_node": args.node,
        "end_node": args.end_node,
        "dst_ips": args.dst_ip,
        "src_ips": args.src_ip,
        "applications": applications,
        "ip_protocols": protocol,
        "max_traces": args.max_traces,
        "ignore_filters": args.ignore_filters,
    }
    ran = await _run(ctx, args, "differential_reachability", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    differences = bool(answer.rows)
    rows, note = answer.rows, None
    destination = args.dst_ip or "any destination"
    _scope = (
        f"Only flows from {args.node} to {destination} were examined, not the rest of the network."
    )
    if differences:
        rows, recognised = summarize_differential_traces(answer.rows)
        if not recognised:
            rows, note = answer.rows, _UNRECOGNISED_TRACES
    else:
        note = (
            "No flow was found that succeeds in only one snapshot. That includes a flow that "
            "fails in both, so this does not show that the traffic works: confirm with "
            "check_reachability in each snapshot before saying it works. " + _scope
        )
    return await publish_table(
        ctx,
        rows,
        kind="differential_reachability",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra={
            **_differential_context(source, args, answer),
            "differences_found": differences,
            "examined": {"from": args.node, "to": args.dst_ip},
        },
    )


async def _get_device_facts(ctx: ToolContext, args: FactsInput) -> ToolOutput:
    keys = list(dict.fromkeys(args.facts))
    ran = await _run(ctx, args, "facts", {"nodes": _csv(args.nodes), "facts": ",".join(keys)})
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    summary = summarize_facts(answer.rows, keys)
    extra: dict[str, Any] = {**_context(source, args, answer), "fact_summary": summary}
    note = (
        "Facts with an empty list are configured with no entries; a fact a device does not "
        "report is left out of its record."
    )
    if answer.rows and not any(entry["nodes_with_values"] for entry in summary.values()):
        extra["keys_seen"] = fact_keys_seen(answer.rows)
        note = (
            "No device reported a value for the requested facts (a fact that is not reported is "
            "not the same as 'none configured'). keys_seen lists the fact names Batfish returned; "
            "say that you could not confirm it rather than answering 'none'."
        )
    return await publish_table(
        ctx,
        shape_facts(answer.rows, keys),
        kind="facts",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=note,
        extra=extra,
    )


_IPS_HIDDEN = (
    "IP addresses are not shown: the user has not allowed addresses to be shared. Device names, "
    "formats and domains are."
)


def _devices_note(
    listing: DeviceListing, rows: list[dict[str, Any]], *, asked_ips: bool, with_ips: bool
) -> str | None:
    parts = []
    if asked_ips and not with_ips and not listing.unavailable:
        parts.append(_IPS_HIDDEN)
    if listing.unavailable:
        names = ", ".join(sorted(listing.unavailable))
        parts.append(
            f"Batfish could not answer for: {names}. Those columns are missing, not empty."
        )
    if listing.truncated_sections:
        cut = ", ".join(listing.truncated_sections)
        parts.append(
            f"The answer for {cut} was cut at the preview row cap: counts are at least these "
            "values and some devices or addresses are missing."
        )
    if with_ips and any(r.get("IP_Count", 0) > len(r.get("IPs", ())) for r in rows):
        parts.append(
            f"IPs shows the first {MAX_IPS_PER_DEVICE} addresses of a device; IP_Count is the "
            "total. Use get_ip_owners for every address."
        )
    return " ".join(parts) or None


async def _list_snapshot_devices(ctx: ToolContext, args: DevicesInput) -> ToolOutput:
    asked_ips = args.include_ips
    wants_ips = asked_ips and ctx.sharing.allows(DataClass.ADDRESSES)
    ran = await _call(
        ctx,
        args,
        DataClass.INVENTORY,
        lambda reader, source: reader.snapshot_devices(
            source, args.network, args.snapshot, list(args.nodes), wants_ips
        ),
    )
    if isinstance(ran, ToolOutput):
        return ran
    source, listing = ran
    if args.nodes and not listing.node_rows:
        # The name check could not run (or the devices vanished): an empty list for names the
        # user gave must not read as "this snapshot has no such devices".
        names = ", ".join(args.nodes)
        return ToolOutput(
            f"Batfish returned no device for: {names}. They may not exist in this snapshot, or "
            "the names could not be checked. Call list_snapshot_devices without nodes to see "
            "the devices.",
            is_error=True,
        )
    with_ips = wants_ips and "ips" not in listing.unavailable
    rows, summary = shape_snapshot_devices(
        listing.node_rows, listing.ip_rows, with_ips=with_ips, max_ips=MAX_IPS_PER_DEVICE
    )
    extra: dict[str, Any] = {
        **_snapshot_context(source, args.network, listing.snapshot, listing.snapshot_created),
        "summary": summary,
        "summary_complete": not listing.truncated_sections,
    }
    if listing.nodes_resolved:
        extra["nodes_resolved"] = dict(listing.nodes_resolved)
    if listing.unavailable:
        extra["unavailable_sections"] = sorted(listing.unavailable)
    return await publish_table(
        ctx,
        rows,
        kind="devices",
        data_class=DataClass.ADDRESSES if with_ips else DataClass.INVENTORY,
        # Any cut section makes the counts lower bounds: one flag, the one the model trusts.
        source_truncated=bool(listing.truncated_sections),
        note=_devices_note(listing, rows, asked_ips=asked_ips, with_ips=with_ips),
        extra=extra,
    )


def _ip_owners_note(args: IpOwnersInput, answer: BatfishAnswer) -> str | None:
    """Say what an empty table does and does not mean."""
    if answer.rows:
        return None
    if answer.truncated:
        return (
            "No rows, but the snapshot has more addresses than were read: the answer was cut, so "
            "the device(s) may own addresses that are not shown."
        )
    if args.nodes:
        return (
            "No addresses for those devices. Check the names with list_snapshot_devices: a name "
            "that is not in the snapshot also gives an empty table."
        )
    return None


async def _get_ip_owners(ctx: ToolContext, args: IpOwnersInput) -> ToolOutput:
    params = {"nodes": _csv(args.nodes), "ips": args.ip, "duplicates_only": args.duplicates_only}
    ran = await _run(ctx, args, "ip_owners", params)
    if isinstance(ran, ToolOutput):
        return ran
    source, answer = ran
    return await publish_table(
        ctx,
        shape_ip_owners(answer.rows),
        kind="ip_owners",
        data_class=DataClass.ADDRESSES,
        source_truncated=answer.truncated,
        note=_ip_owners_note(args, answer),
        extra=_context(source, args, answer),
    )


_NO_PARSE_PROBLEMS = (
    "No parse problems reported: every file parsed and Batfish raised no warnings or issues. "
    "This does not explain why an interface is inactive; check Active and the VLAN / "
    "port-channel settings with get_interface_properties."
)
_TEXT_HIDDEN = (
    "Config lines and issue details are not shown: the user has not allowed config content to "
    "be shared. File names, statuses, line numbers and counts are."
)


def _parse_issues_note(
    diagnostics: SnapshotDiagnostics, rows: list[dict[str, Any]], *, with_text: bool
) -> str | None:
    parts = []
    if diagnostics.truncated_sections:
        cut = ", ".join(diagnostics.truncated_sections)
        parts.append(
            f"The answer for {cut} was cut at the preview row cap: its counts and groups are at "
            "least these values, and messages that only occur later are missing."
        )
    if not rows and not diagnostics.unavailable:
        parts.append(_NO_PARSE_PROBLEMS)
    if diagnostics.unavailable:
        names = ", ".join(sorted(diagnostics.unavailable))
        parts.append(
            f"Batfish could not answer for: {names}. Those sections are missing, not empty."
        )
    if not with_text:
        parts.append(_TEXT_HIDDEN)
    return " ".join(parts) or None


async def _get_snapshot_parse_issues(ctx: ToolContext, args: ParseIssuesInput) -> ToolOutput:
    ran = await _call(
        ctx,
        args,
        DataClass.ADDRESSES,
        lambda reader, source: reader.snapshot_diagnostics(source, args.network, args.snapshot),
    )
    if isinstance(ran, ToolOutput):
        return ran
    source, diagnostics = ran
    # Warning lines and issue details quote the config: only with the content opt-in, and then
    # the table (and its handle) needs content on top of addresses, like interface descriptions.
    with_text = ctx.sharing.allows(DataClass.CONTENT)
    rows, summary = shape_parse_issues(
        file_status=diagnostics.file_status,
        warnings=diagnostics.warnings,
        issues=diagnostics.issues,
        section=args.section,
        include_passed=args.include_passed,
        include_text=with_text,
    )
    extra: dict[str, Any] = {
        **_snapshot_context(
            source, args.network, diagnostics.snapshot, diagnostics.snapshot_created
        ),
        "summary": summary,
        # The counts and warning groups are taken from rows cut at the preview cap.
        "summary_complete": not diagnostics.truncated_sections,
    }
    if diagnostics.truncated_sections:
        extra["summary_cut_sections"] = list(diagnostics.truncated_sections)
    if diagnostics.unavailable:
        extra["unavailable_sections"] = sorted(diagnostics.unavailable)
    return await publish_table(
        ctx,
        rows,
        kind="parse_issues",
        data_class=_ADDRESSES_AND_CONTENT if with_text else DataClass.ADDRESSES,
        source_truncated=diagnostics.truncated,
        note=_parse_issues_note(diagnostics, rows, with_text=with_text),
        extra=extra,
    )


# -- registration -----------------------------------------------------------------------------

_SNAPSHOT_HINT = (
    " The answer comes from a Batfish snapshot (a model of the configs), not from the live "
    "device: always say which snapshot and how old it is (snapshot, snapshot_created)."
)

_TOOLS: tuple[tuple[str, str, type[BaseModel], Callable[..., Awaitable[ToolOutput]]], ...] = (
    (
        "list_batfish_networks",
        "List the networks (collections of snapshots) on the Batfish coordinator. Call this first "
        "to learn the 'network' name the other Batfish tools need.",
        NetworksInput,
        _list_networks,
    ),
    (
        "list_batfish_snapshots",
        "List the snapshots of one Batfish network, newest first, with their creation time. Use "
        "it to check how recent the model is or to pick an older snapshot.",
        SnapshotsInput,
        _list_snapshots,
    ),
    (
        "get_routes",
        "Routes from the Batfish model. To answer 'which route does 10.1.2.3 use on r1' pass "
        "nodes=['r1'], prefix='10.1.2.3' (longest_prefix_match is the default). Large results "
        "return a preview and a handle for query_result / fetch_slice." + _SNAPSHOT_HINT,
        RoutesInput,
        _get_routes,
    ),
    (
        "get_traceroute",
        "Simulate where a packet goes: the hop-by-hop path from a device to a destination IP, "
        "with its disposition (ACCEPTED, NO_ROUTE, DENIED_IN, DENIED_OUT, NEIGHBOR_UNREACHABLE, "
        "LOOP, ...). Identical paths are grouped with a count. This is a model, not a live ping."
        + _SNAPSHOT_HINT,
        TracerouteInput,
        _get_traceroute,
    ),
    (
        "get_bgp_session_status",
        "BGP sessions and whether they are established, from the Batfish model, with counts per "
        "status. Use only_problems=true to list just the sessions that are not ESTABLISHED."
        + _SNAPSHOT_HINT,
        BgpInput,
        _get_bgp,
    ),
    (
        "get_interface_properties",
        "Interface settings from the configs (address, VLAN, MTU, filters, active state), one "
        "record per interface, plus a summary over every interface (total, active, inactive, "
        "shut down, inactive although configured up, switchport modes). Only 20 records are "
        "shown at once: for a device with many interfaces answer from the summary, narrow with "
        "status (for example inactive_but_admin_up to find interfaces Batfish deactivated), "
        "nodes or interface, and page the rest with query_result." + _SNAPSHOT_HINT,
        InterfacesInput,
        _get_interfaces,
    ),
    (
        "get_device_facts",
        "Facts Batfish extracted from the configs: management servers (Logging_Servers = syslog, "
        "NTP_Servers, DNS_Servers, TACACS_Servers, SNMP_Trap_Servers), hostname, domain name, "
        "config format, VRFs and zones. Use it for 'is syslog/NTP/DNS configured on ...' and "
        "'which devices have no ...'. Check the fact_summary (devices with a value / devices "
        "asked) first. Key material and large structures are not available." + _SNAPSHOT_HINT,
        FactsInput,
        _get_device_facts,
    ),
    (
        "analyze_acl",
        "Test one flow against one named ACL / filter on a device: PERMIT or DENY, and (when the "
        "user allows config content) the matching line. Use it after get_traceroute reports "
        "DENIED_IN or DENIED_OUT, with the filter name from get_interface_properties "
        "(Incoming_Filter_Name / Outgoing_Filter_Name)." + _SNAPSHOT_HINT,
        AclInput,
        _analyze_acl,
    ),
    (
        "check_reachability",
        "Whether traffic matching a description can get from a device to a destination (or to "
        "end_node) in the model, with the paths found. reachable=false means no matching flow "
        "succeeds. Run it with and without ignore_filters to tell a filter problem from a "
        "routing problem." + _SNAPSHOT_HINT,
        ReachabilityInput,
        _check_reachability,
    ),
    (
        "compare_filters",
        "Compare the ACLs / filters of two snapshots (same-named filters): the lines that treat a "
        "flow differently, with the line numbers in both snapshots and the action of the newer "
        "line (the older action is the opposite, shown as the derived Reference_Line_Action). "
        "Use it after a change, or to find why a flow was permitted before and is denied now. "
        "'reference_snapshot' is the older state, 'snapshot' (default newest) the newer. "
        "Filters present in only one snapshot are not compared; an empty answer does not prove "
        "the ACLs are the same." + _SNAPSHOT_HINT,
        CompareFiltersInput,
        _compare_filters,
    ),
    (
        "differential_reachability",
        "Flows whose outcome differs between two snapshots: example flows that succeed in one but "
        "not the other, with the dispositions and paths on each side (in_snapshot = the newer "
        "'snapshot', in_reference = the older 'reference_snapshot'). Constrain it with node, "
        "end_node, dst_ip (optional) and protocol/port. No rows means no flow succeeds in only one "
        "snapshot; it does not show that the traffic works (it may fail in both), so confirm "
        "with check_reachability." + _SNAPSHOT_HINT,
        DifferentialReachabilityInput,
        _differential_reachability,
    ),
    (
        "list_snapshot_devices",
        "List the devices of a snapshot: one record per device with its configuration format and "
        "domain, and (with the addresses opt-in) how many IP addresses it owns, how many sit on "
        "inactive interfaces and a sample of them. Use it first for 'which devices / IPs are in "
        "the snapshot': it is much faster than get_device_facts or paging "
        "get_interface_properties. "
        "A summary covers every device. For every address use get_ip_owners." + _SNAPSHOT_HINT,
        DevicesInput,
        _list_snapshot_devices,
    ),
    (
        "get_ip_owners",
        "Which device and interface owns each IP address of the snapshot (flat table: Node, VRF, "
        "Interface, IP, Mask, Active). Pass ip (an address or a prefix) to answer 'who owns "
        "10.1.2.3', nodes to limit it to some devices, duplicates_only to find address conflicts "
        "(with nodes it shows every owner of an address one of those devices owns, so the other "
        "side of the conflict stays visible). "
        "Large results return a preview and a handle for query_result / fetch_slice."
        + _SNAPSHOT_HINT,
        IpOwnersInput,
        _get_ip_owners,
    ),
    (
        "get_snapshot_parse_issues",
        "What Batfish reported while reading the snapshot's configs: files that failed to parse "
        "or parsed only partly, lines the parser did not recognise (grouped, with line numbers) "
        "and problems found while building the model. Use it for 'show me the parsing errors / "
        "parser output of snapshot X', and as a first lead when many interfaces are inactive "
        "or devices are missing. Batfish does not always report the reason an interface is "
        "inactive here: if nothing relevant shows, say so and check get_interface_properties "
        "(Active)." + _SNAPSHOT_HINT,
        ParseIssuesInput,
        _get_snapshot_parse_issues,
    ),
)


def build_batfish_tools() -> list[Tool]:
    return [Tool(name, description, model, handler) for name, description, model, handler in _TOOLS]
