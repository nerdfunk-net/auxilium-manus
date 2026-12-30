# AI tool chain: reference

The normative description of the assistant's tools: the rules a tool follows, the surfaces that offer
them, the gates every call passes, the budgets, and the catalogue of every tool. It states what is
true of the code now. How the design came about, and what was verified live on which day, is in
`doc/AI_TOOL_CHAIN.md` (the log and the per-feature notes, found by section number through the index
in that file); what is still open is in `doc/OPEN_AI_TODOS.md`.

The catalogue below is **generated** from the code (`backend/scripts/gen_ai_tool_catalogue.py`; the
unit test `tests/unit/test_ai_tool_catalogue.py` fails when it is stale, when a tool is missing from
the Ask the Net help, or when a normative document names a tool that does not exist). Everything
else in this file is written by hand.

## 1. Rules for a tool

- **A tool is a pure read or a proposal.** A proposal never performs its effect: the user's click
  calls a confirmed-execution endpoint (§5). A tool that is neither does not ship.
- **Names are `<verb>_<object>`** (guard `tests/unit/test_ai_tool_naming.py`, over the tools of every
  surface). Reads use `get_`, `list_`, `find_`, `search_`, `summarize_`, `compare_`, `diff_`,
  `differential_`, `check_`, `analyze_`, `describe_`, `preview_`, `query_`, `fetch_`, `resolve_`,
  `parse_`, `render_` or `validate_`; every tool that proposes something starts with `propose_`, and the
  one card that is not a proposal (`offer_config_download`) with `offer_`. No name starts with `run`,
  `trigger`, `execute`, `start` or `delete`.
- **A description names the user's data switches in one closing sentence** that starts "Needs ..."
  and names every switch the answer needs ("Needs no switch; ..." when part of the answer is always
  shown). No other sentence names a data switch and no description says "opt-in"
  (guard `tests/unit/test_ai_switch_clauses.py`; a tool that needs no switch is on a reviewed list with
  its reason).
- **Every call is gated again.** The permission is checked on every call (never cached from the
  start of the chat), the user's data switches decide what a value may contain, and a refused answer
  is a fixed sentence or a `not_shared` marker, never a partial read.
- **A reader owns its contract.** The Protocol a tool calls and the errors it raises live in the
  reader module (or a `*_contract.py` beside it). No module under `services/ai_assistant` outside
  `tools/` imports a `tools/` module except the composition roots (guard
  `tests/unit/test_ai_import_direction.py`; `doc/AI_TOOL_CHAIN.md` §63).
- **Every tool has an activity label** in `tool_labels.TOOL_LABELS`, and a proposal's `kind` is one of
  those in `proposal_kinds.py`; the panel's `proposal-parsers.ts` has a parser for each
  (guards `test_ai_tool_labels.py`, `test_ai_proposal_kinds.py`).
- **A new tool** therefore touches: its module in `tools/`, the capability table
  (`general_capabilities.py`) or a surface list in `tool_catalogue.py`, its label, the Ask the Net
  help (`frontend/src/components/features/ask-the-net/constants/help-content.ts`), and this file's
  catalogue (run the generator).

## 2. Surfaces

| Surface | Where | Tools |
|---|---|---|
| `general` | Ask the Net (`/ask-the-net`) | one capability table, `general_capabilities.py`: each capability says what grants it and what it adds |
| `template_editor` | template editor | `TEMPLATE_EDITOR_TOOLS` |
| `workflow_editor` | workflow builder | `WORKFLOW_EDITOR_TOOLS`, the step alias and wiki notes tools |
| `run_viewer` | workflow runs page | `RUN_VIEWER_TOOLS` |
| `inventory` | inventory page | `INVENTORY_TOOLS`, `INVENTORY_FILTER_TOOLS`, the glossary tool |
| `reports` | Reports page | `REPORT_TOOLS` |

A tool group is offered only to a user who holds that group's permission, and again checked on
every call. The tool set per permission profile of Ask the Net is pinned by
`tests/unit/test_ai_general_profiles.py`. No permission is called "Ask the Net": the page needs
`ai_assistant:use`, each tool group its own permission (`doc/claude/auth.md`).

## 3. What every call passes

1. **The choke point** (`tools/base.py`, `Toolbox.execute`): input validation against the tool's
   schema (an invalid call is an error answer that lists the accepted values), the handler, redaction of
   the answer (credentials always, addresses unless the user shares them), the output cap of 20 000
   characters (`MAX_TOOL_OUTPUT_CHARS`; a tool fits its own answer under it and says what it left out)
   and a fixed "failed unexpectedly" answer for an exception (the stack goes to the log only). The choke
   point does **not** check rights, data switches or handle ownership and does **not** record audit
   references; each of those is done where the data is read (see "Audit references" below).
2. **The data switches** (`data_sharing.py`, `doc/ai_integration/AI_ASSISTANT.md` §4). Class A (definitions,
   structure) is sent; class B (device names, Nautobot attributes: the inventory switch, plus the addresses,
   custom fields and config context switches for those fields), class C (content: command output, configs,
   run content, free text) and class E (report data) need the user's opt-in; class D (secrets) is never
   sent. A withheld value is a marker naming the switch, never a silent gap.
3. **Stored results.** An answer above 20 rows is stored behind a handle (4 hours, per user, 2 MB,
   `results/store.py`). Each read of a handle checks every data class its rows were read under, so
   turning a switch off closes the handles that need it.

**Audit references.** The turn's audit line (`audit.py`, logger `ai_assistant.audit`) carries `refs`: the ids the
tools touched, the only per-turn trace of what the assistant read. A tool adds them to `ctx.audit_refs`; the
choke point adds nothing. The rule for a tool:

1. A read of an **external system** records the source id, one ref per source actually read:
   `catalyst_center:<source_id>`, `aci:<source_id>`, `nautobot:<source_id>` (the Nautobot tools, the device-name
   check, the neighbour comparison, the file comparison and the inventory-page tools), `batfish:<source>/<network>`.
2. A read of a **stored object** records that object's id: `run:`, `artifact:`, `inventory:`,
   `report_source:`, `report_snapshot:`, `workflow:`, `workflow_notes:`, `template:`, `result:`, `device:`, `config:`, `playbook:`.
3. A **proposal** records the object it proposes against.
4. Ids only: never a value or content, and no device name where an id exists (`config:<device_id>` carries the
   inventory id of the device the backup belongs to). One ref carries a name that is configured, not read: the
   Batfish network and the backup repository (`config-search:`).

A ref is added only after the permission and the budget passed, so a refused call leaves none (pinned for the
Nautobot and inventory tools by `tests/unit/test_ai_audit_refs.py`).

**Guard G20** (`tests/unit/test_ai_audit_ref_rule.py`) works per tool: for every `Tool(...)` a module builds it follows the
handler through the functions of the same module, by name, and asks whether it can reach one of the recorders
(`audit_refs`, `record_nautobot_source`, `record_inventory_source`, `sources_or_error`, `make_device_proposal`,
`load_stored_result`, the helpers that call it, and the Batfish reader call). A tool that cannot is on its exempt list
(`module.py:handler`) with a reason, and an exemption that is no longer needed fails. A handler the walk cannot resolve
fails. Exempt today: the client data tools (collected observations, no object id of their own), the DNS lookup (its own
log line per lookup), listings (no single object), fixed text and catalogues, and the tools that work on the unsaved text
of an editor. A "KNOWN GAP" mark in the list would name a tool that reads a stored object or an external system and records no id; there is none today.

## 4. Gates by capability

Which permission, operator switch or opt-in grants each group of tools is the "Offered with" line of
the catalogue (§8). The per-surface rules, with the cases that differ, are in `doc/claude/auth.md`.

## 5. Confirmed execution

A proposal that acts is carried out only by an endpoint the user's click calls. The token the tool
signed is bound to the user and expires after 10 minutes; the endpoint checks it, the permission, the
data switch and the user's own assistant switch (`require_assistant_enabled`) again and runs as that user.

| Endpoint | Proposals | Checks |
|---|---|---|
| `POST /ai/exec/device-command` | `propose_device_command`, neighbour discovery, feature learn, ping / traceroute | `netmiko:execute`, the content opt-in, the operator switch `AI_DEVICE_COMMANDS_ENABLED`; bucket `ai-device-command` (10 per minute); an SSH credential the user picks from their own |
| `POST /ai/exec/workflow-run` | `propose_workflow_run` | `workflows:execute`; the release of the workflow (hash-pinned) is checked again; the run starts as the user |
| `POST /ai/exec/report-generate` | `propose_report` | `ai_assistant:use` and `reports:write`; the report is generated as the user |

The model never writes a device command, a credential or a run input of the secret kind; the server
builds them. Details and the cases that differ: `doc/AI_TOOL_CHAIN.md` §16, §29, §53.

## 6. Budgets

A bucket is per user and is charged after the permission and before the backend call; a spent budget
answers with one fixed sentence and sends nothing. Sizes marked * are operator settings
(`doc/claude/development.md`).

| Bucket | Default | Covers |
|---|---|---|
| chat | 30 turns per minute | one chat turn |
| `batfish-query` | 30 per minute | the Batfish tools and the REST query endpoints (fixed) |
| `ai-nautobot-read` * | 60 per minute | the Nautobot tools and the inventory surface |
| `reports-query` * | 60 per minute | `preview_report_query` and the REST report query endpoint |
| `ai-parse` * | 12 per minute | `parse_command_output` |
| `ai-learn-replay` * | 4 per 10 minutes | `compare_bgp_learns(detail=true)`, two slots per comparison |
| `ai-catalyst-read` * | 20 per minute | the Catalyst Center tools |
| `ai-aci-read` * | 20 per minute | the ACI tools |
| `ai-device-command` | 10 per minute | the confirmed device-command route |

The rest of the rules for a budget (what a call costs, what is not metered) are
`doc/AI_TOOL_CHAIN.md` §62.

## 7. Where to read more

| Topic | Document |
|---|---|
| Architecture, providers, loop, data sharing, saved conversations | `doc/ai_integration/AI_ASSISTANT.md` |
| Per-feature notes (Batfish, device commands, configs, Nautobot, neighbours, ACI, client data, learn, reports, ...) | `doc/AI_TOOL_CHAIN.md` (index at the top: section number to file) |
| Permissions of the assistant | `doc/claude/auth.md` |
| What is open | `doc/OPEN_AI_TODOS.md` |

## 8. Catalogue

<!-- BEGIN GENERATED: tool-catalogue (scripts/gen_ai_tool_catalogue.py) -->

143 tools; a tool offered on two surfaces is listed under each.

#### Ask the Net: `batfish`

Offered with: `sources.batfish:query`.

| Tool | What | Needs |
|---|---|---|
| `list_batfish_networks` | List the networks (collections of snapshots) on the Batfish coordinator. | Needs the inventory switch. |
| `list_batfish_snapshots` | List the snapshots of one Batfish network, newest first, with their creation time. | Needs the inventory switch. |
| `get_routes` | Routes from the Batfish model. | Needs the addresses switch. |
| `get_traceroute` | Simulate where a packet goes: the hop-by-hop path from a device to a destination IP, with its disposition (ACCEPTED, NO_ROUTE, DENIED_IN, DENIED_OUT, NEIGHBOR_UNREACHABLE, LOOP, ...). | Needs the addresses switch. |
| `get_bgp_session_status` | BGP sessions and whether they are established, from the Batfish model, with counts per status. | Needs the addresses switch. |
| `get_interface_properties` | Interface settings from the configs (address, VLAN, MTU, filters, active state), one record per interface, plus a summary over every interface (total, active, inactive, shut down, inactive although configured up, switchport modes). | Needs the addresses switch; descriptions also need the content switch. |
| `get_device_facts` | Facts Batfish extracted from the configs: management servers (Logging_Servers = syslog, NTP_Servers, DNS_Servers, TACACS_Servers, SNMP_Trap_Servers), hostname, domain name, config format, VRFs and zones. | Needs the addresses switch. |
| `analyze_acl` | Test one flow against one named ACL / filter on a device: PERMIT or DENY, and the matching line. | Needs the addresses switch; the matching line also needs the content switch. |
| `check_reachability` | Whether traffic matching a description can get from a device to a destination (or to end_node) in the model, with the paths found. reachable=false means no matching flow succeeds. | Needs the addresses switch. |
| `compare_filters` | Compare the ACLs / filters of two snapshots (same-named filters): the lines that treat a flow differently, with the line numbers in both snapshots and the action of the newer line (the older action is the opposite, shown as the derived Reference_Line_Action). | Needs the addresses switch; the line text also needs the content switch. |
| `differential_reachability` | Flows whose outcome differs between two snapshots: example flows that succeed in one but not the other, with the dispositions and paths on each side (in_snapshot = the newer 'snapshot', in_reference = the older 'reference_snapshot'). | Needs the addresses switch. |
| `list_snapshot_devices` | List the devices of a snapshot: one record per device with its configuration format and domain, and how many IP addresses it owns, how many sit on inactive interfaces and a sample of them. | Needs the inventory switch; IP addresses also need the addresses switch. |
| `get_ip_owners` | Which device and interface owns each IP address of the snapshot (flat table: Node, VRF, Interface, IP, Mask, Active). | Needs the addresses switch. |
| `get_snapshot_parse_issues` | What Batfish reported while reading the snapshot's configs: files that failed to parse or parsed only partly, lines the parser did not recognise (grouped, with line numbers) and problems found while building the model. | Needs the addresses switch; the line text also needs the content switch. |

#### Ask the Net: `modelled_neighbors`

Offered with: with `batfish`.

| Tool | What | Needs |
|---|---|---|
| `get_modelled_neighbors` | Layer 3 and routing protocol neighbours of a device as the Batfish model sees them (no device contact). | Needs the addresses switch. |

#### Ask the Net: `device_commands`

Offered with: `netmiko:execute` + operator switch `AI_DEVICE_COMMANDS_ENABLED` + content switch.

| Tool | What | Needs |
|---|---|---|
| `propose_device_command` | Ask the user to run read-only 'show' commands on one device, for live data the Batfish model does not have (for example the running or startup config). | Needs the content switch and the inventory switch; naming the device by IPv4 address also needs the addresses switch. |
| `propose_neighbor_discovery` | Ask the user to run read-only neighbour discovery on one device. layer 'l2' = CDP/LLDP neighbours; 'l3' = routing table next hops, or the adjacencies of one routing protocol (ospf, bgp, eigrp, isis); protocol 'discover' lists the routing protocols and VRFs the device uses. | Needs the content switch and the inventory switch; naming the device by IPv4 address also needs the addresses switch. |
| `propose_feature_learn` | Ask the user to run the read-only commands that learn one feature of a device: 'ospf' (process, areas, interfaces, neighbours, database) or 'bgp' (address families, neighbours, sessions). | Needs the content switch and the inventory switch; naming the device by IPv4 address also needs the addresses switch. |
| `propose_bgp_neighbor_detail` | Ask the user to run the read-only commands for ONE BGP neighbour of a device: its policy and the number of prefixes advertised to it and received from it. 'neighbor' is an address from the summary of an earlier propose_feature_learn(feature='bgp'); pass the same 'vrf' as that learn. | Needs the content switch and the inventory switch; naming the device by IPv4 address also needs the addresses switch. |
| `propose_ping_traceroute` | Ask the user to run a ping and/or traceroute FROM one inventory device TO an IPv4 address, for questions such as 'can LAB reach 192.168.178.241?'. | Needs the content switch and the inventory switch; naming the device by IPv4 address also needs the addresses switch. |

#### Ask the Net: `device_results`

Offered with: result store + with `device_commands`.

| Tool | What | Needs |
|---|---|---|
| `get_discovery_result` | Neighbours from the output of a discovery the user ran: one record per CDP/LLDP neighbour or routing adjacency, or the routing table grouped by next hop, each L2 neighbour checked against the inventory. | Needs the content switch; the check against the inventory also needs the inventory switch (and, by address, the addresses switch) and the comparison with Nautobot the addresses switch. |
| `parse_command_output` | Parse the stored output of a device command (the handle of a confirmed propose_device_command run) into structured rows with TextFSM or Genie. | Needs the content switch. |
| `summarize_interface_errors` | Which interfaces of a device have errors or drops, from the parsed rows of 'show interfaces' (the parsed handle of a confirmed propose_device_command run with parser 'textfsm'). | Needs the content switch. |
| `summarize_interface_utilization` | How busy the interfaces of a device are, from the parsed rows of 'show interfaces' (the parsed handle of a confirmed propose_device_command run with parser 'textfsm'): the traffic rate in and out, the capacity and the utilization in percent, busiest first. | Needs the content switch. |
| `render_port_panel` | Draw the front panel of a switch or router with every physical port coloured by state (up, down, disabled), from the parsed rows of 'show interfaces' (the parsed handle of a confirmed propose_device_command run with parser 'textfsm'). | Needs the content switch. |
| `render_topology` | Draw which devices are connected to which, from any confirmed run of 'show cdp neighbors detail' or 'show lldp neighbors detail', whether propose_neighbor_discovery or propose_device_command proposed it. | Needs the content and inventory switches. |

#### Ask the Net: `neighbor_sources`

Offered with: with one of `modelled_neighbors`, `device_commands`.

| Tool | What | Needs |
|---|---|---|
| `get_neighbor_sources` | Which evidence exists about a device's neighbours (live discovery, Batfish model, Nautobot cabling) and what can be asked of its platform. | Needs the inventory switch; naming the device by IPv4 address also needs the addresses switch. |

#### Ask the Net: `genie`

Offered with: `netmiko:execute` + operator switch `AI_DEVICE_COMMANDS_ENABLED` + content switch + with `device_commands`.

| Tool | What | Needs |
|---|---|---|
| `get_bgp_learn_result` | Read the BGP learn the user confirmed (the handle of a propose_feature_learn run with feature 'bgp', parsed with Genie) as one table: a record per neighbour and address family with remote AS, type, state, prefixes received, up/down time, hold time and the reason of the last reset, plus the local AS and router ids. | Needs the content switch. |
| `compare_bgp_learns` | Compare two readings (raw handles of two BGP learns of the same device and scope) and say what changed between them: neighbours added or removed, sessions whose state changed, and flaps (the drop counter going up, a new reset reason). | Needs the content switch. |

#### Ask the Net: `config_backups`

Offered with: `git.files:read` + content switch.

| Tool | What | Needs |
|---|---|---|
| `list_config_backups` | List the git repositories that hold device configuration backups (name, branch, which of running/startup they have, last sync). | Needs the content switch. |
| `get_config_backup` | Read a device's backed-up running or startup configuration from git (no SSH, instant). | Needs the content switch. |
| `get_config_section` | Read parts of a backed-up device configuration (git backup, no SSH): a topic such as routing, ospf or bgp, the sections that start with a line like 'router ospf 100', or sections whose first line matches a regex. | Needs the content switch. |
| `offer_config_download` | Show the user a download button for a backed-up configuration that get_config_backup already fetched (pass its handle). | Needs the content switch. |
| `search_config_backups` | Find which devices have a text or regular expression in their backed-up running or startup configuration (git backup, no SSH). | Needs the content switch, and location, role, term and match='absent' also the inventory switch. |

#### Ask the Net: `nautobot`

Offered with: `sources.nautobot:read`.

| Tool | What | Needs |
|---|---|---|
| `list_locations` | Nautobot locations (countries, regions, cities, sites ...), each with its path such as 'Germany → Berlin'. | Needs no switch; description, facility, address, time zone and coordinates need the inventory switch. |
| `get_location` | One Nautobot location with its parent and direct children. | Needs no switch; description, facility, address, time zone and coordinates need the inventory switch. |
| `list_location_types` | Nautobot location types and their hierarchy, for example Country > State > City. | - |
| `list_roles` | Role names in Nautobot for one object type (device, IP address, prefix ...). | - |
| `list_statuses` | Status names in Nautobot for one object type. | - |
| `list_tags` | Tag names in Nautobot that can be applied to one object type. | - |
| `list_devices` | Nautobot devices (the documented inventory, not live state), filtered. | Needs the inventory data switch. |
| `get_device` | One Nautobot device by name or id, with rack, tenant and its interfaces and their IP addresses. | Needs the inventory data switch; addresses, serials and interfaces also need the addresses switch, interface descriptions the content switch. |
| `list_interfaces` | The interfaces of one Nautobot device with their IP addresses, paged: the way to the interfaces of a device that has more than get_device shows. | Needs the addresses data switch; interface descriptions and cable labels also need the content switch. |
| `list_interfaces_by_mac` | Which interface, on which device, has this MAC address in Nautobot: the answer to 'on which interface can I find the MAC address aa:bb:cc:00:01:00?'. | Needs the addresses data switch. |
| `list_device_types` | Nautobot device type models with their manufacturer (valid values for the device_type filter). | - |
| `list_platforms` | Nautobot platforms (for example 'Cisco IOS') with manufacturer and network driver. | - |
| `list_virtual_chassis` | Nautobot virtual chassis (Cisco stacks, documented not live), one row per stack with its master, member names in stack order and member count. | Needs the inventory data switch; the master address also needs the addresses switch. |
| `get_virtual_chassis` | One Nautobot virtual chassis (Cisco stack) by name or id with every member device: position, priority, device type, master flag, primary IPv4 and serial. | Needs the inventory data switch; primary IPv4 and serial also need the addresses switch. |
| `list_ip_addresses` | Nautobot IP addresses (documented, not live), filtered; each shows its prefix, namespace and the device interfaces it is assigned to. | Needs the addresses data switch; descriptions also need the content switch. |
| `list_prefixes` | Nautobot IP prefixes (networks, documented), filtered: exact, inside a network, or containing an address. | Needs the addresses data switch; descriptions also need the content switch. |
| `get_next_free_ip` | The next free IP address(es) of one Nautobot prefix, like the workflow step 'Get Next Free IP'. | Needs the addresses data switch. |
| `list_namespaces` | Nautobot IPAM namespaces (the same prefix can exist once per namespace). | - |

#### Ask the Net: `file_compare`

Offered with: `git.files:read` + `sources.nautobot:read` + result store.

| Tool | What | Needs |
|---|---|---|
| `list_file_repositories` | Git repositories the user can compare files from (category csv_imports or csv_exports): name, branch, category and last sync. | - |
| `compare_file_with_nautobot` | Compare a column of a CSV file in a git repository with a Nautobot device field (serial, name, primary_ip4, location, software_version) and find what is on only one side (file values no device has, device values that are not in the file) and what is on both sides (the matching rows, with their device). | - |

#### Ask the Net: `datasets`

Offered with: `sources.nautobot:read`.

| Tool | What | Needs |
|---|---|---|
| `list_query_datasets` | The datasets query_dataset can answer questions over. | Needs no switch; names and descriptions only. |
| `describe_query_dataset` | The fields of one dataset with their type, meaning and what each needs. | Needs the inventory data switch (prefixes and ip_addresses: the addresses switch; device_data also the content switch); custom fields also need the custom field switch. |
| `query_dataset` | Filter, sort, count and group the rows of a dataset, for example config_backups: when a backup was last checked and when the configuration last changed, which devices have no backup. | Needs the inventory data switch, or for prefixes and ip_addresses the addresses switch; backup fields, failure codes and messages and device_data also need the content switch, custom fields the custom field switch, serials, asset tags and addresses the addresses switch. |
| `get_glossary` | Look up a local word or acronym for a group of devices (for example 'core' or 'not-lab') that the administrators defined. | Needs the inventory data switch. |

#### Ask the Net: `catalyst_center`

Offered with: `sources.catalyst_center:read`.

| Tool | What | Needs |
|---|---|---|
| `find_catalyst_center_device` | Look a device up in Cisco Catalyst Center (also called DNAC or DNA Center; the network controller) by hostname, management IP or serial number. | Needs the inventory data switch; lookup by IP or serial and the addresses in the result also need the addresses switch. |
| `get_catalyst_center_device_details` | Facts of one device from Cisco Catalyst Center, the same as the workflow step 'Get Catalyst Center Details': device (serial, role, reachability, uptime), software (type and version), interfaces (status, speed, duplex, VLANs; paged with interface_limit / interface_offset, narrow with interface_name_contains), vlans (VLAN interfaces) and compliance. | Needs the inventory data switch; addresses and serials also need the addresses switch, interface descriptions the content switch. |
| `list_catalyst_center_fabric` | Which devices are part of the SD-Access overlay or underlay, from Cisco Catalyst Center. network=overlay lists devices with a fabric role (border, control plane, edge, wireless controller, extended node), network=underlay also the intermediate nodes of the fabric sites that have no fabric role (every overlay device is in the underlay too). | Needs the inventory data switch; management IPs and serials also need the addresses switch. |
| `list_catalyst_center_sites` | List the sites configured in Cisco Catalyst Center, also called DNAC or DNA Center (the site hierarchy: areas, buildings, floors, as 'Global/EMEA/Berlin'). | Needs the inventory data switch. |
| `list_catalyst_center_devices` | List the devices of Cisco Catalyst Center (DNAC): all managed devices, or with site the devices assigned to one site ('Show me the devices in the DNAC', 'What devices are part of site X?'). | Needs the inventory data switch; management IPs and serials also need the addresses switch. |
| `get_catalyst_center_device_health` | Health of one device from Cisco Catalyst Center: overall health score, CPU and memory with their scores, communication state, HA status, maintenance mode, last boot. | Needs the inventory data switch; lookup by IP or serial also needs the addresses switch. |
| `list_catalyst_center_site_health` | Health of the Catalyst Center sites: average network health, number of devices, health per device role (access, core, distribution, router, switch, AP, WLC) and client health, worst sites first; the controller's aggregate rows (All Sites) come separately as overall. | Needs the inventory data switch. |
| `list_catalyst_center_virtual_networks` | List the SD-Access virtual networks of Cisco Catalyst Center: the layer 3 networks (VRFs such as INFRA_VN, DEFAULT_VN) with the fabric sites each is deployed to (deployed=false: defined but in no fabric site), and their layer 2 VLANs (name, VLAN id, traffic type, fabric site). | Needs the inventory data switch. |
| `list_catalyst_center_border_handoffs` | List the SD-Access border nodes of Cisco Catalyst Center and what each hands off to the outside (legacy) network: layer 3 handoffs to IP transits (interface, virtual network, VLAN, IP pool, local/remote address), layer 3 handoffs to SD-Access transits (internet, multicast) and layer 2 handoffs (interface, internal/external VLAN). | Needs the inventory data switch; neighbour addresses and management IPs also need the addresses switch. |
| `list_catalyst_center_transits` | List the SD-Access transit networks of Cisco Catalyst Center: IP transits (to the legacy or WAN side; routing protocol and AS number) and SD-Access transits that connect fabrics (multicast over transit, control plane devices). | Needs the inventory data switch. |
| `find_catalyst_center_client` | Where is a client connected RIGHT NOW, from Cisco Catalyst Center (the live view of the controller, wired and wireless; also called DNAC). | Needs the inventory and the addresses data switches. |

#### Ask the Net: `aci`

Offered with: `sources.aci:read`.

| Tool | What | Needs |
|---|---|---|
| `find_aci_endpoint` | Where is an IPv4 or MAC address in the Cisco ACI fabric? | Needs the inventory and addresses switches. |
| `list_aci_endpoints` | List the endpoints (servers, VMs, devices) the Cisco ACI fabric has learned in a tenant, an application profile or an EPG: MAC, IPs, EPG, VRF, bridge domain, encap and where each is attached (leaf and port or vPC). | Needs the inventory and addresses switches. |
| `get_aci_endpoint_history` | When did the APIC learn and last change an endpoint? | Needs the inventory and addresses switches; the log text needs the content switch. |
| `list_aci_subnets` | List the gateway subnets of the Cisco ACI fabric with their tenant, VRF, bridge domain (or EPG) and scope. | Needs the inventory and addresses switches. |
| `search_aci_epgs` | Search the application EPGs of the Cisco ACI fabric by name, tenant, application profile, bridge domain, class id (pc_tag) or the contract they provide / consume. | Needs the inventory switch. |
| `get_aci_epg` | One ACI EPG by exact tenant, application profile and name: bridge domain, class id and the contracts it provides and consumes ('tenant/name'). include_deployed_on also lists the leaves that carry it (one read per leaf, so only when asked). | Needs the inventory switch. |
| `search_aci_contracts` | Search the contracts of the Cisco ACI fabric by name, tenant, scope, the EPG that provides or consumes them, or a filter entry that matches a protocol and destination port ('which contracts allow tcp/1433'). | Needs the inventory switch. |
| `get_aci_contract` | One ACI contract by tenant and name: scope, subjects, filters and entries (protocol, ports), and the provider and consumer EPGs ('tenant/app_profile/epg'). | Needs the inventory switch. |
| `find_aci_contracts_between` | Which ACI contracts connect two EPGs? | Needs the inventory switch. |
| `list_aci_l3outs` | List the L3Outs of the Cisco ACI fabric: VRF, routing protocols, border nodes, routed interfaces and the external EPGs with their subnets and contracts. | Needs the inventory switch; router ids, interface addresses and external subnets also need the addresses switch. |
| `check_aci_connectivity` | Can a host (source IPv4) connect to another host (destination IPv4) on tcp or udp port, or icmp, in the Cisco ACI fabric? | Needs the inventory and addresses switches. |
| `find_aci_device` | Look a leaf or spine up in the Cisco ACI fabric (APIC) by name (wildcards * ?), node id, serial number or management IP. | Needs the inventory switch; lookup by serial or IP and those fields also need the addresses switch. |
| `list_aci_devices` | List the leaf and spine switches of the Cisco ACI fabric: node id, name, role, pod, model, software, state. | Needs the inventory switch; serials and addresses also need the addresses switch. |
| `get_aci_device_details` | Facts of one ACI leaf or spine, the same as the workflow step 'Get Details from ACI': device, software (default), hardware, interfaces, neighbors (LLDP/CDP), vlans, health, faults, routes, protocols (BGP, IS-IS, OSPF), endpoints, vpc, epgs (deployed on that leaf) and contracts (the rules the leaf enforces, not the contract objects). | Needs the inventory switch; addresses also need the addresses switch, descriptions the content switch. |

#### Ask the Net: `client_data`

Offered with: `client_data:read`.

| Tool | What | Needs |
|---|---|---|
| `find_client` | Where is a MAC address, IP address or hostname connected? | Needs the inventory and addresses switches. |
| `list_clients` | List collected client observations (MAC, IP, hostname, device, port, VLAN, VRF), filtered by device, port, VLAN, VRF, the start of the IP address (ip_prefix) or parts of the MAC, IP or hostname (plain text matches). | Needs the inventory and addresses switches. |
| `get_client_history` | Earlier observations of one MAC address, IP address or hostname across the retained collections (a device keeps only its last few runs, so this is short). | Needs the inventory and addresses switches. |
| `get_client_data_coverage` | Which devices the client data covers, when each was collected and whether each command worked (ok, not_supported, no_template, skipped). | Needs the inventory switch. |

#### Ask the Net: `dns`

Offered with: operator switch `AI_DNS_LOOKUP_ENABLED`.

| Tool | What | Needs |
|---|---|---|
| `get_dns_lookup` | Ask DNS. | Needs the inventory and addresses data switches. |

#### Ask the Net: `runs`

Offered with: `workflow_runs:read`.

| Tool | What | Needs |
|---|---|---|
| `get_run` | Run overview: status, timings, error category, every step with its status (failed steps show device_failures_by_cause, e.g. 'connect/timeout': 14), and fan-out device groups. | Needs no switch; device names need the inventory switch, error text and run inputs the content switch. |
| `get_step_result` | What one step produced, per outcome and device: status, capabilities, commands with artifact ids, structured failures (phase, kind, attempts, elapsed_ms, hint) and error text. | Needs no switch for statuses and failures; device names and attributes need the inventory switch, error text, commands and parsed values the content switch. |
| `get_artifact` | Text of a stored artifact (command output, config backup) by artifact id from get_step_result; long output is truncated. | Needs the content switch. |
| `list_run_events` | The most recent live events of the run (connection attempts, retries, auth failures), oldest first, optionally for one step. | Needs no switch; device names need the inventory switch, the message text the content switch. |
| `get_run_workflow` | The workflow definition this run belongs to (steps, config, edges), as saved now. | Needs the user's permission to read workflows. |
| `list_runs` | Find workflow runs: newest first, optionally for one workflow and/or one status (e.g. status='failed' for 'what failed last night'). | - |

#### Ask the Net: `walk_topology`

Offered with: result store + with `runs`.

| Tool | What | Needs |
|---|---|---|
| `render_walk_topology` | Draw the network a Discover Network run walked: devices, links and the neighbours it did not visit. | Needs the inventory, addresses and content switches. |

#### Ask the Net: `released_workflows`

Offered with: `workflows:execute` + with `runs`.

| Tool | What | Needs |
|---|---|---|
| `list_released_workflows` | Workflows an administrator-approved person released for you to start, with a short summary. | - |
| `describe_workflow` | What a released workflow does, its inputs (which ones you set and which only the user can) and device limit. | - |
| `propose_workflow_run` | Ask the user to start a released workflow with the inputs and devices you give. | - |
| `get_run_result` | The result the releaser designated for a finished run of a released workflow: the output of one step. | Needs the content switch; device names also need the inventory switch, the crawl record the inventory, addresses and content switches. |

#### Ask the Net: `workflow_schedules`

Offered with: `workflows:execute`.

| Tool | What | Needs |
|---|---|---|
| `list_workflow_schedules` | The scheduled workflows the user may see: workflow, schedule name, cron expression or one-time date (UTC), whether it is enabled, and when it last fired and fires next. | - |

#### Ask the Net: `report_schedules`

Offered with: `reports:read`.

| Tool | What | Needs |
|---|---|---|
| `list_report_schedules` | The scheduled reports: report, schedule name, cron expression or one-time date (UTC), whether it is enabled, when it last fired and fires next, the result of the last execution and the delivery channels (not the recipients). | - |

#### Ask the Net: `reports`

Offered with: `reports:read`.

| Tool | What | Needs |
|---|---|---|
| `list_report_sources` | The places a report can read from: 'nautobot' (the documented network, read live) and 'report_data' (facts that workflows collected from the devices). | - |
| `list_report_datasets` | Datasets of one report source: name, grain (device = one row per device, items = one row per list element) and the fields with their types. | - |
| `preview_report_query` | Try a report query and read its first rows (up to 100). | Needs the report data switch for the report_data source; nautobot rows need the inventory switch, serials, addresses and the interfaces, ip_addresses and prefixes datasets also the addresses switch, their descriptions the content switch. |
| `list_report_templates` | Report templates (layouts) the user's organisation made: id, name, description and the section ids each one reads. | - |
| `propose_report` | Propose a report: a name, sections (each a title, a checked query and a presentation of table, number, bar or line, with an id when a template needs it) and optionally a template id. | - |

#### Ask the Net: `device_names`

Offered with: with `batfish`, `nautobot`.

| Tool | What | Needs |
|---|---|---|
| `get_device_name_matches` | Find one device under both names: the node name Batfish uses (the config hostname, for example 'lab') and the device name Nautobot uses (the full name, for example 'LAB.local.zz'). | Needs the inventory data switch. |

#### Ask the Net: `results`

Offered with: result store.

| Tool | What | Needs |
|---|---|---|
| `query_result` | Filter and project a stored table result by its handle. | - |
| `fetch_slice` | Read the next part of a stored result by handle: rows for a table, characters for a text such as a configuration. | - |
| `diff_results` | Compare two stored table results by handle (for example the routes of two snapshots, or the same device before and after). | - |

#### Ask the Net: `playbooks`

Offered with: a reader the session has.

| Tool | What | Needs |
|---|---|---|
| `list_playbooks` | List the playbooks: reviewed step-by-step recipes for troubleshooting questions (for example 'a destination is not reachable'). | - |
| `get_playbook` | Read one playbook by name and follow its steps in order. | - |
| `render_playbook_flowchart` | Show the user the reviewed flowchart of one playbook as a drawing in a card. | - |

#### Surface `template_editor`

Offered with: the assistant of that page.

| Tool | What | Needs |
|---|---|---|
| `get_template_reference` | Reference for writing templates in this app: which variables exist (device, nautobot, commands, parsed.*, run_input, ...), their paths, and examples. | - |
| `list_templates` | List saved templates (id, name, type, category, description), optionally filtered by a search string. | - |
| `get_template` | Read one saved template (content, variables, commands) by id, as an example. | - |
| `render_template` | Trial-render a template (default: the current editor content) with the user's custom variables plus optional sample_variables you invent. | - |
| `propose_template` | Propose a new full content for the template. | - |

#### Surface `workflow_editor`

Offered with: the assistant of that page.

| Tool | What | Needs |
|---|---|---|
| `get_workflow_reference` | Rules for authoring workflows here: the plan format, outcomes, capability flow, fan-out / fan-in, static attributes, references and secrets. | - |
| `get_workflow_recipes` | Confirmed wiring for recurring requests (devices from an inventory, ask the user for a device, attributes, onboarding a device into Nautobot, collecting data for reports, Batfish and TextFSM pitfalls). | - |
| `list_steps` | List workflow steps (id \| name \| category \| requires -> produces \| overview), optionally filtered by a search string or palette category. | - |
| `get_step_schema` | Full detail of one step: configuration fields (name, type, required, default), outcomes and capabilities. | - |
| `list_references` | List real credentials (id, name, type - never secrets), git repositories, sources or saved inventories available to the user, so references in step config are real. | - |
| `validate_workflow` | Check a complete plan (schema, references, capability flow, attribute paths) without proposing it. | - |
| `propose_workflow` | Propose the COMPLETE new workflow plan (all steps and edges, not a diff). | - |
| `get_glossary` | Look up a word the user used for a workflow step that matches no step id or name in list_steps (a nickname or local term, for example 'Get from GIT'). | - |
| `get_workflow_notes` | The wiki notes (Markdown) of the open workflow: its purpose, assumptions and hints. | Needs no switch; addresses appear as __ADDR_n__ tokens unless the addresses switch is on. |
| `get_wiki_template` | The standard structure of a workflow wiki (Purpose, Assumptions / prerequisites, Gotchas, Example), how to fill each section from the canvas, and a finished example. | - |
| `propose_workflow_notes` | Propose the COMPLETE new wiki notes of the open workflow (not a diff), keeping every token you want to keep. | - |

#### Surface `run_viewer`

Offered with: the assistant of that page.

| Tool | What | Needs |
|---|---|---|
| `get_run` | Run overview: status, timings, error category, every step with its status (failed steps show device_failures_by_cause, e.g. 'connect/timeout': 14), and fan-out device groups. | Needs no switch; device names need the inventory switch, error text and run inputs the content switch. |
| `get_step_result` | What one step produced, per outcome and device: status, capabilities, commands with artifact ids, structured failures (phase, kind, attempts, elapsed_ms, hint) and error text. | Needs no switch for statuses and failures; device names and attributes need the inventory switch, error text, commands and parsed values the content switch. |
| `get_artifact` | Text of a stored artifact (command output, config backup) by artifact id from get_step_result; long output is truncated. | Needs the content switch. |
| `list_run_events` | The most recent live events of the run (connection attempts, retries, auth failures), oldest first, optionally for one step. | Needs no switch; device names need the inventory switch, the message text the content switch. |
| `get_run_workflow` | The workflow definition this run belongs to (steps, config, edges), as saved now. | Needs the user's permission to read workflows. |

#### Surface `inventory`

Offered with: the assistant of that page.

| Tool | What | Needs |
|---|---|---|
| `list_inventories` | Saved inventories available to the user: id, name, type (filter or static), scope and description. | Needs no switch; the free-text description needs the content switch. |
| `resolve_inventory` | Devices of one saved inventory (resolved against Nautobot now): total_count, counts by role / platform / location / status for ALL devices, and up to `limit` devices with the requested fields. | Needs the inventory switch (total_count is always shown); addresses and serials also need the addresses switch, custom fields the custom fields switch. |
| `search_devices` | Find devices by part of their name across Nautobot (not limited to one inventory); withheld_fields says what was left out. | Needs the inventory switch; the primary IP also needs the addresses switch. |
| `get_device_attributes` | Nautobot attributes of one device (by id from another result), optionally only some; withheld_attributes says which were left out and why. | Needs the inventory switch; addresses, custom fields and config context also need their own switches. |
| `get_inventory_reference` | How the inventory builder selects devices: fields, operators per field, value formats, AND/OR/NOT, recipes. | - |
| `list_field_values` | Nautobot's real names for a filter field (location, role, status, tag, device_type, manufacturer, platform, tenant, contact_team). | Needs the inventory switch. |
| `preview_filter` | Run a filter now without proposing it: returns total_count, counts by role/platform/location/status and a few sample devices. | Needs the inventory switch, and the addresses or custom fields switch for a condition on such a field; otherwise the filter is checked but not run. |
| `propose_inventory` | Propose a filter as a new inventory. | Needs no switch; the device count needs the switches preview_filter needs. |
| `get_glossary` | Look up a word or acronym the user used that matches no Nautobot name (for example 'core' or 'DC'). | Needs the inventory switch; an entry whose filter uses an address or custom field also needs that switch. |

#### Surface `reports`

Offered with: the assistant of that page.

| Tool | What | Needs |
|---|---|---|
| `list_datasets` | Datasets available for reports: name, grain (device = one row per device, items = one row per list element) and fields with their types. | - |
| `describe_dataset` | Fields and types of one dataset. | - |
| `preview_report_query` | Try a report query and read its result rows (up to 100). | Needs the report data switch for the report_data source; nautobot rows need the inventory switch, serials, addresses and the interfaces, ip_addresses and prefixes datasets also the addresses switch, their descriptions the content switch. |
| `list_reports` | Saved reports: sections (title, dataset) and their recent snapshots (id, status, time). | - |
| `get_report_results` | The stored results of one report snapshot, section by section; a withheld section shows only its title, status and not_shared. | Needs the switches preview_report_query needs for each section's query: the report data switch, or for a nautobot section the inventory switch (and the addresses and content switches as there). |
| `propose_query` | Check a query against the catalog and show it to the user, who can apply it to the query builder. | Needs no switch. |
| `propose_report_outline` | Propose a new report: a name and ordered sections, each with a title, a query, a presentation (table, number, bar, line) and optional text. | Needs no switch. |
| `propose_section_text` | Propose the complete new text for one section of a saved report (ids from list_reports). | - |

<!-- END GENERATED: tool-catalogue -->
