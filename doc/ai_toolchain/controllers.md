# AI tool chain: Catalyst Center and ACI tools

Catalyst Center devices, SD-Access fabric, health, virtual networks and border handoffs, and the ACI tools.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 42. Catalyst Center tools: `find_catalyst_center_device`, `get_catalyst_center_device_details` (2026-11-03)

"Show the Catalyst Center device details of LAB." Cisco Catalyst Center is a second source next to Nautobot (§24.11):
Nautobot says what is documented, the controller says what it collected. Two pure reads, as the calling user.

* **Nautobot first, then Catalyst Center: no new orchestration.** The agent loop already chains tool calls.
  `CATALYST_PROMPT` and the tool descriptions tell the model: `get_device` (Nautobot), then
  `find_catalyst_center_device` with the name, or with the primary IP / serial Nautobot shows when the name does not
  match, then `get_catalyst_center_device_details`. A device Catalyst Center does not know is an answer
  (`matches: []` / `found: false`, "documented in Nautobot but not managed there"), not an error.
* **Tools** (`tools/catalyst_center_tools.py`). `find_catalyst_center_device`: `name`, `management_ip` or
  `serial_number` (at least one). `get_catalyst_center_device_details`: the same lookup plus `facts` (`device`,
  `software` = default; `interfaces`, `vlans`, `compliance`), `interface_name_contains`, `interface_limit` (25, max
  50), `interface_offset`. The facts are the ones of the step `get-catalyst-center-details`
  (`CatalystCenterDetailsService`; `device` and `software` share one request). One failing fact is an `error` entry,
  the others still return. Several matches are an error that lists the candidates; nothing is read then.
* **Name matching.** The controller matches hostnames case-sensitively and full-string (`.*` is the only wildcard,
  `device_filters.py`). The first request carries the name, its lower, upper and capitalised form, the short hostname
  of a domain name, and `<name>.*`, and reads up to 200 server matches (`SEARCH_CAP`, `search_devices`). `LAB.*`
  also matches `LAB2.local.zz`, so the result is checked again (equal, the name inside the domain, or the short name
  of a domain name, any case). **When that finds nothing** (or more than 200 match), the whole inventory is read once
  (`SCAN_CAP` 5000 devices) and compared case-insensitively, so `lab-sw1` finds `Lab-SW1.Local.zz`. A controller
  above 5000 devices gives a fixed "look it up by IP or serial" sentence. A miss therefore costs a full inventory read
  (since 2026-11-30 also two more budget slots per Catalyst Center, see "Budget" below).
* **Lookup keys are alternatives.** `serial_number`, `management_ip` and `name` are tried in that order and the first
  key that finds a device is used (the controller ANDs filters, so a stale IP from Nautobot would otherwise hide a
  device its name finds). All confirmed matches are collected before the cap: at most 10 are shown, sorted by source
  and hostname, and `has_more` is true when there were more (it no longer depends on the controller's window).
  Details with more than one confirmed match is the ambiguity error.
* **No source configured.** The tools are offered to anyone holding `sources.catalyst_center:read` (the router passes
  the reader on the permission alone, unlike Nautobot where the tools disappear without a source). Without a usable
  source the tool answers with an error that tells the model to tell the user an administrator must add a source
  under Settings -> Sources and not to guess. Sources that exist but all fail to load (credentials, settings) are a
  different error (`CatalystSourcesUnusableError`): "check the sources", not "add one". A user without the permission has no Catalyst tools (the seeded
  `viewer` role has none).
* **Reader** `services/ai_assistant/catalyst_center_reader.py`: `DbCatalystCenterReader.sources()` checks the
  permission on every call, resolves the credentials of every source (a source that fails is skipped and logged by
  exception type only) and hands the tools ready-built `CatalystSource(source_id, devices, details)` services. All
  sources are searched; a failing one is a fixed sentence in `source_errors`, never upstream text. If every source
  fails the call is an error naming the sources.
* **Gating** (no new data class, a field no rule names is never sent):

  | Data | Needs |
  |---|---|
  | either tool at all | inventory (checked before any request) |
  | lookup by `management_ip` / `serial_number` | addresses (else existence would leak) |
  | `management_ip`, `serial_number`, `mac_address`, interface `ipv4_address/ipv4_mask/mac_address`, VLAN `ip_address/prefix/network_address` | addresses |
  | interface `description`, software `description` (the controller's free-text device description) | content (free text) |
  | the raw controller payload | never |

  `withheld_fields` names what a switch would release. Values are redacted before JSON encoding, text is cut at
  500 characters.
* **Wiring.** `surfaces.py::build_general_session(readers={"catalyst_reader": ...})`, `routers/ai_assistant/chat.py`
  (`can_read_catalyst`), `playbook_tools.known_general_tool_names`.
* **Tests.** `backend/tests/unit/test_ai_catalyst_center_tools.py` (51). Mutation-checked: ungating the inventory
  switch or the address lookup, ungating interface descriptions, dropping the redaction, sharing a field no rule
  names and dropping the second hostname check each fail a test; so do switching off the inventory scan, the sort,
  `has_more`, the first-key-wins rule, the software description gate, the unusable/missing split and a debug line
  with `exc_info`.
* **Review fixes** (review of 2026-11-03): the name search no longer trusts the controller's window
  (confirmed matches are counted, then capped; a wildcard neighbour such as `LAB1`..`LAB12` cannot hide `LAB`);
  mixed-case hostnames are found by the inventory scan; several lookup keys are alternatives, not a conjunction; the
  software `description` needs the content switch; unusable sources are reported as such and the reader's debug line
  with `exc_info` is gone (the error text can carry credential material). The fake controller in the tests still uses
  `re.fullmatch`, looser than the controller for metacharacters other than `.*`.
* **Open.** Not run live: against the DevNet sandbox, check hostname spelling (domain or not) and that
  `serialNumber` / `managementIpAddress` filters match as the unit fakes assume; a live model run of "Show the
  Catalyst Center details of LAB". At most 10 confirmed matches are shown (`has_more` says more exist). No `source` argument: all sources are
  searched. Health and topology (`get-catalyst-center-health` / `-topology`) are not offered as tools yet. SD-Access fabric membership is §57.
* **Budget and controller skeleton (2026-11-30).** All Catalyst Center tools (§42, §57-§60) share the per-user bucket `ai-catalyst-read`
  (20 per minute, `catalyst_center_reader.BUDGET`), charged in the reader after the permission check, **once per Catalyst Center a call
  reads**; a refused charge returns the slots it reserved. A name lookup that falls back to the inventory scan costs `COST_NAME_SCAN` = 2
  more slots per source, charged late: a source whose scan the budget refuses answers in `source_errors` with "Not searched further: …
  look the device up by management IP or serial number" and its inventory is not read. A site-less `list_catalyst_center_devices` costs
  `COST_SITELESS_LIST` = 3. A refused call answers "Too many Catalyst Center reads in a short time (each Catalyst Center a question reads
  counts against the budget); ask the user to try again in a minute." The reader is built on `controller_reader.py` (`build_sources`,
  `Budget`, `pick_and_charge`) and the tools on `tools/controller_common.py` (`sources_or_error`, `read_each`, `none_read`, `all_failed`),
  shared with ACI (§47). Sources are read concurrently (they were read one after the other); every source a call reads adds an audit ref
  `catalyst_center:<source_id>`. With three sources a name scan costs 9 of the 20 slots; the bucket size is not yet checked against the
  expected source count.


## 47. ACI tools: 14 tools, phases 1-4 (2026-11-07)

Phases 1-4 are built (devices; endpoints and subnets; EPGs, contracts, L3Outs; rate bucket, playbooks, docs). Phase 5 is optional.

* **Reader:** `services/ai_assistant/aci_reader.py::DbAciReader` checks `sources.aci:read` on every call, resolves the credentials of every
  ACI source and hands the tools `AciSource(source_id, devices, details)`. Fixed sentences for no access, not configured, none usable.
  Since 2026-11-30 the reader is built on the controller skeleton it shares with Catalyst Center (`controller_reader.py`: `build_sources`
  with the permission check, `Budget`, `pick_and_charge`), and the tools on `tools/controller_common.py` (`sources_or_error`, `read_each`,
  `none_read`, `all_failed`), each family passing its own fixed sentences. Every APIC a call reads adds an audit ref `aci:<source_id>`.
  The permission check of the reader itself is pinned by `tests/unit/test_ai_aci_reader.py`.
* **Tools** (`tools/aci_tools.py`, offered with the permission alone, so the seeded `viewer` role has none): `find_aci_device` (keys node id,
  serial, management IP, name with `*` / `?`, alternatives tried in that order), `list_aci_devices` (role, pod, model, `name_contains`, paged,
  `total`), `get_aci_device_details` (the 14 facts of the step; `FACTS` parity is pinned by a test; `limit` / `offset` page list facts,
  `interface_name_contains` narrows interfaces). Every tool takes an optional `source`; without it all sources are read and one failing source
  is a fixed sentence in `source_errors`.
* **Data gates:** inventory before any request; lookup by serial / IP needs addresses (whole call); a field table (`_RULES`, by field name,
  fail closed, `dn` / `epg_dn` / `raw` never sent) puts serials, TEP and management addresses, MACs, interface IPs, route data in addresses
  and `description` in content. A test pins every model field to a rule. Upstream error text never reaches the model.
* **Phase 2 (2026-11-07):** `find_aci_endpoint` (IPv4 or MAC; empty = "not learned", never "does not exist") and `list_aci_subnets`
  (`contains_ip`, `within`, `prefix`, tenant / VRF / BD, paged, IPv6 ok) in `tools/aci_lookup_tools.py`. Both need the inventory **and**
  addresses switch for the whole call, checked before any request (mutation-checked); a malformed address or prefix sends nothing.
* **Phase 3 (2026-11-07):** `search_aci_epgs`, `get_aci_epg`, `search_aci_contracts`, `get_aci_contract`, `find_aci_contracts_between`,
  `list_aci_l3outs` (`tools/aci_policy_tools.py`) over one policy snapshot per source. Pure searches in `services/aci/policy_search.py`
  (port ranges, named ports, closest names), cache `services/aci/policy_cache.py` (TTL 120 s, 8 entries, single flight, key = source id +
  digest of URL and credentials; the process instance `POLICY_CACHE` lives in `aci_reader.py`). The permission and the inventory switch are
  checked on every call **before** the cache is read. The tool-side gate, the lock and the key were mutation-checked on 2026-11-07; the
  reader's own permission check was then protected only by a fake's error order and is pinned by `test_ai_aci_reader.py` since 2026-11-30. Answers carry `as_of_seconds_ago`; DNs are never sent (EPGs are
  `tenant/app_profile/epg`); `find_aci_contracts_between` and the contract reads carry a `limits` note (no vzAny, preferred groups, taboo
  contracts, VRF enforcement) and the prompt forbids "traffic is allowed" from them. `get_aci_epg include_deployed_on` (off by default) lists the leaves that carry an EPG from each leaf's `get_epgs` (up to 50 leaves, 4 at a time; failures are counted, never quoted; costs `COST_LEAF_WALK` = 5 slots per APIC read; a leaf without a pod id is counted in
  `leaves_without_pod` and not read; live-checked).
* **Phase 4 (2026-11-07):** per-user budget `ai-aci-read` (20 per minute), checked after the permission and before any APIC request (a
  denied user does not use it up; tests). Since 2026-11-30 it lives in the reader (`aci_reader.BUDGET`, a `controller_reader.Budget`) and a
  call costs its cost **once per APIC it reads** (a `source` that does not exist costs nothing; a refused charge returns the slots it
  reserved); the refusal says "Too many ACI reads in a short time (each APIC a question reads counts against the budget) …". A malformed
  address (`find_aci_endpoint`, `get_aci_endpoint_history`, `management_ip`) is refused before the reader and costs nothing; two built-in playbooks `aci-where-is-it` (Nautobot, then
  `find_aci_endpoint` and `list_aci_subnets contains_ip`) and `aci-epg-reachability` (`get_aci_epg`, `find_aci_contracts_between`,
  `get_aci_contract`, the limits), validated by `scripts/check_playbooks.py`; prompt, Help tab and tool labels.
* **Totals:** 14 tools (devices 3, endpoints and subnets 4 incl. `list_aci_endpoints` and `get_aci_endpoint_history`, EPG and contract 5, L3Out 1, `check_aci_connectivity` 1), none of them writes.
  Still open: a run with a real model, to be done by the maintainer with their own key (record the result here, as §42 does), a single-subnet Nautobot check, fabric-wide faults.
  The field rules live in `tools/aci_fields.py` (`RULES`, `EXCLUDED`, `project`).
* **Endpoint listing, endpoint history and the connectivity check (2026-11-07):**
  * `list_aci_endpoints` (tenant, optional profile / EPG / `within` prefix, paged): `AciEndpointService.list_endpoints` filters `fvCEp` on a `wcard(fvCEp.dn, "/tn-T/ap-A/epg-E/")` substring (names must be plain ACI names; more than 2 000 endpoints fail with "narrow it" instead of truncating). An endpoint now also carries `vrf`, `bridge_domain` and `esg`. Costs 2 budget slots.
  * `get_aci_endpoint_history(address)`: **the APIC keeps no move history** (checked: no history class, `eventRecord` / `faultRecord` hold nothing per endpoint on the sandbox). The tool returns what exists: `fvCEp.modTs`, `fvIp.createTs` / `modTs` per address, the endpoint's `epmMacEp` record on each attached leaf (interface, `modTs`; the epoch is shown as unknown) and the newest 15 event and 15 fault lines that name the MAC or an address (validated values only in the filter; log text needs the content switch). A leaf or the log read that fails is flagged (`leaf_records_failed`, `events_unavailable`), never an empty-looking answer. The answer says in words that it is not a move timeline. Costs 2 slots.
  * `check_aci_connectivity(source_ip, destination_ip, protocol, port)`, **"does the REST API support a reachability check?"**: not as a read. The APIC's Visibility & Troubleshooting session (class `troubleshootSession`) is created with a POST, and this integration never writes to the APIC. The tool therefore assembles the answer from reads (`services/aci/connectivity.py`, pure and tested): both hosts as learned endpoints (or the L3Out external EPG whose `import-security` subnet covers an unlearned address, longest prefix), then ESG / different VRF (`unknown`), VRF enforcement (`fvCtx.pcEnfPref`), same EPG and intra-EPG isolation (`fvAEPg.pcEnfPref`), preferred group (`vzAny.prefGrMemb` plus `fvAEPg.prefGrMemb`), `vzAny` contracts (`vzRsAnyToProv` / `ToCons`), and the contracts the destination provides and the source consumes, with scope and a filter entry for the protocol and port. A taboo relation (`fvRsProtBy`) turns a permit into `unknown`. Result `permitted` / `not_permitted` / `unknown` with a reason code, the contracts and what they allow; a contract in the opposite direction is noted. It is contract intent, not a packet trace; service graphs, policy-based redirect, route leaking, ESGs, taboo evaluation and the real forwarding path are not evaluated and the answer says so. The policy snapshot is read with `with_flow=True` (five more class reads) under its own cache key. Costs 3 slots. The playbook `aci-can-a-reach-b` and the prompt tell the model never to say "the traffic flows".
  * **`verify_on_leaf` (second opinion from the hardware, 2026-11-07):** with it, `check_aci_connectivity` also reads the leaves of both hosts (up to four; `AciDetailsService.get_contracts` and `get_vrf_scopes`, one read per leaf per call) and applies `services/aci/zoning.py`: the VRF's scope id from the leaf's `l3Ctx` (keyed by its exact `ctxPKey`, `tenant/vrf`), the class tags of both EPGs from the policy snapshot, then the rules of that scope whose tags match (exactly or `any`) and whose filter covers the protocol and destination port. **The priority class decides, as on the leaf** (`PRIORITY_RANK`, the twelve classes of Cisco's *Troubleshoot ACI Security Policies*: `fully_qual(7)` ... `any_any_filter(17)` ... `any_any_any(21)`; lower is checked first); the action never breaks a tie across classes, so a vzAny permit (`any_any_filter`) beats the implicit deny (`any_any_any`). **It does not guess**: a leaf answers `unsure` for a priority class or action it does not know, a filter entry that names a client source port (unless it is all ports) or a port name it cannot read, and a permit and a deny of one class; rules whose `operSt` is `disabled` are not installed and are ignored (`not_enforced` when only those match; the simulated sandbox reports every rule so); the reverse leg (`uni-dir-ignore`) is skipped. Each verdict gets `programmed` (per leaf: `outcome` = `permit` / `deny` / `redirect` or no answer: `no_rule`, `not_enforced`, `unsure`, `no_vrf_scope`, `unreadable`; the winning rule and its filter entries), `programmed_summary` and `programmed_note`. **`permit` / `deny` only when every leaf that was read gave it and none was left out**; `mixed` (they differ), `partial` (some leaves did not answer or were beyond the four-leaf limit, `programmed_leaves_skipped`) and `unavailable` are not hardware answers. The intent verdict is never overwritten; the note says agree, "Differs" or "settles what the intent could not". `programmed_limits` (no enforcement direction, no order inside a class, no service graph, no shared-service tags) travels with the answer. Skipped when a host is not placed (`*_not_found`, ESG, different VRF); an outside address has no leaf. Cost: 3 + 2, plus one slot per leaf read (charged once the leaves are known; if they do not fit the budget they are not read and the verdict says so). Verified live: the sandbox leaf reports `operSt: disabled` on every rule, so the live answer is `not_enforced`; the rule logic is covered with the real rows made `enabled` in the tests.
  * **A bug found on the way and fixed:** the `contracts` fact of `get_aci_device_details` / `get-aci-details` lost the filter id of every filter entry, because the DN regex expected `scope-<id>/flt-<id>/` while a leaf's entries are `.../sys/actrl/filt-<id>/ent-<id>_<n>`; the old test used a guessed DN. The regexes now match the real shapes (also `s-any-d-any` rules) and the tests use rows copied from the sandbox (`tests/unit/fixtures/aci_zoning_sandbox.json`).
* **Verified live 2026-11-07** against the DevNet APIC (3 switches, facts, paging, contracts). Not yet done: a run with a real model
  (the rate bucket and the playbooks were built in phase 4).
* **`find_aci_device` names (2026-11-30):** matched through `AciDeviceFilters` with `ignore_case=True` (`*` and `?` are wildcards,
  `[...]` is literal), the same matcher as the `get-aci-devices` (Get from ACI) step, which stays case-sensitive.

## 57. SD-Access overlay / underlay: `list_catalyst_center_fabric` (2026-11-18)

> **Budget (2026-11-30):** these reads share the Catalyst Center bucket `ai-catalyst-read`, charged once per controller read; see §42 "Budget and controller skeleton".

"Which devices are part of the overlay network?" / "...the underlay network?" One pure read of Cisco Catalyst Center
(not ACI: APIC has no SD-Access roles), as the calling user. Built 2026-11-18, **unit-tested only, not run live**.

* **Meaning.** *Overlay* = devices that hold a fabric role (`BORDER_NODE`, `CONTROL_PLANE_NODE`, `EDGE_NODE`, wireless
  controller, extended node). *Underlay* = those devices **plus** the role-less intermediate nodes of the fabric sites'
  hierarchy (site membership minus fabric devices). Rows carry `roles`, `fabric_site`, `in_overlay`, `in_underlay`.
  The research idea "a pool without a virtual-network binding is underlay" was dropped (it mislabels pools); pools are not read.
* **Tool** (`tools/catalyst_center_fabric_tools.py`): `network` (`overlay` default | `underlay`), `fabric_site`, `role`,
  `limit` (25, max 40), `offset`. Returns per source: `total`, `has_more`, `devices` (first), then `fabric_site_count`/`fabric_sites` and `virtual_network_count`/`virtual_networks` (each capped at 20, so an over-long answer is cut from the lists, not from the rows), and `incomplete_sites` when a fabric site could not be read completely.
  No fabric site is an answer ("no SD-Access"), a controller without the `sda` API is a fixed sentence, never upstream text.
* **Service** (`services/catalyst_center/fabric_service.py`, `CatalystCenterFabricService.read_fabric`): `GET /sda/fabricSites`,
  `GET /sda/fabricDevices?fabricId=` per site, `GET /sda/layer3VirtualNetworks`; underlay-only nodes through
  `CatalystCenterSiteService.device_ids_for_sites` (only when `network=underlay`; `fabric_site` limits the per-site reads, the site list is read once, a device under nested fabric sites belongs to the most specific one, a site too wide to read (>100 sub-sites) is `incomplete_sites`, not a failure; a 404 on virtual networks or on one site's devices no longer erases the membership answer). The page's device ids are joined to the
  inventory with `CatalystCenterDeviceService.get_devices_by_ids`. At most 100 fabric sites.
* **Sites tool** `list_catalyst_center_sites` (same file): the controller's site hierarchy (`CatalystCenterSiteService.list_sites`,
  `GET /site`, verified live earlier), `name_contains`, `limit` (100, max 200), `offset`; inventory switch only. Not Nautobot locations.
* **Site devices tool** `list_catalyst_center_devices` (same file): "What devices are part of site X?" / "Show me the devices in the DNAC" (no `site`: every managed device, cap 1000). Exact `site` name,
  `include_child_sites` (true), `role` (controller spelling, case-sensitive), `limit` (max 40)/`offset`. Errors are told apart: unknown site (`CatalystCenterUnknownSiteError`), site with >100 sub-sites (`CatalystCenterTooManySitesError`), more than 1000 devices, anything else is the generic sentence. Uses
  `CatalystCenterDeviceService.search_devices` with the `sites` filter (membership, `doc/CISCO_CATALYST_INTEGRATION.md` "Site filter"),
  cap 1000 devices per site (a fixed sentence beyond), unknown site -> a sentence pointing to `list_catalyst_center_sites`.
  Inventory switch; management IP / serial need the addresses switch.
* **Gating.** Same reader and permission as §42 (`sources.catalyst_center:read`, checked every call). Inventory switch before any
  request; `management_ip` and `serial_number` need the addresses switch (`withheld_fields` names them).
* **Tests.** `test_catalyst_center_fabric_service.py`, `test_ai_catalyst_center_fabric_tools.py`. Mutation-checked: ungating the
  inventory switch and the addresses switch each fail a test.
* **Open.** Verify live: field names (`networkDeviceId`, `deviceRoles`, `fabricIds`, `virtualNetworkName`), paging and the
  `/sda/*` paths on 2.3.7.x and 3.x (the DevNet sandbox may have no SD-Access); membership of a fabric site as the underlay set;
  a live model run of both questions. Legacy `/business/sda/*` is not used. Not a workflow step.


## 58. Catalyst Center health: `get_catalyst_center_device_health`, `list_catalyst_center_site_health` (2026-11-18)

> **Budget (2026-11-30):** these reads share the Catalyst Center bucket `ai-catalyst-read`, charged once per controller read; see §42 "Budget and controller skeleton".

"How healthy is device X?" and "Which sites are unhealthy?" Two pure reads of Catalyst Center as the calling user
(`tools/catalyst_center_health_tools.py`). Built 2026-11-18; both calls were checked live on the DevNet sandbox the same day (see "Live check" at the end of this
section; no fabric is configured there).

* **Device health.** Same lookup as §42 (`name`, `management_ip`, `serial_number`; several matches are an error). Reads
  `GET /device-detail?identifier=uuid&searchBy=` through the existing `CatalystCenterHealthService` (verified on the DevNet
  sandbox earlier): overall health, CPU and memory with scores, communication state, HA status, maintenance mode, `collected_at`
  and `last_boot` (the controller's milliseconds as UTC text; 0 means unknown and is left out). A failing read is an `error`
  entry with a fixed sentence.
* **Site health.** New `CatalystCenterSiteHealthService` (`services/catalyst_center/site_health_service.py`) reads
  `GET /dna/intent/api/v1/site-health` (`siteType` AREA or BUILDING only, no floors; `limit` 1..50, so pages of 50; 1-based `offset`). Rows: site name/type/parent, average network health,
  device count, health per role (access, core, distribution, router, wireless, others), client count and wired/wireless client
  health. The tool (`limit` max 50) filters by `site_type`, `name_contains` and `max_network_health` ("unhealthy"), sorts **worst first**
  (sites without a score last) and pages. A controller without the endpoint (404) answers with a fixed sentence.
* **No thresholds.** The tool descriptions and `CATALYST_PROMPT` tell the model to give the scores as reported (device scores
  are usually 0-10, site averages 0-100) and never to invent a "healthy" limit.
* **Gating.** Both need the inventory switch (before any request); a device lookup by IP or serial also needs the addresses
  switch. No field of the results is an address. Permission `sources.catalyst_center:read` is checked on every call by the reader.
* **Wiring.** `CatalystSource` gained `health` and `site_health`; `service_factory.build_catalyst_center_site_health_service`.
* **Tests.** `test_catalyst_center_site_health_service.py`, `test_ai_catalyst_center_health_tools.py`. Mutation-checked:
  ungating the inventory switch and the name filter each fail a test.
* **Open:** the field names, paging and `siteType` values were confirmed on the sandbox (below); still open are the score
  scales and a live model run of both questions.
* **Review fixes** (review of 2026-11-18): site health pages at 50 and has no `FLOOR`; underlay reads only the asked
  `fabric_site`, reads the site list once and degrades to `incomplete_sites`; "unknown site" only for an unknown site; 404 on one
  SD-Access call no longer discards the rest; lists capped and rows first; non-finite or fractional numbers are skipped
  (`common/coerce.py`: `number` rejects NaN/Infinity, `integer` only whole values); fabric device ids outside the id pattern are
  skipped. **Still open:** underlay subtraction assumes `fabricDevices.networkDeviceId` equals the membership `instanceUuid`; floors
  and `/dna/data/api/v1/siteHealthSummaries` are not read.
* **Live check on the DevNet sandbox** (`sandboxdnac.cisco.com`, Catalyst Center 3.723.75300, 2026-11-18, read-only GETs, no fabric
  configured there): `site-health` field names match; `limit` max 50 and `siteType` AREA|BUILDING confirmed (400 otherwise);
  `device-detail` health works; `sda/layer3VirtualNetworks` returns `{id, virtualNetworkName}` (no `fabricIds` when nothing is
  deployed); `sda/fabricSites`, `layer2VirtualNetworks` exist (empty); `sda/fabricDevices` needs `fabricId`; `sda` paging is
  `limit` 1..500, `offset` from 1; `business/sda/virtual-network/summary` needs `siteNameHierarchy`.
  Two findings fixed: `/site-health` also returns aggregate rows (`" All Sites"`, `" All Buildings"`, empty or name-equal `siteId`),
  now flagged `is_total`, left out of `sites`/`total` and returned as `overall` (only on an unfiltered first page); and the role
  scores `networkHealthSwitch`, `networkHealthAP`, `networkHealthWLC` are mapped (`health_switch`, `health_ap`, `health_wlc`).
  **Still unverified:** `fabricSites` / `fabricDevices` row fields (`siteId`, `networkDeviceId`, `deviceRoles`) - the sandbox has no fabric.


## 59. SD-Access virtual networks: `list_catalyst_center_virtual_networks` (2026-11-18)

> **Budget (2026-11-30):** these reads share the Catalyst Center bucket `ai-catalyst-read`, charged once per controller read; see §42 "Budget and controller skeleton".

"Which virtual networks exist?" / "Which VNs are deployed to fabric site X?" One pure read of Catalyst Center as the calling
user (`tools/catalyst_center_vn_tools.py`, service `CatalystCenterFabricService.list_virtual_networks`).

* **Data.** `GET /sda/layer3VirtualNetworks` (`{id, virtualNetworkName, fabricIds?}`; **verified live** on the DevNet sandbox
  3.723: `DEFAULT_VN`, `INFRA_VN`, no `fabricIds` while nothing is deployed) and `GET /sda/layer2VirtualNetworks` (VLANs; endpoint
  exists, empty there, so the row fields `vlanName`, `vlanId`, `trafficType`, `associatedLayer3VirtualNetworkName`, `fabricId` are
  **not verified live**). Fabric ids are mapped to site names through `fabricSites` + `/site`.
* **Tool.** `name_contains`, `fabric_site` (exact), `include_layer2` (true), `limit` (25, max 50), `offset`. Rows are sorted by
  name: `deployed` (false = defined but in no fabric site), `fabric_sites`, and with layer 2 `layer2_count` plus up to 10
  `layer2_networks` (VLAN name/id, traffic type, fabric site). VLANs attach by network name (any case); VLANs whose network is
  unknown are `layer2_without_virtual_network` (up to 20, only on a request without `name_contains`). No layer 2 API (404):
  the layer 3 answer stays, with a `layer2_note`; no `fabricSites`/`layer3` API: "no SD-Access API" sentence.
* **Gating.** Inventory switch before any request; no address or free-text field in the result. Same reader and permission as §42.
* **Not covered.** IP pools / anycast gateways per virtual network (the legacy `business/sda/virtualnetwork/ippool` needs
  `virtualNetworkName` and was not checked; the `/sda` replacement path is not known), and anchored virtual networks
  (`sda/anchoredVirtualNetworks` is a 404 on the sandbox).
* **Tests.** `test_ai_catalyst_center_vn_tools.py`, three tests in `test_catalyst_center_fabric_service.py`.


## 60. SD-Access border handoffs: `list_catalyst_center_border_handoffs` (2026-11-18)

> **Budget (2026-11-30):** these reads share the Catalyst Center bucket `ai-catalyst-read`, charged once per controller read; see §42 "Budget and controller skeleton".

"What connects the fabric to the legacy network?" / "Which handoffs does border X have?" One pure read of Catalyst Center as the
calling user (`tools/catalyst_center_border_tools.py`, service `services/catalyst_center/border_service.py`). Built 2026-11-18,
**unit-tested only; the row fields are not verified on a live fabric** (the DevNet sandbox has none: every list was empty).
To be tested on the operator's production system.

* **Terms.** A *border node* is the fabric device that connects to the outside; the connection is a *handoff* (layer 3 or layer 2);
  a *transit* is the link to another fabric or WAN (IP transit, SD-Access transit). ACI calls the same idea L3Out on a border leaf.
* **Calls** (paths and query parameters checked on the sandbox: 200 and `[]`): border nodes from `GET /sda/fabricDevices?fabricId=`
  (role `BORDER_NODE`, via `CatalystCenterFabricService.read_fabric`), `GET /sda/transitNetworks` (id -> name/type), and per border
  `GET /sda/fabricDevices/layer3Handoffs/ipTransits`, `.../layer3Handoffs/sdaTransits` and `.../layer2Handoffs`, each with
  `fabricId` and `networkDeviceId`. `layer3Handoffs` without a sub-path is a 500 on the sandbox. Shared paging in
  `services/catalyst_center/sda_pages.py` (`limit` 1..500, `offset` from 1, verified live).
* **Fields assumed from the Cisco API reference (verify in production):** ip transit `transitNetworkId`, `interfaceName`,
  `virtualNetworkName`, `vlanId`, `externalConnectivityIpPoolName`, `localIpAddress`, `remoteIpAddress`, `localIpv6Address`,
  `remoteIpv6Address`; sda transit `transitNetworkId`, `connectedToInternet`, `isMulticastOverTransitEnabled`; layer 2
  `interfaceName`, `internalVlanId`, `externalVlanId`; transit `id`, `name`, `type`. Unknown shapes are skipped.
* **Tool.** `name_contains` (hostname), `fabric_site`, `limit` (3, max 5 borders: a border can have many handoffs), `offset`.
  Per border: hostname, fabric site, three groups (`count` plus up to 10 `items` each), `unavailable` (a kind the controller could not
  answer for that border: the list is partial), per source `incomplete_sites`. Handoffs are read for the page only (3 calls each).
* **Gating.** Inventory switch before any request; neighbour addresses (`local_ip`, `remote_ip`, IPv6) and the management IP need the
  addresses switch (`withheld_fields`). Same reader and permission as §42. Errors are fixed sentences.
* **Not covered:** `borderDeviceSettings` (border type, internal/external, default exit), multicast per VN, the legacy
  `business/sda/border-device` calls (400 without a provisioned device on the sandbox).
* **Tests.** `test_catalyst_center_border_service.py`, `test_ai_catalyst_center_border_tools.py`; mutation-checked (inventory and
  addresses gates).

### 60.1 Transits: `list_catalyst_center_transits` (2026-11-18)

"Which transits exist?" Same file and reader as the border tool. `GET /sda/transitNetworks` (checked on the DevNet sandbox 3.723:
200 and `[]`; `type` accepts `IP_BASED_TRANSIT`, `SDA_LISP_PUB_SUB_TRANSIT`, `SDA_LISP_BGP_TRANSIT`; `/count` works; `GET /sda/transitNetworks/{id}`
is a 500, `business/sda/transit*` a 404). **Row fields not verified live** (no transit there): `id`, `name`, `type`,
`ipTransitSettings.routingProtocolName` / `autonomousSystemNumber`, `sdaTransitSettings.isMulticastOverTransitEnabled` /
`controlPlaneNetworkDeviceIds`.

* **Tool.** `transit_type`, `name_contains`, `limit` (25, max 40), `offset`. Rows: name, type, routing protocol and AS number (IP
  transit), multicast over transit and control plane devices (SD-Access transit; `control_plane_count`, up to 10 hostnames from
  the inventory, an unknown id stays as the id). Filters are applied after one read. None configured is an answer.
* **Gating.** Inventory switch before any request; no address in the result. The border handoffs of §60 name the transit each
  handoff uses; "which borders use transit X" is read from there (not a separate call).
* **Tests.** `test_ai_catalyst_center_border_tools.py` (transit block), `test_catalyst_center_border_service.py`; mutation-checked.

**Names.** Users also say DNAC, DNA Center or Cisco DNA Center for Catalyst Center. `CATALYST_PROMPT` tells the model they mean the same
controller (use the Catalyst Center tools, not Nautobot), and the descriptions of `find_catalyst_center_device`,
`list_catalyst_center_sites` and `list_catalyst_center_devices` carry the name; the help page says so too. No playbook mentioned
Catalyst Center then; since §64 (2026-12-07) `where-is-this-host` names `find_catalyst_center_client`.

## 64. Live client lookup: `find_catalyst_center_client` (2026-12-07)

"Where is this client **now**?" The stored client data (`find_client`, §48) is only as new as its last collection: a computer switched on a
minute ago is not in it. This tool asks Catalyst Center itself (`tools/catalyst_center_client_tools.py`), a pure read as the calling
user. Built 2026-12-07 on `feature/catalyst-center-live-client-lookup`; **unit-tested only, not verified against a real controller**
(the DevNet sandbox has no clients).

* **Input.** One `address`: a MAC in any notation, an IPv4 address or a hostname, parsed by the same `classify_identifier` as `find_client`
  (twelve hex digits are tried as a MAC, then as a hostname). IPv6 is refused with a message (the API filter is `ipv4Address`). A MAC is only
  `aabbccddeeff`, `aa:bb:cc:dd:ee:ff`, `aa-bb-cc-dd-ee-ff` or `aabb.ccdd.eeff` (`core/mac_address.py`): an IPv4 address such as
  `192.168.100.100` has twelve hex digits too and is no MAC (review of 2026-12-07; the same flaw sat in `find_client` and the ACI lookup).
* **Service.** `CatalystCenterClientDataService.find_clients(key, value)` in the file of the workflow step's service (one `_query` for
  both): `POST /dna/data/api/v1/clients/query`, views `Wired` **and** `Wireless`, window = the last 30 minutes (`LIVE_WINDOW_MINUTES`),
  filters one key (`macAddress` in colon form, `ipv4Address`, lowercase `eq`) plus `connectionStatus eq connected`, and follows full pages
  (up to 10). Every row is matched again locally, so a filter the controller ignores cannot return other clients. A **hostname is always
  read as a scan** (an equality filter cannot say `pc1.*`, and its case rules are unknown) and matched as `find_client` does: a name with a
  dot is the whole name, a short name also matches the first label of a fully qualified one (`pc1` finds `pc1.example.net`, never
  `pc10.example.net` or `pc1.example.net.other`).
* **Scan and completeness.** A hostname lookup, or a 400 for the key filter, reads the window page by page (10 pages of 500); the tool charges
  `COST_CLIENT_SCAN` (4) more of `ai-catalyst-read` first (refused: a fixed sentence for that source). Whenever the last page read is still
  full (a filtered or a scanned read) the answer carries `incomplete`, so a miss is not read as absence; the flags of every attempt count
  (a MAC read that stopped early is not undone by a later hostname miss).
* **Result.** Per match: `source_id`, `client_type` (Wired / Wireless), `mac_address`, `ip_addresses`, `hostname`, `vlan`, and the switch and
  `port` (wired) or the access point, `ssid` and `site` (wireless). `CatalystCenterClient` got these optional fields; the step ignores them
  and never copies the user a client authenticated as. An empty list is "not connected in the window", never "does not exist".
* **Gating.** Inventory **and** addresses switches before any request (MAC and IP are the key and the answer); `sources.catalyst_center:read`
  on every call by the reader; budget `ai-catalyst-read`, one slot per controller. No other permission, nothing is stored.
* **No duplicated code.** `core/mac_address.py` is now the only place that parses a MAC (`mac_chars`, `mac_digits`, `colon_mac`, `dotted_mac`).
  The ACI service, `interface_values`, the collect / CC client data steps, the client data repository and `classify_identifier` call it; the
  former `normalize_mac` (ACI, interface values), `workflow_steps/common/mac_address.py` and the private regexes of the repository and
  `client_data_tools.py` are gone.
* **Playbook `where-is-this-host`** (step 6 there): a **client** question, a bare address or any "now" question asks Catalyst Center live
  first, then the stored client data (a different switch or port means the client moved), Nautobot, Batfish, ACI, DNS; an explicit
  **server** asks ACI first and Catalyst Center live last. The prompt blocks follow the same rule without naming the other family's tools
  (G5).
* **Tests.** `test_catalyst_center_client_data_service.py` (live block), `test_ai_catalyst_center_client_tools.py`, `test_core_mac_address.py`,
  the playbook and prompt tests in `test_ai_playbooks.py`.
* **To verify on a real 3.1+ controller:** that `macAddress` / `ipv4Address` / `hostname` filter (else the scan runs), the `Wireless` view
  field names (`connection.ssid`, `location.siteHierarchy`, `hostname`, `type`), how soon a freshly started client appears (the 30 minute
  window is a guess), that `connectionStatus eq connected` is valid with both views, the response `cursor` beyond 500 clients.
