"""The model-facing descriptions of the Batfish tools (``batfish_tools.py``), one per tool name.

Kept apart from the handlers so the text the model reads can be reviewed (and trimmed) on its own
(WP-11 follow-up, WP-15). Every description is re-sent with every request that offers the tool.
"""

from __future__ import annotations

# The snapshot reminder ("say which snapshot and how old it is") is in BATFISH_PROMPT, which comes
# with these tools; each description names only the switches its gate checks (AT4-05, D6-b).
_INVENTORY = " Needs the inventory switch."
_ADDRESSES = " Needs the addresses switch."
_LINE_TEXT = " Needs the addresses switch; the line text also needs the content switch."

DESCRIPTIONS: dict[str, str] = {
    "list_batfish_networks": (
        "List the networks (collections of snapshots) on the Batfish coordinator. Call this first "
        "to learn the 'network' name the other Batfish tools need." + _INVENTORY
    ),
    "list_batfish_snapshots": (
        "List the snapshots of one Batfish network, newest first, with their creation time. Use "
        "it to check how recent the model is or to pick an older snapshot." + _INVENTORY
    ),
    "get_routes": (
        "Routes from the Batfish model. To answer 'which route does 10.1.2.3 use on r1' pass "
        "nodes=['r1'], prefix='10.1.2.3' (longest_prefix_match is the default). Large results "
        "return a preview and a handle for query_result / fetch_slice." + _ADDRESSES
    ),
    "get_traceroute": (
        "Simulate where a packet goes: the hop-by-hop path from a device to a destination IP, "
        "with its disposition (ACCEPTED, NO_ROUTE, DENIED_IN, DENIED_OUT, NEIGHBOR_UNREACHABLE, "
        "LOOP, ...). Identical paths are grouped with a count. This is a model, not a live ping."
        + _ADDRESSES
    ),
    "get_bgp_session_status": (
        "BGP sessions and whether they are established, from the Batfish model, with counts per "
        "status. Use only_problems=true to list just the sessions that are not ESTABLISHED."
        + _ADDRESSES
    ),
    "get_interface_properties": (
        "Interface settings from the configs (address, VLAN, MTU, filters, active state), one "
        "record per interface, plus a summary over every interface (total, active, inactive, "
        "shut down, inactive although configured up, switchport modes). Only 20 records are "
        "shown at once: for a device with many interfaces answer from the summary, narrow with "
        "status (for example inactive_but_admin_up to find interfaces Batfish deactivated), "
        "nodes or interface, and page the rest with query_result. Needs the addresses switch; "
        "descriptions also need the content switch."
    ),
    "get_device_facts": (
        "Facts Batfish extracted from the configs: management servers (Logging_Servers = syslog, "
        "NTP_Servers, DNS_Servers, TACACS_Servers, SNMP_Trap_Servers), hostname, domain name, "
        "config format, VRFs and zones. Use it for 'is syslog/NTP/DNS configured on ...' and "
        "'which devices have no ...'. Check the fact_summary (devices with a value / devices "
        "asked) first. Key material and large structures are not available." + _ADDRESSES
    ),
    "analyze_acl": (
        "Test one flow against one named ACL / filter on a device: PERMIT or DENY, and the "
        "matching line. Use it after get_traceroute reports DENIED_IN or DENIED_OUT, with the "
        "filter name from get_interface_properties (Incoming_Filter_Name / Outgoing_Filter_Name). "
        "Needs the addresses switch; the matching line also needs the content switch."
    ),
    "check_reachability": (
        "Whether traffic matching a description can get from a device to a destination (or to "
        "end_node) in the model, with the paths found. reachable=false means no matching flow "
        "succeeds. Run it with and without ignore_filters to tell a filter problem from a "
        "routing problem." + _ADDRESSES
    ),
    "compare_filters": (
        "Compare the ACLs / filters of two snapshots (same-named filters): the lines that treat a "
        "flow differently, with the line numbers in both snapshots and the action of the newer "
        "line (the older action is the opposite, shown as the derived Reference_Line_Action). "
        "Use it after a change, or to find why a flow was permitted before and is denied now. "
        "'reference_snapshot' is the older state, 'snapshot' (default newest) the newer. "
        "Filters present in only one snapshot are not compared; an empty answer does not prove "
        "the ACLs are the same." + _LINE_TEXT
    ),
    "differential_reachability": (
        "Flows whose outcome differs between two snapshots: example flows that succeed in one but "
        "not the other, with the dispositions and paths on each side (in_snapshot = the newer "
        "'snapshot', in_reference = the older 'reference_snapshot'). Constrain it with node, "
        "end_node, dst_ip (optional) and protocol/port. No rows means no flow succeeds in only one "
        "snapshot; it does not show that the traffic works (it may fail in both), so confirm "
        "with check_reachability." + _ADDRESSES
    ),
    "list_snapshot_devices": (
        "List the devices of a snapshot: one record per device with its configuration format and "
        "domain, and how many IP addresses it owns, how many sit on "
        "inactive interfaces and a sample of them. Use it first for 'which devices / IPs are in "
        "the snapshot': it is much faster than get_device_facts or paging "
        "get_interface_properties. "
        "A summary covers every device. For every address use get_ip_owners. Needs the inventory "
        "switch; IP addresses also need the addresses switch."
    ),
    "get_ip_owners": (
        "Which device and interface owns each IP address of the snapshot (flat table: Node, VRF, "
        "Interface, IP, Mask, Active). Pass ip (an address or a prefix) to answer 'who owns "
        "10.1.2.3', nodes to limit it to some devices, duplicates_only to find address conflicts "
        "(with nodes it shows every owner of an address one of those devices owns, so the other "
        "side of the conflict stays visible). "
        "Large results return a preview and a handle for query_result / fetch_slice." + _ADDRESSES
    ),
    "get_snapshot_parse_issues": (
        "What Batfish reported while reading the snapshot's configs: files that failed to parse "
        "or parsed only partly, lines the parser did not recognise (grouped, with line numbers) "
        "and problems found while building the model. Use it for 'show me the parsing errors / "
        "parser output of snapshot X', and as a first lead when many interfaces are inactive "
        "or devices are missing. Batfish does not always report the reason an interface is "
        "inactive here: if nothing relevant shows, say so and check get_interface_properties "
        "(Active)." + _LINE_TEXT
    ),
}
