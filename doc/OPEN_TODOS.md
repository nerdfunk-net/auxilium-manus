# Open TODOs

Running list of known, deliberately-deferred cleanups. Each entry says what the
end state should be and what is currently blocking it, so a future session can
pick it up without re-deriving the context.

---

## Stored canvas JSON is spread onto the DOM by React Flow (found 2026-12-15, HIGH; frontend allow-list done 2026-12-15, uncommitted; backend model open)

Found in the review of the React Flow 13 update (`doc/analysis/REVIEW.md`, finding 3). It is **not caused by**
that update and needs its own change. Read from the library source, **never exploited or run**.

What happens:
- The backend stores `canvas_nodes` / `canvas_edges` as untyped `list[dict[str, Any]]` (`backend/models/workflows.py:83-96`),
  so any field a writer sends is kept.
- The frontend casts that JSON to nodes and edges and keeps unknown fields: `migrateCanvasState` returns the node as is, or
  `{ ...node, data }` (`utils/migrate-canvas.ts:136`); `canvasFromWorkflowResponse` is in `utils/apply-loaded-workflow.ts`.
- React Flow 13.1.0 spreads `node.domAttributes` onto the node wrapper `<div>` and `edge.domAttributes` onto the edge `<g>`,
  and merges `node.style` into the wrapper style. The TypeScript type omits `dangerouslySetInnerHTML` and the event handlers,
  but that omit does not exist at runtime. A saved node with `domAttributes.dangerouslySetInnerHTML` (HTML such as an
  `<img onerror=...>`) would be rendered by React in the builder of everyone who opens that workflow: another editor, a shared
  workflow, an imported file. Not checked: whether 12.12 does the same (the review says yes since 12.8; `node_modules` now holds 13).
- `node.style` is a smaller problem of the same kind (CSS injection, for example a remote image on the card).
- Only the builder is affected; the workflow runner does not mount React Flow.

**Done (frontend):** `utils/canvas-allow-list.ts` is applied in `migrateCanvasState` (a stripped canvas counts as migrated, so it is
saved clean) and in `canvasPersistPayload`; `style` keeps only numeric `width`/`height`; tests in `canvas-allow-list.test.ts`
(mutation-checked). The import path is covered too: `parseWorkflowExportFile` and the payload of
`executeWorkflowImportSave` run the same allow-list (file import and gallery). Not browser-checked. Still open: the backend model below, and workflows already stored are only cleaned
when someone opens and saves them.

End state:
- An allow-list of node and edge fields, applied when loading (`migrateCanvasState`) **and** in the save payload, so a later
  edit cannot write the field back: `id`, `type`, `position`, `parentId`, `width`, `height`, `zIndex`, `data`, `source`,
  `target`, `sourceHandle`, `targetHandle`, plus whatever the app really stores (check `PersistedCanvasNode`, the waypoint and
  edge-style `data`, `selected`, `measured`). Drop `domAttributes`, `style`, `className` and the rest.
- Consider the same allow-list on the backend (a Pydantic model instead of `dict[str, Any]`), so the API does not store what
  the builder will refuse. That is a persistence-format decision: existing workflows must still load.
- **Decision (2026-12-15): the backend model ignores unknown fields for now** (`extra="ignore"`, no `extra="forbid"`), so
  importing the files in `contributing-data/workflow-gallery/` keeps working. All 19 carry `dragging` and edge `zIndex`, and
  several carry `resizing`, none of which is on the allow-list (transient React Flow state; the canvas sets the edge z-index
  itself). The gallery files stay as they are. Ignoring means dropping on validation, so the model must not keep them in the
  stored JSON. Later we may switch to reject-unknown; then strip those three fields from the gallery first, and check what
  `backend/scripts/ai_workflow_apply.py` writes.
- Tests: a node and an edge with `domAttributes` / `style` come out of load and out of save without them; a normal canvas is
  unchanged (round trip); a mutation check on the allow-list.
- Who can write it: anyone with `workflows:write` (and the AI collaboration path `backend/scripts/ai_workflow_apply.py`);
  who is hit: anyone who opens the workflow. Decide the severity with that in mind (`doc/claude/auth.md`).

---

## Hatchet: capability-scoped API tokens (found 2026-12-17, not started)

**Added:** 2026-12-17 · **Area:** `docker/docker-compose.yml`, `docker/.env.example`, `docker/hatchet/create-token.sh`, `docker/README.md`, `doc/HATCHET_UPDATE.md`

Engine v0.123.4 (running since 2026-12-17) gives API tokens capabilities: every REST and gRPC call must be allowed by one
of the token's capabilities, and existing tokens keep full access (`["all"]`). Today **one** `HATCHET_CLIENT_TOKEN` serves
`manus-web`, `manus-worker` and `manus-background-worker` (one shared env block in `docker/docker-compose.yml`), so the web
process, which never runs a task, holds the right to register workers and the workers hold the right to everything else.
Not adopted, because the capability names are not in the release notes and nothing has been tried.

What is known (SDK 2.1.1): `CreateAPITokenRequest.capabilities` is a list of strings, for example `["worker"]` or
`["events:push"]` (default `["all"]`), and the REST client has `api_token_capability_list` (`clients/rest/api/api_token_api.py`)
to read the valid names from the engine.

To check later:
- List the capability names (`api_token_capability_list`, or the dashboard under Settings, API Tokens) and write them into
  `doc/HATCHET_UPDATE.md`.
- Work out what each process really calls and give it the narrowest set:
  - `manus-web`: trigger runs (`run`), cancel (`runs.cancel`), read run and worker state (`runs.get/list`, `workers.list`,
    `metrics`), create and delete crons and scheduled runs, push the batch-approval event (`events.push`), `crons.list` for the
    status check. It must not need `worker`.
  - `manus-worker` / `manus-background-worker`: register and run tasks (`worker`); the run reaper reads a run status
    (`runs.aio_get_status`) and the cache rebuild and scheduled trigger start runs from inside the worker, so these may need
    more than `worker`.
- Create the tokens with `docker/hatchet/create-token.sh` (extend it to take capabilities, or document the `hatchet-admin token
  create` flags), put one token per role in `docker/.env` (for example `HATCHET_CLIENT_TOKEN_WEB` and `..._WORKER`) and
  split the shared env block. Keep a working all-capability token for the integration suite and the host-run dev stack.
- Test with the integration suite (`-m "not mutations"`) and by hand: Run now, a cron schedule, cancel, a batch approval, the
  diagnostics page and the Workers card. A missing capability shows as a permission error (gRPC `PERMISSION_DENIED` or HTTP 403),
  so check the log of each container after a full run. A failure to start the worker must not be swallowed: SDK 2.1.1 now exits
  non-zero when the worker lifespan raises.
- Rotation: today the token is long-lived and shared; with several tokens write down who rotates which one and when.

---

## Hatchet: engine-side idempotency key for run dispatch (built 2026-12-17, uncommitted; the rest is open)

**Added:** 2026-12-17 · **Area:** `backend/hatchet/workflows/workflow_run/__init__.py` (`build_workflow_execution`), `backend/hatchet/workflows/dispatch.py`
(`dispatch_workflow_run`), `backend/services/execution/run_service.py`, `backend/services/execution/schedule_fire.py`,
`backend/tests/integration/test_double_delivery.py`; background and measurements: `doc/HATCHET_UPDATE.md` ("Engine-side idempotency")

**Built:** `WorkflowExecution` and every `WorkflowBackground-<id>` workflow carry
`StatusBasedIdempotencyConfig("string(input.run_id)", fallback_ttl=25 h)`. Both dispatch sites call `dispatch_workflow_run`, which turns an
`IdempotencyCollisionError` into "already started": `existing_run_external_id` becomes the run's `hatchet_run_id`, a warning is logged, the
`dispatch_breaker` is not charged, and the caller gets the run (decided with the maintainer: a manual trigger returns the run, not 409; the run id is
created inside the same request, so a collision can only be this request's own trigger). The unused `workflow:run` event is removed.
Unit tests pin the key, the TTL (> 24 h), the missing event and the collision path at both sites (mutation-checked, 8 of 8 killed);
`test_double_delivery.py` shows live that the full definition and a bare `_dispatch_handle` both raise a collision naming the first engine run, and that
the run still ends `success`. The `RunAlreadyStarted` guard in `execute_steps` stays as the second layer (unit tests in `test_workflow_run_lifecycle.py`).

Still open:
- **Release when the engine run is purged, or cancelled while still queued** (point 3): not measured. If a key were held that long, a re-dispatch of that
  `run_id` would collide; today nothing re-dispatches a `run_id`.
- **Dynamic background worker** keeps the old definition (no key) until it restarts: a published workflow is not protected until then.
- **A bad expression does not raise** (point 2): the engine would create the run `FAILED` and the app run would sit `pending` until the reaper. The expression
  is pinned by a unit test and proven by a real run (`test_double_delivery.py`), but there is no check of the engine status after the first dispatch.
- **Lost-response retry** (point 7): settled by reading the SDK, no proxy needed. Only the gRPC `TriggerWorkflow` call is retried (5 attempts, every code
  except `UNIMPLEMENTED`, `INVALID_ARGUMENT`, `ALREADY_EXISTS`, `UNAUTHENTICATED`, `PERMISSION_DENIED`, `NOT_FOUND`); a retry that meets the accepted first trigger
  gets `ALREADY_EXISTS` "idempotency key collision", which is not retried and which the SDK's outer handler turns into `IdempotencyCollisionError`, the
  exception `dispatch_workflow_run` catches (`clients/admin.py` `run_workflow`, `clients/rest/tenacity_utils.py`). Two edges stay: a collision whose detail
  does not unpack is re-raised raw (a dispatch failure), and five lost attempts leave an app run `failed` that the engine may hold (as before the key).
  Not reproduced live; recommended not to build the gRPC fault proxy.
- **Key on `DeviceGroupExecution`** (point 8, optional): `parent_run_id` + `child_index`; both workers that register it need the same definition, and `aio_run`
  raises on a collision. Low value now that `execute_steps` is never reassigned. Not started.

Not covered by any key: a re-executed task of the same run (that is `max_reassignments_allowed=0`), the `ScheduledWorkflowTrigger.dispatch` task (it creates a
new `WorkflowRun` on every execution), and a dashboard "Replay" (not a trigger).

How to check: `cd backend && python -m pytest -q --no-cov`; the integration suite needs the dev workers stopped:
`python -m pytest tests/integration -m "not mutations" --no-cov` (`test_double_delivery.py` about 45 s).

---

## Git Files: open decisions (built 2026-12-15)

The duplicated code of the Git Files feature is merged and the close-after-Monaco delays are gone (`doc/GIT_FILES.md`,
`doc/plans/DUPLICATED_CODE.md`; nothing of that plan is open).

Open decisions: `git.files:write` is not on the admin-only list (P3) in `doc/claude/auth.md`, so
a role may be granted it by anyone who holds it (P2). The commit author is the repository's
configured author, not the logged-in user (the user's name is in the commit message).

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

## IMPORTANT, needs investigation: `run-command` with `parser: genie` parses every device in one shim request (found 2026-12-05)

**Status: open, measured 2026-12-06 (see "Measurement" below), chunking not built, left as it is for now (decided 2026-12-06).** Do not forget it: at larger fan-outs it can silently lose all Genie
parsing. A first look is below; the next step is a measurement, not a fix.

**What the code does.** `workflow_steps/run_command/enrichment.py::enrich_with_genie` sends the raw output of **every
successful device** of the step in one `POST /v1/parse` (`PyATSShimService.parse_batch`, `services/pyats/client.py`). The shim
(`pyats-shim/app/parse.py`) parses the devices, and the commands of each device, strictly one after the other; one command may
take up to `PARSE_COMMAND_TIMEOUT_SECONDS` (30 s) before it is abandoned. The client waits once, for the pyATS source's
`timeout` (default 30 s, at most 120 s).

**What goes wrong when the request is too slow or refused.** A `PyATSAPIError` (timeout, transport, 5xx) or a
`PyATSValidationError` makes `enrich_with_genie` log a warning ("run-command genie parsing unavailable, skipping enrichment")
and return the devices **without any parsed output, all of them**. The step still ends `success`; the run shows nothing. The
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
   only the log shows it.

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
Steps 2 to 4 are not done.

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

- Used live by the user in workflow "Check Backup Age" (git age and marker, missing key checked); the warning event and
  `marker_found` were added afterwards and not yet seen in a real run.
- `DeviceDataRecordRepository.upsert` now always moves `updated_at` (changes what that column means for every Store in DB user: "last stored").
- Verified 2026-11-23: `{:gt(n)}` is false for `null`, so the gallery `check-backup-age` routes `marker_found` = false first and wires the age step's `failure`. In that workflow `Get Nautobot Attributes` `failure` is still unwired (devices dropped there are not notified).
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

## Inventory `all_devices` field (built 2026-11-19, committed on `main`)

Review: findings 1, 2, 4, 5 fixed, 3 not applicable (every device has a location, Nautobot 3).

- **Live check.** Unit-tested only. Build `All Devices` + `Location not_equals X` and `All Devices` + a negated
  `name equals` group in the builder, compare the preview count with Nautobot, save, run a workflow on it; ask
  Ask the Net for "all devices but the device X".
- **Unbounded all-devices query.** A cold cache plus All Devices loads the whole fleet in one GraphQL response
  (`_query_all_devices_live`, no `limit`; same as the cache refresh). A cap or a confirmation on the preview
  response is a product decision.
- ~~**`get-ise-devices` is not strict.**~~ Done (checked 2026-12-05): `_resolve_devices_via_nautobot` calls `preview_inventory(..., strict=True)`, so a failed
  evaluation no longer reads as "no devices".
- **Glossary editor** (`glossary-filter-editor.tsx`) has its own field list without All Devices on purpose.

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

## Neighbour discovery (Ask the Net, L2 / L3)

- **Live checks.** Built and unit-tested only (`doc/AI_TOOL_CHAIN.md` §45). Nothing ran against a device, a Batfish
  coordinator or a live Nautobot: sample output and column names per platform (only IOS and the NX-OS routing table were
  run, on hand-written output), the per-VRF command forms, Batfish `edges` (row shape, `edgeType`), Nautobot paging, and the
  model following the playbook `neighbors-of-a-device`.
- **VRF coverage (possible improvement).** A non-default VRF works for the routing table (IOS, NX-OS, XR, EOS), OSPF
  (NX-OS, XR) and BGP (NX-OS, EOS) only. Missing: IOS OSPF/BGP/EIGRP/IS-IS, XR BGP, EOS OSPF, Junos. Candidates are further
  per-VRF command forms with a template, or the Genie fallback. Also not built: `vrf=all`, checking the VRF name against the
  discovered names, a parsed VRF list, VRFs from the model or Nautobot, `get_modelled_neighbors` per VRF
  (`doc/AI_TOOL_CHAIN.md` §45 "VRF support").
- **Other platforms.** Comware, ASA and anything not in the catalogue are refused; the Junos RIB has no template.
- **Matching by address.** Built 2026-12-02 (`doc/AI_TOOL_CHAIN.md` §55 "Device identity"): a neighbour no name matches is looked up by
  the management address CDP / LLDP reported. Open: a run against a real Nautobot, and the same for `get_modelled_neighbors`.
- **Reconciliation with the model.** The Batfish model is a separate tool, not a source in the comparison; `single_source`
  is not worked out.

---

## Feature learn (Ask the Net OSPF / BGP, `doc/AI_TOOL_CHAIN.md` §49)

Built 2026-11-08. Checked live on the lab pair (two IOS routers, iBGP, AS 65000): the learn card, Genie parsing, the merged
neighbour table (`get_bgp_learn_result`) and `compare_bgp_learns` with and without `detail`. Not yet checked:

- **Neighbour detail on a router.** `propose_bgp_neighbor_detail`: whether `| include Total number of prefixes` works on
  `advertised-routes` / `received-routes` on a real IOS-XE (the total is read locally by `genie_parser.filtered_total`), and whether
  Genie parses the global `policy` output.
- **VRFs.** The three VRF learn commands and the VRF form of the neighbour detail were taken from the Genie IOS-XE parser
  registrations, not from a run (the lab has no VRF BGP). The VRF `policy` form has no Genie parser, so it stays raw.
- **The command list against `pyats learn bgp -v`.** The BGP list was read from the Genie source, not from a run.
- **A real model run** of both learn playbooks (a person has driven the tools, not a model on its own).
- **Size.** A router with many neighbours or address families (output size, the 600 s run cap).
- **Later:** other platforms (NX-OS, IOS-XR, EOS, Junos) and other features (`interface`, `routing`, `vrf`, `platform`, `arp`,
  `lldp`): each needs one `pyats learn <feature> -v` run first; do not copy IOS commands to another OS.
- **Known test failures outside this work:** ~~`test_check_flag_parsing_guard`~~ passes (checked 2026-12-05; `scripts/check_flag_parsing.py`
  is green). Three `pyats-shim/tests/test_parse.py` tests whose sample `show version` text lacks keys the installed Genie requires:
  not re-checked (Genie is not installed in the project venv, the tests skip there).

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

## Follow-ups noted while fixing the correctness findings

- **Batch event writer** (checked 2026-12-05, still open: `run_events_reporter.py` opens a short-lived session per event). Live run events open one database session per event. A single writer task that
  batches inserts would cut connection use under a 300-device fan-out (the pool size is configurable now,
  `DATABASE_POOL_SIZE`; this is the structural fix).
- **One worktree per git operation** (checked 2026-12-05, still open: `tree_scope.py` has no per-operation worktree). All git-touching steps share one working tree per repository, serialised
  by the repository lease. A worktree per operation would let independent steps overlap; the lease, the
  branch scope and the commit pin are the interim safety.
- **Frontend verification runs (FV-1).** The parts of the frontend nobody has read (the canvas, nodes, edges,
  most step panels, settings, templates, inventory, reports, dashboard, tools) are covered by the conventions
  pass (Q4) and by Playwright flows: login → forced password change → build → run → view → schedule → logout,
  a revoked session followed by another user's login, two tabs saving one workflow, a 300-device fan-out run,
  a paused Wait & Run batch.
  *Done 2026-10-19 (`doc/HOWTO_TEST_THE_FRONTEND.md`):* sign-in, forced password change, builder (add, connect,
  auto layout, align, group), save / reopen / reload, export and import, the save-conflict dialog and the import
  dialog as a non-admin; in a second pass two real tabs saving one workflow (409, Keep editing, Overwrite, Reload),
  every page outside the builder loaded as admin and as a non-admin, and the schedule dialog; the product owner ran a
  workflow and created a schedule against the real engine. *Still open:* a revoked session, a 300-device fan-out
  run and a paused Wait & Run batch (they need a worker; the isolated test stack has a dead Hatchet endpoint), and
  Reports with data. See "Frontend test and verification backlog" below.
- **Retries for Nautobot, ISE and shim requests** (checked 2026-12-05: no `tenacity` or retry loop in the backend; a quick search). None of the clients retries an idempotent GET. A bounded retry
  with backoff belongs with the timeout review (O2).
- **Workflow restore can change visibility silently** (checked 2026-12-05, still open: `restore_version` builds `WorkflowUpdate(visibility=data.get("visibility"))` from the file). Decide whether restoring a version should keep the
  current visibility (recommended); a one-line change in `workflow_git_service.restore_version`.
- **Idle logout counts watching a run as inactivity.** A "run in progress" heartbeat on the shared activity
  clock would keep a person who is watching a long run signed in.
- **Webhook-driven approvals have no actor.** The run header could show "webhook" as the trigger source.
- **Agent-loop limits are not tied to the provider's real limits** (`MAX_OUTPUT_TOKENS`, stream options; checked 2026-12-05: `agent_loop.py` still has the constant `MAX_OUTPUT_TOKENS = 16000`).
- **Running a workflow rewrites its definition** (`static_attributes` are persisted so the run dialog has a
  schema). Kept on purpose; it benefits from `expected_updated_at` only if the call sends it. "Run saved version"
  (unsaved canvas) does not: it reads the stored workflow and writes nothing (2026-10-19).
- **No undo/redo in the builder.** A product decision, not a defect.

## Dashboard (`/dashboard`, `doc/DASHBOARD.md`)

Redesigned 2026-12-07 (KPI tiles, Runs over Time, Runs by Status, Schedule Calendar, Add card panel). Open:

- **KPI window is fixed at 7 days** (`useKpis()` in `widgets/kpi-widgets.tsx`); the endpoint already takes `range`. Make it a card setting.
- **Chart hour labels are UTC** (buckets are UTC); a timezone parameter would fix it for hourly views. The calendar already uses the browser's time zone.
- **Not built:** KPI sparklines, run duration trend, top failing workflows / devices, schedule heatmap.
- **Older scheduled runs have no `schedule_id`**, so the calendar shows them by workflow name only (`doc/SCHEDULES.md`).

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

## Credential-resolver adapters: kept on purpose (decided)

**Added:** 2026-09-10 · **Area:** `backend/services/credentials`, `backend/workflow_steps`

### What we have

`services/credentials/manager.py::CredentialManager` is now the single
implementation of "resolve a credential reference to its secret". The three
historical resolver modules were reimplemented as **thin adapters** over it —
they hold no (or almost no) logic any more, just return-shape and
exception-type translation:

| Shim | Logic left in it | Consumers |
|---|---|---|
| `workflow_steps/common/credential_resolver.py` | dataclass → tuple; remap `CredentialLookupError`/`CredentialUnusableError` → `CredentialReference{NotFound,Invalid}Error` | 9 workflow executors |
| `services/credentials/source_credentials.py` | remap facade errors → `SourceCredentialError` | 5 source-config services + 3 routers (`SourceCredentialError` caught by name in 6 places) |
| `services/git/auth.py::GitAuthenticationService.resolve_credentials` | `GitSecret` → `(username, token, ssh_key_path)`; open/close a `SessionLocal` | `GitService`, `GitConnectionService`, `GitDebugService` |

> Note: `GitAuthenticationService` also owns real git-transport logic
> (`build_auth_url`, `setup_auth_environment`, `normalize_url`). Even after the
> resolve part is gone it stays as the git-transport helper — only its
> `resolve_credentials` method is in scope for removal.

### Decision (maintainer, 2026-11-23, W12 Q1): keep them

The three modules stay as **thin adapters** over `CredentialManager`; this is no longer a task. Collapsing them would
buy no behaviour, only a rewrite of the test mocks (the credential patches of 25 step test files, the adapter tests)
and of the six `except SourceCredentialError` sites. Rules that follow from it:

- New code resolves credentials through `CredentialManager` directly or through one of these adapters; never add a
  fourth resolver.
- An adapter holds no logic beyond return-shape and exception translation. `resolve_generic_only_credential` was such a
  wrapper without a caller and has been removed (the mail service uses `CredentialManager.generic_only`).
- `GitAuthenticationService` keeps its git-transport logic (`build_auth_url`, `setup_auth_environment`,
  `normalize_url`) either way.
- Step tests patch the adapter through `tests/unit/_step_helpers.py::patch_ssh_credential` (17 files); eight older
  files still patch `resolve_ssh_credential` in the step module and move to the helper when they are next touched.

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

## `pyright` backlog (`types` CI job) — DONE (checked 2026-12-05)

`pyright` (pinned `==1.1.414` in `requirements-dev.txt`, basic mode, `[tool.pyright]` in `backend/pyproject.toml`) reports
**0 errors** over the whole project, and the `types` job of `.github/workflows/backend-ci.yml` has no `continue-on-error`: it
blocks. This replaces two older entries ("Clear the pyright backlog", 158 errors, and "Bring `pyright` to zero", 54 errors);
the work that took the count to zero is in the git history, not summarised here. `tests/` is not part of the pyright `include`.

---

## Support more OpenBao authentication methods for Secret Manager connections

**Added:** 2026-09-16 · **Area:** `backend/services/secret_manager`, `frontend/.../settings/dialogs/secret-manager-connection-dialog.tsx`
**Checked 2026-12-05, still open:** `openbao_client.py` still hardcodes `auth_method="approle"`.

### What we have

`OpenBaoSecretManagerClient._build_vault_config` (`services/secret_manager/openbao_client.py`)
hardcodes `auth_method="approle"` — every Secret Manager connection to
OpenBao authenticates via AppRole (Role ID + Secret ID, stored as the
connection credential's username/password), with no way to choose
`cert` (mTLS) or a dev-only static `token`. This came up when a user asked
which OpenBao auth method the feature needs and how to configure it — see
`doc/SECRET_MANAGER_INTEGRATION.md`'s "OpenBao client" section and the
OpenBao tab of the connection page's Help dialog
(`secret-manager-help-dialog.tsx`), both of which currently document AppRole
only because it's the only one wired up.

The groundwork already exists to add the others cheaply: `OpenBaoSecretManagerClient`
already wraps `services/vault/client.OpenBaoService`/`VaultConfig`, and
`services/vault/auth.py::build_auth_strategy` already implements `AppRoleAuth`,
`CertAuth`, and `TokenAuth` behind one `VaultAuthStrategy` protocol for the
app's own credential vault (`doc/VAULT_INTEGRATION.md`). None of that needs
to be rewritten — it needs to be *reached* from a Secret Manager connection's
config instead of a hardcoded `"approle"`.

### Original goal

Let a Secret Manager OpenBao connection pick an auth method the same way the
app's own vault does: `auth_method` in `backend_config` (`approle` default,
`cert` for mTLS, `token` for dev-only), with the matching extra fields
(`client_cert`/`client_key`/`ca_cert` for cert auth) — surfaced conditionally
in `secret-manager-connection-dialog.tsx`.

### Why it's deferred

No concrete need yet — AppRole covers the primary machine-to-machine case
and matches `VAULT_INTEGRATION.md`'s own "AppRole is primary, cert is a
first-class swappable alternative" status. Adding the other methods now
would mean new config fields, new connection-service validation, cert file
handling, and new frontend UI without a driving use case.

### When we revisit

If/when someone needs mTLS-based (or dev-only static-token) access for a
Secret Manager OpenBao connection specifically:

1. Add `auth_method` (+ `client_cert`/`client_key`/`ca_cert` for `cert`) to
   the OpenBao `backend_config` shape (documented in the
   `backend_config` field description of `models/secret_manager.py`, and `connection_service.py`'s
   `_REQUIRED_BACKEND_CONFIG_KEYS`/`_validate_backend_config`).
2. In `_build_vault_config`, read `auth_method` from `backend_config` instead
   of hardcoding `"approle"`, and pass through the cert fields when present —
   `VaultConfig`/`build_auth_strategy` already accept them, no new auth code.
3. Add the conditional fields to `secret-manager-connection-dialog.tsx`
   (`authMethod === "cert"` conditional fields).
4. Update `secret-manager-help-dialog.tsx` and
   `doc/SECRET_MANAGER_INTEGRATION.md` to document the new method(s) —
   don't let those two drift from the code again.

---

## No concurrency cap on independent sibling branches

**Added:** 2026-09-21 · **Area:** `backend/services/execution/step_runner/runner.py`
**Checked 2026-12-05, still open:** no semaphore or `max_concurrency` in `services/execution/step_runner/`.

### What we have

`StepRunner._run_wave` runs every node in one topological generation
concurrently via `asyncio.gather`, uncapped — no semaphore, no
`max_concurrency`-style knob. This is a deliberate asymmetry with device
fan-out, which has always had `fan_out.max_concurrency` precisely because an
uncapped burst there is a real, verified risk (a wide device count means a
simultaneous SSH-login/TACACS+ burst against real external infrastructure).
Branch-level concurrency was reasoned to be different in kind, not just
degree: the number of concurrent siblings in one wave is bounded by how many
independent branches a human actually drew on one canvas — low-cardinality
by construction, not attacker- or inventory-controlled the way a device
count is. See [[project_parallel_exec_discussion]] (memory) and
`doc/ARCHITECTURAL_OVERVIEW.md` → "Branch-level concurrency" for the full
design context this decision was made in.

### Original goal

Not a goal so much as a standing decision to revisit: keep sibling-branch
concurrency uncapped as long as the low-cardinality assumption holds in
practice.

### Why it's deferred

No concrete workflow has shown a canvas with wide-enough sibling fan-out
(tens of independent branches) to make this a real burst risk, unlike device
fan-out where the risk was obvious a priori (SSH/TACACS+ against real
network infrastructure). Adding a cap speculatively means a new
`branch_concurrency` (or similar) setting with no driving use case yet.

### When we revisit

If a real canvas is built with enough independent sibling branches feeding
into the same external resource (many parallel API/SSH calls with no shared
device-level pooling to fall back on) that an uncapped `asyncio.gather` burst
becomes a problem: add a `Semaphore` around `_run_wave`'s gather, sized by a
new run- or workflow-level setting, mirroring `fan_out.max_concurrency`'s
existing shape (`hatchet/workflows/workflow_run/fan_out_dispatch.py::_run_groups`)
rather than inventing a new pattern.

---

## No save-time warning for git-touching steps split across concurrent branches

**Added:** 2026-09-21 · **Area:** `backend/services/workflow/workflow_service.py`,
**Checked 2026-12-05, still open:** no such check in `workflow_service.py` or `workflow_validation_service.py` (a quick search, not a full audit).
`backend/workflow_steps/registry.yaml`

### What we have

Two independent canvas branches (or a fan-out branch without an intervening
Fan In node) that both reach a git-touching step
(`store-artifact`/git-clone/git-pull/git-push/open-change-request)
configured against the *same* `git_repository_id` will each still run their
own clone/pull/commit/push — `services/git/repo_lock.py` (see
[[project_parallel_exec_discussion]]) makes this safe against working-tree
corruption, but it does not merge concurrent callers into one logical
operation, so the result is still N commits/branches/change-requests instead
of one. Today this is purely a documentation concern — `doc/WORKFLOW-STEPS.md`
→ "Writing concurrency-safe steps", the `registry.yaml` entries, and the
frontend `HelpWarning` panels all tell the workflow author to place such a
step after a join point, but nothing at save time actually checks for this
misconfiguration and warns or blocks it.

### Original goal

Detect, at workflow save time, a git-mutating step that is reachable via two
or more concurrent (non-joined) paths sharing the same `git_repository_id`
config value, and surface a validation warning (or block the save) —
mirroring the existing save-time structural check
`WorkflowService._validate_stop_here_not_in_fan_out` uses for a related
class of problem (a `stop-here` node placed somewhere fan-out semantics make
it meaningless).

### Why it's deferred

No concrete incident yet, and the existing policy already accepts the same
gap for the older, narrower case (a git step placed directly inside a
fan-out branch with no Fan In was never validated either — only
documented). Building real detection is also more involved than the
stop-here check it would mirror: that check is purely structural (is this
node inside a fan-out region), while this one needs to resolve each
candidate step's actual `git_repository_id` *config value* (not just its
position in the graph) and compare it across every concurrent path to the
same node — cross-node config comparison during save-time graph validation
has no existing precedent in this codebase.

### When we revisit

If this repeatedly produces duplicate commits/branches/change-requests for
real users (rather than being caught by the documented guidance): add a
`WorkflowService` save-time check, in the same architectural spot as
`_validate_stop_here_not_in_fan_out`, that walks the graph for each
git-touching step type, resolves its `git_repository_id` from config, and
flags any `GitRepository` id reachable via more than one concurrent
(non-joined) path — a warning first, since some workflows may intentionally
want N commits (e.g. distinct branches per caller), not an outright block.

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

## Inventory ownership by user id (FK instead of username string)

**Added:** 2026-10-09 · **Area:** `backend/core/models/inventories.py`, `InventoryRepository`, `InventoryService`, `reference_resolver`
**Checked 2026-12-05, still open:** `inventories.created_by` is still `String(255)`, no FK.

### What we have

Inventories are owned by the username *string* (`created_by`) in ~20 places.
Phase 8 (S14 / R6) of the merge plan closes the hole without a schema
change: private inventories are carried along on user rename and removed on user delete,
and pre-existing orphans only produce a startup warning.

### End state

An `owner_user_id` FK to `users.id` (with back-fill migration), replacing all username-string
ownership checks, so identity can never be inherited via a reused username.

### What blocks it

Touches every ownership query/access check plus a data back-fill via the full migration
framework (`doc/MIGRATION_SYSTEM.md`); deliberately deferred as a larger, separate plan.


---

## Finish the Phase 9 quality items that were only started

**Added:** 2026-10-09 · **Area:** `backend/models/`, `backend/workflow_steps/`, `backend/services/`

### Q7 — `extra="forbid"` on request models

`tests/unit/test_request_models_forbid_extra.py` now enforces the rule with a `LEGACY_LENIENT`
allow-list (76 request models left at the 2026-12-05 check; credentials is converted). Convert one domain at a time:
add `ConfigDict(extra="forbid")`, delete the names from `LEGACY_LENIENT`, compare the keys the
frontend sends for that domain with the model, and exercise the flow in the browser. Order:
git repositories → workflows/runs → templates → sources → settings → the rest.

### Q1 / Q10 — long functions

The five worst functions were split into phase helpers (all behaviour covered by unit tests):
`configure_replace_config._process_one_device` 257 → 92, `undefined_and_unused.execute` 200 → 63,
`compare_pyats_snapshot._compare_one_device` 181 → 71, `git_workflow_step.run_git_workflow_step`
158 → 100, `open_change_request.execute` 154 → 118. The 50-line target was not reached for
`_process_one_device`, `run_git_workflow_step` and `open_change_request.execute` (long signatures,
docstrings and metadata dicts); split further when those files are next touched. Q10 (`DeviceCommonService`
pass-throughs, `InterfaceManagerService`, `DeviceUpdateService.update_device`, `GitService.push`) is untouched.
Since 2026-11-26 `backend/tests/unit/test_step_function_length_ratchet.py` pins the functions of
`workflow_steps` over 50 lines per file (170 in 119 files at the 2026-12-05 check): the count may only fall, and a split
must lower the entry.


---

## Before flipping the repository to public (D7 leftovers)

**Added:** 2026-10-09 · **Area:** repo root, `SECURITY.md`, `backend/routers/git/debug.py`
**Checked 2026-12-05, still open:** `SECURITY.md` offers GitHub private reporting only (no e-mail); `routers/git/debug.py` still exists.

- Run `gitleaks detect` over the history. `gitleaks` is installed on the dev machine
  (`/opt/homebrew/bin/gitleaks`), and the `secret-scan` workflow already runs `gitleaks detect --no-git` on
  every push (green on `main` since 2026-10-19). Run any local scan on a **clean clone**: in the working tree it
  also reads gitignored files such as `backend/.env`. (`git log --all -- '*.env' '*oidc_providers.yaml'` is
  already empty.)
- Add a real security contact to `SECURITY.md` if an e-mail address should be offered besides GitHub
  private vulnerability reporting (enable that feature in the repository settings).
- Decide whether `routers/git/debug.py` stays (dev-tools gated, 404 in production; keeping it is fine).
- ~~Confirm the restored `.github/workflows/backend-ci.yml` actually runs green on GitHub.~~ Done: green on
  `main` on 2026-10-19 (commit 8505143), after the `integration-postgres` marker fix.

---

## Hardening follow-ups noted in the Phase 1–9 reviews

**Added:** 2026-10-09

- **Chunked request bodies are unbounded in the app** (checked 2026-12-05: `main.py::limit_request_body` still only reads the declared length). `limit_request_body` only checks a declared
  `Content-Length`; certificate uploads are bounded after Starlette spools them. Either enforce a limit
  in the reverse proxy (`docker/DOCKER.md`) or add an ASGI body-size limiter that counts streamed bytes.
- ~~**Management AppRole material is still in the worker environment.**~~ Done (checked 2026-12-05): `production_guards`
  requires `VAULT_MANAGE_ROLE_ID` / `VAULT_MANAGE_SECRET_ID` only for `process_role == "web"`; a worker is not given them.
- **`/health/ready` stays 200 when OpenBao is down** (checked 2026-12-05: still the case, `check_readiness` gets a `vault_status`) (V12 decision). Alert on `vault.ok == false`, or add
  an opt-in setting that makes vault readiness blocking.
- **A private inventory created between a rename/delete and the user change can still be orphaned**
  (`created_by` is not an FK). Closed by the "Inventory ownership by user id" entry above.
- ~~**No 429-specific message in the frontend.**~~ Done 2026-10-19: `useApi` builds "Please wait N seconds" from
  `Retry-After`. The login route (`app/api/auth/login/route.ts`, checked 2026-12-05) answers 429 with a fixed "Too many login
  attempts" and does not pass `Retry-After` on.
- **Per-process fallback for the rate limiters** when Redis is down is per-API-worker, so the effective
  budget multiplies by the worker count during an outage (accepted in the plan).
- **`nautobot/ops.py` error ladders** (checked 2026-12-05: 27 `except` clauses, no sibling `errors.py`) were left alone in Q2; if they are identical to the ISE ones, add a
  sibling `errors.py` decorator.
- **Request-model strictness for the Secret Manager and auth models** is done; see the Q7 entry above
  for the other 76 (count of 2026-12-05).


---

## Report datasets identify devices by name

`report_data_records` rows are keyed by `(dataset, device name)`. `store-for-report` fails a second
device with the same name inside one step, but two devices with the same name at different locations
share one history across runs, because the report catalogue identifies devices by name. By design
for now; an author qualifies the dataset name (`interfaces_{location}`) to keep them apart. The same
rule holds for `store-in-db` / `get-from-db` (records are shared across workflows by name; a
`storage_key` placeholder separates same-named devices).

## AI assistant: keep the session while the user works — IMPLEMENTED

**Added:** 2026-10-10 · **Implemented:** 2026-10-10 (tested by the product owner)

- **Done:** the panel (open state, messages, draft) now survives navigation in an in-memory store keyed
  by surface and subject, and a conversation can be saved on the server with an explicit Save and
  resumed later (`ai_conversations`, list / resume / delete, 90-day retention). Design and limits:
  `doc/ai_integration/AI_ASSISTANT.md` §18; overview: `doc/ARCHITECTURAL_OVERVIEW.md` → "Sessions and
  saved conversations".
- **Remaining, deliberately not done:** an *unsaved* chat is lost on a full page reload (no browser
  storage for data that may contain device or run output). Only worth revisiting if it hurts: an opt-in
  autosave as a draft conversation, or a "Save before reload" prompt, rather than `sessionStorage`.
- **Not yet verified:** the retention purge on a real Hatchet worker.

---

## AI assistant: Nautobot GraphQL queries — DONE as structured tools (checked 2026-12-05)

Decided and built the "alternative to raw GraphQL" of the old entry: Ask the Net answers open questions ("which devices are in
City A?") through structured read tools on the shared library `libs/nautobot_read` (`services/ai_assistant/tools/nautobot_tools.py`,
`doc/ai_toolchain/nautobot.md` §31, §44, §46), each gated by the user's data switches, bounded, rate limited per user
(`ai-nautobot-read`) and read-only; there is no raw GraphQL tool and none is planned. Live checks of those tools are in the
index at the end of this file.

## AI assistant: glossary for inventory acronyms — IMPLEMENTED

**Added:** 2026-10-28 · **Implemented:** 2026-10-27 (committed on `main`, checked 2026-12-05)

- **Done:** admin-managed table `ai_glossary_terms` (term, aliases, structured filter, admin-only
  note), `GET/POST/PUT/DELETE /ai/glossary` (admin only), the `get_glossary` tool gated by
  `share_inventory_data`, and an administrator card in Settings -> AI Assistant with an "Open
  glossary" dialog. Design and limits: `doc/ai_integration/AI_ASSISTANT.md` "Inventory glossary".
- **Not verified:** a real (local) model calling `get_glossary` from a sentence like "all core
  devices in City A", the dialogs in a browser, and the save-time check against a real Nautobot.
- **Deliberately not built:** per-user glossaries, free-text definitions, import / export of the
  table, groups nested deeper than one level.
- **Workflow step aliases (built 2026-10-28, committed on `main`):** same table with `kind = workflow_step`,
  phrase -> one registry step id, `get_glossary` on the workflow surface. Not verified with a real
  model or in a browser. **Deferred:** config presets in an alias, report and template kinds
  (`describe_dataset` / variable paths are the validators), "save as alias" proposals after a user
  correction, `list_steps(search=)` also returning alias hits. Drop the old glossary tables once
  (see AI_ASSISTANT.md, "Upgrade note").

---

## Isolate Jinja rendering outside the AI assistant — DONE (checked 2026-12-05)

Every render of author Jinja runs in a killable child process (`core/isolated_process.py`, `core/jinja_worker.py`): the template
editor's preview (`POST /templates/render`, through `services/ai_assistant/render_isolated.py`), the report renderer, and the
workflow steps (`workflow_steps/common/jinja_render.py`, 10 s per job, 4 children per worker). `services/templates/templates_service.py`
no longer renders at all. The details of the step side are in `doc/WORKFLOW-STEPS.md` "Author templates and replace rules".

---

## AI assistant: structured failure records — follow-ups

**Added:** 2026-10-11 · **Area:** `backend/models/failure.py`, `doc/ai_integration/AI_ASSISTANT.md` §19

The record (`FailureInfo`) is built for Netmiko, Catalyst Center, ISE, templates, git and Nautobot and
is covered by unit tests only. Open items:

- **Verify against real sources** (product owner, pending). Per source: a wrong credential, an
  unreachable host, and one source-specific failure, each with "Run and device content" off, asking the
  assistant what went wrong. Suggested cases: Netmiko (timeout, auth), Catalyst Center (self-signed
  certificate, wrong password), ISE (401 / 403), git (wrong token, non-fast-forward push), a template
  with an undefined variable, a Nautobot job that fails. Also check that:
  - the new `workflow_step_results.failure` column appears after the backend restarts,
  - a **fan-out** run carries the step-level record through `__step_errors__` to the aggregated step,
  - the classifier picks the right kind for the real error texts (git and Netmiko classify by
    inspecting text; add a case to the tests whenever a real failure comes out as `unknown`).
- **Show the record in the runs page.** The step result API already returns `failure` and `DeviceError`
  has it (`frontend/src/lib/workflow-context-types.ts`); the step result viewer
  (`step-result-viewer/device-error-list.tsx`) still shows only the message. Show kind, attempts and the
  hint next to it, and use it for filtering ("show all timeouts").
- **Live run events carry no record.** `workflow_run_events` keeps its `kind` (`connect_failed`,
  `auth_failed`, ...) and a text message. Decide whether events need a structured field or whether the
  step-level record is enough.
- **Not covered yet** (partly stale: `get-pyats-running-config`, `send-mail` and `store-artifact` record `failure=` now; the
  ratchets `test_device_error_failure_ratchet.py` and `test_failure_record_wrapper_ratchet.py` list what is left): the pyATS steps (`get-pyats-*`, `compare-pyats-snapshot`, `add-pyats-testbed`),
  Batfish steps, `store-artifact`, `send-mail`, `notify*`, `secret-*` / Secret Manager and any other
  step that fails with a bare `RuntimeError(message)`. They still record text only; the fix is the same
  as for the others (classifier next to the client, `.failure` on its exception, or `from exc` in the
  cause chain).
- **Catalyst Center raise sites without a `code`** (for example the site-membership checks in
  `site_service.py`) classify as `unknown`. Set a `code` there.
- **Nautobot GraphQL `errors` bodies (narrowed).** Strict queries (`graphql_query(strict=True)`, used by
  the workflow-step lookups and the live/bulk query services) now raise `NautobotAPIError(code="graphql_error")`,
  classified `invalid_response`. The older resolvers in `resolvers/base_resolver.py` and
  `network_resolver.py` still log and return nothing; move them to strict queries when their callers
  can tell "not found" from "failed".
- **Run history per device** (`get_device_history`: the last N runs of this workflow for this device,
  status and failure kind only) was deferred in the design discussion. It would let the assistant say
  whether a failure is new or recurring.
- **Revisit the strict host / port rule** after testing. The record deliberately has no host or port
  (device addresses stay class B). If the assistant needs them to be useful, add them behind the
  inventory opt-in rather than to the always-visible record.

- **One-time purge of plaintext run inputs (S3-03).** Runs created before the `secret` run-input
  type may hold a former `string` input (for example a TACACS key) in `workflow_runs.run_inputs`.
  Operators should clear them once (`UPDATE workflow_runs SET run_inputs = NULL` or delete the old
  runs) and change the declaration of such inputs to type `secret`.

- **Isolate the remaining Jinja/regex steps (S4-07): done 2026-11-26.** Every workflow step now runs author Jinja and
  author regexes in a killable child: `render-jinja-template`, `update-config-context`, `batfish-validate-facts`
  (`core/jinja_worker.py`) and `update-content` (`core/regex_worker.py` op `replace_many`), 10 s / 8 MiB / 16 MiB, see
  `doc/WORKFLOW-STEPS.md` "Author templates and replace rules". The follow-ups are done too (2026-11-26):
  the dead `TemplatesService.render` is deleted, `core/textfsm_isolated.py` and
  `services/ai_assistant/render_isolated.py` spawn through `core/isolated_process.py` like the rest, and `route-on-content`
  records a stopped pattern as `resource_limit`.

- **Container hardening trial (S6-09).** The compose files drop all capabilities but the few
  `start.sh`/supervisord need and set `no-new-privileges`, PID and memory limits, but `read_only: true`
  (with `tmpfs` for `/tmp`, `/run/supervisor`, `/var/log/supervisor`) is not enabled: it needs a trial of
  the real image (start, log in, run a workflow, upload a certificate, restart) to find every writable
  path. The runtime image still derives from the build stage; a slim runtime stage and
  `pip install --require-hashes` are open. The shipped proxy build ARGs remain in the `base` stage.
- **Image tags (S6-11).** `mattermost`, `litellm-proxy` and `batfish` require an explicit
  `*_IMAGE_TAG`; choose and review the tags, add digests for the images that hold secrets (OpenBao,
  LiteLLM, Postgres, Redis), and add the `docker` and `pip` (pyats-shim) ecosystems to Dependabot.
- **Deferred from the security review.** Single-use refresh tokens (`jti` denylist); `path_prefix` per
  Secret Manager connection; `/health/ready` for monitoring now that port 8000 is unpublished; `docker/infisical/`,
  `Dockerfile.basic`, `Dockerfile.worker` and the helper scripts are dead code candidates (the worker
  image lacks `git`).

---

## Mirror run events into the Hatchet task log (`ctx.log`)

**Added:** 2026-10-18 · **Area:** `backend/services/execution/run_events_reporter.py`,
**Checked 2026-12-05, still open:** no `ctx.log` call in `hatchet/workflows/workflow_run/`.
`backend/services/execution/step_runner/runner.py`, `step_runner/subgraph.py`, `backend/hatchet/workflows/`

### What we have

Run events (connect retries, per-device failures) go only to our own `workflow_run_events` table via
`emit_run_event()`, and the run page reads them from there. Nothing is written to the Hatchet task log, so
the log tab of a task in the Hatchet dashboard is empty for our runs. The operator view (run metadata, the
"Engine details" panel, the Workers card, "Open in Hatchet", see `doc/ARCHITECTURAL_OVERVIEW.md` → "Hatchet
run labelling and operator diagnostics") shows engine status, tasks, errors and fan-out children, but no log
lines.

### End state

Warning and error run events are also sent to the Hatchet task log with `ctx.log(...)`, so a person working in
the Hatchet dashboard sees a run's problems next to its metadata. Behind a switch that defaults to off.

### Why it is deferred

Small, but with trade-offs that need a decision (read from the SDK source, not measured):

- **Cost.** `ctx.log()` only queues the line (`queue.Queue(maxsize=log_queue_size)`, default 1000) and returns;
  a background thread sends it. Executors and device sessions never wait on the network. But the sender makes
  one gRPC `PutLog` call per line with retries and no batching, and a full queue drops the line (it logs a
  warning, never blocks). A 500-device backup with about 5 events per device is roughly 2,500 calls; a burst
  such as many devices failing to connect at once is when lines would be lost. `ctx.log` also writes each line
  to the worker's Python log, so the worker log would see every event twice.
- **Redaction.** The Hatchet log is a second store with a possibly wider audience. Messages must go through
  the same redaction as run events before they are sent, and some event messages can carry device output or
  exception text; check each kind.
- **Fan-out.** Each device group is its own Hatchet task, so hundreds of groups give hundreds of small log
  tabs. It helps only when you already know which group to open.
- **Little extra value.** The run page already shows per-device events from our table, and the operator view
  shows failed groups and error text.

### When we revisit

If operators ask for run problems in the Hatchet dashboard. Then:

1. Add an optional `hatchet_log` callable to `RunEventContext` (`run_events_reporter.py`); `emit_run_event`
   calls it after the database write inside its existing try/except, so it stays best-effort.
2. Bind `ctx.log` where the context is bound: `step_runner/runner.py` (~line 495) and `step_runner/subgraph.py`
   (~line 96). `StepRunner` does not see the Hatchet `Context` today, so thread it in from the task functions
   (`execute_steps`, `execute_device_group`).
3. Send only `warning` and `error` events (not connect and progress lines), redacted, one line each:
   `[warning] r1.lab: connect retry 2/3`. Add an environment variable (default off) to enable it.
4. Tests with a fake log callable: the happy path, and a failing or full `ctx.log` never breaking the run.
   Check a fan-out run with many failing devices against a real engine for dropped lines.

---

## Frontend test and verification backlog

**Added:** 2026-10-19 · **Area:** `frontend/`, `doc/HOWTO_TEST_THE_FRONTEND.md`

Left over from the vitest coverage passes and the Playwright passes (coverage 13.5 % → about 33 % statements,
about 40 bugs fixed; the ratchet in `frontend/vitest.config.ts` (38 / 29 / 28 / 37) keeps the gain).

### Decided: no import with references the user cannot list

A user without `credentials:read`, `git.repositories:read` or `sources.*:read` may **not** import a workflow that
references a credential, git repository or source: the import dialog needs a visible replacement for every
reference, and a user who cannot list them cannot choose one (decided by the product owner, 2026-10-19). Such a
user can still import a workflow that references none of them. The dialog says why ("the list could not be loaded,
probably because you don't have permission ... ask an administrator") and keeps Import disabled; the remap hook
test "still requires a replacement when the credential list could not be loaded" pins the behaviour. Do not
add a "keep the references unverified" path without a new decision.

### Smaller findings, not fixed

- **Pages request lists a workflow-only user may not read** (round 5, 2026-10-19: done except as noted). The
  requests that were pure noise are gated with `useHasPermission` (`hooks/use-has-permission.ts`): the `/workflows`
  git list (`useWorkflowGitRepositories`, `git.repositories:read`), the credential list in the template editor's options
  dialog and in the schedule parameter fields (`credentials:read`) and the Batfish source list (`sources.batfish:read`).
  The gated components (`workflow-manage-dialog`, `workflow-save-as-dialog`, `options-dialog`,
  `schedule-parameter-fields`, `batfish-options-tab`) have component tests since round 6 (2026-10-20).
  `/reports` and `/change-requests` were checked and need nothing (router-level `reports:read` /
  `change_requests:read`, which the viewer role has). **Fixed in round 6 (2026-10-20, decided by the product owner):**
  the Nautobot source lookup on `/inventory`, in the template editor, in the Nautobot step panels, in the step's
  source dialog and in the import remap no longer reads `settings`. They use
  `GET /sources/nautobot/configured-sources` (`sources.nautobot:read`, which the viewer role holds), which returns
  only `source_id`, `url` and `token_configured`. The settings form still reads and writes the rows, and a settings
  write refreshes the new query. `use-workflow-import-remap` is still not gated: a list that could not be loaded
  stays a reason to refuse the import.
- **The Overview minimap covers node handles** at about 1200×700 (fit view ignores the panel), and **new steps are
  placed only 44 px apart**, so they overlap until Auto layout runs. Both made handle clicks fail in the browser pass.
- **`/api/auth/me` is requested twice per page load.** Harmless, but one request would do.

### Found in round 6 (hook and component tests, 2026-10-20)

Fixed: `useDeviceFilter` kept an operator the next field does not offer (`within_include` on the name field) and the
previous field's values when "custom fields" or an emptied custom field was picked; `useSavedInventories` created a
duplicate when "update" came without an id and ignored a filter inventory with no conditions (the loader did nothing
and said nothing); `useWorkflowSave` depended on mutation objects and returned a new object every render; the Save As
dialog and the Manage dialog stored a cleared folder as `""` (an overwrite and an edit both wrote it; the workflow
service now stores the root for an update too, as `create` does); the Manage dialog hid the server's reason for a
failed edit and said nothing when a delete failed (for example a workflow with runs in progress); the options dialog
kept the test device of the previous Nautobot source.

Also fixed after a decision (2026-10-20): changing the Batfish source in the template editor now clears the network and
snapshot, and `sources.batfish:query` implies listing (the source list, networks and snapshots accept `:read` or
`:query`; create, update and delete still need `:write` / `:delete`; `build_source_crud_router(also_reads=...)`,
`require_any_permission` now names the accepted permissions in its 403).

Round 7 (2026-10-22): `device-selector` has a component test and no longer toasts twice (the mutation hooks toast in
`onError`; `useSavedInventories` now toasts the one failure no mutation covers, an update without an id).
`schedule-parameter-fields` shows a hint instead of an empty select without `credentials:read`; the Save As dialog
shows "name unavailable" without an `existing_id`. Thresholds 38/29/28/37.

Browser pass (isolated stack, 2026-10-22), what ran: viewer on `/inventory` (no 403, source `pw1` bound, no
`/settings` call); `:query`-only user in the template editor (`GET /sources/batfish` 200, both sources listed, a source
change cleared the network); workflow Manage dialog (rename and folder move onto an existing name: 409 shown inline;
cleared folder stored as `/`; failed delete toasts "Workflow not found"); workflow Save As (cleared folder normalised,
overwrite offer with the server message). Not run: the schedule credential hint and the Save As "unavailable without
`existing_id`" message in a browser (unreachable there), a Nautobot source that answers (the source was a dead address),
a Batfish source that answers, runs.

Found in that pass and fixed the same day: renaming an inventory onto an existing name (now `409`, same rule as create:
a name is unique among what its owner can see; checked on rename or scope change only, so older twins stay editable), and
the Manage Workflows list keeping a row after a delete answered `404` (the hook refetches the list on a 404). Both were
checked in the browser. `useWorkflowMutations` still returns a new object every render (callers read `isPending`);
not changed.

- **Legacy folder rows:** rows stored with `""` or `NULL` as the folder are read as `/` but not migrated. Decided
  2026-10-22: no cleanup (development system, no data worth migrating).
- **Inventory names are not unique at the database level (open, 2026-10-22).** The name rule is check-then-write in
  `InventoryPersistenceService` (`create_inventory`, `update_inventory`): `InventoryRepository.name_taken` runs in one
  statement and the write commits in another, and `inventories.name` has no unique index. Two overlapping creates or
  renames to the same free name both pass. A fix needs partial unique indexes (or a lock) that also cover the
  global/private overlap, plus a pre-check for existing duplicates so `AutoSchemaMigration` does not fail on them.
  Fixed from the same review: the conflict check runs as the editor, not the owner (no
  private-name oracle); only the owner may make an inventory private; `scope` is `global` | `private` only; the Save As
  and Import dialogs treat `existing_id: null` as "no workflow to overwrite".

### Found in round 2 (hook tests)

Round 5 (2026-10-19): Save & Run writes the run-input schema once (the save carries it; `requestRun` takes
`schemaPersisted`), and a 429 now says how long to wait (`Retry-After`, `use-api.ts`) instead of the backend's generic
text. Round 4 fixed "Run saved version" using the unsaved canvas (it now reads the stored workflow and writes
nothing), `useDevicePreview` keeping stale selected ids after a new preview, and the `/workflows` 403 on the git list.

Fixed in round 2: ISE preview CIDR matching of junk, name-mode crash and missing `truncated`; unstable returns
in `useDevicePreview`, `useTemplateEditorDevice`, `useWorkflowRunActions`, `useCanvasNodeChanges`; Get Configs
posting an empty host. The ISE preview hook also refuses a blank group name or CIDR without a request now (the panel
already disabled its button). Still open:


### Second Playwright pass (2026-10-19, pages outside the builder)

Fixed in or after that pass:
- a read-only user saw New Template, Import, Edit and Delete on `/templates`;
- `/schedules` and `/change-requests` showed "No schedules yet." / "No change requests yet." after a 403;
- `/inventory` said "No Nautobot source is configured" after a 403 (now "Could not load the Nautobot source: ...");
- a schedule the engine SDK rejects showed raw pydantic text (now only the field and rule, detail logged);
- 37 router sites put `str(exc)` of a built-in exception (pydantic `ValidationError`, OS errors with paths) into a 4xx
  `detail` (now `client_error_message`, enforced by `scripts/check_http_4xx_leaks.py` in CI);
- non-admins got the built-in 20-minute idle timeout (and `switch_to_runs_on_start` defaulted) because both were read
  from `general/settings`, which needs `general_settings:read` (decided: every signed-in user may read them, now
  served by `GET /general/client-settings`, no export directory in it);
- mutation objects in dependency arrays (every hit is fixed; the last was `use-sources-settings-save.ts`, 2026-10-19).

Decided: **desktop only.** The tool has no small-screen layout (at 390 px the sidebar leaves about 100 px for the
page); `doc/claude/frontend.md` says so.

Not exercised in a browser: Reports with data, Inventory with a Nautobot source and the settings forms (sources,
users, git repositories) beyond loading them. The isolated stack has no Nautobot source.

### Not yet covered

- **Browser:** a revoked session, a 300-device fan-out run, a paused Wait & Run batch, Reports with data, the
  settings forms, and an inventory with a Nautobot source. Running a workflow and a schedule were checked by the
  product owner on the real stack; the isolated stack still has no working worker (decide how to give it one without
  letting it reach the real Hatchet engine).
- **Unit tests, largest gaps by uncovered statements** (after round 6, 2026-10-20; coverage 33.0 % → 36.7 %
  statements): `query-keys.ts` (a data file), `update-device-config` and `set-default-attributes-config` (58 each),
  then the remaining `.tsx` components (behaviour tests with the shared helpers in `src/test/`; layout is checked in
  the browser). Rank the list again with `coverage/coverage-summary.json`: it changed in round 6.
  Round 6 added the first component tests for the dialogs rounds 4 and 5 changed, and for the confirmation dialogs
  of `workflow-builder-page.tsx` (the rest of the page is stubbed, so the page's wiring beyond those is untested).
- **Raise the ratchet** (`coverage.thresholds`) after each round; never lower it. Now 38 / 29 / 28 / 37 against
  measured 38.2 / 29.7 / 29.1 / 37.9 (2026-10-22).
- **Pages that fetch more than they need** — the import dialogs were the case found; a quick check of the other
  always-mounted dialogs for queries that ignore `enabled` is cheap (`grep -rn "use.*Query()" frontend/src`).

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

## Reports from Ask the Net (`nautobot` report source, `propose_report`, CSV)

**The handoff file with the full list of not-built items and the live-check recipe is not part of the repository.**

**Added:** 2026-11-13 · **Area:** `backend/services/reports/sources/`, `backend/services/ai_assistant/tools/report_general_tools.py`,
`report_gating.py`, `report_run_*`, `frontend/.../ai-assistant/components/report-run-proposal-card.tsx`, `doc/AI_TOOL_CHAIN.md` §53, `doc/REPORTS.md`

- **Checked live (lab Nautobot 3.2.7, isolated browser stack with a scripted stand-in for the model):** six report sections, snapshot, PDF, CSV (single file and
  zip), a report in an organisation layout, the 403 without `sources.nautobot:read`, the Reports-page assistant following the source picker.
  The maintainer confirmed report writing with a real model in their own system.
- **Large Nautobot (maintainer tests on production).** More than 5000 rows of one table is an error, not a cut list. A software version used by very many
  devices may show a `device_count` that is a lower bound: the nested `devices { id }` list is not paged.
- **Nautobot older than 2.2.** The software fields (`software_version`, `software_versions`) do not exist there, so the whole Nautobot report source fails, not only
  those columns. A fallback that drops the software selection is small; do it if a target Nautobot is that old.
- **Filters are read first, filtered after.** Only `eq` / `in` on a device name and on a software version are sent to Nautobot (`_server_filters`). Location, tag,
  role, status and the software version of a device are applied after the read, so they do not avoid the 5000-row limit. Each needs a Nautobot filter of the same
  meaning, checked live.
- **Not built.** ~~Datasets for interfaces, IP addresses~~ (built: `nautobot_source.py` has `interfaces`, `ip_addresses` and `prefixes`, checked 2026-12-05) and a `locations` dataset (none found); an XLSX download; saved reports as a target of the assistant (`propose_report` only drafts a
  new one-off report); scheduled reports; a report from several Nautobot instances.
- **Ad-hoc snapshot cap per username.** `MAX_ADHOC_SNAPSHOTS_PER_USER` counts by `generated_by` (a username), so a renamed user starts again at zero.
  The snapshot has no user id; add one only if renames matter.
- **The confirm token is not single-use** (decided: generating a report only reads and stores a snapshot; bounded by the rate limit and the cap).


## `textfsm` pin (recheck regularly)

**Added:** 2026-11-17 · **Area:** `backend/requirements.txt`

- `textfsm==2.1.0` is pinned (transitive, via netmiko and `ntc_templates`). The 2.1.1 wheel installs a top-level `tests/` package that shadows
  `backend/tests` (`ModuleNotFoundError: tests.unit`). Checked 2026-11-17: 2.1.1 is the latest release and still has it; 2.1.0 does not.
- **Automated:** the `textfsm-pin` job in the weekly `audit.yml` runs `backend/scripts/check_textfsm_pin.py`. It goes red when a release newer than the pin has a wheel
  without a top-level `tests/`. Then raise the pin, run the full pytest and delete this section.


## `anthropic` SDK 2.x — DONE (verified live)

**Added:** 2026-11-14 · **Area:** `backend/requirements.txt`, `backend/services/ai_assistant/providers/anthropic_provider.py`

- **Done:** bumped `anthropic` 1.17.0 → 2.1.0 (Dependabot PR #42). The adapter and chat-service unit tests (17) and pyright pass against 2.1.0; the adapter
  uses none of the changed types (`MessageParam` is now a union alias, `Message.to_param()` returns `AssistantMessageParam`).
- **Verified live (2026-11-14, maintainer):** Ask the Net still works against `api.anthropic.com` with 2.1.0, although the SDK now sends the API key as
  `Authorization: Bearer …` (1.17.0 sent `X-Api-Key`).
- **Only if a gateway is ever added:** a LiteLLM-style gateway (`ANTHROPIC_BASE_URL`) or a TLS-intercepting proxy that reads `X-Api-Key` must be tested again.


## Ask the Net: hostname, network and interface-spelling lookups — production check

**Added:** 2026-11-16 · **Area:** `repositories/client_data_query_repository.py`, `services/ai_assistant/knowledge/playbooks/where-is-this-{host,network}.md`,
`services/network/interface_names.py`, `tools/nautobot_tools.py` (`list_interfaces`), `tools/config_backup_tools.py` (`get_config_section`), `tools/batfish_tools.py`
· `doc/AI_TOOL_CHAIN.md` §48 and the paragraphs before §49

Built and unit-tested on 2026-11-16, checked live in the lab only for the hostname fix (the seeded client was found). The rest was **not** run against a real
Nautobot, Batfish or model. The maintainer checks it on the production system and reports what has to change.

- **Hostname (`find_client`).** A name without a dot also matches the first label of the stored FQDN (`pc1` finds `pc1.example.net`, not `pc10.example.net`).
  Check with a real client name. If the stored name has another spelling than `<name>.<domain>`, the fix does not help: look at `client_hostnames` for that client.
  The lab example rows come from `scripts/seed_example_client.py` (`--remove` deletes them).
- **Playbook `where-is-this-network`.** Check that the local model reads it first (`Reading a playbook`), asks all four sources and builds the table. Seen in the lab:
  all four sources were asked, the ACI call failed (no ACI source there, expected). Not seen: the search text (`192.168.178.`), the backup age in the answer.
  Known limits: a prefix that is not on an octet boundary (/25-/31) returns the hits of the whole /24 and the model has to filter them; no text-search rule for IPv6.
  The config-backup tools are offered with the content switch and `git.files:read` (no Batfish since 2026-12-01); without them the playbook says "config backups: not available".
- **Order of the host playbook.** The playbook says client data first; in the lab the model asked Nautobot and Batfish first and client data last. The answer was still right.
  Not investigated: which playbook was selected and why the order differed. Strengthen the `when:` line or the prompt only if it causes a wrong answer.
- **Interface spellings (`Po51` = `Port-channel51` = `Port-Channel51` = "port-channel 51").** A whole name (`Po51`, `Gi1/0/1`) now lists only the same port under any
  spelling in `list_interfaces` and `get_config_section(starts_with='interface ...')`; a part of a name (`Gi1/0/`) stays a text match with an honest note.
  **Behaviour change:** `list_interfaces(name_contains='Gi1/0/1')` used to return `Gi1/0/1x` as well; use `Gi1/0/` for that. A whole-name lookup can make up to three
  Nautobot requests (one before). Check on production: a port channel asked as `Po51` and as `port-channel 51`, a port that is not documented (must give an empty
  list, never a longer name), and an IOS `Et1/5` port from the client data.
- **Batfish `interface` argument: not retried, decision open** (checked 2026-12-05: no `same_interface` use in the Batfish tools). `get_interface_properties(nodes, interface)` passes the string unchanged to `interfaceProperties`
  (`interfaces=`). The query helper itself says that parameter was never exercised against a live coordinator. Unknown: whether Batfish matches case-insensitively or
  as a regex, which name it gives a Cisco port channel (`Port-Channel51`?) and whether a miss is an empty table or the "does not exist" error (which
  `batfish_reader.py` turns into a sentence that sends the model towards "not configured"). **Check:** ask for one port channel in three spellings (`Po51`,
  `Port-channel51`, `Port-Channel51`) and note rows, empty or error. If only one works, implement the fix that needs no Batfish rules: with `nodes` set and a whole
  interface name, query the node without `interfaces=`, keep the rows whose `Interface` is `same_interface(...)` (as for Nautobot), compute the summary from all
  rows. Without `nodes` keep today's behaviour (a network-wide interface list is too large to filter client-side).
- **Other gaps.** `search_config_backups` is a free-text search: the model has to search `Port-channel51` itself (the prompt says so). `name_contains` is still a
  substring match (`Port-channel51` also matches `Port-channel510` in the partial-name path).

## Ask the Net: interface utilization (§56)

Built 2026-11-17, unit-tested only. Open: a live run on the lab device (IOS first, then NX-OS and IOS-XR: BW string, NX-OS rate unit); a real model following the playbook
`interface-utilization-of-a-device`; uplink vs downlink direction (Nautobot role of the neighbour); Port-channel members; LLDP fallback card checked on a platform without CDP.

## Ask the Net: Catalyst Center SD-Access, health, border handoffs and transits (§57-§60)

Built 2026-11-18, unit-tested; the DevNet sandbox (3.723) was checked read-only (site-health, device-detail, `sda` paths and paging, layer 3 virtual networks). It has **no
fabric**, so the operator checks on a production controller: `fabricSites` (`siteId`), `fabricDevices` (`networkDeviceId`, `deviceRoles`) and the assumption that `networkDeviceId`
equals the site-membership `instanceUuid` (else every overlay device is also listed as underlay); `layer2VirtualNetworks` rows; the handoff rows (`ipTransits`, `sdaTransits`,
`layer2Handoffs`) and `transitNetworks` settings; the `deployed` flag of a virtual network. Also open: a real model asking each question (overlay/underlay, sites, "devices in the DNAC",
health, handoffs, transits); floors and `/dna/data/api/v1/siteHealthSummaries` (not read); IP pools per virtual network; border settings (`borderDeviceSettings`). One unexplained one-off failure of
`test_catalyst_center_router.py` was seen once in a subset run (passed on every re-run; passed again on 2026-12-05, and in the full suite).

## `enrich-attributes` step and the shared file-source root

Built 2026-11-19, unit-tested only (backend 41 + helper 4 tests, panels tested with a mocked picker). Open:
- **Live run.** A real workflow with Nautobot devices and a CSV in the export directory and in a git repository; the attribute picker dialog in the browser; a stale read (`allow_stale_repository`, which needs `refresh_repository` on) showing its warning event.
- **Fan-out without a pull (2026-11-20, unit-tested only).** `refresh_repository` (default off) reads the local clone without a pull or a status check, so a fan-out of 10 children no longer queues behind pulls (deliberate, `doc/WORKFLOW-STEPS.md`). Not yet run live: a 10-device fan-out with the git source and the `git_not_refreshed` run event in the run view; the "Timed out after 90s" message should be gone. Also open: an integration test with a real Redis that cancels inside `git_repo_lock` and checks the key is released (`async_scope` is only tested with an in-memory probe); an optional per-run cache of the parsed CSV so children do not each read the file.
- **Strict git readers** (checked 2026-12-05: both still call `git_checkout` without `allow_stale`). `set-default-attributes` (`workflow_steps/set_default_attributes/git_source.py`) and `get-git-devices` (`services/git/device_service.py::fetch_devices`) call `git_checkout` without `allow_stale`; the option would need an executor flag, `get_config`, a registry entry and the `GitSourceConfigPanel` switch.
- **`get-from-config`** (checked 2026-12-05: `_load_git_repo_for_search` still in its executor) checks the repository out with its own `_load_git_repo_for_search` (it needs the repository dict as well as the directory); move it to `file_source_root.py` if that shape can be shared.
- **`read-from-file`** has the same sealed-secret and empty-value merge behaviour the `enrich-attributes` review fixed (a column or key landing on a sealed envelope with `overwrite` on; `git_repository_id` coerced with `int()`); not changed, since the step was out of scope.

## Ask the Net: compare a file with Nautobot (§61)

Built 2026-11-19, unit-tested (backend, library, frontend). **Confirmed live by the product owner the same day:** a real model, a real Gitea repository and Nautobot gave the correct lists in both directions for `serial` / `match` (no details recorded). Open: the CSV download and "Try again" in a browser; fields other than `serial` and the `contains` mode on real data; a real Gitea repository of category "CSV files" (`csv_imports`, set in Settings -> Git Repositories; the dialog option is unit-tested, not browser-checked) with a real file (delimiter, header names, size); the 5000-device cap against the real Nautobot (raise `max_items` for this tool if it bites); `software_version` and the pushed-down device filters on the real Nautobot; how stacks and devices with several serials look (one serial per device in Nautobot, a stack's members are separate devices); the MCP server tests (`mcp/nautobot`, own virtualenv) after the `list_devices` filter refactor in `libs/nautobot_read`. Decided against for now: letting the model read values (needs the data switches and a second tool), other sources than Nautobot, XLSX files.


## Ask the Net tool-chain: leftovers of the refactoring (2026-12-05)

What the refactoring of `backend/services/ai_assistant/` left open. Every item below **needs a decision** (it changes what the
model sees, what a user may do, or an audit line); none is a pure move. Done on 2026-12-05 and no longer listed: the confirm routes
check the user's assistant switch, a stored result remembers and re-checks the permissions it was produced under, device
references need the inventory switch (and an IPv4 reference the addresses switch), the five reads without an audit id record one,
the SSE stream was checked through the production Next server with gzip (`docker/DOCKER.md`).

**Behaviour or access decisions**
- **A declared data class on every tool.** Today each tool checks its switch by hand; a `gates=` on `Tool` would let one guard
  prove that every tool is gated and that a tool's declared class matches its code. Decide the form, then write the two guards.
- **Per-user rate buckets** for the device resolver (a name-resolution loop is not metered) and for the callers of the Genie parser
  that are not the replay (`get_bgp_learn_result`, `compare_bgp_learns`, the neighbour tools, the device-command confirmation).
- **`propose_report` has no bound of its own** beyond the report model (20 texts of 5 000 characters, unbounded filter strings).

**Text the model sees (each needs a real-model look)**
- **One marker encoding.** The "not shared" answer is indented (`indent=1`) for the Nautobot, Catalyst Center, ACI, inventory, DNS and
  device-name tools and compact for the Batfish query tools, config backups, client data and `get_neighbor_sources`;
  `tests/unit/test_ai_gate_markers.py` pins which tool uses which. Unifying is a model-facing change.
- the one-comma difference between the two `_NO_ACCESS`
  report sentences; the "and the raw handle" sentence in `device_tools.py` (kept on purpose).
- **The fourth projection copy** `data_sharing.filter_nautobot_attributes` (`get_device_attributes`, `get_step_result(include=['attributes'])`)
  still reports setting labels and `"never"` where the other three use `{"not_shared": "<class>"}`.

**Operations**
- The SSE check above was made on the Next server only; behind a production ingress it is still unverified.
- `run-command` with `parser: genie` and one request per step: see the "IMPORTANT" section at the top of this file.

**Not reproduced.** A device run that outlives its budget keeps its SSH session in a worker thread; the session is closed when
that thread ends (the pool's disposable path disconnects in a `finally`), pinned by `tests/unit/test_ai_device_exec_timeout.py`.
The thread itself runs on until Netmiko's own read timeout: bounded, not killed.

---

## Ask the Net: open and unverified items, by section (index)

The tool-chain notes in `doc/ai_toolchain/*.md` keep their "open" and "not verified" remarks inside the section they
belong to, with the reasoning around them. This is the index of those remarks: one line each, so nothing has to be found by
reading nine files. Where a remark is done, the section is the place to update; this list is then updated with it.
Almost every item is a **live check** (a real device, controller, Nautobot or model run) that only the maintainer can do.

**Every section: a run with a real model.** Most sections list "a real model following the playbook / answering the
question" as not done (§29, §40, §42, §45, §47, §48, §50, §52, §54, §56, §57, §58 and the Nautobot and Batfish sections).
Record the result in the section, as §42 and §47 do.

| Section (file) | Open or not verified |
|---|---|
| §24 neighbours (`device-commands.md`) | per-VRF command forms are from general knowledge, not run on a device |
| §29 device commands (`device-commands.md`) | LAB's `primary_ip4` / network driver values; whether `show startup-config` survives the redaction cap on a very large config |
| §30 config from git (`config-and-files.md`) | the optional "test with device" admin endpoint; `{nautobot.custom_fields.<name>}` does not work (no attribute groups requested) |
| §31 Nautobot tools (`nautobot.md`) | `virtual_chassis` root with `name__ic` / `id`; REST filters equal GraphQL filters (compare counts per root); whether `available-ips` lists network and broadcast address; several Nautobot sources (no `source` argument); a live run against the dev Nautobot |
| §32-§37 Batfish (`batfish.md`) | parse-diagnostic and `ipOwners` columns from the question definitions, not a real answer; `name__ie` / `name__isw` filters; `nodeProperties` calls; `Active` / `Admin_Up` / `Switchport_Mode` columns; stable interface ordering across pages; devices with hundreds of interfaces; the speed gain of §37 (compare timing logs) |
| §40 run explanations (`runs-and-workflows.md`) | no real model has answered a run question; the panel was not checked in a browser |
| §41 config search (`config-and-files.md`) | no live check against the lab repository; only the current tree is searched (no history) |
| §42 Catalyst Center (`controllers.md`) | DevNet sandbox: hostname spelling, `serialNumber` / `managementIpAddress` filters |
| §43 parsing (`device-commands.md`) | TextFSM on a real `show version`, Genie through a real shim; `ntc_templates` entries for `cisco_xe` and `hp_comware` |
| §44 cabling (`nautobot.md`) | `has_cable` live; cabling through a patch panel; whether the prompt should steer towards `cabled_only` |
| §45 neighbour discovery (`device-commands.md`) | the per-VRF forms (see §24) and the review items listed under "Open (not verified)" there |
| §46 interface by MAC (`nautobot.md`) | a real model picks `list_interfaces_by_mac`; the MCP tool was tested against a fake client only |
| §47 ACI (`controllers.md`) | a single-subnet Nautobot check; fabric-wide faults |
| §48 client data (`client-data-and-dns.md`) | larger real networks; `likely_location` with port-channels, VPC, wireless, hypervisors; the playbooks `where-is-this-host` and `where-is-this-network` with a real model |
| §49 feature learn (`device-commands.md`) | the shim's stored `ops.to_dict()` containing `_exclude` (the test is skipped without genie); the rest is in the BGP section above |
| §50 DNS (`client-data-and-dns.md`) | a per-user rate bucket; a DNS-vs-Nautobot playbook; a check against the lab DNS |
| §51 ping / traceroute (`device-commands.md`) | lab check of each family's syntax (IOS `ttl`, EOS / XR); IPv6; a playbook; a rate bucket beyond the two open runs |
| §52 walk the network (`device-commands.md`) | a released walk workflow end to end; how large a record the model copes with; the 20-devices-per-outcome limit |
| §53 reports (`runs-and-workflows.md`; also "Reports from Ask the Net" above) | Nautobot older than 2.2; more than 5000 devices; a software version used by very many devices (`device_count` a lower bound) |
| §54 interface errors (`device-commands.md`) | TextFSM column names on NX-OS, EOS, XR; the "since when" of counters |
| §56 interface utilization (`device-commands.md`) | the BW string and rate units of the IOS-XR / NX-OS templates; direction from the neighbour's role; port-channel members |
| §57 SD-Access fabric (`controllers.md`) | field names, paging and `/sda/*` paths on 2.3.7.x and 3.x; fabric-site membership as the underlay set |
| §58 Catalyst Center health (`controllers.md`) | score scales; underlay subtraction assumes `fabricDevices.networkDeviceId` equals the membership `instanceUuid` |
| §59-§60 virtual networks, border handoffs, transits (`controllers.md`) | row fields not verified on a live fabric (the sandbox has none) |
| §64 live client lookup (`controllers.md`) | everything against a real controller: key filters (`macAddress`, `ipv4Address`, `hostname`), `Wireless` view fields, the 30 minute window, `connectionStatus` with both views, cursor beyond 500 clients; a real-model run of "where is the client X now" |
| §61 file comparison (`config-and-files.md`) | the Download CSV button and "Try again" in a browser; the "CSV files" repository option; fields other than `serial` and the `contains` mode on real data; `software_version`; the 5000-device cap |

## Parser templates: TTP and custom TextFSM (2026-12-08)

- **Not verified with the user's templates:** the 48 templates in `ttp/` have not been run through the hardened
  shim (no processes, no file writes since 2026-12-08).
- **Deferred by decision:** TTP in Ask the Net and in the template editor preview; choosing a TTP template by platform
  and command (it is picked per step).
- **Unverified:** `ttp-shim-ci.yml` and the new audit job have not run on GitHub yet.


## checkmk-sync agent: live checks open (2026-12-09)

`agent/checkmk-sync/` (compare_device, sync_device, get_from_checkmk, is_in_checkmk; code ported from cockpit-ng) is built, unit-tested and
smoke-tested in its image against fake Nautobot / CheckMK servers. `get_from_checkmk` and `is_in_checkmk` were confirmed working live by the
user (2026-12-13; example workflows in `contributing-data/workflow-gallery/`); the review fixes after that check (host policy of the
rows, strict CIDR, list timeout, attribute masking) are unit-tested only. Still open: a run against the real Nautobot and CheckMK (read-only compare first, then one test host),
golden parity with cockpit on real device JSON (same device in, same normalised config out), the Redis transport, the workflow in the builder,
and exporting the cockpit priority rules into `config/checkmk/priority_rules.yaml`. Decide whether to add a separate `activate_changes`
handler (activation is global; per-device activation in a fan-out is wasteful).
