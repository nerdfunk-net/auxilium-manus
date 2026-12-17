# AI tool chain: Batfish tools

Parse diagnostics, device names, large interface tables, device and IP listings and `get_device_facts`.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 32. Snapshot parse diagnostics: `get_snapshot_parse_issues` (2026-11-02)

**Why.** Batfish marks interfaces inactive ("no dependencies") and the user had no way to see what it had
reported while reading the configs. The tool answers "show me the parsing errors / the parser output of the
last snapshot" with the three questions of the pybatfish script: `fileParseStatus`, `parseWarning`, `initIssues`.

**Layers.** `BatfishService.parse_warning` / `init_issues` (new, no parameters, like `file_parse_status`) →
`query_parse_warnings` / `query_init_issues` (`query_helpers.py`; the generic allow-list is unchanged) →
`BatfishPreviewService.run_parse_diagnostics` (returns `ParseDiagnostics`; the questions run one after the
other; one that fails is listed in `unavailable`, all failing raises) → `DbBatfishReader.snapshot_diagnostics`
(one `sources.batfish:query` check and one `batfish-query` rate-limit charge; the same row cap) →
`get_snapshot_parse_issues` in `tools/batfish_tools.py`, shaped by `shape_parse_issues`
(`tools/batfish_shaping.py`).

**Input.** `network`, `snapshot` (default newest), `source_id` as for the other Batfish tools, plus
`section` (`all` | `files` | `warnings` | `issues`) and `include_passed` (also list files that parsed fine).

**Result.** One table of problem rows (`Section`, `File_Name`, `Nodes`, `Status`, `Format`, `Line`, `Message`,
`Count`, `Text`) with the usual preview and handle, and a `summary` that always covers all three answers
(files by status, warning count, issue count). Repeated warnings collapse to one row per (file, message) with
the first lines (at most 10) and a count. File names are mapped to device names through `fileParseStatus`.

**Data classes.** Addresses (B) to use the tool at all. The offending config line (`Text`) and the issue
`Details` quote the config, so they need the content opt-in; then the table (and its handle) needs content and
addresses, as for interface descriptions. Without it the model is told what is withheld.

**What it does not promise.** A clean answer does not explain an inactive interface: "no dependencies" usually
means a missing parent interface or port-channel member, which Batfish does not always report as a warning. The
prompt and the empty-result note send the model on to `get_interface_properties` (`Active`).

**Not verified live.** Column names (`File_Name`/`Status`/`File_Format`/`Nodes`; `Filename`/`Line`/`Text`/
`Parser_Context`/`Comment`; `Source_Lines`/`Type`/`Details`) come from the question definitions, not from a
real answer; the shaping leaves out what is absent. Check against the lab snapshot with the inactive
interfaces and compare with the output of the pasted script.

## 33. Device names: Batfish hostname vs Nautobot full name (2026-11-02)

**Problem.** Batfish names a node after the hostname in the config (lower case, usually without a domain:
`lab`); Nautobot names the device by its full name (`LAB.local.zz`). A name from the user or from a Nautobot answer
was therefore not found in Batfish, and a Batfish name was not found by `get_device` (exact match only).

**Rule (`services/ai_assistant/node_names.py`, pure).** Two names are the same device when they are equal ignoring
case, or when one is the other followed by a domain (`lab` / `lab.local.zz`). Different domains
(`lab.a.zz` / `lab.b.zz`) are different devices. An exact match wins over a domain match. A name that fits several
nodes is **ambiguous and is never guessed**; a name that fits none comes back with close names.

**Batfish side (first).** `DbBatfishReader.query` rewrites the device names in `nodes`, `node`, `start_node` and
`end_node` to the node names of the snapshot before anything reaches the coordinator. The node list is a
`nodeProperties` question asking for the node column only, cached per (host, port, network, snapshot) for 5 minutes
(`NODE_CACHE`; snapshots can be re-created under a name). The query then runs on the snapshot the names were checked
against. The rewrites are returned as `nodes_resolved` (asked -> used) in every Batfish tool result that has one.
Unknown or ambiguous names are an input error listing the candidates. If the node list cannot be read the query goes
ahead unchanged (it reports the real problem); an empty node list rejects nothing.

**Nautobot side.** `libs/nautobot_read` `_device_by_name` (used by `get_device`, `device_name` and the IP lookups,
so the MCP server gets it too) tries the exact name, then the name ignoring case (`name__ie`), then as the start of a
full name (`name__isw` with a trailing dot). A short name in two domains is `AmbiguousNameError` with the ids. A miss
says what was tried. `list_devices` was already substring based (`name__ic`).

**Prompt.** One paragraph in `GENERAL_PROMPT` (pass the name as the user wrote it; `nodes_resolved`; ask when
ambiguous) and one sentence in `NAUTOBOT_PROMPT`.

**`get_device_name_matches`** (`tools/device_name_tools.py`; inventory (B); offered only with both Batfish and
Nautobot access; named with the `get_` prefix because the read-tool rule pins prefixes). Input `name` plus optional
`network`, `snapshot`, `source_id`. It returns both spellings with a status per side. The Nautobot lookup uses the name
as given only: the short Batfish node `lab` carries no domain, so it matches `LAB.other.zz`, but Nautobot must not
answer with `LAB.local.zz` for that.

**Not covered.** Names that do not follow `hostname.domain` (config says `sw-lab1`, Nautobot `lab1-sw...`). Nothing
automatic can match them; that needs an explicit mapping, for example a Nautobot custom field with the Batfish node
name. **Not verified live:** the `name__ie` / `name__isw` GraphQL filters (the lib already uses `name__ic`), the
`nodeProperties` call with `properties="Hostname"`, and the model's use of `nodes_resolved`.

## 34. Devices with hundreds of interfaces (2026-11-02)

**Finding.** The Batfish side has no pagination: `BatfishService._answer` takes the whole answer (cut at
`MAX_PREVIEW_ROWS` = 5000). What the model saw as "truncated" was our own preview: `publish_table` shows
`PREVIEW_ROWS` = 20 rows with `truncated: true` and keeps the table behind a handle, and `query_result` /
`fetch_slice` return at most 20 rows per call, so 300 interfaces meant about 15 calls. Checked by feeding a synthetic
answer through the real tool code (15, 300 and 6000 interfaces). The Nautobot side had a separate hard cap:
`get_device` returned at most `MAX_INTERFACES` = 100 interfaces with no way to see the rest.

**Batfish: summary and status filter.** `get_interface_properties` now returns, next to the rows, a `summary` over
every interface (`total`, `active`, `inactive`, `admin_down`, `inactive_but_admin_up`, `by_switchport_mode`) and
`summary_complete` (false when the Batfish row cap cut the answer, so the counts are a lower bound). The new `status`
input (`all` | `active` | `inactive` | `admin_down` | `inactive_but_admin_up`) narrows the rows (and the handle) while
the summary still describes the whole device; a filter note says "n of total". `inactive_but_admin_up` (Active false,
Admin_Up true) is the "no dependencies" case from §32: configured up, deactivated by Batfish. Pure functions
`summarize_interfaces` / `filter_interfaces` in `tools/batfish_shaping.py`; a row without the `Active` column never
matches a state that needs it. The prompt tells the model to answer counts from the summary and never from the 20 rows.

**Nautobot: `list_interfaces`.** New lib query `dcim.list_interfaces(device, name_contains, limit, offset)` (device by
name or id, with the name matching of §33; interfaces fetched as a bounded top-level page, filter `name__ic`), and an
assistant tool of the same name (addresses-class like the interfaces in `get_device`, so it answers with the
not-shared marker before anything is sent; `limit` at most 50 so a page fits the output cap). `get_device` now says
"use list_interfaces" when `interfaces_truncated` is true. Not yet exposed through the MCP server.

**Not verified live.** The Batfish `Active` / `Admin_Up` / `Switchport_Mode` columns on a real answer (the shaping
tolerates absent ones), the Nautobot interface filter `name__ic`, and stable ordering across pages (Nautobot's default
interface ordering is assumed). A real device with hundreds of interfaces, or a generated config with a few hundred
interface stanzas loaded as a snapshot, would settle them.

## 37. Listing the devices and IPs of a snapshot (2026-11-02)

**Problem.** No tool listed the devices or the IP addresses of a snapshot. The nearest ones were slow:
`get_device_facts` calls pybatfish `extract_facts`, which runs seven questions (`nodeProperties`, `interfaceProperties`,
two BGP, three OSPF) with every property for every node, and still returns no IPs; `get_interface_properties` has one
row per interface (hundreds per device), shows 20 at a time and only `Primary_Address`, so the model paged a stored
table with many tool steps.

**`list_snapshot_devices`.** `BatfishPreviewService.run_snapshot_devices` asks `nodeProperties` for two columns
(`Configuration_Format, Domain_Name`) and `ipOwners` once, and `shape_snapshot_devices` folds them into one record per
device (distinct-address counts, inactive count, interfaces with an IP, a sample of at most `MAX_IPS_PER_DEVICE` = 10
addresses, numeric order; `IP_Count` and `IPs` use the same unit, so `IP_Count > len(IPs)` really means more
addresses). A device with hundreds of interfaces is still one row. `DbBatfishReader.snapshot_devices` makes one permission
check and one charge, rewrites device names like the other tools (§33) and pins the snapshot. The tool needs the
inventory opt-in; the IP question is only asked, and the IP columns only shown, with the addresses opt-in (the table is
addresses-class then). A failing `ipOwners` question is named (`unavailable_sections`), no devices means no answer.

**`get_ip_owners`.** `ipOwners` was already on the generic allow-list; it is now a typed kind (`ip_owners`) with a
validated `ip` (address or prefix, normalised with `ipaddress`), `duplicates_only` and a node filter applied to the rows
(the question has no node parameter). See §38 for how the filter and the row cap interact.

**Prompt.** Lists devices/IPs with these two tools and says not to use `get_device_facts` or `get_interface_properties`
for that.

**Step 3** (`get_device_facts` on `nodeProperties`) is done: see §39.

**Not verified live.** The `ipOwners` columns (`Node`, `VRF`, `Interface`, `IP`, `Mask`, `Active`; `Mask` as a prefix
length), the `nodeProperties` call with `properties="Configuration_Format, Domain_Name"`, and the speed gain itself.
The timing log (§36) shows the real durations: compare one question before and after.

## 39. `get_device_facts` on one `nodeProperties` question (2026-11-02)

**Why.** `extract_facts` (pybatfish `get_facts`) asks seven questions (`nodeProperties`, `interfaceProperties`, two BGP,
three OSPF) with every property for every node and then builds a dict. Every fact the tool offers (`FactKey`) is a plain
`nodeProperties` column, and the other six answers were thrown away by the shaping.

**What changed.** `DbBatfishReader._run_facts` asks `BatfishPreviewService.run_node_properties` once, restricted to the
requested columns (`properties="Hostname, Logging_Servers, ..."`; the tool passes its `facts` list, the reader refuses
any name that is not in `FACT_KEYS`, so key material such as `IKE_*` / `IPsec_*` is never requested, not just never
shown; no list means all offered facts). `facts_from_node_properties` (pure, `services/batfish/node_facts.py`) applies the cleanup
`extract_facts` does after the same question: drop the `Interfaces` column, remove Batfish-constructed names (strings
starting with `~`) from list values. Raw rows are flat, while `extract_facts` files servers under a section
(`Syslog`, `NTP`, ...); `_node_facts` already reads both, and a parity test pins that a flat and a sectioned record
shape and summarise identically. A test through the real `BatfishService._answer` with a pandas frame covers the path.

**Safety net.** If the `nodeProperties` question fails with a Batfish API error (the column names were not checked
against a live coordinator), the reader logs a warning (`falling back`) and answers with the old `extract_facts` path.
A question that cannot be answered because a device does not exist (`BatfishAnswerFailedError`) and a bad request
(`ValueError`) are not retried through the slow path.

**Check live.** Ask the same facts question twice (before the change is deployed it is `extract_facts`) and compare the
timing log (§36): `tools=` should drop. If the log shows `nodeProperties for device facts failed ... falling back`, the
column names or the `properties` format need a fix; the answer is still correct but slow.
