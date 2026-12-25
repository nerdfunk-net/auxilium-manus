# Architectural Overview

Deep-dive notes on how specific parts of the system behave, aimed at answering
"how does this actually work" questions that aren't obvious from the code
layout alone. Complements `doc/WORKFLOW-STEPS.md` (step contracts, registry,
fan-out) and `doc/MANUS_BASIS_DATATYPE.md` (the canonical `WorkflowContext`/
`DeviceContext` shape, capability model, merge rules) rather than repeating
them — this file references those docs instead of duplicating them.

More topics will be added here over time.

---

## Step execution granularity: once per node, not once per device

**Question:** When a workflow step runs against many devices, does the engine
call that step's code once per device, or once for the whole batch? If I add
a new step, do I need to worry about it being invoked repeatedly per device?

**Answer:** Once per node, per run. A step's `execute()` (the contract is
documented in full in `doc/WORKFLOW-STEPS.md` → "executor.py — required for
every executable step") is called **exactly once** by `StepRunner`
(`backend/services/execution/step_runner.py`) each time execution reaches
that node — never once per device. It receives the **entire** current device
set in a single `context: WorkflowContext` argument, where
`WorkflowContext.devices` is a `dict[str, DeviceContext]` holding every
device that reached this node from upstream (canonical shape defined in
`doc/MANUS_BASIS_DATATYPE.md`; see "Per-device data isolation" below for the
isolation guarantees). There is no per-device invocation of `execute()`
anywhere in the engine — `doc/WORKFLOW-STEPS.md`'s "Execution path" diagram
(`StepRunner.execute_all() → STEP_REGISTRY[step_type] → execute()`) is the
whole call chain, and it runs once per node.

### What a step does with that dict is entirely up to the step

Since `execute()` gets the whole `context.devices` dict at once, how it
processes those devices — sequentially, concurrently via `asyncio.gather`,
one external call per device, or several devices batched into one external
call — is a private implementation choice inside that step, invisible to the
engine and to every other step. Nothing about `StepRunner`, the registry, or
the canvas/config changes based on that choice.

A concrete example: `get-pyats-running-config` and `get-pyats-snapshot`
(`backend/workflow_steps/get_pyats_running_config/executor.py`,
`get_pyats_snapshot/executor.py`) originally looped over `context.devices`
and made one HTTP call to the pyATS shim per device. They were later changed
to group devices by `pyats_source_id` and make one shim call per chunk of up
to 5 devices instead (`backend/services/pyats/batch.py`, grouped by `backend/workflow_steps/common/pyats_batch.py`; full
rationale in `doc/PYATS_INTEGRATION.md` → "Get & Parse Config"). Both before
and after that change, `StepRunner` still called each step's `execute()`
exactly once per node, with the same full `context.devices` dict — only the
loop *inside* the executor changed.

### Two exceptions to "one node at a time": fan-out and branch concurrency

Under `fan_out.enabled: true` (`doc/WORKFLOW-STEPS.md` → "Fan-out
execution"), each device or chunk runs as its own independent Hatchet child
workflow. Inside that child branch, every step's `execute()` is still called
exactly once per node — but now once **per child**, each with its own
disjoint subset of `context.devices` (one device in `per_device` mode, one
chunk in `chunked` mode), not once for the parent's whole device set. The
"once per node" rule still holds; fan-out just means there are now multiple
parallel node-executions, each scoped to fewer devices.

Separately — and this does not require fan-out at all — two canvas nodes
with no dependency edge between them run **concurrently**, not sequentially.
See "Branch-level concurrency" below for the full mechanics; the short
version is that `execute()` is still called exactly once per node either
way, just not necessarily one-after-another in canvas order anymore.

---

## Branch-level concurrency: independent nodes run in the same wave

**Question:** If the canvas has two branches with no dependency on each
other — `a → {b1, b2} → c` — do `b1` and `b2` run one after the other, or at
the same time? And if they do run concurrently, what stops them from
corrupting shared state (the run's own DB rows, a shared git repository)?

**Answer:** They run concurrently, in every execution path (a plain run, a
post-fan-in resume, and inside one fan-out child's own subgraph) — this is
not opt-in and has no canvas toggle, unlike `fan_out.enabled`. Two
serialisation mechanisms make that safe: one for the run's own bookkeeping,
one for git.

### How the scheduling works

`StepRunner` groups the topologically-sorted canvas into dependency layers —
`services/execution/graph.py::topological_generations` — instead of walking
one flat list. Every node in a layer has all its parents in strictly earlier
layers, so nodes within one layer never depend on each other by
construction. `execute_all` (phase 1), `resume_after_join` (phase 4), and
`subgraph.run_subgraph` (fan-out children) all walk layer by layer; within a
layer, `StepRunner._run_wave` runs every node's `execute()` concurrently via
`asyncio.gather(..., return_exceptions=True)`, and the walk only advances to
the next layer once the whole current one finishes. `c` above only starts
once both `b1` and `b2` are done — not through any wait/join primitive, just
because it isn't "ready" (all parents finished) until then.

A hard, unexpected exception in one sibling (not a step-level failure — those
are already caught and turned into a failed `WorkflowStepResult`, same as
before) doesn't strand or cancel the others in that layer; they finish, then
the exception is re-raised, matching the pre-concurrency contract that such
an exception aborts the whole run — just after the layer completes instead
of immediately.

### The run's own Session

All of this happens inside one `StepRunner` instance sharing one SQLAlchemy
`Session`, which is not safe for interleaved concurrent use. Rather than
give each concurrent branch its own `Session` (the fan-out-child pattern),
`StepRunner` holds a single `asyncio.Lock` (`self._db_lock`) and every
`WorkflowStepResult` write goes through `_persist_step_result`, which
acquires it. This works because `RunRepository.update_step_result`/
`create_step_result` already call `self.db.commit()` internally — each write
is already a self-contained unit, so the lock only needs to stop two
commits interleaving, never the surrounding step work (SSH sessions, HTTP
calls) that's the actual reason to run branches concurrently in the first
place.

### Git working trees

A workflow step (`git-clone`/`git-pull`/`git-push`, `store-artifact` with
`destination: git`, `open-change-request`) that touches a `GitRepository`'s
on-disk working tree is a different hazard: two concurrent callers against
the *same* repository — two sibling branches, or a fan-out child on another
Hatchet worker entirely (a different process, so `StepRunner`'s in-process
`_db_lock` can't help there) — can race on `index.lock` or a non-fast-forward
push. `services/git/repo_lock.py` closes this with a Redis `SET NX EX`
advisory lock keyed by `git_repository_id`. Without a usable cache (Redis not
configured, or erroring while acquiring) the outcome depends on
`GIT_REPO_LOCK_REQUIRED`, which is on by default outside development: the step
**fails** with a retryable `repo_locked` error and does not touch the working
tree; in development the lock is skipped with a warning. A lock that stays held
by another caller past the 90 s acquire timeout **fails the step**
(`GitOperationError`, a `RuntimeError` carrying a `repo_locked` failure record)
in every environment rather than proceeding on a shared working tree. It does not turn N concurrent callers into one
logical operation, only into N safely-serialised ones — see `doc/WORKFLOW-STEPS.md` → "Writing
concurrency-safe steps" for the author-facing guidance on why a git-touching
step still usually belongs after a join point.

---

## Per-device data isolation

**Question:** When a workflow runs against multiple devices, how can we be
sure the app treats each device separately and never mixes their data? Can a
device "see" the attribute bag of another device?

**Answer:** Isolation is structural, not just conventional — the data model
and the resolver APIs make cross-device reads impossible by construction.

### The data model

Every device's state lives in its own `DeviceContext` object
(`backend/models/workflow_context.py`):

```python
class DeviceContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    hostname: str
    ...
    attribute_bags: dict[str, dict[str, Any]] = Field(default_factory=dict)
    parsed: dict[str, Any] = Field(default_factory=dict)
    command_results: dict[str, list[CommandResult]] = Field(default_factory=dict)
    status: DeviceStatus = DeviceStatus.PENDING
    errors: list[DeviceError] = Field(default_factory=list)
```

A `WorkflowContext` — the single envelope that flows along every edge of the
workflow graph — just holds a `dict[str, DeviceContext]` keyed by device ID:

```python
class WorkflowContext(BaseModel):
    devices: dict[str, DeviceContext] = Field(default_factory=dict)
    pending_commands: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
```

There is no shared/global attribute bag that all devices write into. Each
device's `attribute_bags` is its own dict instance.

### No cross-device read path exists

The functions that resolve attribute values only ever take a **single**
`DeviceContext` as input:

- `resolve_device_attribute(device, path)` / `resolve_device_value(device, path)`
  (`backend/services/workflow_context/attribute_path.py`) — resolves a dotted
  path against *that device's* `attribute_bags` / `parsed` / scalar fields
  only.
- `build_jinja_context(device, ...)` (`backend/workflow_steps/common/jinja_render.py`)
  — same pattern; builds the Jinja namespace from one device.

Neither function receives the rest of `WorkflowContext.devices`, so a Jinja
template or a `route-on-attribute` condition evaluated "for device A" has no
syntax that can address device B's data — the resolver simply never receives
it.

### Per-device processing is immutable, not shared-mutable

Steps that operate on multiple devices (e.g. `run-command`,
`backend/workflow_steps/run_command/exec_mode.py`) loop/gather over
`context.devices` and call a per-device helper (`_run_on_device(device_id,
device, ...)`) that returns an **updated copy**:

```python
failed = device.model_copy(update=update)
return device_id, failed, False
```

Results are reassembled into a new `devices` dict afterward. One device's
failure or update can't leak into another device's copy, because each
`DeviceContext` is an independently produced, immutable Pydantic model.

This same discipline is also what makes concurrent sibling branches safe (see
"Branch-level concurrency" below): two nodes with no dependency edge share
the identical `WorkflowContext` object as their input (no defensive copy is
made), so their concurrent execution only stays correct because neither
mutates it — every step is expected to produce new copies via
`.model_copy(...)`, never write into `context.devices`/`.metadata`/a
`DeviceContext`'s fields in place.

SSH sessions follow the same per-device discipline: `DeviceSessionPool`
(`backend/services/network/netmiko/session_pool.py`) keys pooled connections
by `(host, device_type, credential_reference)`, so a session is never shared
across devices.

### Fan-out strengthens isolation further

When an inventory step has `fan_out.enabled: true` (see
`doc/WORKFLOW-STEPS.md` → "Fan-out execution"), each device or chunk runs as
an **independent Hatchet child workflow**, each with its own disjoint subset
of `context.devices` — physical process-level separation, not just logical
separation within one context. `merge_fan_out_contexts`
(`backend/services/workflow_context/merge.py`) performs a plain union of
devices when folding children back together; it never merges two children's
data for the same device, since fan-out children own disjoint device sets by
construction.

**Caveat:** this guarantee is about *device* data. Workflow-level
`WorkflowContext.metadata` (not `attribute_bags`) merges with
**first-child-wins** semantics on conflict under fan-out — so a step that
writes an aggregate value into `metadata` expecting a per-run total will not
get that reconstructed correctly across fan-out children. Device data itself
never mixes.

---

## Scheduling: cron and run-once-in-the-future

**Question:** When a workflow is configured with a cron schedule or a
one-time future run, is it registered with Hatchet so it fires without the
workflow ever being opened again?

**Answer:** Yes. Once saved, the schedule is owned entirely by Hatchet's own
server-side scheduler. Neither the frontend/browser nor even the FastAPI API
process needs to be running for it to fire — only PostgreSQL and the Hatchet
**worker** process matter.

> **Many schedules per workflow, each parameterized.** A workflow is no longer
> limited to one schedule. `workflow_schedules.workflow_id` is a plain indexed
> FK (not `UNIQUE`), each row carries its own `name` and `run_inputs` (a
> per-schedule static-attribute value bag), and schedules are managed from the
> dedicated **Schedules** app (`/schedules`), not the workflow builder's
> properties panel. See `doc/SCHEDULES.md`. The mechanics below are otherwise
> unchanged.

> **Report schedules** use the same Hatchet cron / one-time triggers
> (`services/execution/hatchet_triggers.py`) with their own task,
> `ReportScheduleTrigger`; they create no workflow run. See `doc/SCHEDULES.md`
> "Report schedules".

### 1. Saving a schedule registers it with Hatchet immediately

`ScheduleService.create_schedule` / `update_schedule`
(`backend/services/execution/schedule_service.py`) registers the schedule
directly with Hatchet at save time:

```python
if schedule.schedule_type == "cron":
    result = hatchet.cron.create(
        workflow_name="ScheduledWorkflowTrigger",
        cron_name=f"workflow-{schedule.workflow_id}-schedule-{schedule.id}",
        expression=schedule.cron_expression,
        input={"workflow_id": schedule.workflow_id, "schedule_id": schedule.id},
        additional_metadata={"workflow_id": schedule.workflow_id},
    )
else:
    result = hatchet.scheduled.create(
        workflow_name="ScheduledWorkflowTrigger",
        trigger_at=schedule.run_at,
        input={"workflow_id": schedule.workflow_id, "schedule_id": schedule.id},
        additional_metadata={"workflow_id": schedule.workflow_id},
    )
```

Both paths target a fixed wrapper workflow, `ScheduledWorkflowTrigger`, with a
small, fixed payload (`workflow_id`, `schedule_id` — not the workflow
definition or the `run_inputs` themselves). The `cron_name` is keyed on the
**schedule** id, not just the workflow, so a workflow's multiple schedules
don't collide. The returned Hatchet cron/scheduled ID is persisted on the
`WorkflowSchedule` row (`hatchet_cron_id` / `hatchet_scheduled_id`) so it can
be deleted or replaced later (`_delete_hatchet_entry`).

Creating a schedule also **publishes the workflow to the background tier**
(`BackgroundTierService.publish`, concurrency limit from the dialog, default
`1`) so overlapping fires of the same workflow are serialised by Hatchet
rather than each opening its own device fan-out — see "Background-tier
workflows" below. This is why `POST /api/schedules` requires
`workflows:publish`. Registration is all-or-nothing: if the Hatchet call fails, the schedule row
is removed again **and** the publish this call caused is undone (a tier it created is removed; a
tier that already existed stays, with its previous concurrency limit), so a failed create never
leaves a half-published workflow behind. An unreachable engine (transport error or 5xx) answers the
same `503` and message as a manual trigger.

### 2. Firing is owned by Hatchet, independent of the app

When a cron tick or a `run_at` timestamp arrives, Hatchet's engine (its own
DB/queue, external to this app) dispatches `ScheduledWorkflowTrigger` to
whichever **Hatchet worker process** is running — in dev, that's
`python scripts/run_worker_dev.py`. This is a separate process from the
FastAPI API and from the frontend; no browser tab or open workflow editor is
involved at all.

### 3. The wrapper workflow does the actual dispatch

`dispatch()` in `backend/hatchet/workflows/scheduled_trigger.py` runs inside
the worker process when triggered:

1. Re-reads the `WorkflowSchedule` row and skips if it was disabled/deleted
   between the tick firing and this task running (avoids running a stale
   config — cron replays a fixed input payload, it doesn't call back into the
   app to check first).
2. Creates a fresh `WorkflowRun` row (`trigger_type="scheduled"`, `schedule_id` = the schedule that fired;
   the schedule calendar reads it, `doc/SCHEDULES.md`).
3. Marks the schedule triggered — disabling it if `schedule_type == "once"`
   (a one-time trigger is consumed on fire; a cron keeps repeating).
4. Resolves `run_inputs` by merging the **schedule's own `run_inputs`** with
   the workflow's declared static-attribute defaults
   (`services/execution/run_input_validation.py::resolve_run_inputs`), then
   re-checks every `type: "reference"` value still resolves for the schedule
   owner (`services/execution/reference_resolver.py::validate_reference_inputs`
   — inventory not deleted, credential not rotated away). A required attribute
   still missing, or a reference that no longer resolves, fails the run
   immediately (`status="failed"`, `error_category="configuration"`) rather
   than dispatching with an incomplete/broken input bag. `triggered_by_id` is
   the schedule's `created_by_id`, so credential/inventory resolution is scoped
   to that user.
5. Dispatches into the execution engine exactly like a manual "Run" click
   would, via the same resolver both paths share:
   `resolve_dispatch_workflow(workflow, db).run(WorkflowRunInput(run_id=run.id), wait_for_result=False, ...)`
   (`hatchet/workflows/dispatch.py`) — see "Background-tier workflows" below
   for what that resolver actually picks.

### Summary

- The schedule lives in Hatchet's own scheduler from the moment it's saved —
  not in application memory, not tied to a browser session.
- For a workflow on the default (unpublished) tier, only two things need to
  be up for a scheduled run to actually execute: the **Hatchet worker
  process** (`hatchet/worker.py`) and **PostgreSQL**. The API process and
  frontend can be down. A workflow published to the background tier
  additionally needs the **dynamic worker process** (`hatchet/dynamic_worker.py`)
  up — see "Background-tier workflows" below.
- A **required static attribute with no default** must be supplied by the
  schedule's own `run_inputs` (the Schedules app validates this at save time).
  A schedule that doesn't cover it — or a manual-trigger workflow with no
  schedule — still fails such a run immediately with a configuration error.

---

## Hatchet run labelling and operator diagnostics

**Labels.** Hatchet names a run `<workflow name>-<timestamp>` and the SDK has no per-run display name, so
every run we trigger carries `additional_metadata` (`hatchet/workflows/run_metadata.py`, all values strings):
`run_id`, `workflow_name`, `trigger_type`, and `parent_run_id` for a child started by a `start-workflow` step.
Fan-out device groups (`DeviceGroupExecution`) carry `run_id` and `parent_run_id` (both the parent's), `child_index`
and `trigger_type=fan_out`. The Hatchet dashboard filters on these keys.

**Operator view** (permission `hatchet_settings:read`, rate limited, read-only, never returns task input/output):

- `GET /hatchet/runs/{run_id}` - the engine's status, tasks, events and fan-out children for one of our runs
  (`services/hatchet/hatchet_diagnostics_service.py`). The caller must also be allowed to see the run's workflow.
  A mismatch between our run status and the engine's (for example run still `running` here, `FAILED` there) is
  reported in `mismatch`. An unreachable engine returns `engine_reachable=false`, not a 5xx.
- `GET /hatchet/workers` - workers the engine lists, their slots and heartbeat, and which configured worker
  (live / background) has no active process.
- `WorkflowRunResponse.hatchet_dashboard_url` - "Open in Hatchet" link
  (`{HATCHET_DASHBOARD_URL or server_url}/tenants/{tenant_id}/runs/{hatchet_run_id}`), set only by
  `GET /runs/{id}` and only for users with `hatchet_settings:read` (the dashboard shows task input and output).
  `user:password@` in the base URL is stripped.

**Large fan-outs.** The panel does not list every device group. Exact counts per status come from the engine's task
metrics for the parent run's spawning task(s) (`hatchet.metrics.aio_get_task_metrics`, no row limit); only groups
that need attention are listed, failed and cancelled first (at most 100), then running and queued (at most 50), found
through the `parent_run_id` metadata. Completed groups are counted, not listed. `child_summary.truncated` is set when
more groups need attention than are shown, and `exact=false` when the metrics call failed and the counts come from
the listed rows only. The engine event list keeps the last 200 events (`events_truncated`). The window is the
run's whole span (creation to finish, or now), at most 30 days (`truncated` beyond that); a span of 7 days or more is
listed through the SDK's per-day pagination. Every engine call has a 10 s timeout, and the request's database session
is released before the engine is asked.

UI: "Engine details" on the run detail pane (`run-engine-panel.tsx`) and the Workers card in Settings -> Hatchet.
Engine error text is length-capped and URL credentials are masked, but it is otherwise engine-supplied: that is why
the panels sit behind `hatchet_settings:read` and not `workflow_runs:read`.

---

## Background-tier workflows: per-workflow Hatchet identity

**Question:** Every workflow dispatches through one shared Hatchet workflow,
`"WorkflowExecution"` — so how can I get Hatchet's own per-workflow
concurrency limit (e.g. "never run two overlapping instances of this specific
workflow") when Hatchet only sees one workflow type across the whole app?

**Answer:** A workflow can be **published** to a second, opt-in tier that
gives it its own dedicated Hatchet workflow name, registered on a **second,
separate worker process** — without changing anything about the default,
unpublished path.

### The two tiers

- **Default (unpublished):** every workflow starts here. Dispatch always
  targets the single static `"WorkflowExecution"` workflow
  (`hatchet/workflows/workflow_run.py`), run by `hatchet/worker.py`. Zero
  friction — create, edit, and run a workflow with no extra step, exactly as
  before this feature existed.
- **Published (background tier):** an admin (`workflows:publish` permission)
  toggles "Publish to background tier" in the workflow's Properties panel,
  optionally setting a concurrency limit. This writes one row to
  `workflow_background_tier` (`core/models/background_tier.py`) — existence
  of the row *is* the published flag — assigning the workflow a permanent,
  deterministic name, `f"WorkflowBackground-{workflow_id}"`, keyed on the
  workflow's own database ID — deliberately not its display name, which has
  no uniqueness guarantee in this app (`repositories/workflow_repository.py::name_exists`
  only enforces uniqueness within `(name, folder, creator_id/visibility)`,
  and only as a soft check at save time, not a database constraint).

### Dispatch resolution

Both dispatch call sites — `RunService.trigger_run` (manual "Run") and
`scheduled_trigger.py`'s `dispatch` task (scheduled/cron) — resolve the
target through one shared helper, `resolve_dispatch_workflow(workflow, db)`
(`hatchet/workflows/dispatch.py`): unpublished → the existing
`workflow_execution` object; published → a lightweight client handle built
from `hatchet_workflow_name`. Both paths call `.run(..., wait_for_result=False)` on whichever
object comes back — a run doesn't know or care which tier it's on beyond that
one lookup.

The dispatch call is synchronous and the Hatchet SDK retries an unreachable engine for about 17 s,
which would hold one of the web server's threads per trigger during an outage. `RunService` therefore
releases its database connection before the call and guards it with a per-process circuit breaker
(`services/execution/dispatch_breaker.py`): after a failed dispatch the breaker stays open for 15 s and
further triggers answer `503` ("The workflow execution engine is unavailable. Try again in a minute.")
immediately; the first dispatch after the window is a real attempt, and a success closes the breaker at
once. The failed run is stored with status `failed`, never left pending.

### The second worker

A dedicated worker process, `hatchet/dynamic_worker.py`, registers one
Hatchet workflow per published row at startup — each attaching the *same*
`prepare`/`execute_steps` task functions `WorkflowExecution` uses (via a
shared `build_workflow_execution()` factory), just under a different name and
optional `concurrency=` limit. It also registers `DeviceGroupExecution`
alongside them, so fan-out from a published workflow still works.

Because Hatchet's worker action registration is fixed for a process's
lifetime, a newly published/edited/unpublished workflow only becomes
dispatchable once this process restarts. It handles that itself.

It logs to its own sink, `worker-background.log` (process name
`worker-background` in `core/logging_config.py`), rather than sharing the live
worker's `worker.log` — two processes must never write the same
`RotatingFileHandler` file. Settings → Logging lists both worker files, and the
persisted overrides are re-applied per process on each worker's startup.

### How the restart is triggered — no Redis, no pub/sub, no event

Publishing (or unpublishing, or editing a concurrency limit) writes **only** a
row to `workflow_background_tier` — `BackgroundTierService.publish` /
`BackgroundTierRepository.publish` (`services/execution/background_tier_service.py`,
`repositories/background_tier_repository.py`). Nothing is sent to Redis,
Hatchet, or any other process at that moment; the API request just commits
and returns.

The dynamic worker independently polls that same table for a change — it is
the one doing the watching, not the one being notified:

```python
# hatchet/dynamic_worker.py::_self_restart_on_change
while True:
    await asyncio.sleep(poll_interval_seconds)   # HATCHET_DYNAMIC_WORKER_POLL_INTERVAL_SECONDS, default 30s
    with SessionLocal() as db:
        fingerprint = BackgroundTierRepository(db).fingerprint()
    if fingerprint != initial_fingerprint:
        os.kill(os.getpid(), signal.SIGTERM)
        return
```

`fingerprint()` is one cheap aggregate — `SELECT COUNT(*), MAX(updated_at)
FROM workflow_background_tier` — captured once at the worker's own startup
and re-checked on every tick; a publish, unpublish, or edited concurrency
limit always changes the count or `updated_at`, so one query catches all
three cases. On a mismatch the process sends itself `SIGTERM` — the same
signal a normal supervised stop already uses, so it exercises Hatchet's
existing graceful-shutdown path (drains in-flight slots, respects
`stopwaitsecs=600` under supervisord) rather than a new one — then exits;
`main()` re-runs `_load_published_workflows()` from scratch on the next
start, so the new process doesn't need to know *what* changed, only *that*
something did.

Postgres was chosen deliberately over adding a Redis pub/sub channel or an
event: it's already the source of truth for `workflow_background_tier`, so
polling it directly means there's nothing to keep in sync and no delivery
guarantee to worry about (a missed pub/sub message would mean a publish
silently never takes effect; a missed poll tick just gets caught by the next
one). The cost is a bounded propagation delay — up to one poll interval
between publishing and the workflow becoming dispatchable — which the
Properties panel's "Publish" UI states explicitly.

In production the restart is brought back up by `supervisord`'s
`autorestart=true` in its own container, `manus-background-worker`
(`docker/supervisord-background-worker.conf` → `[program:hatchet-dynamic-worker]`)
— a separate container from the live worker's `manus-worker`
(`docker/supervisord-worker.conf`), so a self-restart to pick up a
publish/unpublish/edit never touches a live/interactive run on the other
container; in local dev, `scripts/run_dynamic_worker_dev.py` does the same
(it does not use `watchfiles.run_process` for this, since that utility only
reacts to file changes, not the process exiting on its own — the script
wraps the process directly and respawns it on any exit).

### What this does *not* change

- Fan-out per-device concurrency (`fan_out.max_concurrency`) is untouched —
  a background-tier concurrency limit governs *top-level runs* of one
  workflow, not devices within a run.
- `cancel_run` and Wait & Run batch approval are already workflow-name-agnostic
  (keyed by opaque Hatchet run id or by `hatchet.event.push` event scope) —
  publishing a workflow doesn't change how either behaves.
- Cron/scheduled trigger *registration* (`hatchet.cron.create`/`hatchet.scheduled.create`
  against the fixed `"ScheduledWorkflowTrigger"` workflow, described above)
  is unaffected — only what `"ScheduledWorkflowTrigger"`'s `dispatch` task
  does with the run once it fires changes.

---

## Child workflow runs: start, wait, cancel

**Question:** Can a workflow start another workflow, hand it devices, wait a little to see that it
succeeded, and what keeps that from running away?

**Answer:** Yes, through the `start-workflow` step (see `doc/WORKFLOW-STEPS.md` -> "Starting
another workflow"). The child is an ordinary `WorkflowRun` created by `RunService.start_child_run`
and dispatched through the same `resolve_dispatch_workflow(...)` path as a manual trigger or a
schedule, so it has its own run row, step results, logs and tier.

- **Link.** `workflow_runs.parent_run_id` (self FK, `ON DELETE SET NULL`, added by
  `AutoSchemaMigration`) points at the run whose step started it; `trigger_type` is `workflow`. The
  run detail shows "started by run #N".
- **Data in: only through declared run inputs.** Nothing is injected into a run from the side. The
  caller fills the target's inputs exactly as a schedule or a manual run does. Devices travel as the
  text input of a **Get from User** step (`device_param`, one `name,ip[,network_driver]` line per device), so a
  workflow that is called, scheduled or run by hand has one contract. The builder reads the target's
  declared inputs (`static_attributes`) to generate the form, including the saved-inventory picker.
- **One run or one per device.** One run for all devices, or one per device with `max_runs` as a
  guard checked before anything starts; per-device runs let each device be routed by its own result.
- **Waiting.** A step executor has no `DurableContext`, so the wait is a bounded poll (<= 600 s,
  default 300) of the runs' status through short database sessions of its own, run in a thread
  because the run's session is shared by concurrent branches. Durable waits across hours belong in
  the change-request pattern (two runs joined by a row), not here. A finished run only counts if the
  Get from User step that took the devices really ran.
- **Authority.** A child runs as the parent's triggering user; a parent without one cannot start a
  child. The user needs access to the workflow and `workflows:execute`, and the child's steps are held to
  the same step permissions as any run (see "Step permissions" below).
- **Secrets.** A step's `run_inputs` are stored in the canvas, so a `secret` input of the target
  cannot be given there (rejected on save and at run time); a callable workflow brings its own
  credentials.
- **Loops.** A workflow may not appear twice in a chain and a chain is at most 3 deep. The guard
  reads `ancestor_workflow_ids` (the ancestors' workflow ids, copied to each child), not
  `parent_run_id`, which is cleared when a finished ancestor is deleted or purged. A run that is no
  longer active cannot start children.
- **Cancel.** `cancel_run` cancels the run, then (recursively) its active children with the same
  database-first transition and best-effort Hatchet cancel (`_cancel_active_run`,
  `cancel_child_runs`), walking through finished children to the running runs below them.
  `RunLifecycleService.fail_interrupted` does the same for a parent lost to a worker crash, engine
  cancel or the reaper; a parent that merely fails on a later step leaves its child to finish.
  Because cancel marks the parent and then sweeps once, `start_child_run` re-checks the parent after
  creating a child and cancels it if the parent ended in between.

---

## Version-controlled workflows: Git is a mirror, not a source of truth

**Question:** When a workflow has version control turned on, does its JSON
move into Git and out of the database? If a run executes while the two
disagree, which one wins — and what happens to a save if Git is
unreachable?

**Answer:** PostgreSQL is unconditionally the full, authoritative store for
every workflow. Git — when enabled — is an additional, best-effort mirror
written *after* the database save already succeeded, purely for history,
diffing, and rollback. Turning version control on never moves data out of
the database, and a Git failure never blocks or rolls back a save.

### The database always holds the complete definition

The `workflows` table's `canvas_nodes`, `canvas_edges`, `canvas_groups`, and
`static_attributes` columns hold the full workflow graph for *every*
workflow — version-controlled or not. `is_version_controlled`
(`core/models/workflows.py`) is just a boolean opt-in flag on that same row;
flipping it off doesn't delete or move anything, it only stops the mirroring
described below. A triggered run always reads this live database row at
execution time (`StepRunner`/`load_execution_graph`) — there is no
run-to-git-commit pinning. This was a deliberate scope decision: Git exists
for a human to browse/diff/roll back, not to make runs reproducible against
a specific commit, so the execution path is completely unchanged by whether
a workflow is version-controlled.

### What gets mirrored, and when

`WorkflowGitService.sync_workflow_to_git`
(`backend/services/workflow/workflow_git_service.py`) runs at the end of
`WorkflowService.create_workflow` / `update_workflow`
(`backend/services/workflow/workflow_service.py`) — strictly *after* the
database transaction has already committed. If the workflow is
version-controlled and a repository is configured, it serializes the same
content that's in the database (minus DB-only bookkeeping like `id` and
timestamps) to pretty-printed JSON, writes it to `workflows/<uuid>.json` in
the repo's working tree, then commits and pushes. There is exactly one
global repository for all version-controlled workflows — enforced as the
single `GitRepository` row with `category="workflows"`, configured once
under Settings → Git Repositories — not a per-workflow repo choice.

### Best-effort, not transactional

`sync_workflow_to_git` never raises. On any failure (repo unreachable, auth
failure, nothing configured, workflow not version-controlled) it returns a
`status` of `"failed"` or `"skipped"` instead, which rides back to the
frontend as a `git_sync` field on the save response — surfaced as a
non-blocking toast, never a rolled-back save. A workflow that isn't
version-controlled short-circuits before any Git or even repository-lookup
call, so the common case (most workflows) pays no cost for this feature
existing.

### Restore is forward-only

Restoring an older commit (`WorkflowGitService.restore_version` →
`WorkflowService.restore_workflow_version`) reads that commit's JSON and
applies it through the exact same `update_workflow` path a normal save
uses — full validation, then a *new* mirrored commit. Restore never runs
`git reset`/`git revert`/history rewrite, so Git history only ever grows
forward, and a "bad" restore is itself just one more commit to restore away
from.

## Nautobot device caching: what is cached, when it is refreshed

**Question:** The Redis page shows "Cached items: 1" — is every device cached
separately, and how does a device added in Nautobot reach a workflow run?

**Answer:** The devices of a Nautobot source are cached in a few Redis **hashes**
(one data hash plus one small index per attribute), and a few other entries are
derived from them. "Cached items" counts Redis keys, not devices.

| Redis key (under `manus-cache:`) | Holds | Written by | TTL |
|---|---|---|---|
| `nautobot:devices:data:<scope>` | hash: device id → JSON of that device | `RefreshNautobotDeviceCache` cron (every 5 min) | `device_ttl_seconds` (default 30 min) |
| `nautobot:devices:idx:<scope>:<field>` (`role`, `status`, `device_type`, `manufacturer`, `platform`) | hash: attribute value → JSON list of device ids | same cron run, swapped in atomically with the data hash | `device_ttl_seconds` |
| `nautobot:devices:location:<scope>:<eq\|not>:<location>` | devices of one location filter (equals / not equals), child locations included | first query of that filter | `location_ttl_seconds` (default 10 min) |
| `nautobot:device_details:<scope>:<id>`, `nautobot:device_attributes:<scope>:<id>:<groups>` | one device's full details / attribute bag | first per-device lookup | `device_ttl_seconds` |

`<scope>` is a hash of the Nautobot URL and token, so several sources never
share entries.

- **Indexed filters** (role, status, device type, manufacturer, platform,
  tenant — equals / not equals; the builder offers only equals for platform and
  tenant) read the id list from the index and fetch only those
  devices (`HMGET`), so `role = server` on a few thousand devices only
  deserialises the servers. If the cache is cold or an index is missing they fall
  back to the full list.
- **Outdated entries:** a cached device that lacks a key listed in
  `_REQUIRED_CACHE_KEYS` (`live_query_mixin.py`) was written before that field
  existed, and Nautobot is read instead. Add every new cached device field to the
  set, or a warm cache from the previous release makes its filter match nothing
  and its exclusion keep everything.
- **AND narrowing:** in an AND, the indexed conditions are resolved to device ids
  straight from the indexes and intersected; only the survivors are fetched, and
  the AND's other conditions (name, tag, custom field, nested groups) run over
  just those devices. `role = server AND status = Active` therefore parses the
  servers, not the fleet. OR / NOT groups are not narrowed.
- **Other filters** (name, tag, has-primary, custom field) load the whole data
  hash (`HVALS`) and filter in Python; `!=` on an indexed field does too (its
  result is most of the fleet).
- A filter is several Redis commands, so a cron swap can land between them. The
  fetched devices are therefore checked against the condition that selected them;
  a missing id, a body that no longer matches, a Redis error or corrupt index
  entry all discard the indexed read and fall back to the full list (one
  snapshot) — never to an empty or partial answer.
- The cron rewrites the data hash and all indexes in one `MULTI/EXEC` (build under
  a temp key, `RENAME` over the live key), so a reader never sees a mix of old
  and new. The read log lines (`Cache index ...`, `Cache fetch ...`,
  `Cache hit ...`) show Redis vs. parse time in ms, handy for comparing timings.
- **Location** can't use the cached devices: Nautobot resolves the
  child-location hierarchy server-side, and the cached devices only carry their
  own location name. It queries Nautobot, and caches each distinct filter's result. Locations are
  matched exactly — the operators are **equals** and **not equals** only, never
  "contains" ("City" must not match "City A"); the API rejects a location
  `contains`/`not_contains` condition and the UI doesn't offer it. Device names
  and custom fields keep their "contains" operator. Empty and
  errored results are never cached, so a just-created location shows up at once.
  IP-prefix and primary-prefix filters always query Nautobot live.
- **Freshness:** each cron run compares the fresh device list with the stored
  one and, if anything differs (device added, removed, moved, or a detail such
  as its primary IP edited), drops all location entries of that source. A change
  therefore reaches inventories and runs within about 5 minutes; the TTL is only
  an upper bound if the cron isn't running.
- **Rebuild cache** (Settings → Redis → Cache Management, `POST /cache/rebuild`)
  starts the on-demand `RebuildNautobotDeviceCache` Hatchet workflow: the same
  routine as the cron, but forced — it reloads every device from Nautobot and
  drops the location, details and attributes entries even if nothing changed.
  The location filters that were cached at that moment are then re-run (5 at a
  time; a failing one is just left uncached), so the ones people actually use are
  warm again; details/attributes and never-used filters refill on first use.
  Nothing is dropped if Nautobot can't be reached. Unlike **Clear cache** it
  never empties the cache first, so runs during a rebuild still hit warm data.
  It needs the worker running; the request itself returns immediately.

Code: `services/sources/nautobot/query_service.py` (`refresh_bulk_cache`, the
index reads), `evaluator.py` (`_narrow_by_index`), `services/cache/redis_cache_service.py`
(hash helpers, `replace_hashes`), `live_query_mixin.py` (location cache),
`services/nautobot/devices/query.py` (`invalidate_cache`),
`hatchet/workflows/cache_devices.py`.

## Device selection: three representations of "which devices"

**Question:** A saved inventory, a `get-nautobot-devices` canvas node, and an
actual Nautobot query each seem to describe device selection differently. Are
these the same format, and if not, what converts between them?

**Answer:** No — there are three genuinely different shapes. Getting this
wrong (assuming a converter exists where it doesn't, or that two of these
shapes are interchangeable) is an easy mistake — a real one, corrected in
`doc/ai_collaboration/PROCESS.md`'s 2026-09-24 updates.

1. **Saved format** — `Inventory.conditions` (`core/models/inventories.py`), a
   JSON string decoded by `InventoryService`/`_model_to_dict`
   (`services/sources/nautobot/persistence_service.py`) to
   `[{"version": 2, "tree": {"type": "root", "internalLogic": "AND"|"OR",
   "items": [...]}}]`. This is what a saved inventory actually stores in the
   database.
2. **Canvas format** — `device_filter` on a `get-nautobot-devices` node's
   `pluginConfig`: `{"id": "root", "logic": "AND"|"OR", "negate": bool,
   "items": [...]}`. An *ad-hoc* filter stored in the step itself — only used
   by a step that has **no** saved inventory selected (imported or AI-written
   workflows; the builder UI no longer creates these).
3. **Runtime query format** — `LogicalOperation`/`LogicalCondition`
   (`models/sources_nautobot.py`), what actually gets sent to Nautobot.

**How a `get-nautobot-devices` step finds its devices** (executor:
`workflow_steps/get_nautobot_devices/executor.py`). The API process and the
Hatchet worker share every stage after the first decision, because both build
the device list with `service_factory.build_nautobot_source_service` and
`NautobotSourceService.preview_inventory`:

- **The step names a saved inventory** — either `inventory_id` selected in the
  builder (`inventory_source: "fixed"`) or the id held in a run parameter
  (`"run_param"`). Both go through one helper,
  `NautobotSourceService.resolve_saved_inventory_devices_by_id`, which loads
  the inventory **at run time**, RBAC-checked against the user that triggered
  the run, and converts it with `utils/inventory_converter.py::
  convert_saved_inventory_to_operations`. Editing the saved inventory therefore
  changes what the next run targets. The builder only stores the *link*
  (`inventory_id` + `inventory_name` for display); selecting an inventory does
  not copy its filter or device list into the step, and any copy left in the
  step by older versions is ignored. A deleted, inactive or inaccessible
  inventory fails the step with a message naming it — it never silently falls
  back to an old copy.
  Resolution is **strict** (`preview_inventory(..., strict=True)`): the evaluator turns a
  failed condition into "no devices", and a run (like the inventory page preview) must not act
  on that. For a filter that subtracts (`all_devices` minus a negated group) a failed
  exclusion would otherwise select the whole fleet, so a failed condition raises
  `InventoryEvaluationError` and fails the step.
- **The step names no inventory** — the ad-hoc `device_filter`
  (`_filter_tree_to_operations`, canvas → runtime) or `device_ids`
  (`resolve_devices_by_ids`) stored in the step is the definition. The ad-hoc filter is
  evaluated strictly too.
- **Previewing in the builder** ("Preview devices") calls
  `GET /sources/nautobot/{inventory_id}/devices` for a linked inventory — the same
  resolution a run performs — and the `/preview` / `/preview-device-ids`
  endpoints only for an ad-hoc selection.

Conversions between shapes: **saved → runtime** is
`convert_saved_inventory_to_operations` (above); **canvas → runtime** is
`_filter_tree_to_operations` (ad-hoc steps only). **Saved → canvas** exists only
for authoring (`savedConditionsToFilterTree` in the frontend, and its Python
port `backend/scripts/ai_inventory_filter.py::saved_conditions_to_device_filter`)
and is no longer part of selecting an inventory.

**Why live and not a snapshot:** an earlier design froze the inventory's filter
into the step when it was selected, so editing the inventory later silently did
not affect existing steps — runs kept using devices nobody had chosen any more.
The step now behaves like any other reference: it points at the inventory, and
the inventory is the single source of truth. The cost is that a workflow
definition is no longer self-contained: it depends on the inventory still
existing and being visible to whoever runs it.

---

## Canvas groups: a view over the flat graph, not an execution unit

**Question:** Does putting steps into a group (or a "Step Group") change how the
workflow runs?

**Answer:** No. A group is frontend-only organisation. `canvas_nodes` and
`canvas_edges` always hold the complete flat graph, and `StepRunner` executes
that graph exactly as if no groups existed — same layers, same concurrency, same
per-node results. `canvas_groups` only records *membership* (which node ids belong
to which group); a group's input/output ports are derived from the edges that
cross its boundary in the browser and are never persisted. (A group may also record
the background it sits on — `CanvasGroup.parentId` — purely so it moves with that
background; it has no effect on execution.) The one backend touch
is `WorkflowService._repair_orphan_groups`, which drops dangling member ids on
save and dissolves selection groups left with fewer than two members (palette
"Step Group" containers are exempt). Full design:
[`doc/FEATURE-GROUPING.md`](./FEATURE-GROUPING.md).

---

## Change requests: a review gate as two decoupled runs

A config change that must be reviewed before it reaches devices is **not** a
paused workflow — the `execute_steps` durable task is capped at 24 h, and a
review can take days. Instead the pipeline is two ordinary `WorkflowRun`s
joined by a `change_requests` row:

1. A **stage run** ends in the `open-change-request` step, which renders the
   configs, pushes them to a per-change git branch, stores a diff, and writes
   the `ChangeRequest` in `status="staged"`. The run then finishes normally —
   the "wait" is just that row.
2. Approval — a JWT `POST /change-requests/{id}/approve` **or** a signed inbound
   git webhook (`POST /webhooks/git/{repo_id}`, the one unauthenticated,
   non-proxy entry point, guarded by HMAC + its own per-repo+IP rate limit (60/min) + replay dedup +
   fail-closed) — atomically transitions the row and dispatches a **deploy
   run** through the same `resolve_dispatch_workflow(...).run(..., wait_for_result=False)` path
   a schedule uses. `WorkflowRun.change_request_id` links the deploy run back;
   the `from-change-request` step then checks out the change request's branch
   (pinned to the reviewed commit). Every state move is a conditional
   `UPDATE ... WHERE status IN (...)`, so a UI click racing a webhook yields
   exactly one deploy run.

Full spec: [`doc/CICD_PIPELINE.md`](./CICD_PIPELINE.md).

---

## Step permissions: one declaration, checked at four moments

`workflows:execute` decides who may *start* a workflow; what its steps may *do* is decided separately, against
**the user the run acts for** (`WorkflowRun.triggered_by_id`: whoever started it, a schedule's creator, the user
who staged a change request). Every step in `workflow_steps/registry.yaml` declares the permissions it needs
(`required_permissions`, plus `conditional_permissions` for what depends on its configuration, and
`writes_git_repository` for the steps that push to a repository's configured branch). One resolver,
`services/auth/step_permission_service.py`, evaluates those declarations on a node's saved configuration, so it
runs at save time without touching a device or a repository.

It is applied where a permission could otherwise be outlived:

1. **Save.** `WorkflowService` refuses the steps a save adds or changes that the saver may not run (an AI-assisted
   edit is checked for the human who enabled the session).
2. **Run start and schedule.** The pre-run validation reports `missing_step_permission` / `git_write_not_permitted`
   per node (it already blocks every run path); a schedule is checked when created, and again **at every fire**,
   where a creator who lost a permission gets the schedule disabled instead of a run.
3. **Just before each step.** `StepRunner._execute_step` re-reads the permissions for the one step about to run
   (nothing is cached, so a revocation stops the next step), for first walks, post-join resumes and fan-out
   children alike. A denial is a step failure with the error category `permission`.

A run is always for a user: the signed-webhook deploy runs as the user who staged the change request, and a
run whose user was deleted executes nothing. Full model, the step to permission map and the accepted limits:
`doc/claude/auth.md` "Step permissions", `doc/plans/ENFORCE_RBAC.md`, `doc/SECURITY-NOTES.md`.

---

## Secret redaction: sealed envelopes plus run-scoped content scrubbing

Secrets that ride in `DeviceContext.attribute_bags` are sealed (Fernet envelopes) and persisted only as
`***REDACTED***` (`redact_secrets_in_data`). Because a step may unwrap a secret and copy it into free
text (a command echo, a diff line, an error message), every `StepRunner` entry point that holds a run
segment open (`execute_all`, `resume_after_join`, `execute_subgraph`, and the fan-out child task) runs
inside `run_secret_scope()`: `unwrap_secret` and the credential decrypt methods register each cleartext
(8+ characters) in a per-segment registry, and `redact_secrets_in_data` / `scrub_known_secrets` replace
exact occurrences in string leaves, overlap-safe. A fan-out child scrubs its result before returning it
to the parent, so the parent's persisted output and the Hatchet result carry no cleartext either. A
secret that never passed through those calls (typed into a template) is unknown to the redactor. See
`doc/WORKFLOW-STEPS.md`.

## Per-user rate limiting

Expensive endpoints (Netmiko, git sync, template render, ISE ops, Nautobot analyze, Secret Manager
test, Batfish queries) carry `Depends(rate_limited("<bucket>", attempts=…, window_seconds=…))`
(`core/rate_limit.py`): a sliding window per authenticated user and bucket, counted and recorded
atomically (Redis Lua script), 429 with `Retry-After` when exceeded. When Redis is unreachable the window is
kept in process instead (exact with one web process, per replica with several), so operators are not
blocked; login and token refresh behave the same unless `RATE_LIMIT_FAIL_CLOSED=true`, which refuses
those requests instead (`doc/claude/auth.md`). A bucket name is one budget; reusing it with
another fails at import.

---

## Failure records: why a step failed, without the content opt-in

**Question:** A run failed because a device was unreachable. Which part of that is safe to show the
AI assistant when the user has not shared run and device content?

**Answer:** The *cause*, never the *text*. Error messages echo device output, hostnames, URLs and
response bodies, so they stay class C (opt-in). Next to every message a step can record a
`FailureInfo` (`backend/models/failure.py`): a closed vocabulary (`phase`, `kind` such as `timeout`,
`auth_failed`, `tls_error`, `push_rejected`, `undefined_variable`), numbers (`attempts`, `elapsed_ms`,
`http_status`, template `line`), the exception class name and a hint code. It has no free-text field
by design, and every classifier only *inspects* exception text to choose a kind.

- **Where it lives:** per device on `DeviceError.failure` (inside the persisted step output), and for
  failures that are not one device's fault on `WorkflowStepResult.failure` (JSON column). A step sets
  `StepOutcome.failure`, or raises with the client error in its cause chain; `StepRunner` and the
  fan-out subgraph read it through `failure_from_exception`. An unexpected exception (a bug)
  records only its class name.
- **Where it is produced:** next to each client, not in the steps. Netmiko
  (`services/network/netmiko/failure.py`), Catalyst Center, ISE and Nautobot (a `.failure` property on
  their exception base class, fed by `http_status` and a short `code` set at the raise site), git
  (`services/git/failure.py`) and Jinja (`JinjaTemplateError.failure`). Transport errors (DNS,
  refused, TLS, no route) are recognised once in `services/network/transport_failure.py`.
- **Who reads it:** the run explainer shows `failures` per device, `device_failures_by_cause` per
  step and `failure` on the step without the opt-in; the runs-page UI does not yet.

New integration? Put the classifier next to the client, give its exceptions `http_status`/`code` and a
`.failure`, and pass it to the `DeviceError` or outcome. Rules and the full list are in
[`doc/ai_integration/AI_ASSISTANT.md`](./ai_integration/AI_ASSISTANT.md) §19.

---

## Reports: from a workflow step to a PDF in an inbox

**Question:** A workflow runs once per device, so nothing in a run sees the whole fleet. How does a report
across all devices come about, and where can it go wrong?

**Answer:** Four decoupled stages joined by tables, never by a live workflow. Details, API and limits are in
[`doc/REPORTS.md`](./REPORTS.md); this is the shape.

1. **Collect.** The `store-for-report` step appends small scalar facts per device to `report_data_records`
   (JSONB, append-only) under a dataset name and updates the dataset catalog (`report_datasets`). One
   execution of the step for one (dataset, device) is a *collection*; the newest collection per device is
   what reports read. Secret-looking fields are refused, strings are capped, and an empty list is stored as a
   marker row so it supersedes older data (but a query cannot show it, see "Known limits"). Fan-out children
   write disjoint devices, so the step needs no Fan In.
2. **Query.** A report query is declarative JSON (dataset, scope latest or history, filters, group by,
   metrics), validated against the catalog and compiled with SQLAlchemy Core (no free SQL, bound JSON paths,
   15 s statement timeout). The Explore tab, saved reports and the AI assistant all go through the same
   `ReportQueryService`; a *source* adapter (`describe` / `validate` / `run`) is the seam for a second data
   source.
3. **Freeze.** Generating a report runs every section's query and stores an immutable **snapshot**
   (`report_snapshots`: the definition copy, every section's result, the rendered text). The text comes from a
   Jinja2 template of category `report` (or a built-in default) rendered in the same killable, sandboxed child
   process the template assistant uses, with strict undefined handling. A failing section or template makes
   the snapshot `partial`; it never loses the other results. Nothing later changes a snapshot.
4. **Deliver.** The stored Markdown becomes the browser view (sanitized `react-markdown`), a PDF (reportlab)
   and an email (plain text, HTML, optional PDF attachment) through the global SMTP settings. Raw HTML and
   images are switched off in all three; data values are Markdown-escaped in the default template.

Why it holds together: every stage reads the stage before it from the database, so a restart, a second
worker or a deleted workflow cannot break a finished report; every stage that takes untrusted text (cells,
templates, recipients) validates or escapes at its own boundary. The permissions are `reports:read|write|delete|send`
and `system.mail:read|write` (the latter admin-grantable only).

---

## In-app AI assistant: tools that propose, never write

**Question:** The assistant can "edit" a Jinja2 template or a workflow. What stops it from saving,
running or leaking something it should not?

**Answer:** Nothing it can call is able to. Every tool is either a pure read or a *proposal*, and
the only way a change reaches the database is the user's own Save. Full design and the per-phase
build notes live in [`doc/ai_integration/AI_ASSISTANT.md`](./ai_integration/AI_ASSISTANT.md); this
section is the short version of how a request actually flows.

### One chat turn

1. The browser posts the chat text plus the surface's **current state** to `POST /api/ai/chat`
   (through the Next.js proxy, which streams the response unbuffered): the template editor's buffer
   or the workflow builder's canvas, saved or not (the server never loads that row itself), or just
   the open run id (runs page), Nautobot source id (inventory page) or report source id (reports page).
   Five surfaces, each with its own prompt and tool set.
2. The router checks `ai_assistant:use` and the user's **enable switch**, resolves the user's
   provider config, builds a surface *session* (system prompt with the state, plus the tools for
   that surface) and **releases its database session before streaming**: a stream can last minutes
   and must not pin a pooled connection.
3. The history is **client-held**: the browser re-sends the earlier messages as plain role/content
   each turn and the server keeps nothing between turns (see "Sessions and saved conversations"
   below). `agent_loop.run_agent` calls the provider (Anthropic, Gemini or an OpenAI-compatible server,
   behind one `LlmProvider` interface), runs the tools the model asks for, feeds the results back
   and repeats, at most 8 tool steps. Provider-specific blocks (for example thinking blocks) exist
   only inside this loop; the client's history is plain text.
4. Progress reaches the browser as SSE events: `text`, `tool` status chips (with `truncated` and
   `withheld` hints), `proposal`, `usage`, `error`, `done`. One audit log line per turn is written
   (`ai_assistant.audit`: user, surface, provider, model, tools, withheld classes, tokens, outcome;
   never content). Provider failures are mapped to neutral messages (HTTP status plus the
   provider's short error category, never its response body).

### Who calls what: the tool-call round trip

**The model never executes anything; it only asks.** The app calls every function, which is why
permissions, opt-ins and redaction can be enforced in one place.

1. **The app describes the tools.** Each request carries the surface's tool list: a name, a
   description and an argument schema per tool (the `Tool(...)` definitions in
   `services/ai_assistant/tools/`). That list is everything the model knows about the app. It never
   sees the code, only "there is a tool `list_steps` taking an optional `search`".
2. **The model replies with a tool-call request** instead of an answer, as structured data, for example
   `list_steps(search="nautobot")`. It then stops; nothing has run.
3. **The app executes it.** `agent_loop.py` looks the name up in the `Toolbox`, validates the arguments
   (Pydantic), runs the Python function as the calling user with RBAC, then redacts and size-caps the
   result.
4. **The app returns the result** as a tool-result message and calls the model again with the whole
   conversation. The model either requests another tool or writes its answer.

```
App --[messages + tool specs]--> LLM
LLM --[tool_call: list_steps(search="nautobot")]--> App
App runs _list_steps() as the user, redacts, caps
App --[messages + tool_result]--> LLM
LLM --[tool_call: propose_workflow(plan)]--> App
App expands + validates --> errors go back to the LLM, or a proposal goes to the UI
LLM --[final text]--> App --SSE--> browser
```

Consequences worth knowing:

- **The tools are the model's only window into the app's data.** It does not know the steps,
  credentials or inventories until it calls `list_steps` / `list_references`. References in a plan are
  therefore real ids from tool results, and validation rejects invented ones.
- **Validation is a feedback loop.** `propose_workflow` is an ordinary tool: the app expands and
  validates the plan, and any error is returned as the tool result so the model can fix the plan and
  call it again. The model decides the plan; the app decides whether it is valid.
- **Knowledge loads on demand.** `get_workflow_reference` and `get_workflow_recipes` return markdown
  from `services/ai_assistant/knowledge/` only when the model asks, so turns that do not need them do
  not pay for them. Recipes are the in-app counterpart of `doc/ai_collaboration/AI_VOCABULARY.md`.
- **Static knowledge vs. live vocabulary.** Those markdown files are product knowledge, reviewed in git
  and read once per process. Organisation-specific words live in an admin-managed **glossary**
  (`ai_glossary_terms`, one table, a `kind` per entry): on the inventory page a word like "core" expands
  to a filter, on the workflow builder a nickname like "Get from GIT" maps to one registry step id. The
  model reads it through `get_glossary`, by whole word only (a miss returns close names as
  `did_you_mean`, never a definition), and every entry is re-checked on each read against Nautobot or the
  step registry, so one that no longer holds comes back `stale` without its payload. Only administrators
  write it, and the stored payload is data (a filter, a step id), never prompt text. See
  `doc/ai_integration/AI_ASSISTANT.md` §15.
- **Vendors differ, the loop does not.** Anthropic `tool_use` blocks, Gemini `functionCall` parts and
  OpenAI `tool_calls` are translated by the adapters in `providers/` to and from the neutral
  `ToolSpec` / `ToolCall` shapes.

### Why it cannot write

- **Surfaces:** the template editor and the workflow builder have a proposal tool that changes their
  buffer or canvas; the reports page has `propose_query`, which is checked against the report catalog,
  never run, and only fills the Explore query builder. The inventory page has `propose_inventory`, which
  checks a filter against Nautobot's real names and only fills the unsaved inventory builder (the user saves
  it). The runs page surface is read-only: it offers no `propose_*`, run, trigger or execute tool, and no
  surface has one for saving, running or touching a device, so even a prompt-injected model has nothing
  to call (asking for one returns "Unknown tool"). The glossary is read-only for the model; only an
  administrator edits it, through its own admin API.
- **Tools** run as the calling user, each opening a short database session of its own and
  re-checking RBAC (`templates:read`, `credentials:read`, `sources.<type>:read`, ...). Input is
  validated with Pydantic, output is redacted and capped, and an exception becomes a generic tool
  error. There is no execute, run, SSH or git tool.
- **Proposals** are validated before the user ever sees them. A template is syntax-checked and
  trial-rendered. A workflow is sent as a compact plan (steps and edges) that
  `workflow_expand.py` merges onto the open canvas (existing steps keep position and identity) and
  that `WorkflowValidationService` checks across all four tiers *as the calling user*. Errors go
  back to the model; a proposal is only emitted when none remain.
- **Apply** happens in the browser, into the unsaved editor or canvas. Saving then goes through the
  normal path: validation again, `WorkflowChange` audit, git mirror. The backend has no "apply
  proposal" endpoint.

### What the model is allowed to see

*Definitions* (workflows, templates, step schemas, credential and repository names, step aliases) always.
Inventory glossary entries are the exception: their values are Nautobot names, so they follow the
inventory opt-in. Anything
derived from devices or runs only with the user's **opt-in**, which is enforced in the tool layer, not
the UI (`services/ai_assistant/data_sharing.py`): a base switch for device basics, three nested switches
for addresses and serials, custom fields and config context, one for run and device content
(command output, errors, run inputs, event text) and one for report data (query results and report
snapshots; dataset and field names and types are always visible, sample values never are). A withheld value is replaced by a
`{"not_shared": ...}` marker, so the model can tell the user what to enable, and devices are shown as
`device-1`, `device-2` unless inventory data is shared. Nautobot attributes go through an allow-list;
unknown attribute names are never sent. The template editor surface still sends device and run
variables by name only.

Everything a tool returns is redacted (structured secret keys, then a free-text pass over config
syntax of several vendors) and size-capped. Secrets that appear in a definition become request-scoped
tokens (`__SECRET_n__`) before the prompt is built and are restored when a proposal comes back, so
redaction can neither leak a secret nor overwrite one with a placeholder. The token table lives for one
request and is never stored. Redaction is best-effort, which is why every opt-in asks for confirmation.

### Sessions and saved conversations

The server never remembers a chat, so where the conversation lives is a client concern with one
optional server-side copy:

- **While the user works** it is held in an in-memory Zustand store
  (`ai-assistant/store/assistant-session-store.ts`) keyed by surface and subject
  (`workflow_editor:12`, `template_editor:3`, `run_viewer`, `inventory:<source>`, `reports:<source>`), so leaving a page
  and coming back restores the panel, messages and draft. It is **never written to browser storage**
  (messages can hold device or run data) and is wiped on reload, logout or a 401. A running turn is
  cancelled when the user leaves the page, not continued in the background.
- **For later** the user presses **Save**, which stores the conversation in `ai_conversations`
  (`POST /api/ai/conversations`, private to the owner, 404 for anyone else). Saving is explicit
  because a chat may contain text derived from opted-in device or run data. What is stored is
  redacted by the same `Redactor` the tools use, tool chips keep only name and status, and a proposal
  is reduced to kind and summary (a stored canvas would be stale on resume). **Resume** loads the
  messages back into the session as history; no server state is involved, which is why it works
  across providers and models. Caps: 50 messages, 200,000 characters per conversation, 100 per user.
  Conversations untouched for `AI_CONVERSATION_RETENTION_DAYS` (default 90, `0` = keep) are purged by
  the `purge_ai_conversations` task of the daily Hatchet housekeeping workflow.

### Per-user configuration

`user_ai_settings` holds one row per user (saved chats are the separate `ai_conversations` table
above): master switch (default off), provider, model, one
encrypted key *per provider*, and the data-sharing switches (all default off). Availability is `permission AND switch AND configured`, enforced
server-side; the frontend hides every assistant surface through one hook when `GET /api/ai/status`
says unavailable. A user-configured server URL (OpenAI-compatible) goes through the same outbound
URL policy as the other sources, at save time and before each call, and redirects are never followed.

Code: `backend/routers/ai_assistant/` (package), `backend/routers/ai_conversations.py`,
`backend/services/ai_assistant/` (`conversation_service.py` for saved chats),
`frontend/src/components/features/ai-assistant/`.

