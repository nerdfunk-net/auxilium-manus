# Open TODOs

Running list of known, deliberately-deferred cleanups. Each entry says what the
end state should be and what is currently blocking it, so a future session can
pick it up without re-deriving the context.

This file holds everything that is neither AI nor a workflow step. Split 2026-12-17:
`doc/OPEN_AI_TODOS.md` (the AI assistant and Ask the Net) and `doc/OPEN_WORKFLOW_STEPS.md`
(workflow steps, their agents and parsers).

---

## Stored canvas JSON is spread onto the DOM by React Flow (found 2026-12-15, HIGH; frontend allow-list done 2026-12-15, backend allow-list and repair script built and committed 2026-12-17; browser-checked; repair found nothing; only a manual-sync note open)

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
`executeWorkflowImportSave` run the same allow-list (file import and gallery). Not browser-checked.

**Done (backend, 2026-12-17):** `backend/models/workflow_canvas.py` (`CanvasNodeModel`, `CanvasEdgeModel`, `extra="ignore"`);
`WorkflowCreate` / `WorkflowUpdate` run every node and edge through it (unknown fields dropped, a node without a string `id`, or an edge
without `source` / `target`, is a 422; `canvas_groups` is not covered on purpose: `synthesizeGroupNode` in `canvas-group-projection.ts` builds the React Flow group node field by field
(no spread of the stored group), so a stored group's extra fields never reach the DOM; checked 2026-12-17). `backend/scripts/strip_canvas_fields.py`
cleans stored rows (dry run by default, `--apply` writes; keeps `updated_at`). Tests: `tests/unit/test_workflow_canvas_allow_list.py`
(mutation-checked). The script was run on the real database and found nothing to repair (2026-12-17); had it changed a workflow released for Ask the
Net, the release would no longer match its stamp (the stamp hashes the canvas). **Still open:** the two allow-lists (frontend
`canvas-allow-list.ts`, backend `models/workflow_canvas.py`) are kept in step by hand; a field added to one must be added to the other.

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

**Browser check (2026-12-17, isolated stack, React Flow 13.1.0).** Sanitizer switched off in a scratch copy:
- `domAttributes`, `className` and `style` of a stored node reached the DOM: `data-*` and `title` attributes, the class, an
  outline and a remote `background-image` URL (a request beacon). A string `onClick` did nothing.
- `dangerouslySetInnerHTML` is **not** an XSS: the node wrapper has children, so React throws "Can only set one of `children`
  or `props.dangerouslySetInnerHTML`", the canvas shows "Canvas render error" and the workflow cannot be opened (denial of
  service for whoever opens it; the edge `<g>` has children too). No script execution was shown, so the severity is closer to
  MEDIUM than HIGH.

Sanitizer on: the same row opened normally, injected nothing, and Save wrote it back clean. API: POST and PUT with those fields
came back without them. The repair script found nothing on the real database.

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

## Inventory `all_devices` field (built 2026-11-19, committed on `main`; live checks done 2026-12-17)

Review: findings 1, 2, 4, 5 fixed, 3 not applicable (every device has a location, Nautobot 3).

- ~~**Live check.**~~ Done (2026-12-17). Checked live by the product owner in the builder: `All Devices` + `Location not_equals`,
  a negated group (`all_devices` AND NOT(`name contains` ...)) and a negated custom field. All worked. Ask the Net answered
  "List all devices from nautobot but not device switch.lab.zz" correctly. A saved inventory "All Devices but not switch.lab.zz"
  ran in a Get Backups workflow correctly. Nothing is left to check live; what stays open is the unbounded query below.
- **Negate in the builder (fixed 2026-12-17, uncommitted).** Two bugs made a negated group look missing: the NOT badge was hidden
  for a group that is the first item or at the root (`showsGroupLogicBadge` in `inventory/utils/group-utils.ts` now shows NOT
  everywhere; the Logical Tree dialog calls the shared `generateConditionTreeAscii` instead of its own copy), and the Negate box
  did nothing for "+" (Add Condition); now `addConditionToTree(..., negate)` wraps the condition in its own NOT group. The
  checkbox stays ticked after an add (same as Group); resetting it is a UX choice. The workflow step has no builder of its own
  (it links a saved inventory); `formatLogicalExpression` and `treeToOperations` handle a negated group at any position.
- **Unbounded all-devices query (decided 2026-12-17: no cap for now, warning log added, uncommitted).** A cold cache plus All Devices loads the whole fleet in one GraphQL response
  (`_query_all_devices_live`, no `limit`; same as the cache refresh). A cap or a confirmation on the preview
  response is a product decision.
  *Checked 2026-12-17 (3-device fleet):* after "Clear cache" a preview logs `Cache miss ... falling back to Nautobot API`, then one
  GraphQL POST (about 100 ms) and `Retrieved 3 total devices`. A preview never writes the cache; only the 5-minute cron
  (`RefreshNautobotDeviceCache`) and the Rebuild button do, so the cache is empty until the next tick (confirmed: it refills by
  itself, and Rebuild shows 6 items: the bulk key plus the five field indexes). The full fetch therefore happens only in the gaps
  (after a clear, a Redis restart, a failed refresh, before the first tick, or with caching switched off). Nothing to measure
  on a small fleet. **Decision (product owner, 2026-12-17):** no cap, paging, lock or write-on-miss for now; the live fallback now logs
  a WARNING (`Fetched all devices live because the bulk cache '<key>' could not serve them: N devices in X ms`, only when caching is on,
  so a stopped cron is no longer silent). **Revisit** (cap, paging, one fetch at a time, or filling the cache on a miss) when that line
  shows a large N or a slow X in a real environment. Unexplained and cosmetic: the clear logged
  `0 keys removed` although the cron had written the cache four minutes earlier.
- ~~**`get-ise-devices` is not strict.**~~ Done (checked 2026-12-05): `_resolve_devices_via_nautobot` calls `preview_inventory(..., strict=True)`, so a failed
  evaluation no longer reads as "no devices".
- **Glossary editor** (`glossary-filter-editor.tsx`) has its own field list without All Devices on purpose.

---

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

---

## Dashboard (`/dashboard`, `doc/DASHBOARD.md`)

Redesigned 2026-12-07 (KPI tiles, Runs over Time, Runs by Status, Schedule Calendar, Add card panel). Open:

- **KPI window is fixed at 7 days** (`useKpis()` in `widgets/kpi-widgets.tsx`); the endpoint already takes `range`. Make it a card setting.
- **Chart hour labels are UTC** (buckets are UTC); a timezone parameter would fix it for hourly views. The calendar already uses the browser's time zone.
- **Not built:** KPI sparklines, run duration trend, top failing workflows / devices, schedule heatmap.
- **Older scheduled runs have no `schedule_id`**, so the calendar shows them by workflow name only (`doc/SCHEDULES.md`).

---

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

---

## Isolate Jinja rendering outside the AI assistant — DONE (checked 2026-12-05)

Every render of author Jinja runs in a killable child process (`core/isolated_process.py`, `core/jinja_worker.py`): the template
editor's preview (`POST /templates/render`, through `services/ai_assistant/render_isolated.py`), the report renderer, and the
workflow steps (`workflow_steps/common/jinja_render.py`, 10 s per job, 4 children per worker). `services/templates/templates_service.py`
no longer renders at all. The details of the step side are in `doc/WORKFLOW-STEPS.md` "Author templates and replace rules".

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

## `textfsm` pin (recheck regularly)

**Added:** 2026-11-17 · **Area:** `backend/requirements.txt`

- `textfsm==2.1.0` is pinned (transitive, via netmiko and `ntc_templates`). The 2.1.1 wheel installs a top-level `tests/` package that shadows
  `backend/tests` (`ModuleNotFoundError: tests.unit`). Checked 2026-11-17: 2.1.1 is the latest release and still has it; 2.1.0 does not.
- **Automated:** the `textfsm-pin` job in the weekly `audit.yml` runs `backend/scripts/check_textfsm_pin.py`. It goes red when a release newer than the pin has a wheel
  without a top-level `tests/`. Then raise the pin, run the full pytest and delete this section.
