# Open TODOs: workflow steps

Deferred and unverified items of the workflow steps, the agents behind Route to Agent and the output parsers
(`doc/WORKFLOW-STEPS.md`, `doc/AGENT_INTEGRATION.md`). Same rules as `doc/OPEN_TODOS.md`: each entry says what the end state is and what blocks it.
Other open items: `doc/OPEN_TODOS.md` (platform, infrastructure, frontend) and `doc/OPEN_AI_TODOS.md` (AI assistant, Ask the Net).

---

## Workflow import: references of other objects (built 2026-12-17, unit-tested only)

Built: the importer now asks for every reference to an object of the source system (credentials, sources of nine types,
workflows, deploy workflow, saved inventories, Secret Manager connections, git repositories, templates the file does not carry),
preselects by name, offers "Leave empty, set later", links gallery workflows imported together, and warns about Nautobot-side
ids. Rules and the table of settings: `doc/HOWTO_BUILD_WORKFLOWS.md` "Exporting and importing workflows".

Open:
- **Browser pass done 2026-12-18** on the isolated stack (`doc/HOWTO_TEST_THE_FRONTEND.md` section 3): manual import with every
  reference kind (saved ids checked through the API), gallery import of both change-request workflows (the deploy link points at
  the workflow created first), Back after "Leave empty", export of an old canvas (names filled) and its round trip (all rows
  preselected), and a user without sources / credentials / git permission (permission message, no select, no retries). Not
  covered: a run of the change request (runs cannot execute on that stack), real Nautobot / Mattermost sources (the test
  sources point at `example.com`), and an import of the whole gallery at once. `GET /workflows/null` (422) on every builder load
  is older than this work.
- **Gallery files carry no names for git repositories** (no `git_repositories` list), so those rows have no preselection.
  `open-change-request.json` carries the placeholder `deploy_workflow_id` 999999 next to `deploy_workflow_name`; the other
  gallery files still carry `inventory_id` 1 / 3 and were not stripped: without an id the step falls back to its ad-hoc filter,
  and an empty filter may select every device (not checked in `preview_inventory`). Re-export them from a system that has the
  names, or decide how an empty filter must behave.
- **Review of 2026-12-17 (`doc/analysis/REVIEW.md`) fixed:** stale gallery choices and unanswered ids (now saved empty, never the
  file's id), reference defaults of run inputs (asked), failed lists (block instead of "leave empty"), per-file template
  ids in a batch, the stale template list and the "already exist" toast, an unmentioned template rebind (now stated),
  credentials without a sidecar (only global ones preselected) and the git category. Still only a warning: `run_inputs` of a
  `start-workflow` step (the kind of each input depends on the started workflow).
- **Name match only on exact, unique names.** Two workflows or inventories with the same name give no preselection.
- **Old ids from different gallery files are one namespace** (a remap is keyed by the old id, not per file); correct for files
  exported from one system, wrong for a mix of files from different systems.
- The importer does not check that a preselected credential has the type the step needs.
- A preselected credential that is the importer's own private one (sidecar owner = importer) is shown as such and not blocked.
- Not asked: `source_step_node_id(s)` (ids inside the same workflow).

---

## Set Default Attributes: Nautobot pickers and Ask at run (built 2026-12-08)

Unit-tested only. To check live:
- Tag and custom-field lists in Edit Defaults against a real Nautobot, in a browser.
- Writing a multi-select, boolean, integer and JSON custom field to a test device (Add to Nautobot / Update Device).
- A manual run with asked fields (confirm with Log Attributes), then a schedule with "Run now".

Known limits, deliberate for now:
- The interfaces list cannot be asked; answers apply to all devices of a run.
- Workflow properties and the schedule list show the step's node id, not its title.
- A boolean or integer value saved as text before this change stays text until the step's dialog is saved again.

---

## `run-command` with `parser: genie` parses every device in one shim request (found 2026-12-05)

**Status (2026-12-17): the silent failure is now visible (step 4 built); chunking (step 3) is not built and stays deferred.**
Summary: with `parser: genie` all successful devices of one step execution go to the shim in one `POST /v1/parse`, which
parses them one after the other. If that request is too slow or refused, every device of the step loses its Genie output.

**What the code does.** `workflow_steps/run_command/enrichment.py::enrich_with_genie` sends the raw output of **every
successful device** of the step in one `POST /v1/parse` (`PyATSShimService.parse_batch`, `services/pyats/client.py`). The shim
(`pyats-shim/app/parse.py`) parses the devices, and the commands of each device, strictly one after the other; one command may
take up to `PARSE_COMMAND_TIMEOUT_SECONDS` (30 s) before it is abandoned. The client waits once, for the pyATS source's
`timeout` (default 30 s, at most 120 s).

**What goes wrong when the request is too slow or refused.** A `PyATSAPIError` (timeout, transport, 5xx) or a
`PyATSValidationError` makes `enrich_with_genie` log a warning ("run-command genie parsing unavailable, skipping enrichment")
and return the devices **without any parsed output, all of them**. The step still ends `success`; since 2026-12-17 the run
also gets a `genie_parse_skipped` warning event (see "Done" below). The
shim keeps parsing the abandoned request to the end and throws the result away.

**Why it may matter.** Total time grows with devices x commands x parse time and nothing runs in parallel on the shim for this
endpoint. Rough, unmeasured estimate: about 50 devices with 3 commands at 0.3 s each already reaches the 30 s default, and one
large output (a routing table) adds seconds. Small runs (about 10 devices) are very likely fine.

**Not the same as `run_batched`.** `services/pyats/batch.py::run_batched` chunks `run_job`, which connects to devices;
`run-command` never does that (it uses Netmiko), so the old idea "use `run_batched` for `run-command`" does not apply.

**To investigate (in this order).**
1. Measure: parse N devices x M real command outputs (`show ip route`, `show interfaces`, `show version`, `show ip bgp
   summary`) against the lab shim, with N = 10, 50, 100, 200, and note where the default 30 s and the 120 s maximum are crossed.
   Read-only; no code change. Record the numbers here.
2. Check how often a real step has that many devices with `parser: genie` (the fan-out of the workflows in use).
3. If the limit is reached in practice: chunk the parse request (a helper next to `run_batched`: chunks of devices, a timeout
   per chunk that grows with the chunk, concurrency from the shim's `/health/pyats` limit, a failed chunk skips only its
   devices). That changes what a large run produces (parsed output for the chunks that worked, where today it is all or
   nothing), so it needs a decision, a red test first and a live check against the shim.
4. Independent of the chunking: surface the skipped enrichment in the run (a step warning or an outcome flag), because today
   only the log shows it. **Done 2026-12-17** as a run event (see "Done" below).

**Measurement (2026-12-06, step 1 above).** Against the lab shim container (Genie 26.10, Python 3.12, 10 CPUs), the real
`app.parse.parse_output` handler called in-process (no HTTP, no JSON transport) with synthetic `iosxe` outputs (Genie's
golden fixtures are not shipped in the image); every command parsed without an error. Three commands per device:
`show version`, `show interfaces` (48 ports), `show ip route`.

| Devices | Routes per device | Time of the one request | Per device |
|---|---|---|---|
| 10 | 500 | 1.9 s | 0.19 s |
| 50 | 500 | 9.9 s | 0.20 s |
| 100 | 500 | 19.3 s | 0.19 s |
| 200 | 500 | 38.6 s | 0.19 s |
| 10 | 5000 | 11.5 s | 1.15 s |
| 50 | 5000 | 59.4 s | 1.19 s |

Reading: the time is linear in devices (nothing runs in parallel). With ordinary tables the 30 s default is crossed at about 150
devices and the 120 s maximum at about 600; with 5000-route tables it is crossed at about 25 devices (30 s) and 100 (120 s). The
per-command 30 s limit was never reached. The earlier estimate (50 devices already at 30 s) was too pessimistic for access
switches and about right for core routers. Limits of the measurement: synthetic outputs and one OS, `show ip route` dominates
big runs, the client-side JSON encoding and the network are not in the numbers, and two sweeps may have overlapped for a short
time at the start (the numbers are linear, so this looks harmless; not verified). To repeat it: copy a generator of such outputs
into the container, `docker exec -w /app -e PYTHONPATH=/app pyats-shim python -u sweep.py`, remove the files afterwards.
Step 4 was done on 2026-12-17; steps 2 and 3 are not.

**Decision 2026-12-06: leave it as it is.** Reasoning (read from the code, not tested with a real fan-out): the size of a parse
request is the number of devices in one `run-command` execution. With fan-out on, every child runs the step with only its own
devices (`mode: per_device` = 1 device, `mode: chunked` = `chunk_size` devices) and sends its own `POST /v1/parse`;
`max_concurrency` only says how many children run at once and does not enlarge a request. So the problem occurs only **without
fan-out**, or with a **large `chunk_size`** (about 150+ devices with ordinary tables, about 25+ with 5000-route tables). The usual
setup (Get from Nautobot, fan-out, at most 10 devices at a time) is far below that: 1 device about 0.2 s, 10 devices 1.9 s (11.5 s
with 5000-route tables). **Not measured:** 10 children sending a request at the same moment; parsing is CPU-bound Python, so the
requests probably share about one CPU and each takes longer than alone (worst case about 2 to 12 s, still under 30 s).
**Revisit when:** a Genie step runs without fan-out on a big inventory, a `chunk_size` of 100 or more is used, or the worker log
shows "run-command genie parsing unavailable, skipping enrichment".

**Done 2026-12-17 (step 4).** When `enrich_with_genie` skips the enrichment (`PyATSAPIError`, `PyATSValidationError`,
unknown source), it now also emits one run event `genie_parse_skipped` (level `warning`) through `emit_run_event`
(`workflow_steps/run_command/enrichment.py::_report_genie_skipped`, same pattern as `backup_marker_missing`). The message
names the number of devices and the exception class, never the exception text; the step still ends `success` and the
devices stay `OK`. Test: `test_genie_infra_failure_emits_one_warning_run_event` in `tests/unit/test_run_command_executor.py`.
Not done: a step-level outcome flag (the run event is the only signal), and the event was not seen in a real run or in the
run view in a browser.

**Still open.**
- Step 2: how many devices the Genie workflows in use really send (only the maintainer knows).
- Step 3: chunking, only when a revisit trigger ("Revisit when" above) fires. Smallest shape if needed: one request per device or per
  chunk with `asyncio.gather` and a concurrency limit, as `enrich_with_ttp` already does per device; a failed chunk skips
  only its own devices. Open question: parsing is CPU-bound Python, so parallel requests may share about one CPU on the
  shim and gain little; measure before building.
- Not measured: 10 fan-out children sending a request at the same moment, JSON encoding and network time, real device
  output instead of synthetic output.

**Mitigations that need no code.** Raise the pyATS source `timeout` towards 120 s for sources used by big Genie runs; parse
fewer commands per step; use `textfsm` where it covers the case (it runs in the backend and has no request limit); watch the
log for "run-command genie parsing unavailable".

---

## Step failure shape and exception text (leftovers of the P-S / P-E refactoring, 2026-11-24)

What is done is in `doc/WORKFLOW-STEPS.md` ("Empty branch and step-level failure (D2)", "Which exception text a
failed device stores (P-E, D3)"). Still open:

- **SSH driver text of `run-command` (decided and done).** Both modes store the class name (a `ValueError` keeps its
  step-written text) plus the `FailureInfo`; the driver sentence of a failed result (`result.error`) is no longer stored,
  because it can name a refused line. The operator reads the cause from the failure record and the step's own log.
- **Step-level failure shape of the controller steps (decided and done).** The four steps that raised when the
  controller could not be read (`get-aci-devices`, `get-catalyst-center-devices`, `backup-aci-config`,
  `compare-aci-subnets`) now declare a `failure` handle and end on it (`common/controller_failure.py`): the context is
  unchanged (they add devices or write one result, so there is no device to mark), the summary is `"<APIC | Catalyst
  Center | Nautobot> request failed"` and the outcome carries the `FailureInfo` of the controller error. The other
  controller steps already fail per device. Configuration errors still raise. `backup-aci-config` ends on `failure` for a
  git error too (P-H, 2026-11-26); its other errors still raise.
- **`contact-the-ai` structure** (checked 2026-12-05, still open: `prompt.py::check_path` and `executor.py::_names_gap` both exist). The sharing check is split between `prompt.py::check_path` and
  `executor.py::_names_gap` (one module should own "what may this template read"). (The registry's `produces` is
  `[attributes]` since 2026-11-27, W10-11.)
- **Two failures with no kind yet** (checked 2026-12-05: `diff_checks.py` and `executor.py` still return both without `failure=`). `configure-replace-config` `diff_mismatch` and `confirm_not_pending` record no
  `FailureInfo` (pinned in `test_failure_record_wrapper_ratchet.py`); no kind in `models/failure.py` fits them.
- **`store-for-report` keeps its own loop** by decision (it already records a `FailureInfo` per branch and its repository
  rolls back); migrate it only if the runner gains a way to keep its fixed per-branch messages.

---

## `get-age-of-backup` step (built 2026-11-23, committed on `main`)

Newest git commit of the device's backup file -> `age_days` / `last_changed` / `commit_sha` in a separate bag (`output_bag`);
optional marker from Store in DB (`device_data_records.updated_at`) -> `marker_found` / `last_checked` / `checked_age_days`, one
`backup_marker_missing` warning event when markers are missing (`doc/WORKFLOW-STEPS.md`). Open:

- Used live by the user in workflow "Check Backup Age" (git age and marker, missing key checked) and confirmed working by the
  maintainer on 2026-12-17. Not recorded: whether that run had a device without a marker, so the `backup_marker_missing`
  warning event and `marker_found` = false in the run view may still be unseen.
- `DeviceDataRecordRepository.upsert` now always moves `updated_at` (changes what that column means for every Store in DB user: "last stored"). Documented 2026-12-17: `doc/WORKFLOW-STEPS.md` "Store in DB: what `updated_at` means" and the Store in DB Help tab; the dashboard Stored Data card (`services/dashboard/device_data_card.py`) also reads the date and was not checked for a visible change.
- Verified 2026-11-23: `{:gt(n)}` is false for `null`, so the gallery `check-backup-age` routes `marker_found` = false first and wires the age step's `failure`. The gallery `check-backup-age` now also wires `Get Nautobot Attributes` `failure` to a notification (confirmed by the maintainer 2026-12-17).
- Review (2026-11-23) fixed: literal pathspec, denominator of the missing-marker warning, empty rendered marker key, `parse_repository_id`, the gallery wiring and the constant marker.
- No `refresh_repository` switch (always pulls); no `marker_required` switch (a missing marker is a warning, not a failure). Both left out on purpose.
- Once seen, not reproduced: the editor did not draw a saved edge (`too_old` -> Notify) until the canvas was reopened after a run. If it
  recurs, note the steps, the console and the saved time (`workflows.updated_at`).

---

## `upload-binary` step (built 2026-11-21, committed on `main`)

Git file -> private snapshot -> device over SCP with MD5 before (local, optional `expected_md5`) and after (`verify /md5` with its own
`read_timeout`); shared code with `upload-config` in `workflow_steps/common/device_file_upload.py` (`doc/WORKFLOW-STEPS.md`,
"Uploading a binary"). All findings of the review are fixed. Unit-tested only (a fake device answers `dir` / `verify` /
`delete`). Open:
- **Live check** on a real Catalyst (SCP server on, a real image): free-space check, the identical-file skip, `overwrite`, the md5
  mismatch path with the `delete /force`, a `verify /md5` that takes minutes. Device writes: only on explicit OK.
- **`delete /force` syntax** is IOS / IOS-XE; NX-OS and others may need another form (the removal is best effort and reported).
- **Temporary disk space** (checked 2026-12-05: still no free-space check in `upload_binary` or `device_file_upload.py`). The snapshot needs the file's size free in the system temp directory (limit 4 GiB per file); no free-space
  check before the copy.
- **`source_path` is literal** (no `{placeholder}` templating, no per-device image by platform yet).
- **Browser check** of the panel and Help tab.

---

## Nautobot "from interfaces" modes: Update VLAN, Update IP Prefix, Update IP (built 2026-11-20, committed on `main`)

`update-nautobot-vlan` and `update-nautobot-prefix` add the device's location to the VLANs / parent prefixes of its interfaces;
`update-nautobot-ip` applies user-set values to every address of its interfaces (`doc/WORKFLOW-STEPS.md`, "VLAN step", "Prefix step",
"IP address steps"). Unit-tested; the VLAN mode was confirmed working by the product owner in the `test` workflow. Review fixes (all eight
findings) are in. Open:
- **Live write path.** Only reads were checked against a real Nautobot (assignment endpoints, shared-address check, dry-run diff,
  prefix lookup). Not yet run live: the writes of the prefix mode (`ipam/prefix-location-assignments/` POST / DELETE, PATCH), the IP
  mode (PATCH of status / dns_name / namespace move) and the VLAN / IP panels' final run. Do one reversible write per step.
- **IPv6 prefix lookup.** The canonical-form search is unit-tested only; the lab has no IPv6 prefix.
- **Shared-address rule.** Only `ipam/ip-address-to-interface/` rows are looked at; an address that is exclusive there but also a NAT
  or service address elsewhere is still updated. No live check with a really shared address (the lab has none).
- **No interface filter** for the IP mode (e.g. only `Loopback.*`); loopback, management and the primary IP are updated like any other.
- **Browser check** of the three panels (switch, dry run, per-address tokens, help text) is unit-tested with mocked queries only.
- **Cost.** Since the bag no longer decides, every VLAN / prefix of the device is read from Nautobot on every run (one read each).
  Fine for a switch; revisit if a device with thousands of VLANs shows up.
- **Credentials grid** (`credentials-table.tsx`, resizable columns): the width cap and table roles are in; there is no stacked
  small-screen layout (the product is desktop only).

---

## Client data (`collect-client-data`, `/client-data`, Ask the Net)

**Added:** 2026-11-07 · **Area:** `backend/workflow_steps/collect_client_data`, `backend/routers/client_data.py`,
`backend/services/ai_assistant/tools/client_data_tools.py`, `doc/CLIENT_DATA.md`, `doc/AI_TOOL_CHAIN.md` §48

- **UI page (not built, decided 2026-11-07: not needed for now; checked 2026-12-05: there is still no client-data route under `app/(dashboard)`).** A page to search by MAC, IP, hostname, device, VLAN or VRF, with the
  history of a value, the coverage of the collected devices and a switch for uplink rows. The REST API is there (`GET /client-data`,
  `/client-data/history`, `/client-data/devices`, permission `client_data:read`). It needs a route stub, a feature folder, query keys and
  hooks (`useClientDataQuery` and friends, TanStack Query), a sidebar link shown only with the permission, and `hasPermission` for it in
  `frontend/src/lib/permissions.ts`.
- **Live checks.** The step ran on a lab IOS router and switch (no NX-OS, no VRF with entries; the per-VRF status in `client_data_collections.vrfs` is unit-tested only). Open: NX-OS output, a larger network, `show vrf`
  on very old IOS, ARP volume on big L3 cores (`read_timeout`), the panel in a browser, and the Ask the Net tools with a real model (the
  maintainer runs it with their own key; record the result in `doc/AI_TOOL_CHAIN.md` §48).
- **LLDP/CDP uplinks, `find_host` (removed 2026-12-01) and the "Find the IP address X" playbook/prompt change: checked live** by the maintainer in their lab
  (2026-11-08, it works). The lab is IOS only and has no port-channel. Still open: NX-OS output, port-channels (the channel summary
  parsing and matching a bundle such as Po1 through its member ports), VPC, FEX, breakout and stack port names, a larger network, other CDP capability wording, and a busy access port (a hypervisor, a hub) that advertises nothing, which the
  MAC-count rule (`mac_count`) still guesses (`doc/CLIENT_DATA.md` "Uplinks and the likely location").
- **Not built:** the IPv6 neighbour table (`show ipv6 neighbors`) and other platforms than Cisco IOS, IOS-XE and NX-OS (open, skipped for now).

---

## Update Cable (`update-nautobot-cable`, built 2026-12-30, committed on `main`)

- **Live checks.** On Nautobot 3.3.2 only a dry run, a create, a keep and a delete of one plain cable
  passed, with a hand-written neighbor row. Open: a run on real `show cdp neighbors detail` output,
  `replace` and `sync` with writes, Nautobot 3.2.x (and 3.1), and a breakout cable.
- **Parser.** The ntc-templates parser of the short `show cdp neighbors` can split the platform column
  wrongly (`Linux Uni Eth 0/1` gives the port `Uni Eth 0/1`). The step fails the device; use `detail`.
- **Not built.** LLDP as a source (the planner takes neutral links, so it can be added).
- `doc/WORKFLOW-STEPS.md` "Cables: `update-nautobot-cable`".

---

## Nautobot cabling (`get-nautobot-attributes` cables, Ask the Net `connected_to`)

- **Live checks.** Not run against a server: the filter `has_cable` (`{ interfaces(device_id: ["<id>"],
  has_cable: true) { name } }`, used by `list_interfaces(cabled_only=true)`), the 3.2 cable selection of the
  step end to end, a cable through a patch panel, and a breakout cable (3.2 shows one far end only).
  `doc/AI_TOOL_CHAIN.md` §44, `doc/WORKFLOW-STEPS.md` (Get Nautobot Attributes).
- **Decision.** The MCP `get_device` returns cable labels (free text) with no content gate, like interface
  descriptions. Gate or drop them there if MCP output should be treated as untrusted text.
- **Version support.** Cable layout is chosen by `(major, minor) >= (3, 2)`; Nautobot 2.x is not supported.
  A later release that changes the cable fields again needs a new layout in `attribute_bag.py`.

---

## Run Workflow step (`start-workflow`) and child runs

- **Live verification.** Built and covered by unit and render tests, not yet run end to end: a backup
  workflow (Get from User -> Get Nautobot Attributes -> backup steps) called from a change workflow, in
  both run modes, with a failing backup, a timeout, and cancelling the parent mid-wait. The two new
  `workflow_runs` columns (`parent_run_id` self FK, `ancestor_workflow_ids` JSON) have only been checked as
  generated SQL (`test_auto_schema_parent_run_fk.py`), not applied to a real PostgreSQL.
- **Pre-run validation of the target** (checked 2026-12-05: `workflow_validation_service.py` has no `start-workflow` rule). That the target reads `devices_input` in an enabled Get from User
  step, and that no required input is left empty, is only checked when the step runs. A Tier 1-3 finding in
  `WorkflowValidationService` would show it before a run starts (the builder panel already warns).
- **Inputs are validated before any child starts.** `start-workflow` resolves the run inputs of every group (one
  per device in `per_device` mode) in one pass (`child_runs.validate_child_inputs`) before the first run is started, so a bad
  input of a later group starts nothing. A dispatch problem (engine down) is still found only while starting: it fails that
  group and the later ones, and the runs already started keep running. The step sees the engine only as
  `EngineUnavailableError` (`child_runs.start_child` translates the service's 503), not as an `HTTPException`.
- **Waits are in-process.** The wait holds a worker slot and is lost on a worker restart; the started runs
  are not. A durable wait belongs to the orchestration layer (see the Wait & Run gate), not to a step.
- **AI assistant** (checked 2026-12-05: nothing in `services/ai_assistant` names `start-workflow`). `propose_workflow` has no way to pick the target workflow of a Run Workflow step by name;
  the step is in the registry, but a plan would need a real workflow id from a tool result.

---

## Route to Agent (`route-to-agent`, `/agent`)

Built 2026-10-22 (`doc/AGENT_INTEGRATION.md`); committed and on `main` (checked 2026-12-05: the step, `get-from-agent` and all three agents).

- **Live verification.** Covered by unit suites, backend↔agent interop tests (real HTTP socket, Redis through
  `fakeredis`) and a built agent image answering the backend client; the HTTP transport was confirmed end to end by the
  product owner (2026-10-22). Not yet done: the Redis transport live, and a browser pass over
  Settings → Sources → Agents and the step panel, and a run against the real `manus-redis` with an
  `agents.acl` user (the generated ACL file in `docker/redis/start.sh` was tested in throwaway containers only,
  not by recreating the stack's `manus-redis`). Needs the isolated stack (`doc/HOWTO_TEST_THE_FRONTEND.md`).
- **`agent/ping-range` (built 2026-11-15, committed on `main`).** Verified: unit suites, a built image over the real encrypted HTTP
  protocol, and the product owner's Test connection and a workflow run on Docker Desktop. Not yet verified: a scan of a real
  LAN range on a Linux host (Docker Desktop is behind NAT), the Redis transport, `resolve_dns` against a real resolver with
  a black-holed nameserver (the 15 s budget is tested with fakes only), and `read_only: true` without a tmpfs (a smoke test of
  the built image is still the check). Known limit: a directed broadcast in a dash range is not recognised. The review
  was fully addressed.
- **`agent/reachable-ip-inventory` (built 2026-11-15, committed on `main`).** Verified: unit suites (100 % of the new modules), the
  built image over the real encrypted HTTP protocol against a fake GraphQL server, `docker compose config` and the route
  priority with two networks. Review findings (host policy for the URL and resolved addresses, refused prefixes not echoed,
  unusable PTR names fall back to the address, `.dockerignore`, Dependabot) are fixed. Not yet verified: a real Nautobot
  (the `prefixes(tags: [String])` filter with the variable form, token permissions, paging with `limit`/`offset`), a scan
  of a real LAN from a Linux host, a workflow run Get from Agent -> next step, and a build behind the production proxy.
  **Reverse DNS in production:** on the user's Docker host `gethostbyaddr` of a public address works but of a LAN address
  fails with `herror` errno 2 (a failed lookup, not "no record"); the fix to try is `dns:` in the compose file pointing at the
  LAN's DNS server; the rebuilt agent logs the reason per scan. Known limit: a tagged `/16` is pinged including the broadcast
  address of each `/24` inside it. `ping-range` is still missing from `.github/dependabot.yml` (checked 2026-12-05: `example-agent`, `get-ip-addresses` and `reachable-ip-inventory` are listed).
- **Secret rotation without a gap.** Accept two secrets (current and previous) on both sides for a window;
  today the credential and `MANUS_AGENT_SECRET` must change together.
- **Pull transport.** The agent polls the app over HTTPS, so a remote agent needs no access to Redis. Needs a
  machine-facing API (token auth, queue state) on the backend; `AgentTransport` already leaves the room.
- **Redis over TLS for remote agents.** The repository does not configure it (no certificates to ship);
  today it is the operator's decision (VPN, `rediss://`, TLS proxy).
- **Persistent replay protection** on the agent, for example a small file or Redis `SET NX` for the Redis
  transport; rejected for now because "refuse anything older than the process" drops queued requests.
- **Batching** several devices per call, for fan-outs of hundreds of devices; templating inside `params`
  (deliberately not: another evaluation path).
- **Picking an agent needs `sources.agent:read`.** The step editor uses `GET /sources/agent`, so workflow
  editors without that permission get a 403. The editor now says so ("You don't have permission to list agents",
  naming `sources.agent:read`) instead of "No agents configured yet", and keeps the saved agent visible. This matches the other source types (a step editor needs that source
  type's read permission; `GET /sources/nautobot/configured-sources` is gated by `sources.nautobot:read` too,
  it only avoids `settings:read`). Optional: a minimal listing (id, transport) gated by `workflows:write` would
  also keep agent URLs and credential names from workflow editors.
- **Editor mirror of the secret-path rules** (checked 2026-12-05: still no `secret_path` in `config.ts`). `route-to-agent/config.ts` mirrors the destination, handler and
  output-key rules but not `secret_path_problem`; a secret path fails the step at start instead of in the editor.
- **DNS re-check on the call path** is deliberately skipped like for every source (`doc/SECURITY-NOTES.md`).

---

## Wire Batfish Routing Table/Path Check/ACL Check results into per-device templates

**Added:** 2026-09-15 · **Area:** `backend/workflow_steps/batfish_routing_table`,
**Checked 2026-12-05, still open:** the three executors still only update `context.metadata`.
`batfish_path_check`, `batfish_acl_check`, `backend/services/workflow_context`

### What we have

Extract Facts, Get OSPF Facts, Get BGP Facts, and Batfish Node/Interface
Properties all write into `DeviceContext.parsed[node_id][output_key]`, so their
output is reachable from `route-on-attribute` and `render-jinja-template` via
`parsed['<node_id>'].<output_key>` (see
`doc/BATFISH_INTEGRATION.md` "Extract Facts" / "Batfish OSPF Facts" and
`jinja-help-dialog.tsx`'s "Batfish (per-device steps only)" section).

`batfish-routing-table`, `batfish-path-check`, and `batfish-acl-check` do
**not** — each stores its result only as one workflow-level artifact plus a
`WorkflowContext.metadata[f"{node_id}.{output_key}"]` pointer (see
`doc/BATFISH_INTEGRATION.md` "Batfish Routing Table" → "Result storage" for
why: every existing `artifact_service.store()` call site is per-device, and
a routing table/reachability/ACL answer is one table covering every queried
node, not naturally splittable per device). Confirmed by reading all three
executors: none of them ever call `device.model_copy(update={"parsed": ...})`.
This was flagged while fixing the Template Editor's `batfish` preview
variable, which had been (incorrectly) modeling these three steps' output as
if it were already usable in a template — see that doc section's "Bug found
and fixed" writeup and the "Open items" entry right below it.

### Original goal

Let a template (`route-on-attribute` or `render-jinja-template`) reference
Routing Table/Path Check/ACL Check results per device, the same way it can
already reference Extract Facts/OSPF/BGP Facts results.

### Why it's deferred

It's a real design question, not a mechanical fix: these steps run one
Batfish call for potentially many nodes' worth of rows (a routing table) or
a single flow-level answer with no device dimension at all (path/ACL check
against one start/end node pair) — there's no existing precedent in this
codebase for splitting one workflow-level answer back onto N devices'
`.parsed`, unlike the "one call already grouped by node" shape the
combined-facts/property engines rely on (`group_rows_by_node`). Doing this
properly likely means either (a) grouping routing-table rows by `Node` and
writing `parsed[output_key]` per matching device — mirroring
`batfish_properties.py`'s `_enrich_devices`, with the same "devices outcome
replaces the device list" tradeoff already accepted for the other Batfish
steps — or (b) leaving path/ACL check's single flow-level answer as
workflow-metadata-only (there's no per-device dimension to attach it to) and
scoping this to Routing Table alone. Needs a decision on which, and whether
it's worth the design cost, before writing code — explicitly out of scope
for the Template Editor bug fix that surfaced this gap.

### When we revisit

Only if a real workflow needs to branch or render per-device on a routing
table / reachability / ACL result — the run-detail viewer
(`batfish-result-panel.tsx`) and the Template Editor's ad-hoc preview (now
clearly marked preview-only) may be sufficient on their own otherwise. If
picked up: start with Routing Table only (it has a real per-node `Node`
column to group by, unlike Path/ACL Check), reusing
`workflow_steps.common.batfish_properties.group_rows_by_node` and the same
`devices`-outcome-replaces-the-list contract already established for
OSPF/BGP Facts and Node/Interface Properties, so behavior stays consistent
across all Batfish steps rather than introducing a fourth pattern.

---

## Expose Git Status results as device attributes (for route-on-attribute / templates)

**Added:** 2026-10-07 · **Area:** `backend/workflow_steps/git_status`,
**Checked 2026-12-05, still open:** `workflow_steps/git_status` does not write `device.parsed`.
`backend/workflow_steps/common/git_workflow_step.py`

### What we have

`git-status` routes on three outcomes (`clean` / `dirty` / `failure`) and stores its
full result (`reasons`, `modified_files`, `untracked_files`, `ahead_count`,
`behind_count`, …) in run-level `WorkflowContext.metadata["{node_id}.git_operation"]`.
That location is **not reachable** from `route-on-attribute`, Jinja `{bag.field}`
placeholders, `update-attribute` or `log-message`: attribute-path resolution
(`services/workflow_context/attribute_path.py`) only reads
`DeviceContext.attribute_bags`, never `WorkflowContext.metadata` (see
`doc/WORKFLOW-STEPS.md` → "Making values usable by steps"). So a workflow can
only branch on the coarse outcome (tunable via the `check_*` switches), not on one
specific reason or on a count such as `behind_count > 0`.

### Original goal

Let a workflow route or render on individual Git Status findings, e.g. "behind
origin but not ahead", or include `reasons` in a notification template.

### Why it's deferred

Undecided whether it is worth it. The idea: also write a compact summary into
every device's attribute bag (e.g. `git_status.clean`, `git_status.reasons`,
`git_status.ahead_count`, `git_status.behind_count`). Trade-offs to weigh:

- The result is per repository, not per device, so the same values get copied
  onto every device (same "one answer, N devices" shape as the Batfish
  Routing Table entry above).
- Needs a bag name that does not collide with existing/reserved bags (`parsed`,
  `run_input` are reserved), and file lists should stay out of the bag (size).
- `check_*` switches plus the three outcomes may already be enough.

### When we revisit

Only if a real workflow needs to branch or render on a specific reason/count.
Then: in `workflow_steps/git_status/executor.py`, write the summary via the shared
attribute-write helper (not a flat dotted key; use
`services.workflow_context.node_result` conventions for nesting), keep the
`git_operation` metadata as is, add a `produces`/Help-tab note, and cover it
with an executor test plus a `route-on-attribute` path-resolution test.

---

## Network discovery (`discover-network` step, playbook `walk-the-network`)

- **Live checks.** Unit-tested only (`doc/WORKFLOW-STEPS.md` "Discovering the network", `doc/AI_TOOL_CHAIN.md` §52). Not run against devices: real
  CDP detail output per platform, the platform / software-line to driver mapping (a virtual IOS switch reports `Linux`), `cisco_xe` login to such a
  device, logout per device on a live pool. Not run: a released walk workflow end to end and a real model following the playbook.
- **Credential exposure.** CDP is unauthenticated: a device inside the permitted prefixes can name any management address in them and is offered
  the step's SSH credential. Mitigated by narrow prefixes, a read-only credential and the operator switch; not removable.
- **Not built.** LLDP fallback, non-Cisco platforms, per-device credentials, stored walk history (the result lives in the run), Nautobot as a platform
  fallback for devices whose CDP gives no software text, a UI for the per-device `parsed.<node>.discovery` neighbour lists.
- **Released-workflow free IPv4** (checked 2026-12-05: `production_guards.py` still refuses `ALLOW_NETMIKO_ARBITRARY_HOSTS` outside development) (`doc/AI_TOOL_CHAIN.md` §16.10) still needs `allow_netmiko_arbitrary_hosts`, which startup refuses outside
  development: that path cannot work in production (the same trap the first version of the step fell into).

---

## `enrich-attributes` step and the shared file-source root

Built 2026-11-19, unit-tested only (backend 41 + helper 4 tests, panels tested with a mocked picker). Open:
- **Live run.** A real workflow with Nautobot devices and a CSV in the export directory and in a git repository; the attribute picker dialog in the browser; a stale read (`allow_stale_repository`, which needs `refresh_repository` on) showing its warning event.
- **Fan-out without a pull (2026-11-20, unit-tested only).** `refresh_repository` (default off) reads the local clone without a pull or a status check, so a fan-out of 10 children no longer queues behind pulls (deliberate, `doc/WORKFLOW-STEPS.md`). Not yet run live: a 10-device fan-out with the git source and the `git_not_refreshed` run event in the run view; the "Timed out after 90s" message should be gone. Also open: an integration test with a real Redis that cancels inside `git_repo_lock` and checks the key is released (`async_scope` is only tested with an in-memory probe); an optional per-run cache of the parsed CSV so children do not each read the file.
- **Strict git readers** (checked 2026-12-05: both still call `git_checkout` without `allow_stale`). `set-default-attributes` (`workflow_steps/set_default_attributes/git_source.py`) and `get-git-devices` (`services/git/device_service.py::fetch_devices`) call `git_checkout` without `allow_stale`; the option would need an executor flag, `get_config`, a registry entry and the `GitSourceConfigPanel` switch.
- **`get-from-config`** (checked 2026-12-05: `_load_git_repo_for_search` still in its executor) checks the repository out with its own `_load_git_repo_for_search` (it needs the repository dict as well as the directory); move it to `file_source_root.py` if that shape can be shared.
- **`read-from-file`** has the same sealed-secret and empty-value merge behaviour the `enrich-attributes` review fixed (a column or key landing on a sealed envelope with `overwrite` on; `git_repository_id` coerced with `int()`); not changed, since the step was out of scope.

---

## Parser templates: TTP and custom TextFSM (2026-12-08)

- **Not verified with the user's templates:** the 48 templates in `ttp/` have not been run through the hardened
  shim (no processes, no file writes since 2026-12-08).
- **Deferred by decision:** TTP in Ask the Net and in the template editor preview; choosing a TTP template by platform
  and command (it is picked per step).
- **Unverified:** `ttp-shim-ci.yml` and the new audit job have not run on GitHub yet.

---

## checkmk-sync agent: live checks open (2026-12-09)

`agent/checkmk-sync/` (compare_device, sync_device, get_from_checkmk, is_in_checkmk; code ported from cockpit-ng) is built, unit-tested and
smoke-tested in its image against fake Nautobot / CheckMK servers. `get_from_checkmk` and `is_in_checkmk` were confirmed working live by the
user (2026-12-13; example workflows in `contributing-data/workflow-gallery/`); the review fixes after that check (host policy of the
rows, strict CIDR, list timeout, attribute masking) are unit-tested only. Still open: a run against the real Nautobot and CheckMK (read-only compare first, then one test host),
golden parity with cockpit on real device JSON (same device in, same normalised config out), the Redis transport, the workflow in the builder,
and exporting the cockpit priority rules into `config/checkmk/priority_rules.yaml`. Decide whether to add a separate `activate_changes`
handler (activation is global; per-device activation in a fan-out is wasteful).
