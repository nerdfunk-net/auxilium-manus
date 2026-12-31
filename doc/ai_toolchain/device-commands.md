# AI tool chain: Device commands, output parsing and neighbours

Confirmed device commands, TextFSM and Genie parsing, neighbour discovery (§24, §45), feature learn, ping and traceroute, walking the network, interface errors and utilization, and devices by IPv4 address.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 24. Connectivity tool: neighbours of a device (Layer 2 and Layer 3)

Status 2026-11-05: **built, see §45** (unit tests only, not run against a device). Design as of 2026-10-30. Goal of this first tool: *return the connectivity of
one device to its neighbours.* A second tool (connectivity between two given devices) is composed from it
(24.9). Markers as in §23: [OPEN-U] owner decides or looks up, [OPEN-C] Claude checks in code.

### 24.1 What "neighbour" means

| Layer | Neighbour is | Evidence on the device | Typical commands (Cisco IOS family) |
|---|---|---|---|
| **L2** | a directly attached device seen by a link-layer discovery protocol | CDP (and LLDP where CDP is absent or disabled) | `show cdp neighbors detail`, `show lldp neighbors detail` |
| **L3, adjacency** | a router that has formed a routing-protocol adjacency | per protocol | OSPF `show ip ospf neighbor`, BGP `show ip bgp summary`, EIGRP `show ip eigrp neighbors`, IS-IS `show isis neighbors` |
| **L3, routing table** | a next-hop address in the routing table | the RIB | `show ip route` (also per VRF, `show ip route summary`, `show ip route <protocol>`) |

Layer 2 answers "what is cabled to this device"; Layer 3 answers "which routers does it exchange routes
with and through which next hops does it reach prefixes". Both are needed: a device can see a CDP
neighbour and still have no OSPF adjacency to it, which is a typical finding.

### 24.2 The user is asked which routing protocol is relevant

Routing tables mix protocols (connected, static, OSPF, BGP, EIGRP, IS-IS, RIP). A fully automatic scan
of all of them is slow, noisy and device-specific, so the flow is:

1. **Find candidates** without guessing: first from the model if a snapshot exists (Batfish
   `ospfProcessConfiguration`, `bgpProcessConfiguration`, both already exposed by `BatfishService`; no device
   contact), otherwise from the device (`show ip protocols`, `show ip route summary`: a *proposal* that
   needs the click, §19 D2).
2. **Ask the user**: "OSPF and BGP are configured on r1. Which should I look at? (default: routing table
   only)". The question is required by the playbook text; the tool takes an explicit `protocol`
   parameter.
3. **Run only what was chosen.** `show ip route` is the default and the safe start; protocol-specific
   adjacency commands follow only for the chosen protocol(s).

### 24.3 Tools

Names follow the rule in `AI_ASSISTANT.md` §3.5.

| Tool | Class | Purpose |
|---|---|---|
| `get_neighbor_sources(device)` | read, metadata | which evidence exists without touching the device: last snapshot of the model (Batfish) and its age, last backup, whether device-side data could be fetched; configured protocols from the model |
| `get_modelled_neighbors(device, layer, protocol)` | read, content (B/C) | neighbours from the **Batfish model** (no SSH): L3 edges and routing-protocol edges from existing allow-listed questions (`edges`, `ospfEdges`, `bgpEdges`), BGP session status, OSPF process data; labelled "modelled, may differ from reality" |
| `get_documented_neighbors(device)` | read, content (B) | neighbours **as documented in Nautobot** (the cabling on each interface: `cable` and `connected_to`, from `get_device` / `list_interfaces`, §44; no separate tool was built); labelled "documented, not necessarily complete or current" (24.11) |
| `propose_neighbor_discovery(device, layer, protocol, vrf)` | proposal | **live** discovery on the device; produces an execution proposal; the user confirms; runs read-only commands from a reviewed catalogue and returns the neighbours (24.5) |
| `get_discovery_result(handle)` | read | page through a large live result (the preview is bounded) |

`layer` is `l2`, `l3` or `both`; `protocol` is an enum: `routing_table` (default), `connected`, `static`,
`ospf`, `bgp`, `eigrp`, `isis`, `rip`, `all_configured`. `vrf` is `default` (the default), a VRF name from the discovered list, or `all` (capped, 24.12). All enums,
no free text (cf. §13: a catalogue of named actions, not command text from the model).

The model-or-live choice is the user's, as for baselines (§23.3): the model reports what exists and its age,
**asks**, then calls either `get_modelled_neighbors` or `propose_neighbor_discovery`.

### 24.4 Code that exists and what is missing (verified by reading)

| Need | Status |
|---|---|
| Run a command with TextFSM | `NetmikoService.send_command(s)` (`use_textfsm`), platform mapping in `services/network/netmiko/platform.py` (supports `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `cisco_asa`, `juniper_junos`, `arista_eos`, `hp_comware`) |
| Ad-hoc path without a run | `NetmikoPreviewService.run_commands` (host validation, credential by id with the acting user) |
| Genie parsing | `workflow_steps/run_command/enrichment.py` works on step types; a service-level equivalent is not there |
| Batfish edges | allow-list in `services/batfish/query_helpers.py` contains `edges`, `ospfEdges`, `bgpEdges`, `bgpSessionCompatibility`, `ipOwners`; `BatfishService` has `bgp_session_status`, `ospf_*`, `bgp_*` |
| Map a neighbour to an inventory device | Nautobot resolvers (`DeviceCommonService.resolve_device_by_name`), `bare_hostname` helper; IP to device through Nautobot IPs or Batfish `ipOwners` |
| Nautobot cabling as a neighbour source | verified: the device attribute query (`services/nautobot/devices/attribute_bag.py`, group `cables`, version-specific: `connected_endpoint` and `cable { id, type, label, status, tags }` before Nautobot 3.2; `cable { ..., interfaces { device } }` from 3.2; the `interfaces` group no longer carries cable data) returns for each interface the far end and `cable`, reachable through `get_device_attributes`. **VRFs are not part of that query** ([OPEN-C] whether VRF data is needed from Nautobot) |
| CDP / LLDP / neighbour parsing | **nothing**: `grep` finds no CDP or LLDP code in the backend |
| Command catalogue per platform | **missing**, must be written (24.5) |
| Whether TextFSM templates exist for the chosen commands | **CDP: confirmed by the product owner** (a ready template for `show cdp neighbors` exists and will be used). Not yet confirmed: the *detail* variant (`show cdp neighbors detail`, which carries the neighbour's IP, platform and software) and the templates for LLDP, routing and the protocol commands per platform ([OPEN-C]; netmiko 4.8.0 brings its template set, which was not inspected here) |

### 24.5 Command catalogue (reviewed, in code, read-only)

One table maps `(platform, layer, protocol)` to a list of read-only commands and the parser. It is code,
reviewed, tested, and the only source of commands for this tool (no model text reaches the device).

| (layer, protocol) | IOS / XE | NX-OS | Junos | EOS | Parser |
|---|---|---|---|---|---|
| l2 | `show cdp neighbors detail`, `show lldp neighbors detail` | `show cdp neighbors detail`, `show lldp neighbors detail` | `show lldp neighbors` | `show lldp neighbors detail` | TextFSM |
| l3 routing_table | `show ip route` (`vrf <name>` when set) | `show ip route` (`vrf <name>`) | `show route` | `show ip route` | TextFSM |
| l3 ospf | `show ip ospf neighbor` | `show ip ospf neighbors` | `show ospf neighbor` | `show ip ospf neighbor` | TextFSM |
| l3 bgp | `show ip bgp summary` | `show ip bgp summary` | `show bgp summary` | `show ip bgp summary` | TextFSM |
| l3 eigrp | `show ip eigrp neighbors` | `show ip eigrp neighbors` | n/a | n/a | TextFSM |
| l3 isis | `show isis neighbors` | `show isis adjacency` | `show isis adjacency` | `show isis neighbors` | TextFSM |
| discovery of protocols | `show ip protocols`, `show ip route summary` | same | `show route summary` | `show ip route summary` | TextFSM |

This table is a starting point from general knowledge of the platforms and **has not been run against
devices**; each row needs verification against real output and the available TextFSM template. Platforms
not in the table return "not supported for this platform" and the playbook falls back to the model. [OPEN-U]
which platforms are in the fleet (to fill the table in priority order).

**CDP summary versus detail.** The confirmed template covers `show cdp neighbors`; that output has device id,
local and remote interface, holdtime, capability and platform but **no neighbour IP**. IP-based inventory
matching and the L3 cross-check need `show cdp neighbors detail`. Plan: run `detail` when its template parses,
fall back to the summary and say that the IP is missing. [OPEN-C] which of the two templates is installed.

Rules: only the catalogued commands; one `vrf` argument validated against `[A-Za-z0-9_.-]{1,32}`; no
pipes, no chaining; per-device read timeout; a hard cap on devices per call (D4) and on rows per result.
The execution runs in the confirmed endpoint (D4), as the confirming user, with the credential resolved
through `CredentialManager` (`acting_user_id`).

### 24.6 Result shape

Bounded envelope (§22.7 style) with a handle for the full list. One record per neighbour:

```json
{ "device": "r1", "source": "live|model", "captured_at": "...", "layer": "l2",
  "neighbors": [
    {"layer": "l2", "protocol": "cdp", "local_interface": "Gi1/0/1",
     "neighbor_name": "sw2", "neighbor_interface": "Gi0/24", "neighbor_ip": "192.0.2.2",
     "platform": "WS-C3850", "capabilities": ["switch","igmp"],
     "inventory": {"matched": true, "device": "sw2", "how": "name"}},
    {"layer": "l3", "protocol": "ospf", "vrf": "default", "neighbor_ip": "192.0.2.1",
     "neighbor_id": "10.0.0.1", "interface": "Gi1/0/3", "state": "FULL", "uptime": "3d02h",
     "inventory": {"matched": true, "device": "r2", "how": "ip"}},
    {"layer": "l3", "protocol": "routing_table", "prefix": "198.51.100.0/24",
     "next_hop": "192.0.2.1", "protocol_code": "O", "interface": "Gi1/0/3", "metric": 20}
  ],
  "summary": {"l2": 5, "l3_adjacencies": 2, "next_hops": 7, "unmatched": 1},
  "truncated": false, "handle": "res_cd34" }
```

Notes:

- **Inventory match.** Every neighbour is matched to an inventory device by name (domain suffix and case
  normalised; CDP device ids often carry a suffix or serial) and by IP; the record says how it matched or
  that it did not. An unmatched neighbour is a finding, not an error.
- **Routing table is aggregated, not dumped.** A full RIB is large: the result groups routes by
  `(protocol, next_hop, interface)` with counts and a few example prefixes, and the full list is behind the
  handle. The default route and the number of routes per protocol are always reported.
- **Per-neighbour sources.** Each record has `seen_by`, a list of the sources that report it (`live`, `model`,
  `nautobot`), and the summary counts the discrepancies (24.11).
- **Source and age are always in the result** (`source`, `captured_at`); a modelled result carries the
  snapshot age, and the model must say so.
- Data class: neighbour names, IPs and interfaces are device-derived (class B/C): opt-in required,
  redaction applies.

### 24.7 Security and limits

Follows §13 and the decisions in §19: SSH only after the user's click (D2), operator switch off by
default (D3), the same rights as the matching preview endpoint, rate limit
`rate_limited("ai_neighbor_discovery", ...)`, bounded devices and rows, audit with ids only.
The catalogue and the VRF validation are the injection defence on the input side; on the output side
CDP/LLDP data comes from neighbouring devices and is **attacker-influenced text** (system names,
descriptions, banners can contain instructions): it is returned as quoted data fields, length-capped, and
never interpolated into prompts or commands. `get_modelled_neighbors` reads the Batfish coordinator only.

### 24.8 Plan

| Step | Work | Needs |
|---|---|---|
| N0 | Decide platforms in the fleet; verify the command table against real output; confirm TextFSM templates exist | owner, a lab device |
| N1 | Parsers: CDP/LLDP detail, `show ip route` (grouping), OSPF/BGP/EIGRP/IS-IS neighbour tables into the record shape (24.6); golden tests from real sample output | N0 |
| N2 | Inventory matching service (name normalisation, IP owner lookup) | Nautobot resolvers |
| N3 | `get_neighbor_sources`, `get_modelled_neighbors` (Batfish, no SSH), result envelope and handles | phase 1 |
| N4 | Command catalogue and `propose_neighbor_discovery` through the confirmed endpoint | D2/D4 infrastructure (phase 3) |
| N5 | Playbook "Is device A connected to B?" (24.9) using these tools | §21 |
| N6 | Optional: protocol discovery step (`show ip protocols`) to make the user question concrete | N4 |

N1, N2 and N3 are testable without devices and without a model.

### 24.9 Next tool and playbook: connectivity between two devices

Not built here; the composition is: (1) `get_neighbor_sources` for A and B; (2) L2: is B in A's neighbour
list (and A in B's)? record both interfaces; (3) L3: ask the user for the protocol, check that A has an
adjacency or a next hop towards B's address (and the reverse), and whether a route to the B prefix exists;
(4) report per layer: connected (with interfaces), connected one way only, not connected, or unknown
(no data); mention source and age. A dedicated `check_connectivity(a, b)` tool is possible later as a thin
composition, but the playbook (§21) is the first step.

### 24.10 Open points

- [OPEN-U] Platforms in the fleet and priority; real sample output per command and platform.
- [OPEN-U] Is LLDP in use alongside CDP? Are there non-Cisco devices to cover first?
- [DECIDED 2026-10-30] VRFs are handled **from the start** (24.12).
- [OPEN-U] Should the routing-table view default to all protocols aggregated, or only to the protocol the
  user chose?
- [DECIDED 2026-10-30] Nautobot is **one source among others, not the single source of truth**; neighbour
  relations may be missing there (24.11). Still [OPEN-U]: which other places hold neighbour information (other
  documentation systems, a CMDB, monitoring)?
- [CHECKED] TextFSM templates per platform and a service-level Genie path: see 24.14.
- [CHECKED] Interface-name canonicalisation: no helper exists, it has to be written (24.14).
- [CHECKED] The Batfish `edges` question takes an `edgeType`; no new service method is needed for the model
  view, but the model has no CDP data (24.14).
- Decision needed later: expose the model result (`get_modelled_neighbors`) before the live path; I
  recommend yes, since it is read-only and needs no SSH.

### 24.11 Several sources, none of them the single source of truth

Neighbour information comes from different places that can disagree. Nautobot is useful but incomplete
(relations may not be entered), so the tool treats every source as *evidence* and reports where they
agree and where they differ.

| Source | Tool | What it says | Strength | Weakness |
|---|---|---|---|---|
| **Live device** | `propose_neighbor_discovery` | what the device sees now (CDP, LLDP, adjacencies, RIB) | current, authoritative for the present | needs SSH and the user's click; the device may be unreachable; CDP/LLDP can be disabled |
| **Batfish model** | `get_modelled_neighbors` | what the configs imply | no SSH, whole network | as old as the snapshot; models intent, not the wire (no CDP) |
| **Nautobot** | `get_documented_neighbors` | documented cabling (`cable`, `connected_to`, §44) | names, roles, intent | often incomplete or stale; absent data means nothing |

Rules for the answer (the model is told in the tool text and the playbook):

1. **Absence in a source is not absence of a link.** Missing in Nautobot is "not documented", not "not
   connected". Report each source separately and label "no data" versus "no neighbour".
2. **Priority for the current state:** live over model over Nautobot. Nautobot is used for names, roles and
   intended topology, not to override what the device reports.
3. **Reconciliation per neighbour pair**, keyed by `(local device, local interface, remote device, remote interface)`
   after name normalisation (hostname case and domain suffix, interface long and short forms). Classes:
   - `confirmed`: live and documented (or live and model) agree,
   - `undocumented`: seen live but not in Nautobot (a documentation gap, not an error),
   - `not_seen_live`: documented or modelled but not seen on the device (a finding: link down, CDP off, wrong
     documentation),
   - `single_source`: only one source reports it,
   - `conflict`: the sources name different remote devices or interfaces for the same local port.
4. The summary reports counts of each class and lists the non-`confirmed` ones first.
5. Further sources can be added later as tools of the same shape (another documentation system, monitoring,
   the last backup's CDP output) without changing the reconciliation rules.

The matching service from N2 (24.8) is extended by this reconciliation; its input is the per-source
neighbour lists, its output the classes above. It is a pure function and testable with fixtures.

### 24.12 VRFs from the start

- **L2 neighbours** are VRF-independent. **L3 records always carry `vrf`.**
- **Discovery of VRFs** is part of the first question to the user (24.2): from the model (Batfish `routes`
  rows carry a VRF column; node properties list VRFs) or from the device (`show vrf` / `show ip vrf` on IOS,
  `show vrf` on NX-OS and EOS, `show route instance` on Junos). The user then chooses `default`, one or more
  VRFs, or `all`.
- **Commands per VRF** (catalogue, 24.5): IOS/XE `show ip route vrf <name>`, `show ip ospf neighbor` (lists all
  VRFs; filter in the parser), `show ip bgp vpnv4 vrf <name> summary` (or `show ip bgp vrf <name> summary` by
  platform), `show ip eigrp vrf <name> neighbors`; NX-OS `show ip route vrf <name>`, `show ip ospf neighbors vrf
  <name>`, `show bgp vrf <name> ipv4 unicast summary`; Junos `show route table <instance>.inet.0`; EOS
  `show ip route vrf <name>`. As elsewhere these are starting points from general knowledge, not verified on
  devices.
- **`all`** runs the command set for each discovered VRF with a cap on the number of VRFs and total rows, and
  says when the cap truncated the result.
- The VRF name is validated (`[A-Za-z0-9_.-]{1,32}`) and must be one of the discovered names (or `default`)
  before it is used in a command.
- Nautobot VRF data is not in the current attribute query; whether it should be used for VRF discovery was
  [CHECKED]: not needed for the first version (24.14).

### 24.13 Effect on the plan (24.8)

- N2 (matching service) grows to include name and interface canonicalisation and the reconciliation classes
  (24.11), tested with fixtures.
- N3 gains `get_documented_neighbors` (built as the cabling fields of `get_device` / `list_interfaces`, §44), read-only and
  without SSH; it can ship with the first increment together with the model tool.
- N1 starts with the confirmed CDP template; the detail variant and the L3 parsers follow as their templates
  are confirmed.
- N4 includes the per-VRF commands.

### 24.14 Findings from the code checks, 2026-10-30

Read by code and by inspecting the packages; no device and no Batfish was run.

**TextFSM templates (ntc-templates)**

- netmiko 4.8.0 declares `ntc-templates>=3.1.0` and `textfsm>=1.1.3` (read from its wheel metadata). The
  project's `requirements.txt` does not pin ntc-templates, so the installed version decides the template set.
  I inspected **ntc-templates 9.3.0** (the current release when I downloaded it): 979 templates. Confirm with
  `pip show ntc-templates` in the project environment ([OPEN-U], one command).
- **IOS-XE has no templates of its own.** netmiko retries `cisco_xe` output with the `cisco_ios` templates
  (comment "Retry the output if cisco_xe and not structured data" in `utilities.py`), so XE is covered by the
  IOS column.
- Availability by platform (template present = yes). *Command matching in ntc-templates is by prefix, so
  `show ip route vrf X` should use the `show ip route` template; this was inferred from the index patterns and
  is [OPEN-U] to confirm with real output.*

| Need | IOS / XE | NX-OS | IOS-XR | Junos | EOS | ASA | Comware |
|---|---|---|---|---|---|---|---|
| CDP summary (`show cdp neighbors`) | yes | yes | no | n/a | n/a | n/a | n/a |
| CDP detail (`show cdp neighbors detail`) | yes | yes | yes | n/a | n/a | n/a | n/a |
| LLDP summary | yes | yes | yes | yes | yes | no | no |
| LLDP detail | yes | yes | yes | no | yes | no | no |
| `show ip route` (RIB; vrf suffix by prefix match) | yes | yes | yes | **no** (only `show route summary`) | yes | yes (`show route`) | no |
| OSPF neighbours | yes | yes | yes | yes | yes | yes | no |
| BGP summary | yes (`show ip bgp [all] summary`) | yes, plus a `vrf` variant | yes (`show ip bgp summary`, vrf-all variant) | yes | yes | yes | no |
| EIGRP neighbours | yes (`show ip eigrp neighbors`) | yes | yes | n/a | n/a | n/a | no |
| IS-IS neighbours | yes | **no** | yes | yes (adjacency) | yes | n/a | no |
| VRF list | yes (`show vrf`, `show ip vrf interfaces`) | yes (`show vrf`) | yes (`show vrf all detail`) | **no** | yes (`show vrf`) | n/a | no |
| Route summary (protocol counts) | yes | no | no | yes | no | no | no |
| `show ip protocols` | **no** | no | no | no | no | no | no |

Consequences for the catalogue (24.5):

- **CDP detail has a template on IOS/XE, NX-OS and XR**, so the preferred command (neighbour IP, platform,
  software) can be parsed; the summary form is the fallback (XR has detail only).
- **Protocol discovery cannot use `show ip protocols`** (no template anywhere). Use `show ip route summary`
  (IOS/XE, Junos `show route summary`), which lists the protocols present in the RIB with counts, or the
  Batfish process configuration (model). NX-OS, XR and EOS have no route-summary template: use the model or
  parse the RIB's protocol column.
- **Per-VRF variants with gaps:** IOS `show ip bgp vpnv4 vrf X summary` and `show ip eigrp vrf X neighbors`
  have **no matching template**; `show ip bgp all summary` and the plain EIGRP command do. NX-OS has a BGP
  `vrf` summary template; XR has vrf-all variants for BGP and OSPF. Where a per-VRF template is missing: parse
  the all-VRF output and filter by the VRF column, run Genie through the shim (below), or report
  "not supported for this platform and VRF".
- **Junos:** no TextFSM template for the full route table or the VRF (routing-instance) list. First version:
  Junos L3 uses the model, adjacency commands (OSPF, BGP, IS-IS) and LLDP; the Junos RIB and instances need
  Genie or a project-owned template.
- **Comware and anything else not in the table:** unsupported in the first version.
- The detail/summary decision from 24.5 stands: try detail, fall back to the summary and say the IP is missing.

**Genie as a service-level fallback.** The step helper `enrich_with_genie` lives in `workflow_steps` (not
importable), but what it uses is on the service side: `resolve_pyats_os` (`services/network/pyats/platform.py`),
`PyATSSourceConfigService(db).resolve_credentials(source_id)` and
`service_factory.get_pyats_app_service().parse_batch(credentials, devices={id: {os, commands: [{command, output}]}})`.
So a tool can send the raw output it already fetched to the pyATS shim and get a Genie parse, **if a pyATS
source is configured**. It stays non-fatal (raw output remains) as in the step. Use it only for the gaps above.

**Interface-name canonicalisation: nothing to reuse.**

- The only interface-name code is `infer_interface_type_from_name` (prefix to Nautobot type) in
  `workflow_steps/common/interface_values.py`; it has prefix tables (`te`, `twe`, `fo`, `hu`, `xe`, ...) but
  no function that maps short to long names and it is a workflow-step module anyway.
- The forms to reconcile: Batfish and configs use the full names (`GigabitEthernet1/0/1`); CDP *summary*
  prints short names with a space (`Gig 1/0/1`, `Ten 1/1/1`, `Fas 0/1`); CDP *detail* and LLDP print the full name;
  NX-OS says `Eth1/1` while configs say `Ethernet1/1`; Nautobot has whatever name was entered.
- Plan: a pure helper in `services/` (for example `services/network/interface_names.py`), a prefix table to a
  canonical long name per platform family (`gi`, `gig` to `GigabitEthernet`; `fa`, `fas` to `FastEthernet`; `te`, `ten`
  to `TenGigabitEthernet`; `twe` to `TwentyFiveGigE`; `fo` to `FortyGigabitEthernet`; `hu` to `HundredGigE`; `eth` to
  `Ethernet` on NX-OS; `po` to `Port-channel`; `lo` to `Loopback`; `vl` to `Vlan`), whitespace and case
  normalisation, tested with a table of real examples. The reconciliation (24.11) compares the canonical form;
  the original string is kept for display. [OPEN-U] real interface names from the fleet to build the table from.

**Batfish `edges`.** The question exists in the Batfish question set (`questions/stable/edges.json`) with
`edgeType` (one of `bgp`, `eigrp`, `ipsec`, `isis`, `layer1`, `layer3`, `ospf`, `user_provided_layer1`,
`vxlan`), `nodes`, `remoteNodes` and `initial`. It is already in the app's ad-hoc allow-list, so
`BatfishService.generic_question` can serve it without a new service method (whether the ad-hoc helper passes
`edgeType` through was not exercised; check at N3). **Important limit for L2:** Batfish does not model CDP/LLDP.
`layer1` edges come from a user-provided Layer 1 topology only, so `get_modelled_neighbors(layer=l2)` returns
nothing unless such a topology was supplied. The model is a source for **L3 adjacencies and protocol edges**
(`layer3`, `ospf`, `bgp`, `eigrp`, `isis`); for L2 the sources are the live device and Nautobot's cabling.

**Nautobot VRFs.** Not needed for the first version: VRFs are discovered from the model (the Batfish `routes`
question has a VRF column) or from the device (`show vrf` on IOS/NX-OS/XR/EOS). The Nautobot attribute query
does not include VRFs and need not be extended now.

**Effect on the plan (24.8, 24.13).**

- N0: confirm the ntc-templates version, the platforms in the fleet and sample output; this decides the
  supported matrix above.
- N1: parsers use the templates in the table; missing ones are marked unsupported or routed to Genie.
- N2: add the interface-name helper and its table-driven tests.
- N3: `get_modelled_neighbors` handles L3 edges only and says clearly that L2 is not modelled.
- Add a "supported platforms and VRF variants" test that checks, for every row of the command catalogue, that
  a template exists in the installed ntc-templates (fails the build when a catalogue entry has no parser).

## 29. Phase 3 start: device commands from Ask the Net (2026-11-01)

Target examples (product owner): **"Get the running config of LAB"** and **"Get the startup config of LAB"**
(`show running-config`, `show startup-config` on the device named LAB). Decisions: allow-listed read-only `show`
commands through one propose tool; the user picks the SSH credential in the confirm card (the model never names
or sees a credential); one device per proposal, at most 5 commands; no auto-run (D2); TextFSM/Genie parsing was added later (§43); the model sees
the output only with the content opt-in. Gates follow §13.2 and D1 to D4.

| Step | What | Status |
|---|---|---|
| 1 | `services/ai_assistant/command_policy.py`: `check_command` / `check_commands`. Only the full word `show` + arguments from a character whitelist, at most one output filter (`include`, `exclude`, `begin`, `section`, `match`, `except`, `find` with a safe pattern; `count`; `no-more`; `display set\|json\|xml`); ASCII and printable only (a newline would otherwise split as a space); 200 characters, 5 commands. The reason never echoes the command. Run at propose time **and** again at execution | done |
| 2 | Operator switch `AI_DEVICE_COMMANDS_ENABLED` (default off; `core/config.py`, docker compose and `.env.example`). The import guard `tests/unit/test_ai_device_guard.py`: only `device_access.py` may import Netmiko, paramiko, `workflow_steps`, the step registry or runner | done |
| 3 | `device_access.py`: `select_device` (exact name, then a single case-insensitive match; ambiguous or substring matches never count; mask removed from `primary_ip4`; `validate_device_host` on the result), `DbDeviceResolver` (as the user: `sources.nautobot:read`, every configured Nautobot source), `DbDeviceCommandRunner`. `core/safe_hosts.py` gained `validate_device_host` (the sanity rules without the arbitrary-host switch) and `NetmikoPreviewService.run_commands` a `host_from_inventory` flag, so an inventory host works in production without `ALLOW_NETMIKO_ARBITRARY_HOSTS` while loopback, link-local and metadata hosts stay refused | done |
| 4 | `tools/device_tools.py` `propose_device_command(device, commands)`; `device_token.py` (HMAC over user, source, device, commands, expiry; 10 minutes; constant-time compare; user-bound). Offered by `build_general_session(device_resolver=...)`, which the router passes only if the switch is on, the user has `netmiko:execute` **and** the content opt-in holds (content is switched off when the exact secrets cannot be loaded). The prompt (`DEVICE_COMMANDS_PROMPT`) uses your two examples. Pinned: without a resolver the surface has no `propose` tool; with one, exactly `propose_device_command` | done |
| 5 | `device_exec_service.py` and `POST /ai/exec/device-command` in `routers/ai_assistant/exec_routes.py` (see `AI_ASSISTANT.md` §23). Failures map to `invalid_confirmation` 400, `command_not_allowed` 400, `device_not_found` 404, `device_ambiguous` / `device_no_address` / `device_changed` 409, `device_access_denied` 403, `secrets_unavailable` 503; anything else is a generic 500 with an error id. `StoredProposal` accepts the kind `device_command` for saved conversations | done |
| 6 | Frontend: `DeviceCommandProposalCard` (device and host, the exact commands as plain text, an SSH-login dropdown of the user's own `ssh` credentials, Run / Reject, expiry checked on render and again at the click, the redacted output afterwards), `useDeviceCommandMutation`, `parseDeviceCommand` + `completeDeviceCommand` in `useAssistantChat`, and the panel's follow-up turn (handle only, validated against `res_[0-9a-f]{12}`) | done |
| 7 | Live check in the lab (below) | config path checked by the product owner 2026-11-01 (§30); the card/Run click path to be confirmed |

**Review fixes (review of 2026-11-01).** All seven findings checked against the code and fixed.
(1, High) The follow-up turn was silently dropped when the user started another question while the
command ran (`send` ignores a message during a stream): the card's Run is now disabled while the assistant
is answering (`busy`), and a follow-up that finishes during a stream is held and sent when the stream ends
(dropped if the conversation is cleared). (2) The signed token now includes the address shown on the card;
confirm refuses with `device_changed` if the inventory moved the device since. (3) A device type chosen in the
confirm body is ignored when the inventory already maps a driver; it only applies when the card asked. (4)
Config dumps (`show running-config`, `show startup-config`, `show configuration`, `show tech-support`) use the
120 s config read timeout; the whole run has a 300 s wall-clock cap (reported as a failed run, nothing stored);
one user may have 2 runs open at once (429 `too_many_runs`; counted per process, the per-minute rate limit is
the cross-process bound). (5) `general_prompt(device_commands=True)` replaces the "cannot run commands on
devices" sentence with one that matches the tool. (6) Confirm now checks the content opt-in again (403
`content_sharing_off`): turning sharing off during the 10-minute token window stops the SSH session and the
storing, not only the offer. (7) Output is redacted first and cut second (up to 2,000,000 characters are
redacted, then the shown size of 500,000 is cut on a line boundary), so a secret straddling the cut is gone;
errors are redacted from a 5,000-character prefix and then cut to 500.

**Device type (found in the first lab run, 2026-11-01).** LAB's Nautobot platform / network driver named no Netmiko driver, so the first click failed with `UnsupportedPlatformError` (a generic 500). Fixed: the runner turns it into `DeviceUnsupportedPlatformError` (409 `device_platform_unsupported`); the proposal carries `driver_known` (via `driver_known(device)`, the same resolver Netmiko uses), the inventory's platform and `driver_choices` (the closed list `DEVICE_DRIVERS`, equal to the app's platform map values, pinned by a test); when the driver is unknown the card shows a "Device type" dropdown and Run stays disabled until one is chosen; the choice travels as the optional `network_driver` in the confirm body (validated against the same list in the request model and again in the executor) and replaces the inventory value for that run only, like a driver override on a workflow step. The model cannot set it. To avoid the question, set the device's platform in Nautobot to one of the known names (for example `cisco_ios`, `cisco_xe`, `arista_eos`, `juniper_junos`).

**Try it (lab).** Set `AI_DEVICE_COMMANDS_ENABLED=true` in `backend/.env` (and `AI_ALLOWED_DATA` must contain `content`), restart the backend, make sure your user has `netmiko:execute`, has the "run and device content" sharing switch on in Settings, and has an `ssh` credential. In Ask the Net: "Get the running config of LAB". Expect a card for LAB with `$ show running-config`, a login dropdown and Run. After Run: the redacted config in the card, then the assistant reads the stored result and answers. Also try "Get the startup config of LAB", a device that does not exist, and Reject.

**Not verified.** Nothing ran against a real device or a real model. Unknown until the lab run: the Nautobot `primary_ip4` / `platform_network_driver` values for LAB, whether the network driver of LAB is accepted by Netmiko, and whether `show startup-config` output survives the redaction cap on a very large config (cut at 500,000 characters with a marker). The follow-up turn is a plain user message, so the saved conversation contains "I ran ... stored as res_..."; the stored handle expires after 4 hours.

**Update 2026-11-17:** `device` may also be an IPv4 address of an inventory device, in every device tool (§55); parsed interface rows can be condensed on the server (§54).

Known facts: `NetmikoPreviewService.run_commands` takes `host` and `credential_id` from the caller and runs any
command (no allow-list); `get_configs` returns a parsed model, not the raw text, so the raw running config needs
`run_commands`. The chat is stateless and proposals are client-side cards.


## 43. Parsing device output: TextFSM and Genie (2026-11-03)

"Run `show version` on LAB.local.zz and parse it with TextFSM" (or Genie). Two additions to §29, both built 2026-11-03
and **not run live** (unit tests only; see "Open").

**Custom templates** (2026-12-07): with a `templates` git repository, TextFSM here uses the user's own templates first
(`doc/WORKFLOW-STEPS.md` "Custom TextFSM templates"; loaded in `services/ai_assistant/parse_service.py`, so the parser itself still reads no database).
An unusable repository gives the model a fixed error text, never a file name of the repository.

* **Parser on the proposal.** `propose_device_command` takes `parser: none | textfsm | genie` (default `none`). The
  parser is shown on the card and **signed in the token** (`device_token`, field `p`, closed set `TOKEN_PARSERS`; a
  token without it means `none`). The confirm body cannot choose it (`extra="forbid"`, pinned by a test). `genie` is
  refused at proposal time (tool error pointing at `textfsm`) unless the session has a Genie parser.
* **After the run** (`device_exec_service`). Each command's output is redacted on its own and the stored text is
  the `$ command` blocks joined by a blank line, cut to 500,000 characters (`_shape_blocks`). The offsets of every
  command's output in that final text are recorded at capture time, and the raw handle carries them in `meta`
  (`commands`, `spans`, `parser` = the parser the user confirmed, `network_driver`, `platform`; `StoredResult.meta`
  is optional and ignored if damaged). `partial` is set on the raw handle when the text was cut. Parsing then slices
  the text **at those offsets** (`output_parser.valid_spans` / `slice_outputs`, malformed spans parse nothing), so a
  line in a device's output that looks like the next command's marker is only text inside that output; it never
  moves a boundary. This runs only when the run succeeded and produced output, on the **redacted** text; the rows are
  stored behind a second handle (`kind="parsed_output"`, content class) with the same `partial` flag. Genie gets the
  redacted text only, never the raw read, because the shim is an external process. The response gains `parser`,
  `parsed_handle`, `parsed_text` (indented JSON, cut at 100,000 characters, for the card) and `parse_errors`
  (`[{command, error}]`). **A parse problem never fails the run**: the Genie client factory, the call, a malformed
  answer, a timeout and anything unexpected all end as a fixed-text error on each command
  (`parse_service.parse_stored_text`, `output_parser.parse_outputs`).
* **TextFSM** is `ntc_templates` (the template set Netmiko uses), run **in a killable child process**
  (`core/textfsm_isolated.py` + `textfsm_worker.py`, the shape of `regex_isolated`: `python -I`, empty environment,
  CPU and memory limits, 8 s per command by `SIGALRM`, 30 s for the job, killed on timeout, 2 jobs at once). TextFSM
  matches with `re`, which holds the GIL, so an in-process thread could stall the API and could not be stopped. The
  device type is the inventory's (or the one picked on the card); `cisco_xe` is retried with the `cisco_ios`
  templates, as Netmiko does (`ntc_templates` has none for `cisco_xe`, but IOS-XE devices are stored under that name).
  No template, a template that matches no row, an unknown device type, a timeout and a stopped child are errors on
  that command with fixed texts, never device text. `hp_comware` has templates only for `display ...` commands, which
  the command policy never allows, so TextFSM finds nothing there. **Genie** goes through
  `genie_parser.DbGenieParser`: the Genie `os` comes from `resolve_pyats_os` (an unknown platform is an error, never a
  guess), and the call is `PyATSShimService.parse_batch` with a 60 s timeout on the **one** configured pyATS source.
  It needs `sources.pyats:read`, checked on every call (the seeded `viewer` role has none). The shim's reply is
  validated (a body that is not the documented shape, or not JSON, is "unavailable"), and the shim's per-command
  `error` text, which is `str(exception)` and can quote CLI output, is **not passed on**: it becomes "Genie could not
  parse this output". The shim runs each `device.parse` in a worker thread and abandons it after 30 s
  (`PARSE_COMMAND_TIMEOUT_SECONDS`), so one slow parse no longer blocks its event loop. With no source or several,
  Genie is not offered (`has_pyats_source`; the router passes `genie_parser` only then) and the message says so.
* **Stored rows are flat.** A TextFSM row is one row with the command in `_command`; a Genie result is one row
  `{_command, parsed}` per command; a command that did not parse is `{_command, _error}` (`output_parser.to_rows`).
  So `query_result` and `fetch_slice` filter and page them like any table.
* **`parse_command_output(handle, parser, command?, network_driver?)`** (`tools/output_parse_tools.py`). A pure read
  of an output the user already ran: it cannot reach a device. It reads the handle as the calling user, checks the
  content opt-in on every call (`not_shared` otherwise, nothing parsed), accepts only `device_command` handles that
  carry `meta.commands` and `meta.spans` (older ones: "run it again"), parses with the stored device type (the argument is used only
  when none was stored), and returns the standard envelope (20 rows, `handle`, `parser`, `errors`; a note that the
  rows may be incomplete when the stored output was cut). **Genie only for an output the user approved for it:** the
  tool refuses `genie` unless `meta.parser == "genie"` (the proposal the user confirmed named Genie and the card
  warned that the output goes to the pyATS service); otherwise the model must propose the command again with
  `parser: genie`. TextFSM needs no such approval, it never leaves the process tree. Offered with the
  device tool (resolver and result store present). Playbooks may name it (`known_general_tool_names`).
* **Frontend.** The card shows "Parse the output with TextFSM/Genie" (with a note that Genie sends the redacted
  output to the pyATS service), then the parsed rows **as a table per command** (2026-11-05, see below), the raw
  output and the parsed JSON (both collapsed once a table exists) and the commands that did not parse. The follow-up
  message names the parsed handle only if it matches `res_[0-9a-f]{12}`, and says when the output was cut so the
  parsed rows may be incomplete.
* **Table view** (2026-11-05, frontend only, no server change). The card reads the `parsed_text` it already receives
  (`utils/parsed-tables.ts`, `components/parsed-output-tables.tsx`): a command whose parsed data is a list of flat rows
  becomes a table. Known neighbour columns come first (local interface, neighbour, neighbour interface, management IP,
  platform, capabilities), the others follow in template order, columns empty in every row are hidden, headers are
  readable ("Management IP"). At most 200 rows are drawn (`MAX_TABLE_ROWS`) with a note; the download still has all of
  them. Cells are plain text (device text is never markup). Genie's nested data, a command that did not parse and a
  `parsed_text` that was cut at 100,000 characters (no longer valid JSON) get no table and keep the old view (raw
  output, JSON collapsed). Not looked at in a browser yet.
* **Download.** `GET /ai/results/{handle}/rows` (`ai_assistant:use`, rate limit `ai-result-rows` 30/min) returns
  `{parser, rows}`: the **full** rows behind a `parsed_handle` (the card text is cut at 100,000 characters). Only the
  caller's own `parsed_output` handles resolve; a raw output, another user's handle, a malformed or an expired one are
  the same 404, and the content opt-in is checked on every call (403 `content_sharing_off`; 503 when the store is
  down). The card has "Download JSON" and "Download CSV"; the files are built in the browser from those rows
  (`utils/parsed-rows-export.ts`: CSV with RFC 4180 quoting, nested values as JSON, cells that start with `= + - @`
  and are not numbers get a leading `'` against formula injection). The data is still only kept 4 hours: the
  download is how to keep it. Nothing is saved on the server.
* **Open.** Not run live: TextFSM against a real `show version` from LAB, and Genie through a real shim. Whether the
  Netmiko `device_type` of every platform has `ntc_templates` entries (`cisco_xe` and `hp_comware` not checked). The
  parse tool does not take pasted text on purpose (only a stored, redacted device output).
* **Review fixes** (review of 2026-11-03), all six checked against the code. (1, High) TextFSM runs in
  a killable child process and Genie has a client timeout and a thread-and-abandon limit in the shim. (2, High)
  `cisco_xe` is parsed with the `cisco_ios` templates. (3) `partial` is set on the raw and the parsed handle when the
  output was cut, the parse tool adds a note, and the follow-up message says so. The rows themselves are never cut,
  only the card text, so `partial` is not set for that. (4) Boundaries come from offsets recorded at capture time,
  not from markers found in the text. (5) Every Genie failure ends as a fixed-text error and cannot fail the run; the
  shim's own error text is not passed on. (6) `parse_command_output` refuses Genie unless the confirmed proposal named
  Genie. Not run live; the new child process is covered by tests that start it, kill it and check its environment.

## 45. Neighbour discovery tools (2026-11-05)

Built from §24 (design), 2026-11-05, **not run against a device, a Batfish coordinator or a live Nautobot** (unit tests
only; the TextFSM paths run the real `ntc_templates` over hand-written sample output).

**Why a tool and a playbook.** The model could already ask for `show cdp neighbors detail` through
`propose_device_command`, but it would have to know the syntax per platform and VRF, which commands have a TextFSM
template, and it would get unnormalised rows. So the commands come from a reviewed catalogue and the model only
chooses closed values. The layer 3 question ("which protocol?") is a conversation, so it lives in the playbook
`neighbors-of-a-device` (`knowledge/playbooks/`) and in `NEIGHBOR_PROMPT`.

**Tools** (`tools/neighbor_tools.py`):

| Tool | Class | What it does |
|---|---|---|
| `propose_neighbor_discovery(device, layer, protocol, vrf)` | proposal | `layer` `l2`/`l3`/`both`; `protocol` `routing_table`/`ospf`/`bgp`/`eigrp`/`isis`/`discover`; `vrf` `default` or a name (`[A-Za-z0-9_.-]{1,32}`). Picks the commands from `neighbors/catalogue.py`, checks them with `command_policy.check_commands` again, and builds the **same signed `device_command` card** as §29 (`device_tools.make_device_proposal`). No new token, endpoint or frontend code. Parser `textfsm`, or `none` for `discover` |
| `get_discovery_result(handle, compare_with_nautobot?)` | read, content | Takes the handle of the run (the parsed handle is followed back to the raw one since 2026-12-02; `tools/device_output.py`). Slices the stored output at the recorded offsets, parses it with TextFSM (`parse_stored_text`, no new handle), classifies each command back through the catalogue (a command that is not in it is never read as a neighbour), normalises rows into records (`neighbors/records.py`), matches L2 neighbours to the inventory (`DeviceResolver`, at most 25 neighbours: by name, host part, then management address, §55 "Device identity") and, with `compare_with_nautobot`, reconciles the live L2 neighbours with Nautobot's cabling for **the device the output came from** (its name is stored with the output, the model cannot name another; all cabled interfaces are read in pages of 200, up to 1000; addresses switch required). Result via `publish_table` (20-row preview, handle for the rest) |
| `get_modelled_neighbors(network, device, edge_type)` | read, addresses | Batfish `edges` question (new reader kind `edges`, a generic question with `edgeType`). L3 only; says that Batfish has no CDP/LLDP |
| `get_neighbor_sources(device?)` | read, inventory | which evidence exists and what the device's platform supports |

**Catalogue** (`neighbors/catalogue.py`): IOS / IOS-XE, NX-OS, IOS-XR, EOS, Junos; the family comes from the inventory's
Netmiko type (`device_access.netmiko_device_type`). A test fails when an entry breaks the command policy or has no
template in the installed ntc-templates (9.3.0). Protocol discovery (`discover`) runs `show ip protocols` (IOS only),
`show ip route summary` / `show route summary`, `show vrf` and similar **unparsed**: they have no template (§24.14, and
on XR `show route summary` would match the `show route` template by prefix), the model reads the text and asks the
user. Not supported, with a fixed message: other platforms, the Junos RIB, IS-IS on NX-OS, EIGRP on EOS/Junos, and
per-VRF forms where no template exists (IOS OSPF/BGP/EIGRP/IS-IS, XR BGP, EOS OSPF).

**Records** (`neighbors/records.py`): L2 `{local_interface, neighbor_name, neighbor_interface, neighbor_ip, platform,
capabilities}`; L3 adjacencies `{protocol, vrf, neighbor_ip, neighbor_id, interface, state, uptime}` (BGP also
`remote_as`, `prefixes_received`); the routing table is **aggregated** by `(route protocol, next hop, interface)` with
counts and three example prefixes, and the summary always carries the number of routes per protocol and the default
route. Connected and local routes are counted, not listed. Text from neighbouring devices is stripped of control
characters and cut to 100 characters (it is attacker-influenced); the model is told to treat it as data.

**Reconciliation** (`neighbors/matching.py`): keyed by the canonical local interface (`services/network/interface_names.py`);
classes `confirmed`, `conflict`, `undocumented`, `not_seen_live`, with counts. Absence in a source is "no data".

**Deviations from §24 (decided while building):**

* No `vrf=all` and no check that a VRF name was discovered before use: the name is validated by pattern and by the
  command policy, the device rejects an unknown VRF. Discovery lists the names.
* No Genie fallback; a gap is "not supported" (§24.14 allowed either).
* `get_documented_neighbors` is not a tool (as §44 already said); the comparison is `compare_with_nautobot` on
  `get_discovery_result`. The Batfish model is not part of the reconciliation, it is its own tool.
* IP-based inventory matching is not done (name only). `how` is `name` or `short_name`.
* No separate rate limit bucket: the proposal opens no session; the confirm endpoint (`/ai/exec/device-command`) keeps
  its per-minute limit and the two-runs-at-once cap.
* If the inventory names no supported platform, the tool refuses; it does not ask for a device type on the card
  because the commands are signed before the card (use `propose_device_command`).

**Review fixes (review of 2026-11-05).** All seven findings were reproduced and fixed, each pinned by a
test that fails without the fix.

* (High) NX-OS routing tables: `route_protocol` knew only IOS letter codes. NX-OS names the source with a word
  (`static`, `direct`, `local`, `ospf-1`, `bgp-65001`), so everything became `other` and the device's own connected
  addresses were reported as neighbours. A token of three letters or more is now read as a word (case-insensitive,
  process id ignored), a shorter one as a whole IOS code (`am` is no longer read as `a`).
* (Medium) Inventory lookup: `Lookup` has four outcomes (`match`, `none`, `ambiguous`, `unknown`). Ambiguous and
  not-permitted lookups are `matched: null` with a note, never a match; a device without an address is found with
  `resolve_without_address`. The summary counts `inventory_unclear`.
* (Medium) CDP and LLDP for one port are both kept: the port is `confirmed` when either agrees with the
  documentation, `live_sources_differ` says when they name different devices, and the live label lists both.
* (Medium) VRF rows: a VRF command already limits its output, so an empty `vrf` value fits any VRF; a row that names a
  VRF fits only that VRF (case-insensitive). If a command returned rows and none was usable, the result has an entry
  in `errors` instead of an empty list.
* (Medium) Comparison with Nautobot: the output is stored with `device_name` (`device_exec_service`), the model passes
  only `compare_with_nautobot` (was `documented_device`), and an output stored without a device name is not compared.
  All cabled interfaces are read (200 per page, up to 1000). If the documentation is still incomplete, `complete` is
  false, ports not found are `not_compared` and `not_seen_live` is not worked out.
* (Low) A match on the host part of a name only (`sw2.example.com` -> inventory `sw2`) has `how: short_name` and a
  note. MAC-style chassis ids are no longer cut at their dots.
* (Low) Table view: a cut `parsedText` (the server's `…[cut:` notice) now says so in the card, and a table built from
  cut CLI output carries its own "may be incomplete" notice.

**Help page.** The Ask the Net help window (`frontend/src/components/features/ask-the-net/constants/help-content.ts`) has a
new section "Neighbours (layer 2 and layer 3)" with the four tools, their requirements and example questions, and the
device-commands section now mentions parsing (shown as a table) and `parse_command_output`. Keep that file in step with
the tool list when a tool is added.

**Walking the whole network.** The tools above read one device per click. A crawl that follows CDP from a seed across
every reachable device is the workflow step `discover-network` (`doc/WORKFLOW-STEPS.md` "Discovering the network"): it
runs in the worker, bounded by user-entered CIDR prefixes, and can be released for Ask the Net like any workflow (§16).
The playbook around that released workflow is `walk-the-network` (§52).

**Review notes for the human reviewer.** `device_tools.py` was refactored (the proposal builder is now
`make_device_proposal`, behaviour unchanged, its tests pass). Existing tests that pin the tool set were updated on
purpose (`test_ai_general_surface`, `test_ai_hardening` comment, `test_ai_playbook_tools`): the proposal tools are now
`propose_device_command` and `propose_neighbor_discovery`. `batfish_tools` gained the query kind `edges` and two public
aliases (`run_target_query`, `answer_context`).

**VRF support (state 2026-11-05; read from `neighbors/catalogue.py`).** Layer 3 depends on the VRF, and the feature
supports it **in part**:

* `propose_neighbor_discovery` takes `vrf`: `default` or a name (`[A-Za-z0-9_.-]{1,32}`). The name is substituted only
  into the catalogue's command templates (for example `show ip route vrf BLUE`) and the result passes the command
  policy again. Layer 2 ignores the VRF (CDP/LLDP do not depend on it).
* Every layer 3 record carries `vrf`; rows that name another VRF are dropped (an empty `vrf` value fits the VRF of the
  command, a row that names a VRF fits only that one, names compare case-insensitively). Routing-table summaries
  (routes per protocol, default route) are kept per VRF.
* VRF names are found with `protocol='discover'` (raw text): `show vrf` (IOS, NX-OS, EOS), `show vrf all detail` (XR),
  `show route instance` (Junos). The playbook has the model ask the user which VRF to look at.
* A non-default VRF is catalogued only where a command form with a template exists. Anything else is refused with a fixed
  message ("... not supported for a VRF on this platform"); nothing is proposed.

| Platform | Routing table | OSPF | BGP | EIGRP | IS-IS |
|---|---|---|---|---|---|
| IOS / IOS-XE | yes (`show ip route vrf X`) | no | no | no | no |
| NX-OS | yes | yes (`show ip ospf neighbors vrf X`) | yes (`show ip bgp summary vrf X`) | no | n/a |
| IOS-XR | yes (`show route vrf X`) | yes (`show ospf vrf X neighbor`) | no | no | no |
| EOS | yes | no | yes (`show ip bgp summary vrf X`) | n/a | no |
| Junos | no (no RIB template) | no | no | n/a | no |

A "no" means "not catalogued", not "the device cannot do it". §24.14 verified a missing per-VRF template only for IOS BGP
(`show ip bgp vpnv4 vrf X summary`) and IOS EIGRP (`show ip eigrp vrf X neighbors`); for the other "no" cells nobody has
checked yet whether a command form with a template exists, which is the first step of the improvements below.

**Possible improvements (VRF), not built:**

* **More per-VRF combinations.** IOS OSPF/BGP/EIGRP/IS-IS, XR BGP, EOS OSPF, and the Junos RIB and routing instances are
  the gaps. Candidates are the per-VRF command forms (for example IOS `show ip ospf vrf X neighbor`,
  `show ip bgp vpnv4 vrf X summary`, `show ip eigrp vrf X neighbors`), added as `vrf_command` in the catalogue **after**
  each form is run on a device and shown to parse, or the Genie fallback (`genie_parser.DbGenieParser`, §43) where no
  template exists. The catalogue test (every parsed command needs an installed template) must keep passing.
* **`vrf=all`.** One request that runs the command set for every discovered VRF, capped in the number of VRFs and rows,
  with a note when the cap cut the result (§24.12 had this; it was not built). Needs the VRF list from the device first.
* **Check the VRF name against the discovered names** before it is used in a command (§24.12). Today only the pattern and
  the command policy apply and the device rejects an unknown name. IOS names are case-sensitive, so a wrong case fails on
  the device and the model sees an error text.
* **VRF discovery in one step.** `discover` returns raw text that the model reads; a parsed VRF list (`show vrf`,
  `show vrf detail`) would let the tool offer the names directly and make the check above possible. IOS-XR, NX-OS and
  EOS have `show vrf` templates; Junos has none.
* **VRFs from the model or from Nautobot** as an alternative to the device (Batfish `routes` has a VRF column, node
  properties list VRFs; the Nautobot attribute query has no VRF data and §24.14 decided not to extend it for now).
* **`get_modelled_neighbors` per VRF.** The Batfish `edges` question is not filtered by VRF today.

**Open (not verified):**

* VRF: every per-VRF command form in the catalogue is from general knowledge of the platforms and has not been run on a
  device. In particular that `show ip route vrf X` is parsed by the `show ip route` template through the prefix match of the
  ntc-templates index (the VRF test uses hand-written IOS and NX-OS output), the XR forms `show route vrf X` and
  `show ospf vrf X neighbor`, the EOS form `show ip bgp summary vrf X`, and whether the `vrf` column of each template is
  filled for those commands.
* Everything else against real devices: sample output per platform and the column names of the NX-OS / XR / EOS / Junos
  templates (only the IOS and the NX-OS routing-table ones were run, on hand-written output).
* Batfish `edges`: whether `Interface` / `Remote_Interface` come back as `node[interface]` text or a mapping
  (both are read), and that `edgeType` is accepted through the generic question.
* A neighbour whose CDP name differs from its inventory name (suffixes, serials, fqdn vs short) is matched by the full name,
  then the host part, then (since 2026-12-02, §55 "Device identity") by the management address CDP reports; not run against a
  real Nautobot.
* `list_interfaces(cabled_only=True)`: read in pages of 200 (the library maximum `MAX_LIMIT`, checked in code) up to 1000
  interfaces; the paging (`offset`, `has_more`) against a real Nautobot was not run.
* The live path through the card (one click for L2; the result shows as a table, §43 "Table view") and the model's use of the playbook.

## 49. Feature learn: "learn OSPF of X" (2026-11-08)

Built 2026-11-08. **Checked live** later on the lab pair (two IOS routers, iBGP, AS 65000): the learn card, Genie parsing, the merged
neighbour table (`get_bgp_learn_result`) and `compare_bgp_learns` with and without `detail`; what is still open is in `doc/OPEN_AI_TODOS.md`
("Feature learn"). The command list was read from a real
`pyats learn ospf --testbed-file ... -v` run (IOS-XE 17.15 IOL, `os: ios`, default VRF).

**BGP neighbour detail** (2026-11-08, unit-tested only): `propose_bgp_neighbor_detail(device, neighbor)` in the same file signs
`show bgp all neighbors <n> policy` plus `advertised-routes | include Total number of prefixes` and `received-routes ...` for
one IPv4/IPv6 address (canonicalised by `catalogue.parse_neighbor_address`); with `vrf` it signs the `show bgp ipv4 unicast vrf
<v> neighbors <n> ...` forms. The totals are read by `genie_parser.filtered_total`, not sent to Genie.

**BGP neighbour table** (2026-11-08, unit-tested only): `get_bgp_learn_result(handle)` (`tools/bgp_learn_tools.py`, merge in
`learn/bgp_records.py`) turns the raw handle of a Genie-confirmed BGP learn into one record per neighbour and address
family; shapes taken from the Genie schemas, not yet from a real handle.

**Two readings** (2026-11-08, unit-tested; the shim replay run in the container): `compare_bgp_learns(before, after, detail=False)`
(`tools/bgp_learn_tools.py`, pure compare in `learn/bgp_compare.py`) compares the merged records of two raw handles of one
device and scope: neighbours added/removed and one row per changed field (counters, uptimes and the age of the last reset
are never compared; `times_dropped` and `reset_reason` show a flap). A reading is the stored raw output of a confirmed
learn, so it lives as long as the result store keeps it (4 h); a longer baseline is the Compare Snapshot step. With `detail`
both outputs are replayed through Genie's Ops class (`POST /v1/learn-replay`, `PYATS_INTEGRATION.md`) and the two learned
models diffed through `/v1/diff`, ignoring `bgp_compare.MODEL_NOISE_KEYS` (Genie's own BGP `_exclude` minus the keys that
carry findings); if the replay fails the answer says `model_diff.available: false` and keeps the record comparison.

**VRF** (2026-11-08, unit-tested only): `propose_feature_learn(..., vrf=)` reads `show bgp vrf <v> all summary`, `show bgp ipv4 unicast vrf <v> neighbors` and `... detail` for a
BGP learn (name `[A-Za-z0-9_.-]{1,32}`, substituted into the catalogue only); OSPF and other platforms refuse a VRF.

**Why a catalogue and not pyATS.** `learn` is a fixed group of show commands whose parsed output Genie merges into one
model. Ask the Net already runs reviewed commands and parses them per command (§43), so the group is a catalogue
entry and the model reads the per-command parsed data. The merged Ops model itself is not produced (option A of the
design discussion; running the real Ops class in the shim on replayed output would be a spike, untested).

**Tool** (`tools/learn_tools.py`): `propose_feature_learn(device, feature)`, `feature` = `ospf` or `bgp`. A proposal on the §29
path (same signed `device_command` card, same confirm endpoint). Parser is `genie` when Genie is offered to the user,
else `none` (the model then reads raw text and says so). Catalogue: `learn/catalogue.py`, family `ios` (IOS / IOS-XE)
only; other platforms and features are refused with a fixed message.

**Commands (13)**: `show ip ospf`, `show ip protocols`, `show ip ospf mpls ldp interface`, `show ip ospf mpls traffic-eng
link`, `show ip ospf database router|network|external|summary|opaque-area`, `show ip ospf virtual-links`, `show ip ospf
interface`, `show ip ospf neighbor detail`, `show ip ospf sham-links`. Left out on purpose of what Genie runs:
`show running-config | section router ospf <pid>` (needs the process id from earlier output; `show ip ospf` has it) and the
per-interface `show ip ospf interface <name>` (repeats the full command).

**Command limit.** A free-form proposal keeps `MAX_COMMANDS = 5`. A catalogue plan may carry up to
`MAX_SIGNED_COMMANDS = 16`: `check_commands(..., limit=)` in the tool and in `DeviceExecService._execute`. Every command still
passes `check_command` alone; the signed token is what the confirm step trusts.

**BGP (7 commands, added 2026-11-08, read from the installed Genie source, not from a run; the lab had no BGP then, it has an iBGP pair since):**
`show bgp all summary`, `show bgp all detail`, `show bgp all cluster-ids`, `show bgp all neighbors`, `show ip bgp all dampening
parameters`, `show ip bgp template peer-policy`, `show ip bgp template peer-session`. Genie also runs per neighbour / address
family / VRF: `show bgp all neighbors <n> policy`, `... advertised-routes`, `... received-routes`, `... routes` and
`show bgp vrf <v> all summary`. Those are left out (whole BGP tables, and they need values from the first outputs). Whether
`show bgp all neighbors` is what Genie runs for the neighbour detail is inferred from the parser class list; confirm with a
`pyats learn bgp -v` run on a router that runs BGP.

**Playbooks**: `compare-with-baseline` (pyATS only, §22), `learn-ospf-of-a-device`, `learn-bgp-of-a-device` (the BGP one is written from what the commands return, not from a real BGP reading). Open: a live run through the card, other platforms (each needs its own `learn`
read), non-default VRFs, other features (bgp, interface, ...).

**Compare Snapshot and Genie's `_exclude`.** A learned Ops payload carries Genie's own list of volatile fields next to
`info`. `POST /v1/diff` merges only the **pure-noise** keys of that list from both snapshots (`SNAPSHOT_NOISE_KEYS` in
`pyats-shim/app/diff.py`: age, uptime, last_change, last_state_change, cksum, checksum, seq, seq_num, dead_timer, hello_timer,
area_scope_lsa_cksum_sum) when `use_snapshot_excludes` is on (config key of `compare-pyats-snapshot`, default true). The rest of the
list is **comparison policy** and is not applied: for ospf it names `state`, `dr_*`/`bdr_*`, `statistics` and the whole `lsas`
subtree, which would hide a neighbour falling back to INIT or a new LSA. The reference file is also read for `_exclude`, so a fixed
allowlist stops a writer of the reference store from switching off a comparison (the list is capped at 200 entries). The response
carries `excluded` (applied) and `not_applied`; the step records them as `comparison.excluded_keys` and
`comparison.snapshot_excludes_not_applied`. A user who wants one of the kept keys ignored lists it in `exclude_keys`.
**Not verified live:** that the shim's stored `ops.to_dict()` contains `_exclude` (the CLI dump did;
`pyats-shim/tests/test_diff.py` is skipped without genie).

**Review fixes (review of 2026-11-08).**

* (High) Command order: the stored output is cut at 500,000 characters and the cut drops the LAST commands. The catalogue lists the
  small outputs first (OSPF: process, protocols, interfaces, neighbours) and the LSDB dumps last; BGP puts `show bgp all detail` last.
  The playbooks tell the model to say when a command is empty because the text was cut.
* (Medium) Time: the run budget is 300 s for up to five commands plus 20 s for each one beyond (`run_budget_seconds`: 13 commands =
  460 s), and `show ip ospf database`, `show bgp all` and `show ip bgp all` take the long read timeout (120 s) like `show running-config`.
* (Medium) The playbooks no longer say "stop before the other commands": the whole list runs on one confirmation, so they say to
  report nothing from the other commands and not to propose a second run.
* (Low) More than five commands run at confirm only when the list is exactly one catalogued plan (`learn.catalogue.is_plan`); a
  signed token with other long lists is held to five.

## 51. Ping and traceroute from a device: `propose_ping_traceroute` (2026-11-12)

"Can LAB reach 192.168.178.241?" had no tool: `propose_device_command` allows only full `show` commands (§29), and
`ping` / `traceroute` are refused there on purpose. **Built 2026-11-12, unit-tested only; not run on a device or with a real
model. The per-platform command syntax below is written from vendor documentation and is not yet checked on a device.**

* **Decision (product owner):** a dedicated tool with closed parameters (as §45), not a wider free-form allow-list; targets are
  **IPv4 literals only**.
* **Tool** (`tools/probe_tools.py`): `propose_ping_traceroute(device, target, kind, vrf, count, source)`. `kind` is `ping`
  (default; "can X reach Y"), `traceroute` (only when the user asks for the path) or `both`, `vrf` is `default` or a name (`[A-Za-z0-9_.-]{1,32}`), `count` 1 to 10 (default 5), `source`
  an optional IPv4 address. It resolves the device as the user, picks the platform family (IOS / IOS-XE, NX-OS, IOS-XR, EOS,
  Junos; others are refused with a fixed message) and builds the **same signed `device_command` card** as §29
  (`make_device_proposal`, parser `none`): same token, confirm endpoint (`POST /ai/exec/device-command`) and frontend card. The model
  never writes command text. After the run it reads the raw handle with `fetch_slice` (`PROBE_PROMPT`).
* **Commands** (`probes.py::plan_probes`): every probe is bounded in packets and time.

  | Family | ping | traceroute |
  |---|---|---|
  | IOS / IOS-XE | `ping [vrf V] T repeat N timeout 2 [source S]` | `traceroute [vrf V] T numeric timeout 1 probe 1 ttl 1 30 [source S]` |
  | NX-OS | `ping T count N timeout 2 [vrf V] [source S]` | `traceroute T [vrf V] [source S]` |
  | IOS-XR | `ping [vrf V] T count N timeout 2 [source S]` | `traceroute [vrf V] T numeric timeout 1 probe 1 maxttl 20 [source S]` |
  | EOS | `ping [vrf V] T repeat N [source S]` | `traceroute [vrf V] T [source S]` |
  | Junos | `ping T count N [routing-instance V] [source S] no-resolve` | `traceroute T [routing-instance V] [source S] no-resolve wait 1` |

  Junos `ping` runs forever without `count`, so it is always set. NX-OS and EOS have no traceroute options for time, probes or
  hops (`probes.UNBOUNDED_TRACEROUTE_FAMILIES`); only the 120 s read timeout bounds them. On that timeout the run is **interrupted** (Ctrl-^ then Ctrl-C)
  and the hops printed so far are kept (`NetmikoDeviceSession._send_interruptible`, used for probe runs only; Netmiko's own
  `send_command` would drop them); the run is reported as failed but its handle is stored and read. The interrupt keys are lab-unverified. So the default `kind` is `ping`, and a
  traceroute is proposed only when the user asks for a path. The XR keywords (`timeout`, `probe`, `maxttl`, `numeric`) are from
  the documentation, not yet checked on a device.
* **Policy** (`command_policy.py`): `check_command` still refuses `ping` / `traceroute`. `check_probe_command` accepts no more
  than the builder writes (verb, `vrf` / `routing-instance` NAME, `count` / `repeat` 1-10, `timeout` / `wait` 1-5, `probe` 1-3,
  `maxttl` 1-30, `ttl` two ascending numbers 1-30, `source` IPv4, flags `numeric` / `no-resolve`, one target; each setting at most
  once, `count`/`repeat` and `vrf`/`routing-instance` are one setting each, a VRF is never named like a keyword; no pipe, no name,
  no IPv6). `check_probe_target` refuses
  loopback, multicast, `0.0.0.0/8`, link-local (the metadata address), reserved addresses (so the limited broadcast too) and
  `100.100.100.200` (Alibaba Cloud metadata, not link-local); private ranges are allowed, and a directed broadcast is not seen.
  The tool checks `target` and `source` with it **before** the device lookup (a bad address costs no Nautobot search; the answer is
  still "Not possible: ...", and a bad target is reported before an unknown device); `plan_probes` keeps its own check.
  `source` is left unset unless the user names an address of the device (tool description and `PROBE_PROMPT`); the card shows it. `check_commands(..., allow_probes=True)` is passed only by the confirm step (`device_exec_service.py`), so a
  token the proposer signed runs, and a probe the model typed into `propose_device_command` never does.
* **Timeouts** (`device_access.py::_LONG_COMMANDS`): `ping ` and `traceroute ` get the 120 s long read timeout; the 300 s run cap
  still applies. A **failed probe-only run keeps what finished**: the executor stores the output of the commands that completed
  (a ping before a traceroute that timed out) and returns a handle with `success=false`; the chat panel then still sends the
  follow-up, saying the run did not finish. A failed `show` run still stores nothing and sends no follow-up.
* **Review (review of 2026-11-12):** all three issues were real and are fixed (bounded XR traceroute and ping
  default, tighter confirm grammar and targets, partial results). Still open: lab check of the syntax; the card does not say that a
  probe sends packets.
* **Gates:** the same as §29 (operator switch `AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in, the user's click
  and own SSH credential). A probe is an active action from the device: it sends packets, so the card shows the exact commands.
* **Open:** a lab check of each family's syntax (above all IOS `traceroute ... ttl 1 30` and EOS / XR options); IPv6 (NX-OS needs
  `ping6`, IOS-XR and Junos differ); a playbook; a per-user rate bucket beyond the existing 2 open runs.

## 52. Walking through the network: playbook `walk-the-network` (2026-11-12)

Built after the step `discover-network` (`doc/WORKFLOW-STEPS.md` "Discovering the network"), **unit-tested only, not run
with a real model or a real released workflow**. The loop is not a playbook: every device login needs a click (D2), one
device per proposal, the chat keeps no state, and the single-device tools resolve hosts from Nautobot only (§29, §45). A
workflow does the walk in the worker; the playbook starts it and explains the result.

* **Flow.** `list_released_workflows` (pick the one that discovers the network through CDP) -> `describe_workflow` ->
  tell the user what will happen (their own SSH credential is used on every device the walk may follow) ->
  `propose_workflow_run` with the seed in `devices` (one card, the user's click starts it, §16) -> `get_run` ->
  `get_run_result` -> report. Optional: `list_ip_addresses` for an address the workflow found but Nautobot did not match (the
  workflow compares by the address it logged in to). No released workflow: the playbook says an administrator has to release
  one and stops; it never substitutes single-device lookups.
* **What the assistant cannot do.** Choose or widen the scope: the permitted prefixes, `max_devices`, `max_depth` and the
  operator switch `DISCOVER_NETWORK_FOLLOW_ENABLED` are fixed by the workflow and the deployment. The credential is chosen by
  the user on the card (§16.10). The seed is an inventory device name; a bare IPv4 only if the release allows addresses
  outside the inventory (and `allow_netmiko_arbitrary_hosts` outside development, which production refuses: that part of §16.10
  cannot work in production, as the first version of the step found out the hard way).
* **Reading the result: `include=['discovery']`.** `get_step_result` (and so `get_run_result`, which now passes
  `["parsed", "discovery"]`) returns, before the per-device lists, a bounded view of the crawl record the step wrote to its
  outcome metadata (`<node id>.discovery`): `visited_total` and the first 50 `visited` (name, ip, depth, discovered_from, seed,
  cdp_status), `seen_not_visited_total`, `seen_by_reason`, the first 50 `seen_not_visited` (name, ip, platform, reason,
  seen_from), `links_total`, `limits_hit`, `truncated`, and a `note` when a list was cut. Before this the tool never read
  outcome metadata, so the assistant could not have seen who was not visited. Gates: the record has device names, addresses
  and text the devices reported, so it is shown only when the **inventory, addresses and content** opt-ins are all on
  (otherwise the not-shared marker names the first missing one). Only a record of the right shape under a key ending in
  `.discovery` is read (other metadata, such as log dumps, is never returned), every field is typed (a wrong type becomes
  null), and the answer is redacted like every run result.
* **Setting it up (administrator).** Build `Get from User` (device input, one device) -> `Discover Network`
  (`credential_source: run_param`, `follow_neighbors`, the permitted prefixes, limits) -> `Exists in Nautobot`
  (`strategy: interface_ip`). Release it (`workflows:release_ai`, P3) with the devices input, the credential input marked as chosen on
  the card and **`Exists in Nautobot` as the designated result step**: its outcomes split the devices into known and unknown
  and it carries the walk record in its metadata (checked in the executor: `{**context.metadata, ...}`). Do not fan out before the walk.
  `workflow_recipes.md` has a recipe so the builder assistant can build it.
* **Files.** `knowledge/playbooks/walk-the-network.md`; `run_tools.py` (`_discovery_view`, `MAX_DISCOVERY_ROWS`);
  `released_workflow_tools.py` (`get_run_result`); `playbook_tools.py::known_general_tool_names` now includes the
  released-workflow tools (a built-in playbook could not name them before); `RELEASED_WORKFLOWS_PROMPT` points to the playbook;
  help page entry in `ask-the-net/constants/help-content.ts`. Tests: `test_ai_walk_the_network_playbook.py` (loads; every
  reason code of `crawler.REASON_*` and every field the tool returns is named in the text, so the three cannot drift),
  `test_ai_run_discovery.py`, `test_ai_released_workflow_tools.py`. `test_ai_playbook_tools.py` pins the set of `propose_*` tools; it
  now includes `propose_workflow_run`.
* **Not verified / open.** A real model following the playbook; a released walk workflow end to end (the card, the run, the
  result); how large a record the model copes with (rows are capped at 50 per list, the stored record at 500 / 1000);
  whether the designated step's 20-devices-per-outcome limit is enough (the tool says how many are not shown; ask for one
  device with `get_step_result`).

## 54. Interface errors: `summarize_interface_errors` and the playbook `interface-errors-of-a-device` (2026-11-17)

"Do you see any interface errors on 1.2.3.4?" **Built 2026-11-17, unit-tested. The product owner ran it on a lab device the same day and it worked** (no details recorded: platform, interface count and the model used are not noted here).
The command is `show interfaces`, parsed with TextFSM (§43). A device can have hundreds of interfaces, so the model must not read the
parsed rows: the server counts them and the model sees only a preview of the interfaces that have a problem.

* **Tool** (`tools/interface_error_tools.py`, logic in `interface_errors.py`): `summarize_interface_errors(handle, interface?)`. A pure
  read, like `parse_command_output`: it reads a `parsed_output` handle as the calling user, checks the content opt-in on every call
  (`not_shared` otherwise) and cannot reach a device. A raw `device_command` handle, Genie rows, rows without an `interface` column and
  a template with none of the counters below are errors with a pointer (the last lists the template's columns). Offered with the
  device tools **and** the result store, like the parse tool.
* **Counters are an explicit allow-list in two groups** (`interface_errors.py`), not a name pattern. *Errors:* `input_errors`,
  `output_errors`, `crc`, `frame`, `overrun`, `abort`, `runts`, `giants` (the IOS / IOS-XR template columns), plus the NX-OS columns
  `stomped_crc`, `short_frame`, `underrun`, `late_collisions`. *Drops:* `queue_drops`, `queue_output_drops`, plus the NX-OS
  `input_discards`, `output_discards`, `ignored`, `bad_etype_drop`, `bad_proto_drop`, `interface_down_drop`. `queue_flushes` is not one.
  The NX-OS columns are not part of `input_errors`, so the IOS names alone called an NX-OS device clean (found in review, fixed).
  The template columns were read from the installed `ntc_templates`; EOS and Junos `show interfaces` have no counter columns (the tool
  errors), IOS-XR has no drop columns (`summary.drops_checked` is false and a note says drops were not checked). (`runts` and `giants` are in; take them out of `ERROR_COUNTERS` if they should not count.) Counters are
  reported one by one and **never added into a total**: `input_errors` already includes `crc`, `frame` and `overrun` on IOS.
  A TextFSM value is a string; `""` means "this platform does not report it" and is never read as zero (`counter_value`).
* **Answer.** Standard envelope (§6.1): `rows` are the interfaces with at least one non-zero counter, worst first (sorted by the sum of
  their counters, which is not shown), at most 20 (`PREVIEW_ROWS`), the whole table behind a `handle` when there are more
  (`query_result` pages it). A row has `interface`, `link_status`, `protocol_status`, `description` (when set), `errors` and `drops`
  (non-zero counters only), `input_packets`, `output_packets` and `rates_percent` (`input_errors_percent`, `output_errors_percent`,
  `input_drops_percent`, `output_drops_percent`, only when measurable). `summary` has `interfaces_in_output`, `interfaces_checked`,
  `interfaces_with_problems` / `_with_errors` / `_with_drops`, `clean`, `counter_totals` (per counter, across interfaces),
  `counters_looked_at`, `counters_not_in_output` (counters the platform did not report: not checked) and `unparsed_commands`.
  300 bad interfaces cost the model the same as 20. **`clean` needs `complete`:** `summary.complete` is false when the stored output was
  cut or another command of the handle did not parse, and then `clean` is false even with no counters (a cut output can hide the bad
  interface). `errors_checked` / `drops_checked` say whether the platform's template had counters of that group at all.
  Rows are sorted by the largest single counter, never by a sum (`input_errors` already contains `crc`).
* **One interface.** `interface` takes the full name or an abbreviation, decided by `services/network/interface_names.py::abbreviation_matches`
  (the same table the neighbour join uses, so `Gi0/1`, `Gig 0/1`, `TenGigE1/0/1` and `Portchannel1` work): the numbers are equal, so `Gi0/1`
  never matches `Gi0/10`; subinterfaces are included (`Gi0/1` also reports `Gi0/1.100`, `Gi0/1.100` only itself). A type prefix the table does
  not know keeps the older rule (the letters are a prefix of the type, at least two). An abbreviation of such a prefix that fits more than one type
  of interface (`Se0/1`: `Serial0/1` and `Service-Engine0/1`) is refused with the matching names; a prefix the table knows names one type
  (`Po1` is `Port-channel1`, never `Port1`, since 2026-12-02); the full name is never a clash. The matched interfaces are reported **even when clean**, because the
  question was about them; no match is an error.
* **Counters are cumulative** (since the last clear or the boot): a note says so on every answer, and the playbook tells the model to
  say it once and to use `rates_percent` to size a problem. A delta (two runs some minutes apart) is not built; it needs two confirms.
* **Cut output.** `show interfaces` of a big device can pass the 500,000 stored characters (§29, §43). The parsed handle then carries
  `partial`, the tool adds a note ("interfaces at the end may be missing") and `total_rows_exact` is false; the playbook forbids calling such
  a device clean. If this happens in practice the fix is a shorter per-platform command, not a change to the tool.
* **Playbook** `knowledge/playbooks/interface-errors-of-a-device.md` (tools `propose_device_command`, `parse_command_output`,
  `summarize_interface_errors`, `query_result`): propose `show interfaces` with parser `textfsm` for the device (name or IPv4, §55), wait
  for the click, call the tool, report. The general prompt points "interface errors" questions at it.
* **Tests:** `test_ai_interface_errors.py` (counters, names, summary, the tool, a 300-interface device, the content gate, another user's
  handle, redaction of a description), `test_ai_general_surface.py`.
* **Open:** `show interfaces` through TextFSM on the other platforms (the lab device that worked is the only one checked) (the column names for NX-OS, EOS and XR templates differ; the tool
  reports which counters it did not find); a real model following the playbook; the "since when" of the counters (`Last clearing` is not
  a column of the IOS template).

## 55. Devices by IPv4 address in every device tool (2026-11-17)

Network engineers usually have only the address. Every tool that reaches a device accepts **an inventory name or an IPv4 address** in
`device`: `propose_device_command`, `propose_ping_traceroute`, `propose_neighbor_discovery`, `get_neighbor_sources`,
`propose_feature_learn` and `propose_bgp_neighbor_detail`. **Built 2026-11-17, unit-tested; the lab run of §54 used it** (which tool and whether by name or address is not recorded).

* **One resolver path** (`device_access.py::resolve_device_ref`). `parse_ipv4_literal` (the strict parser §16.10 uses: exactly one dotted
  quad, no CIDR, no whitespace, no leading zeros) decides; an address goes to `DbDeviceResolver.resolve_by_ip`, anything else to
  `resolve` as before. `DeviceResolver` gained `resolve_by_ip`.
* **Only inventory devices.** The match is the device's **primary** IPv4 address (`find_devices_by_primary_ip`). An address no inventory
  device has is `DeviceAddressNotFoundError` (a `DeviceNotFoundError`, so the confirm step still maps it to 404) with a message that does
  not echo the address; it is never used as a host. Two devices with the address are `DeviceAmbiguousError`. Both paths need
  `sources.nautobot:read` (checked in `_load_sources`). The free-address switch of released workflows (`ai_allow_free_ip`, §16.10) is
  not involved.
* **The address is accepted only when its name finds the same device again.** Confirm re-resolves **by name** (§29), so two devices
  with one name would issue a card whose click ends in `device_ambiguous`. `resolve_device_ref` therefore looks the name up too and
  refuses with `DeviceNameNotUniqueError` (a `DeviceAmbiguousError`, 409 at confirm) when it is shared or finds another device; two
  devices with one address are `DeviceAddressAmbiguousError`, whose text says address, not name. One more Nautobot search per address.
* **An address-shaped name is an address.** A device *named* `10.0.0.1` whose management address is another cannot be selected by that
  string (the literal is tried as an address first and never as a name). Rename it or use its real name or address. Not a bypass: the
  card shows the device that was resolved and the user still approves it.
* **The card and the token are unchanged.** The result is the same `ResolvedDevice`, so the card shows the device's name and address and
  the signed token binds the name; the confirm step re-resolves **by that name**. An address typed at proposal time is never looked up
  again.
* **Not covered:** an address that is only on an interface (not the primary), IPv6, the Batfish tools (they take snapshot hostnames) and
  `list_config_backups` / `get_config_backup` (they take the device name of the git backup path).
* **Tests:** `test_ai_device_access.py` (`resolve_device_ref`: found, not found, name path, non-literals, permission) and one found / not
  found pair per tool (`test_ai_device_tools.py`, `test_ai_probe_tools.py`, `test_ai_neighbor_tools.py`, `test_ai_learn_tools.py`).

### Device identity: the name rule and the neighbour read (2026-12-02)

* **One strict name rule for every tool that picks a device from a typed name** (`device_access.select_device`): an exact name, else one
  case-insensitive match; never a substring and never a domain (`r1` is not `r1.example.com`). It is deliberate for a session target
  (§29: "ambiguous or substring matches never count") and stays. Three places bridge naming schemes on purpose and keep their own rule:
  `node_names.py` (Batfish and Nautobot names, §33), the `discover-network` crawler (it follows a crawl and never picks a session target)
  and the Nautobot read tools' name filters (`name`, `name__ie`, `name__isw`).
* **The neighbour read does not need a looser name rule: it tries the neighbour's management address.** `get_discovery_result` matches a
  neighbour by its full name, then the host part (`how: name` / `short_name`), and when no device has either name by the IPv4
  management address the neighbour reported (`how: address`, an exact match through `resolve_by_ip`; loopback, multicast, unspecified and
  IPv6 addresses are not tried). A bare CDP name (`sw2`) against an inventory FQDN (`sw2.example.com`) is found this way.
* **`matched: false` now means neither the name nor the address names a device.** A neighbour that reported **no usable address** and
  whose name matched no device is `matched: null` with the note "no inventory device has exactly this name": the inventory may hold it
  under a longer name, and the exact rule cannot say it is missing. The summary counts it in `inventory_unclear`, not `not_in_inventory`.
  An ambiguous address or an inventory that cannot be searched is `matched: null` too.
* **`resolve_without_address` is part of the `DeviceResolver` Protocol** (the neighbour matching and the config backup use it; the
  `getattr` and the second Protocol in `config_backup.py` are gone). Cost: up to one more Nautobot search per distinct neighbour (still at
  most `MAX_LOOKUPS` = 25 neighbours); the device resolver is not on the `ai-nautobot-read` bucket (§62 "Not metered").

## 56. Interface utilization: `summarize_interface_utilization` and the playbook `interface-utilization-of-a-device` (2026-11-17)

"Show me the bandwidth of 1.2.3.4", "Which interface has the highest utilization / load?", "Show me the uplink utilization on 1.2.3.4".
**Built 2026-11-17, unit-tested only; no live run yet** (platform and model used: not recorded, to be filled in after the first lab run).
Same shape as §54: `show interfaces` through TextFSM (§43), the server does the work, the model sees a preview.

* **Tool** (`tools/interface_utilization_tools.py`, logic in `interface_utilization.py`): `summarize_interface_utilization(handle, interface?, only?, sort_by?)`.
  A pure read of a `parsed_output` handle as the calling user, content opt-in on every call (`not_shared`), cannot reach a device. Offered with
  the device tools **and** the result store, next to the §54 tool. Errors with a pointer: raw handle, rows without an `interface` column, a template
  without a rate column (lists the columns), an unknown or ambiguous interface name.
* **Figures.** Per interface: `rate_in` / `rate_out` (readable) and `_bps`, `capacity` (the template's `BANDWIDTH`, the interface's `BW`; `SPEED` only
  when BW is empty), `utilization_in_percent`, `utilization_out_percent`, `peak_percent` (the busier direction, the default sort key; `sort_by` also takes
  `input` / `output`), `pps_in/out` where the template has them. Columns read: IOS and IOS-XR `input_rate` / `output_rate`; NX-OS `bandwidth_input_rate` / `bandwidth_output_rate`.
  An empty value is `None`, **never zero** (as in §54); an interface with no known capacity gets its rate but no percentage and sorts last. The percentage is not capped:
  above 100 means the BW is wrong. The two directions are never added.
* **Rates are the 5-minute average** (the device's `load-interval`), not a live value or a peak; the percentage is relative to **BW, a setting** (port-channels, tunnels
  and a manual `bandwidth` command make it differ from the link speed). Both are in the `note`, and the playbook says them once.
* **Uplinks and downlinks.** The playbook proposes ONE card with `["show interfaces", "show cdp neighbors"]`, parser `textfsm`, so the parsed handle holds both tables
  (rows tagged `_command`). `only='neighbor_facing'` keeps the interfaces whose canonical name (`canonical_interface_name`, so `Gig 1/0/1` = `GigabitEthernet1/0/1`)
  has a CDP or LLDP row, and attaches `neighbors` (`name`, `platform`, `capabilities`, `port`). Direction cannot be told from CDP: the note says "neighbour-facing"; phones, APs
  and hosts are neighbours too, so capabilities and platform are passed on. **Without a neighbour table in the handle** (`summary.neighbor_data` = `not_in_handle` or
  `command_failed`) the call is an error that tells the model how to propose both commands: a missing table is never read as "no uplinks". The neighbour commands
  are not the §45 discovery catalogue (that uses the `detail` commands and the raw handle).
* **Cut output.** `only='neighbor_facing'` on a cut handle is an error (either table may be the cut one, so the uplink list would be a silent subset); without the filter the answer is given, `busiest` is withheld and the note says so.
* **Answer.** Standard envelope (§6.1), `kind` `interface_utilization`, at most 20 rows, the rest behind a handle. `summary`: `interfaces_in_output`, `interfaces_checked`,
  `busiest` (`interface`, `percent`, `by`: the field that was sorted on; **null with `busiest_withheld` when `complete` is false**, a cut output is a prefix), `neighbor_facing_interfaces`, `neighbor_data`, `interfaces_without_rates`, `interfaces_without_capacity`, `complete`
  (false when the output was cut or a command other than the neighbour table did not parse), `unparsed_commands`.
* **Playbook** `knowledge/playbooks/interface-utilization-of-a-device.md` (tools `propose_device_command`, `parse_command_output`, `summarize_interface_utilization`,
  `query_result`); the general prompt routes bandwidth / utilization / load / uplink questions to it. LLDP is a second card only when CDP gave nothing and the user asked for uplinks.
* **Tests:** `test_ai_interface_utilization.py` (units, percentages, empty is not zero, capacity fallback, NX-OS columns, sorting, name matching, neighbour join and its three data states,
  the tool, 300 interfaces, content gate, another user's handle, redaction), `test_ai_general_surface.py`; frontend `help-content.test.ts`.
* **Open:** a live run (the BW string of the IOS-XR and NX-OS templates and the unit of the NX-OS rate columns were read from the template regexes, not from a device); a real model
  following the playbook; direction (uplink vs downlink) from the neighbour's role, for example Nautobot; Port-channel members (a neighbour sits on the Port-channel name only);
  a shorter average than five minutes needs `load-interval` on the device; a rate over time needs two runs.

## 67. Port panel: `render_port_panel` (2026-12-27)

"Show me the ports of LAB.local.zz" draws the front panel of a device with each port coloured by
state. Unit-tested; not yet verified against a device or a real model.

**Flow.** The model proposes `show interfaces` with parser `textfsm` (§29, §43; the user's click
runs it), then calls `render_port_panel(handle)` on the parsed rows. `show interfaces` is used, not
`show interfaces status`, because routers have it too and it is what the other interface tools read.

**States.** `disabled` when the port is shut down ("administratively down", on EOS "disabled"),
`up` when link and line protocol are up, else `down` (err-disabled is `down`; the detail line says
why). The line protocol is `protocol_status`, or `admin_state` in the XR and NX-OS templates (in the
Junos template that column is "Enabled"/"Disabled" and is ignored). **Platforms:** IOS, NX-OS, XR,
EOS and Junos names are recognised, tested against the ntc templates only. Known limit: the ntc
Junos template fails on a port that is "Administratively down", so such a device gets a parse error
(a custom TextFSM template can replace it). Only physical ports are drawn;
names are canonical (`services/network/interface_names.py`). `unknown` is a port of a model
template that the output does not name.

**Layouts** (`services/ai_assistant/switch_panel/`). `layouts/<model>.yaml` is matched by the
Nautobot device type, only for the very device the output came from. Without a match the ports go,
in the order of their names, on the smallest generic switch of `layouts/generic/` (8, 16, 32 or 64
ports; more switches below above 64). Ports a model file does not place go on a generic switch below
it. To add a model, add one YAML file.

**Card.** The model gets counts and the names of the down and disabled ports. The panel is stored
behind a `model_hidden` handle and read with `GET /ai/results/{handle}/ports`, which checks the
content switch and the permissions of the run again. There is no polling: a new reading is a new
confirmed run.

## 69. Topology diagrams: `render_topology` and `render_walk_topology` (2026-12-30)

> **Built (2026-12-30)**, merged to `main`. **Checked by unit tests**; no live drawing is recorded yet. In the one
> recorded try with a real model, it refused without calling the tool because the description named only one way to
> propose the run; the wording was fixed afterwards. Open checks: `doc/OPEN_AI_TODOS.md`.

"Draw the topology" shows who is connected to whom as a Mermaid flowchart. The server writes the source; the model
gets device and link counts and notes, never the drawing.

| Tool | Input | Source of the links | Gates |
|---|---|---|---|
| `render_topology(handles)` | 1-20 handles of confirmed layer 2 discoveries | `load_neighbor_records` (the reader of `get_discovery_result`) | content and inventory switches; `netmiko:execute` |
| `render_walk_topology(run_id, max_depth?, infrastructure_only?)` | a run with a Discover Network step | `edges`, `visited`, `seen_not_visited` of the `<node id>.discovery` record (§52) | inventory, addresses and content switches; `workflow_runs:read` and run visibility |

**Core** (`services/topology/`, pure, shared with the Topology Map page, `doc/TOPOLOGY_MAP.md`). `graph.py`: one node per device, one edge per cable. A device
that was read is its own node; a neighbour joins it by management IP (a run stores the address of its device,
`device_host`), else by name; a name reported once with that address is that device in every row. An address two
devices share joins nothing. A dotted MAC (chassis id) is never read as a qualified name. A bare host name and a qualified
name are one device only when a single qualified name has that host part; NX-OS serial suffixes are dropped. A cable
reported from both ends is one edge, matched on the reporting device's own port (an LLDP neighbour port may be a
description). `mermaid.py`: `flowchart LR`, generated node ids, labels limited to a safe character set (CDP text is
untrusted), no IP address drawn (a neighbour known only by address is "unnamed device"), dashed border for a device
that was not read, with the walk's reason. At most 100 devices and 200 links; what is left out is said.

**Card.** The source is stored behind a `model_hidden` handle with its data classes and permissions;
`GET /ai/results/{handle}/topology` checks both again. Card kind `topology`, drawn by `renderDiagram` (§68). A saved
conversation keeps the summary only; the handle expires after 4 hours. A walk diagram also records its run, and the
route serves it only while that run is still visible to the user. The stored item is the built Mermaid source
(the design had said the links).

**Which runs can be drawn.** Any confirmed run, from `propose_neighbor_discovery` or `propose_device_command`, raw
or parsed handle. The command must be spelled as in the neighbour catalogue (`neighbors/catalogue.py`): on IOS,
NX-OS and IOS-XR `show cdp neighbors detail` / `show lldp neighbors detail`. `show cdp neighbor detail` (singular)
parses with TextFSM but is not recognised, and abbreviations (`sh cdp nei det`) neither parse nor count; the same
holds for `get_discovery_result`.

**Limits.** Two runs under different inventory and CDP names join only if a neighbour reported the management
address the inventory has for the device; CDP can report an address of the link instead, and then they stay apart.
A run stored before `device_host` existed joins by name only. A layer 3 handle is refused. A device that loses all
its links to the 200-link cap is left out and counted. Two different devices with the same name and no IP to tell them apart are drawn as one. A walk record
keeps at most 500 unvisited devices and 1000 links. `infrastructure_only` removes only neighbours the walk marked
`not_infrastructure`.
