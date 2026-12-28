# AI tool chain: Released workflows, run explanations and reports

Starting released workflows (§16), run explanations, and reports from Ask the Net.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 16. Starting released workflows

> **Status (2026-11-03): built, not yet run against a real workflow.** Differences from the text below:
> release needs the new permission `workflows:release_ai` (P3, admin-granted), not the `admin` role;
> the result is **one designated step** (`ai_result_node_id`) read from the stored step result, no
> "return to assistant" step; audit is a log line plus `ai_released_by_id`/`ai_released_at` (no
> `WorkflowChange` row); tools are `list_released_workflows`, `describe_workflow`,
> `propose_workflow_run`, `get_run_result` (status = `get_run`); confirm endpoint
> `POST /ai/exec/workflow-run`; frontend: "Release to be used by Ask the Net" in the workflow
> properties panel and `WorkflowRunProposalCard`. Code: `services/ai_assistant/tools/released_workflow_tools.py`,
> `released_workflow_reader.py`, `workflow_run_token.py`, `workflow_run_exec.py`,
> `WorkflowService.release_for_ai`, `RunService.trigger_ai_run`. Not built: concurrent-run cap per user,
> device cap beyond 20 per start, waiting for a run inside one chat turn (the user asks for the result).

### 16.10 Devices, credentials and addresses outside the inventory (built 2026-11-03)

- **Devices.** The release names `ai_devices_input` (a text run input read by an enabled Get from User step; checked on
  release). `propose_workflow_run(devices=[...])` takes inventory device names, resolved by `DbDeviceResolver`
  (exact name, management address). The server builds the `name,ip[,driver]` lines
  (`services/workflow/device_lines.py`, also used by `start-workflow`) at start; the devices input is never in the
  model's `inputs` and `build_run_inputs` refuses a clash. `run.device_ids` is no longer set (no step reads it).
- **Credentials.** The workflow declares a credential run input (the step uses `credential_source: param`). The release
  marks it in `ai_credential_inputs`; the card shows a picker of the confirming user's own SSH credentials and the
  confirm body carries `credentials: {input: credential name}`. `trigger_ai_run` validates it with
  `validate_reference_inputs` as that user (private wins over global), the run's `triggered_by_id` is that user, so the
  worker resolves it the same way. Secret inputs stay unavailable to the model; a required credential input the
  release did not mark makes the workflow unstartable by the assistant.
- **Free IPv4 (onboarding).** Only with `ai_allow_free_ip`, which needs a devices input. Strict literal parse (no
  host names, CIDR, lists, whitespace, non-ASCII digits), `validate_device_host` (no loopback, link-local, unspecified,
  multicast) and, outside development, `allow_netmiko_arbitrary_hosts`. The token carries the device as "not in the
  inventory"; the card shows a warning and an optional device type from the closed `DEVICE_DRIVERS` list; without it the
  Get from User step's default driver applies. Such a device has no name (the address stands in).
- Git repositories stay a step setting of the workflow: nothing here selects one.

### 16.11 The release is pinned to what was reviewed (2026-11-03, after a review)

D7 said "clear on edit, no hash". Clear-on-edit alone left holes (a child workflow edited, a save racing a release,
a card made before a re-release), so a release is now also **hash-pinned**; the clear stays as the visible, audited
way a release ends.

- `workflows.ai_release_stamp` = SHA-256 over the workflow's nodes, edges, groups and inputs, the release settings
  (description, result step, devices input, credential inputs, free-address switch) **and the same for every workflow
  it starts** with a `start-workflow` step, transitively (`services/workflow/release_stamp.py`). Stored at release.
- A release counts (`release_is_current`) only while the stored stamp equals the recomputed one. List, describe,
  propose, confirm and `trigger_ai_run` all use it, so editing a child ends the parents' releases without finding them.
- The signed proposal carries the stamp; confirm refuses a different one ("changed or released again after it was
  proposed"), which closes the re-release window. Unreleased, changed and stale all answer 403 `workflow_not_released`.
- The token also carries a random id, recorded in Redis with `SET NX` (`token_once.py`) so a double click or replay
  starts one run. The store **fails closed**: if Redis cannot record the id the confirm answers 503
  `confirmation_unavailable` and nothing starts (no in-process fallback, which would let a replay or a second
  worker start another run). The id is *claimed* (60 s) before the start, *kept* once the run exists and was
  dispatched, and *released* when the start is refused (credential the user cannot use, engine down), so the same card
  can be corrected and tried again until it expires.
- A release pins at most 50 workflows (itself plus everything it starts). A wider graph is refused at release time
  (400) and is never "current", because a partial pin would let a workflow past the cap change under it.
- The properties panel reads `ai_release_current` from `GET /workflows/{id}`: when a workflow it starts changed, it
  says the assistant no longer offers the workflow and the releaser can release again.
- An IPv4 literal is first looked up as the management address of an inventory device (needs
  `sources.nautobot:read`, exactly one match); such a device keeps its name, platform and driver. Only an address
  the inventory does not know is a free address.
- Confirm re-resolves the devices as the user: an inventory device must still have the same address and platform,
  a free address must still pass the host policy and the operator switch.
- The card and the token carry the **resolved** inputs (defaults included, user-filled inputs and secrets left
  out). `workflow_runs.ai_result_node_id` stores the designated result step when the run starts; `get_run_result`
  reads that, so a later re-release cannot change what an older run answers.
- `get_run_result` answers only for runs the assistant started (they carry the stored step). A manual or scheduled run
  of a released workflow, and assistant runs from before 2026-11-03, have none: the model reads those with `get_run`
  plus `get_step_result`. Open choice: store the designated step on every run of a released workflow.
- Release, removal and an edit that ends a release each write a `workflow_changes` row
  (`ai_released`, `ai_unreleased`, `ai_release_cleared`) with the actor.
- A moved node counts as an edit (the stamp covers the whole canvas); that is deliberate and errs on the safe side.

### 16.1 Idea

An administrator marks selected workflows as **released for the assistant**. The assistant can list
them, read what each one does, start one with validated inputs and read its result. The workflow
itself is ordinary, built and tested in the normal editor, so complex procedures (collect, parse,
compare, report, even change steps) are written once by people and the model only chooses and
parameterises them. This is the safe way to give the assistant powerful abilities: **the model selects,
the admin has reviewed.**

It also removes a problem from §14: a released workflow runs as a normal `WorkflowRun` under its own
`Workflow`, so the hidden system workflow is not needed for this path.

### 16.2 What "released" means

- A flag set only by an administrator (P3-style rule in `doc/claude/auth.md`: changes to what the
  assistant may execute are admin-only). Proposed column: `workflows.ai_released` (bool, NOT NULL,
  scalar default `False`, so `AutoSchemaMigration` back-fills) plus `ai_released_by_id` and
  `ai_released_at`, and a `WorkflowChange`-style audit record for set and clear.
- **A release is bound to the version that was reviewed.** If the workflow is edited afterwards, the
  guarantee "it works and returns this" no longer holds. Simplest rule: any edit of a released workflow
  clears the flag, and the admin re-releases. Alternative: store a hash of the released definition and
  only offer the workflow while the hash matches. Pick one; the first is easier to explain.
- **An assistant description is part of the release**: what the workflow does, when to use it, what
  each input means and what the result contains (§16.4). Written by the author or the admin; it is the
  tool documentation the model sees (§1a), so it is reviewed like code.
- Optional gate: require a successful run of the current version before the flag can be set.

### 16.3 Tools

| Tool | Class | Notes |
|---|---|---|
| `list_released_workflows` | read | name, id, short description, category; only workflows the calling user may run |
| `describe_workflow` | read | assistant description, inputs (from `static_attributes`: name, type, required, default, description), whether devices are needed, result contract, expected duration |
| `propose_workflow_run` | execution proposal | `workflow_id`, `inputs`, `device_ids` or an inventory filter. Emits an `exec_proposal` for the user to confirm (§13.2 layer 4); the click calls the normal run endpoint |
| `get_run_status` | read | exists in spirit in `run_tools.py` / `run_reader.py`; reuse |
| `get_run_result` | read | returns the declared result as a handle + preview (§6.1), class C, opt-in |

Prefer **two generic tools** (`describe_workflow`, `propose_workflow_run`) over one tool per released
workflow, so the tool list stays small and stable (§15.2 item 1). Generating a typed tool per workflow
from `static_attributes` is possible later and gives better parameter validation for small models;
keep the generic form as the escape hatch.

### 16.4 Inputs and results

- **Inputs** reuse the existing contract: `static_attributes` declare name, type and required/default,
  and `run_input_validation.resolve_run_inputs` rejects unknown keys, missing values and type
  mismatches. The tool layer validates against this schema before it even proposes the start, so the
  model gets the error and can fix its call. A secret-typed attribute is **never** settable by the model
  (sealed secrets stay sealed; the confirmation UI collects them from the user, if at all). The same holds for an
  `attributes` input (Ask at run of `set-default-attributes`): its values overwrite device data, so the model never
  sets it, and a released run uses the step's saved values.
- **Devices** are chosen by the model only from devices the user may see in the inventory; a hard
  maximum per start; larger sets need the user to select them in the UI.
- **Result contract.** "Returns a suitable result" needs a definition. Proposal: the author marks one
  artifact or one step output as the workflow's *assistant result* (for example the output of a
  designated step or a `store-artifact`), with a short schema/description. `get_run_result` returns
  that, bounded, via a handle. Without a designated result the tool returns only status and a summary
  of step statuses. This is open design work (§11).

### 16.5 Rights and ownership

- The run is started **as the confirming user** (`RunService.trigger_run(workflow_id, data, user_id)`),
  with `trigger_type="ai_assistant"` (the column is `String(20)`; no enum). The existing rules then
  hold unchanged: the user needs `workflows:execute`, `_assert_workflow_access` applies, the user
  owns the run (cancel, approve, delete), Wait & Run approvals stay with the user. The run also goes
  through the step permissions of the confirming user: the pre-run validation reports every step they may
  not run (`missing_step_permission`) and each step is checked again just before it executes
  (`doc/claude/auth.md` "Step permissions"), so a released workflow cannot do more than the user could do by
  hand.
- A released workflow must be visible to the users who should be able to use it. Today a `private`
  workflow is accessible only to its creator, so release should require a non-private visibility (or
  an explicit decision that release grants run access). Open question.
- The assistant never gets more than the user has: if the user cannot run the workflow, it is not
  listed and `propose_workflow_run` refuses.

### 16.6 Security

- Starting a workflow is an **execution**, so §13 applies: default is a confirmation that shows the
  workflow name, the resolved inputs and the device list as data (not as model-written prose).
- A released workflow may change devices (deploy, configure). That is the admin's decision when
  releasing; the confirmation is therefore on by default. A per-workflow switch "may start without
  confirmation" (for read-only workflows) is possible later and is an admin-only part of the release.
- Budgets: maximum concurrent assistant-started runs per user, maximum starts per conversation, and
  `rate_limited("ai_workflow_start", ...)`. No chain where the assistant starts workflow after workflow
  without a user action in between unless auto-start is explicitly released.
- Child workflows (`start-workflow` step) keep working under the existing recursion guard and the
  triggering-user rule.
- The workflow's output is untrusted data when it comes back (device text inside results): same
  class C handling as any tool result.
- Audit: run id, workflow id, user id, conversation id, input keys (not values) in the audit line.

### 16.7 Why this matters for the design

- It is the cheapest way to offer complex abilities safely, and it reuses the most existing code
  (workflow editor, validation, run engine, Hatchet dispatch, run viewer, retention).
- It changes the roadmap: for repeatable procedures (collect interface errors across a site, backup
  configs, run a compliance check) build a workflow and release it, instead of a new ad-hoc tool.
  Ad-hoc tools stay for exploration. This keeps the number of risky tools small.
- A good first workflow-based increment: one or two read-only, admin-released workflows (for example
  "collect and parse show interface for a device set") to prove release, listing, start, status and
  result handles end to end, in parallel with the Batfish read tools (§10a).

### 16.8 Implementation sketch

1. Model and migration: `workflows.ai_released` (+ by, at), clear-on-edit in the workflow update path.
2. Admin API: set/clear release (admin only, audited) and a field for the assistant description and
   result designation; UI toggle in the workflow editor.
3. Tools: `list_released_workflows`, `describe_workflow`, `propose_workflow_run` (proposal),
   `get_run_status`, `get_run_result`.
4. Exec endpoint: confirm → `RunService.trigger_run` with `trigger_type="ai_assistant"`; verify the
   release flag again at start time (defence in depth, the proposal may be old).
5. Result handle storage for `get_run_result` (shared with §6.1).
6. Tests without an LLM: not released, edited after release, user without access, secret input,
   device limit, confirmation payload tamper, result truncation.

### 16.9 Open questions

- Clear-on-edit versus hash-pinned release?
- How is the assistant result declared (designated step output, designated artifact, or a dedicated
  "return to assistant" step)?
- Visibility of released workflows (require non-private, or release grants run access)?
- Auto-start without confirmation for read-only released workflows: allowed at all?
- Who may write the assistant description, and is it reviewed together with the release?
- How long a run may the assistant wait for (polling interval and time limits), and how does the
  result reach the conversation after the turn ended (§12.5)?

## 40. Run explanations in Ask the Net (2026-11-02)

**Why.** The runs page assistant (`run_viewer`, `doc/ai_integration/AI_ASSISTANT.md` §14) explains why a run failed
and what a step did. Ask the Net could not see runs. It now can, with the same tools and no second copy of the logic.

**What is shared.** `build_general_session(readers={"run_reader": ...})` adds `RUN_VIEWER_TOOLS` (`get_run`, `get_step_result`,
`get_artifact`, `list_run_events`, `get_run_workflow`) from `tools/run_tools.py` and the same `DbRunReader`
(`run_reader.py`). `run_viewer_extras()` builds the per-request state for both surfaces; `RUN_ANALYSIS_RULES` in
`prompts/runs.py` (failure vocabulary, `not_shared` handling) is the text of `RUN_VIEWER_PROMPT`; `RUN_EXPLAIN_PROMPT`
uses a shorter subset of the same fragments (`_RUN_EXPLAIN_RULES`: the Ask the Net base prompt already states the rest).
The gates are unchanged and need no new `DataClass` or operator token: device names need the inventory opt-in
(otherwise `device-N`); error text, run inputs, command output, parsed values, events and artifacts need the content
opt-in; failure records and statuses are metadata. `get_artifact` takes `artifact_id` in the form the REST route
also accepts (`ARTIFACT_ID_PATTERN` in `services/artifacts/artifact_id.py`; anything else is an input error and never reaches the reader), and records `artifact:<id>` for the audit line only
after the artifact was found, with the id in lower case; `FilesystemArtifactService` also refuses an id that resolves outside its
`artifacts/` directory (AT9a-01, D11-a).
The assistant reads only the first `ARTIFACT_READ_CHARS` (12 289) characters of an artifact (`DbRunReader` passes
`max_chars` to `RunService.get_run_artifact`, which hands it to `FilesystemArtifactService`); the REST download still reads the
whole file (AT9a-08). The extra character tells an artifact of exactly the window from a longer one, so the answer is the same
as with a whole read.

**What is new.** No run is open in Ask the Net, so the model needs a way to find one: `list_runs` (`workflow_id?`,
`status?`, `limit` 1..20, default 10). It returns metadata only (run id, workflow id and name, status, trigger, error
category, timings), newest first, through `RunService.list_recent_runs` -> `RunRepository.list_recent_runs` (which
already limits to public or own workflows; it gained the optional `workflow_id` / `statuses` filters).

**Access.** The router passes the reader when the user holds `workflow_runs:read`; the reader checks it again on every
call, and run visibility follows `RunService`. A missing and a forbidden run give the same fixed message.

**Tests.** `tests/unit/test_ai_general_runs.py`, plus the existing `test_ai_run_tools.py` (unchanged) and
`test_dashboard_service.py` (repository filters).

**Not verified.** No real model has answered a run question through Ask the Net, and the panel was not checked in a
browser. As for the runs page, that is still open.

## 53. Reports from Ask the Net: `propose_report` (2026-11-13)

Built and unit-tested; the Nautobot source was checked against a lab Nautobot; the browser flow was checked later on the isolated stack and the maintainer
confirmed report writing with a real model in their own system (`doc/OPEN_AI_TODOS.md`). "Write a report that lists the
serial numbers of the network devices" is answered from the Reports engine, so the result is an ordinary report snapshot: it
can use a report template, be opened in the Reports app and downloaded as PDF and as raw data (CSV).

* **Two report sources** (`services/reports/sources/`, `doc/REPORTS.md`). `report_data` is the report database (facts that
  *Store for Report* steps collected). `nautobot` is new: the configured Nautobot source (Settings -> Sources) read live as the
  calling user through `libs/nautobot_read`, with the datasets `devices` (grain device: role, status, device type,
  manufacturer, platform, location, primary IP, serial, tags, `software_version`, `software_lts`, `software_images`) and
  `software_versions` (grain items: version, platform, manufacturer, `long_term_support`, `device_count`, `image_files`;
  includes versions no device runs), plus `interfaces`, `ip_addresses`, `prefixes` (with `size`, `used_ip_count`, `free_ip_count`:
"free addresses in the prefixes of City A") and `locations` (all grain items; fields in `doc/REPORTS.md`). It is an adapter, not a second connection: no new setting. The query is the same
  declarative `ReportQuery`; `row_evaluator.py` applies it to the fetched rows with the rules of the SQL compiler (only scope
  `latest`; no history). At most 5000 rows of one table are read, more is an error, never a cut list.
* **Tools** (`tools/report_general_tools.py`, offered with `reports:read`; `propose_report` only with `reports:write`):
  `list_report_sources`, `list_report_datasets`, `preview_report_query`, `list_report_templates`, `propose_report`. The query
  tool is called *preview* because the playbook test forbids names starting with `run` or `execute`.
* **Gating (what the model may read).** The catalog (names, types) is always visible, sample values never. Rows of `nautobot`
  need the inventory switch, and the addresses switch as soon as `serial` or `primary_ip4` is selected, grouped, filtered or
  counted, or when a list has no `select` (that returns every field). The datasets `interfaces`, `ip_addresses` and `prefixes`
  always need the addresses switch, and the content switch when `description` is read or the list has no `select`; `locations`
  needs the inventory switch only; an unknown Nautobot dataset needs the strictest. Rows of `report_data`, and of any source not classified
  yet (fail closed), need the report-data switch. `propose_report` needs no switch: the model does not have to read a row to
  propose a report. The generated report goes from the server to the user, never through the model; after the click the model
  does not see the rows either, and the prompt says so.
* **Templates.** `list_report_templates` lists active `category=report` templates (needs `templates:read` as well): id, name,
  description and the section ids the template reads (`services/reports/template_sections.py` scans `sections["id"]`,
  `sections.id` and `section_list`). The template text is not shown. `propose_report` with a `template_id` is refused unless
  every id the template reads is among the proposed section ids (otherwise strict rendering would fail on the missing one).
* **Proposal -> click -> snapshot.** `propose_report` validates every query, then signs the whole report
  (`report_run_token.py`: user-bound, 10 minutes, HMAC) and returns a `report_run` card. Nothing is generated before the
  click. The click calls `POST /ai/exec/report-generate` (`ai_assistant:use` and `reports:write`, 10 per minute), which runs
  `ReportService.generate_adhoc` as the user: a snapshot with `definition_id = NULL`; only the newest 50 of each user are kept
  (`MAX_ADHOC_SNAPSHOTS_PER_USER`). A section that fails (Nautobot down, no `sources.nautobot:read`) makes the snapshot
  `partial`, it does not fail the click. **The token is not single-use** (unlike §16): generating a report only reads and
  stores a snapshot, so a second click is a second snapshot, bounded by the rate limit and the cap; this also means no
  dependency on Redis for a report.
* **Downloads.** The card offers *Open* (the snapshot viewer), *PDF* (`GET /reports/snapshots/{id}/pdf`) and *Data (CSV)*
  (`GET /reports/snapshots/{id}/csv`, `reports:read`, 20 per minute; `services/reports/csv_export.py`): one CSV for a report
  with one section, a zip with one CSV per section (named after the section id), UTF-8 with a byte order mark, text cells that
  a spreadsheet would read as a formula get a leading apostrophe. The snapshot viewer in the Reports app has the same button.
* **Event loop.** `ReportSource.run` is synchronous and called from a worker thread; the Nautobot source runs its async reads
  with `asyncio.run`. The app's `NautobotService` keeps connection pools that belong to the main event loop, so the source
  uses `DbNautobotQueryReader.context(isolated=True)`: a service that was never started (a connection per request) and a fresh
  vocabulary cache. Never call a Nautobot source from a thread that runs an event loop.
* **Review fixes.** One gating rule for every report tool (`tools/report_gating.py`): the Reports-page
  assistant's `run_query` (now `preview_report_query`) and `get_report_results` now apply the Nautobot rule too (a stored snapshot is judged section by
  section by its own query; a mixed snapshot withholds only the sections the switches do not cover), and that assistant's reader
  is pinned to the page's source (`DbReportReader(..., pin_source=True)`), so it can neither query nor propose a query for
  another source. A stored snapshot with a Nautobot section needs `sources.nautobot:read` to be read (routes and
  `get_snapshot`). Ad-hoc pruning uses the new `report_snapshots.is_adhoc` column. Nautobot rows are shaped tolerantly,
  `device_count` is only a count of a list, `eq`/`in` on a device name or a version are sent to Nautobot, descending order puts
  missing values first as PostgreSQL does, a template whose section ids cannot be known (`sections[variable]`) is refused at
  proposal time (literal `sections.get("x")` ids are now read, a loop over `sections.items()` needs no ids), and the card also
  warns when only the layout failed.
* **Side fix.** `models/ai_conversations.py::StoredProposal.kind` lacked `workflow_run` (and now `report_run`), so saving a chat
  that contained such a card was refused with a validation error.
* **Files.** `services/reports/sources/{nautobot_source,row_evaluator}.py`, `services/reports/{csv_export,template_sections}.py`,
  `services/ai_assistant/{report_run_token,report_run_exec}.py`, `tools/report_general_tools.py`, `report_reader.py`
  (sources, templates; a query now runs against the source named in the query), `surfaces.py::build_general_session`
  (`report_reader`, `can_propose_reports`), `routers/ai_assistant/exec_routes.py` (`/exec/report-generate`), frontend
  `ai-assistant/components/report-run-proposal-card.tsx`, `hooks/use-report-generate-confirm.ts`,
  `hooks/queries/use-report-snapshot-download.ts`. Tests: `test_report_row_evaluator.py`, `test_report_nautobot_source.py`,
  `test_report_csv_export.py`, `test_report_template_sections.py`, `test_ai_report_run_token.py`, `test_ai_report_run_exec.py`,
  `test_ai_report_general_tools.py`, `test_ai_report_general_session.py`, `test_ai_report_reader_templates.py`, the router tests,
  and the frontend card, hook and chat tests.
* **Verified live (2026-11-13, lab Nautobot 3.2.7, 6 devices, 1 software version).** The Nautobot report source through the app's own
  client: all six example sections ran (serial numbers, device types by location, software by device type, devices on
  `15.0.0`, `software_versions` with `device_count` and image files, one device by name), the snapshot was `complete`, and the
  CSV (zip) and PDF rendered. The GraphQL selections (`software_version { version long_term_support software_image_files {
  image_file_name } }` on devices, `software_versions { ... devices { id } }`) and the pushed-down filters (`devices(name: [..])`,
  `software_versions(version: [..])`) are valid on that version. Note for a local check: the app refuses a loopback Nautobot URL
  unless `ALLOW_LOOPBACK_SOURCE_URLS=true` (`core/safe_urls.py`).
* **Browser flow verified (2026-11-13, isolated stack, scripted stand-in for the model).** A scripted OpenAI-compatible server
  made the assistant call the report tools, so everything after the model was the real code: Ask the Net showed the `report_run`
  card (with no data switch on: "definitions only"), Generate created the snapshot as the signed-in user from the lab Nautobot,
  Open showed the live tables, **PDF** and **Data (CSV)** downloaded (single section: one UTF-8 CSV with a byte order mark; two
  sections: a zip named `s1.csv`, `s2.csv`), a report in an organisation layout (`list_report_templates`, section ids matched)
  rendered the template text above the live table, the three snapshots appeared in the Reports app (Snapshots tab, status
  Complete), and Explore offered the Nautobot source with both datasets. **Permission check (2026-11-13, REST and browser):** a user with
  `reports:read` but without `sources.nautobot:read` gets 403 on the Nautobot snapshot (view, PDF, CSV, template preview, send)
  and 200 on a report-database snapshot; the same user with the permission gets 200 on all of them (send answers 409 only because
  mail was not configured). The viewer shows "This report holds data from a source you may not read (sources.nautobot:read)."
  instead of data.
* **Not verified / open.** Nautobot versions older than 2.2 (the software fields would fail the whole source); a Nautobot with more than 5000
  devices, and a software version used by very many devices (the nested `devices` list is not paged, so `device_count` could be
  a lower bound). Filters other than a device name or a version are applied after the read. Later: more Nautobot datasets
  (interfaces, IP addresses, locations), more filters pushed down, an XLSX download, saved reports as a tool target
  (`propose_report` only drafts a new one-off report).

## 65. Scheduled workflows and reports (2026-12-25)

"Show me the scheduled workflows" and "show me the scheduled reports" in Ask the Net: two pure reads,
`list_workflow_schedules` and `list_report_schedules` (`tools/schedule_tools.py`, `schedule_reader.py`).

* **Rights** are those of the Schedules page, checked on every call: workflow schedules need `workflows:execute` and
  cover the workflows the user may see (`ScheduleRepository.list_visible`); report schedules need `reports:read`. Each
  is its own capability, so one permission offers one tool.
* **What leaves the reader:** workflow or report name, schedule name, cron expression or one-time date (UTC), enabled,
  last and next run; for reports also the last execution's status and the delivery channels. Run input values, email
  recipients, subjects, channel names and error texts are never read into the answer, so no data switch applies.
* The next run is `compute_next_run`, shared with the dashboard. Disabled schedules have none. Enabled schedules come
  first, soonest first; at most 50 are listed, `total` says how many there are.
* Both tools filter by `name_contains` (workflow, report or schedule name) before the cap, the workflow tool also by
  `workflow_id`, which every workflow row carries because workflow names are not unique. A one-time schedule whose time
  has passed has no next run.
* **Not verified live** with a real model.
