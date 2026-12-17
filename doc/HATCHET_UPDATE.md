# Hatchet update: engine v0.123.4 and Python SDK 2.1.1

Status: merged to `main` (commit `c9564f6a`, 2026-12-17). Engine moved from v0.110.8, SDK from 1.42.1.
Unit suite (16060) and the integration suite (`-m "not mutations"`, 238 passed) ran against the new
engine. Not run: the `mutations` tests, a browser check of the Hatchet diagnostics page, and a batch
approval that waits longer than 15 minutes.

Sources: the engine release notes of v0.123.4, the SDK release notes of py/2.0.0 to py/2.1.1 and the
Python V2 migration guide (https://docs.hatchet.run/v1/migration-guide-python-v2). Statements about
capability names, idempotency and reassignment come from those notes and the installed SDK
signatures; none of them has been tried on this stack yet.

## What changed in this repository

| Area | Change |
|---|---|
| Engine images | `hatchet-migrate`, `hatchet-admin`, `hatchet-engine`, `hatchet-dashboard`: `v0.123.4` (`docker/hatchet/docker-compose.yml`) |
| SDK pin | `hatchet-sdk==2.1.1` (`backend/requirements.txt`) |
| Dispatch | `run_no_wait(x, options=...)` is `run(x, wait_for_result=False, additional_metadata=...)`; `aio_run(options=...)` is `aio_run(additional_metadata=...)` |
| Metadata helpers | `hatchet/workflows/run_metadata.py`: `run_additional_metadata`, `device_group_additional_metadata` (plain dicts, no `TriggerWorkflowOptions`) |
| No-input tasks | `EmptyModel` is removed; the cron and purge tasks take `input: None`; the cache rebuild calls `run(wait_for_result=False)` |
| Client names | `hatchet.cron` is `hatchet.crons`, `hatchet.event` is `hatchet.events` |
| List results | `runs.aio_list`, `workers.aio_list` and `crons.aio_list` return plain lists (no `.rows`); `aio_list_with_pagination` is gone, `limit` and `offset` now span the whole time range |
| Models | `V1TaskStatus` is a `RunStatus` string; `NotFoundException` is `NotFoundError` (aliased `HatchetNotFoundError` in `schedule_service.py`, which has its own domain `NotFoundError`); `result.metadata.id` is `result.id`; `workflow_run_external_id` is `workflow_run_id`; metrics `parent_task_external_id` is `parent_task_run_id` |
| Durable task | `execute_steps` sets `eviction_policy=None` (see below) |
| Tests | the mocks follow the new shapes; tests that read SDK internals use `_to_proto()`, `_parents`, `_execution_timeout`, `_eviction_policy` |

## Trap: durable-task eviction

SDK 2.x gives every durable task a default `EvictionPolicy` (TTL 15 minutes, capacity eviction
allowed). SDK 1.42.1 had no eviction. `execute_steps` is a 24 hour durable task that keeps live device
sessions and the run state in the worker process and waits on child runs and on batch approvals. An
evicted task is replayed later in a new context, which would lose both. It is therefore built with
`eviction_policy=None` in `build_workflow_execution`
(`backend/hatchet/workflows/workflow_run/__init__.py`), and `test_hatchet_registration_snapshot` pins it.
Do not remove it, and give any new durable task the same thought.

## Behaviour changes that need no code

- `Worker.start()` returns after a graceful shutdown. A worker lifespan that raises before its `yield`
  now makes the process exit non-zero (it exited 0). `manus-worker` and `manus-background-worker`
  (`restart: unless-stopped`) therefore show a failed start as an error exit.
- `on_failure_task` and `on_success_task` inherit the workflow's `task_defaults` (V1 used fixed
  defaults). We set `execution_timeout` on `fail_run` ourselves and use no `task_defaults`.
- Engine: `TenantUpdate` needs the ADMIN or OWNER role. A filter or idempotency expression that does
  not compile returns 400 or creates a FAILED run (it used to be dropped); we use no event filters.
  `SERVER_OBSERVABILITY_ENABLED` must have the same value on API, engine and dashboard (it does).
- Renamed environment variables of the SDK (`HATCHET_CLIENT_LISTENER_V2_TIMEOUT` and others) are not
  set anywhere in this repository.

## Possible follow-ups

Ordered by value for us.

1. **`max_reassignments_allowed`** (engine v0.123.4, task option in SDK 2.x): implemented, see
   "max_reassignments_allowed" below.
2. **Capability-scoped API tokens** (engine v0.123.4). Tokens can be limited (examples in the notes:
   worker, read-only, `runs:read`); existing tokens keep full access. Today one `HATCHET_CLIENT_TOKEN`
   serves `manus-web`, `manus-worker` and `manus-background-worker`. A worker-only token for the two
   workers and a narrower one for the web process fit the least-privilege approach of the project. The
   capability names are not in the notes; read them from the dashboard first. Tracked in `doc/OPEN_TODOS.md`
   ("Hatchet: capability-scoped API tokens").
3. **Engine-side idempotency** (`idempotency=` on `hatchet.workflow()`): adopted for run dispatch, see
   "Engine-side idempotency" below.
4. **Plain typed returns** are already in use (diagnostics service). `runs.list` has no default limit
   any more, so every call passes an explicit `limit`.

Not adopted:

- Dynamic DAGs (SDK 2.1.0, `hatchet.dynamic_dag`): would map a canvas workflow to engine tasks and
  replace the in-process `StepRunner` walk. Out of proportion.
- Durable eviction and capacity eviction: frees slots during long waits, but `execute_steps` holds live
  sessions (see the trap above).
- Sandboxes (Labs, `SERVER_SANDBOX_OPERATOR_ENABLED`): off by default, not needed.

## max_reassignments_allowed

The engine reassigns a task to another worker when the worker running it stops heartbeating or never
acknowledges it. The option caps that; at the cap the task fails, and `0` means never reassign. The SDK
documents `0` for tasks where "re-running it would be unsafe". Without the option the server's default
limit applies.

What a reassignment did before:

- `execute_steps`: guarded in the application. `prepare` claims the run (`pending` to `running`) and a
  second start raises `RunAlreadyStarted` (the run already has step results or is being executed), which
  `execute_steps` turned into "The run was delivered to a worker twice; it was not executed again" and
  failed the run (that handler is gone, see "Engine-side idempotency"). The devices were safe, but the
  run failed with a message that does not say a worker was lost, and the first worker, if only its
  heartbeat was starved, kept running unnoticed.
- `execute_device_group` (the fan-out child): **no guard.** `run_device_group` loads the run and the
  graph and calls `execute_subgraph` against the devices. A reassigned child would have run the group
  on its devices a second time.
- `prepare`: only the status claim; a reassignment is harmless.

Change (not committed when written):

| Task | Setting | Effect of a lost worker |
|---|---|---|
| `execute_steps` (`workflow_run/__init__.py`, also used by the dynamic worker) | `max_reassignments_allowed=0` | the task fails, the workflow-level `fail_run` finalises the run as interrupted |
| `execute_device_group` (`device_group_execution.py`) | `max_reassignments_allowed=0` | the child fails; the parent gathers children with `return_exceptions=True` and counts it as a failed group |
| `prepare` | unchanged | may be reassigned |

Pinned by `test_hatchet_registration_snapshot` and `test_device_group_task_is_never_reassigned`; the
generated proto carries `max_reassignments_allowed: 0` for the child.

Consequence to know: a worker that dies mid-run (crash, `kill -9`, host loss) now ends the run as
failed and the operator starts it again, instead of the engine silently restarting it. A graceful
shutdown should be unaffected: the SDK source says the listener's heartbeat is stopped only after the
in-flight tasks have drained (`finalize_listener_cleanup`). That is from reading the code, not from a test.

Verified live on 2026-12-17 against engine v0.123.4 (`tests/integration/test_worker_loss.py`, opt-in with
`MANUS_ITEST_WORKER_LOSS=1`, about 40 s). A fan-out run of two unreachable TEST-NET devices (held open
by `retry_backoff_seconds`, so no lab device is involved) ran on the test worker; the whole worker
process tree, including the SDK's heartbeat child, was killed with SIGKILL:

| Time after the kill | What happened |
|---|---|
| about 5 s | the engine marks the worker INACTIVE |
| about 30 s | `execute_steps` gets a `REASSIGNED` event and is `FAILED` at once (attempt 1, one `STARTED`, no second `ASSIGNED`); both `execute_device_group` runs are `FAILED` with "Task reached its maximum reassignment count"; `fail_run` is queued |
| no worker | `fail_run` stays queued (`REQUEUED_NO_WORKER`) and the run row stays `running` |
| 2 s after a worker is back | `fail_run` runs, the run is `failed` with the "worker stopped" message |

So nothing was replayed. A `REASSIGNED` event in the engine's list means the cap was reached, not that a
second worker got the task. While no worker is up, a lost run stays `running` until one is; the run
reaper also needs a worker.

Not covered: the same kill without the cap (the "before" behaviour is inferred from the code, not
measured), and a graceful stop (SIGTERM) during a run.

**Found and fixed:** the rows of `workflow_run_device_groups` stayed `running` after the run was
failed this way (both groups showed `running` with the run `failed`). `fail_interrupted` and the
operator cancel only closed the step rows (`finalise_open_step_results`), never the device groups.
`RunRepository.finalise_open_device_groups(run_id, message=...)` now runs next to it in both places
(`run_lifecycle_service.py`, `run_service.py::_cancel_active_run`; the run reaper goes through
`fail_interrupted`): `running` groups become `failed` with the message and their `running` steps
`failed`; `pending` groups (never started) become `failed` with "Not started: <message>", because the
status list (`pending | running | success | partial | failed`, also in the frontend type) has no
`skipped`; finished groups are untouched. Unit tests cover the repository method, `fail_interrupted`,
a run that was already terminal and the operator cancel; removing either call fails a test.
`test_worker_loss.py` also asserts the groups end `failed`; that live re-run is still to be done.

## Engine-side idempotency

Source: https://docs.hatchet.run/v1/idempotency (a dedicated page exists; the SDK docstrings are thin)
plus a live experiment on 2026-12-17 against engine v0.123.4 with throwaway `scratch-idem-*` workflows
and a scratch worker (stopped and deleted afterwards).

**What it is.** A workflow (or standalone task) gets a CEL expression that must return a string. A
trigger whose key equals the key of an earlier run is rejected by the engine. Two strategies:

| Strategy | Key is held | Use |
|---|---|---|
| `TTLBasedIdempotencyConfig(key_expression, ttl)` | from the first accepted trigger until `ttl` has passed, finished or not | debouncing |
| `StatusBasedIdempotencyConfig(key_expression, fallback_ttl)` | while the owning run is active; released when it reaches a terminal status; `fallback_ttl` is only a safety cap | at most one active run per key |

**Measured behaviour.**

- Status-based: a duplicate trigger during the run is rejected, a different key is accepted, and after
  the run completed the same key is accepted again.
- TTL-based (20 s): a duplicate 3 s after the first run had finished is rejected; 11 s after is
  rejected; 25 s after the first (14 s after the last rejected one) is accepted. So the window is
  fixed from the first accepted run and rejected duplicates do not extend it (the docs example reads
  ambiguously; one sample).
- A collision does not create a run. `run(...)` / `aio_run(...)` raise
  `hatchet_sdk.IdempotencyCollisionError` with `.existing_run_external_id`, the id of the run that
  holds the key, so the caller can treat it as "already started" and keep that id. Event-triggered
  runs swallow the collision (no error, no second run). Bulk triggers have
  `BulkTriggerIdempotencyCollisionError`.
- The expression must return a string. `input.run_id` (an int) is not accepted: since v0.123.4 the run
  is created as `FAILED` with "output must evaluate to a string: got double" (it is not dropped and
  nothing is raised at the caller). `string(input.run_id)` works, also for 1797497573 and
  2147483647 (distinct values are distinct keys; JSON numbers are doubles in CEL, exact up to 2^53).
- `additional_metadata.run_id` works as a key as well, but a trigger without that metadata key (a
  dashboard replay, an event trigger) would then fail its expression.
- The SDK retries `TriggerWorkflow` with tenacity (`clients/admin.py`). If the engine accepted a
  trigger and the response was lost, the retry would now be rejected with a collision that names the
  run we wanted; without the key it starts a second engine run.

**Where it would help us.**

1. *Dispatch of a `WorkflowRun`* (`WorkflowExecution` and the dynamic `WorkflowBackground-<id>`
   workflows, both built by `build_workflow_execution`). Today a second delivery of the same `run_id`
   is stopped only inside the worker: `prepare` fails its `pending` to `running` claim and
   `execute_all` raises `RunAlreadyStarted` because step results exist. **That handler then calls
   `fail_interrupted(run_id, _DELIVERED_TWICE)`, which would also mark the healthy first delivery's
   run `failed`, close its step rows and cancel its child runs while it keeps executing.** (Read from
   the code: `execute_steps` in `workflow_run/__init__.py`, `runner.py:140`,
   `RunLifecycleService.fail_interrupted`; not reproduced with a real double delivery.) A status-based
   key `string(input.run_id)` with a `fallback_ttl` above the 24 h task limit would reject the second
   delivery at trigger time. The callers (`run_service.py`, `schedule_fire.py`) would catch
   `IdempotencyCollisionError` and record `existing_run_external_id` as the run's `hatchet_run_id`.
2. *Fan-out children* (`DeviceGroupExecution`): a key such as
   `string(int(input.parent_run_id)) + ":" + string(int(input.child_index))` would stop a replayed
   parent from spawning the same group twice. `aio_run` would raise on a collision, so the dispatcher
   must catch it and wait for the existing run. Lower value now that `execute_steps` is never
   reassigned. The SDK also has `child_key` on `run()`; not used by us.

**What it does not cover.** It dedupes triggers, not task re-execution. A reassigned or replayed task
of the same run is not a new trigger (that is what `max_reassignments_allowed=0` is for), so the
`ScheduledWorkflowTrigger.dispatch` task, which creates a new `WorkflowRun` row on every execution,
is not protected by a key on its workflow. A manual dashboard "Replay" is not a trigger either.

**Reproduced** (2026-12-17, `tests/integration/test_double_delivery.py`): a
run with one healthy device and one unreachable device held about 32 s by a retry back-off; a second
engine run for the same `run_id` was sent 0.1 s after the first was inside the step.

| After the duplicate | What happened |
|---|---|
| about 1 s | the run row is `failed` ("The run was delivered to a worker twice ...") and the running step is `failed`; the first engine run is still `RUNNING` |
| about 33 s | the first delivery finishes its walk normally (engine `COMPLETED`) |
| end | the run stays `failed` (terminal states are sticky), the `cmd` step row says `partial` but carries the "delivered twice" error text |

So a duplicate delivery makes the operator see a failed run while the real one keeps configuring
devices for another half minute, and the step rows end inconsistent. A fan-out run would also have its
device groups closed as `failed` (the stale-groups fix) while the children still execute. The first
engine run lists a completed `fail_run` task as well; I did not investigate why.

**Fixed (app guard, 2026-12-17):** `execute_steps` no longer finalises the run on `RunAlreadyStarted`
and no longer raises: it logs a warning and returns `{"skipped": True, "reason": "already_started"}`
(the `_DELIVERED_TWICE` message is removed). Raising would not do: the engine would fail the task and
the workflow-level `fail_run` would finalise the healthy run as well. Verified with
`test_double_delivery.py` (no longer an xfail): the run ends `success`, the step `partial` without a
stale error, the first engine run `COMPLETED`, and the duplicate's `execute_steps` returns the skipped
result in a few milliseconds (its `fail_run` is shown `COMPLETED` but is `SKIPPED`: no start time, a
`SKIPPED` event, empty output, so the function does not run). Unit tests:
`test_redelivered_run_is_skipped_and_the_running_run_is_left_alone`,
`test_redelivery_is_logged_without_the_exception_text`. What this does not do: a first delivery that
crashed leaves its rows `running`; that case is `fail_run` (engine fails the task, no reassignment)
and the run reaper.

Two layers close it, and they are independent (the engine key, layer 1, is still open): (1) the engine key above keeps a duplicate trigger from
starting at all; (2) the `RunAlreadyStarted` handler in `execute_steps` does not finalise a run that
another delivery is executing (done). The handler exists for a crashed delivery that leaves `running` rows
behind, but with `max_reassignments_allowed=0` there is no redelivery after a crash any more (the
workflow-level `fail_run` finalises), and a replay of a failed run finds it terminal already. A dashboard
"Replay" of a running `execute_steps` is not stopped by the key, so (2) is still needed.

**Adopted (2026-12-17, uncommitted).** `build_workflow_execution` sets
`StatusBasedIdempotencyConfig(key_expression="string(input.run_id)", fallback_ttl=25 h)` for the static
`WorkflowExecution` and every `WorkflowBackground-<id>` workflow. `hatchet/workflows/dispatch.py::dispatch_workflow_run`
is the one place both dispatch sites (`run_service.py`, `schedule_fire.py`) call the engine: an
`IdempotencyCollisionError` returns `existing_run_external_id`, which is stored as `hatchet_run_id`, and is neither an
error nor a `dispatch_breaker` failure. A manual trigger therefore returns the run (maintainer's decision; a 409 would
report an error for a run that is executing). The `workflow:run` event is removed from `WorkflowExecution`.
Live check: `test_double_delivery.py` now expects the collision from both the full definition and a bare
`_dispatch_handle` (the key lives in the registered definition, the handle carries none, and the engine still
rejects), and the run ends `success`; the real run also proves the expression is accepted. Layer 2 (the
`RunAlreadyStarted` guard) stays and is reachable only through a replay.

Still open (details in `doc/OPEN_TODOS.md`): key release after a purge or a queued cancel, the dynamic worker keeps
the old definition until it restarts, no engine-status check after the first dispatch (a bad expression creates a
`FAILED` run without raising), and the optional key on `DeviceGroupExecution`. The lost-response retry was settled by reading the SDK
(`clients/admin.py`, `tenacity_utils.py`): a retry that meets the accepted first trigger gets a non-retryable
`ALREADY_EXISTS`, which the SDK turns into `IdempotencyCollisionError`; not reproduced live.

## Upgrade procedure used

1. Stop the development workers (the integration suite refuses to start while another worker is active).
2. Back up the `hatchet_postgres_data` volume (`hatchet-migrate` migrates the schema forward and there is
   no easy way back).
3. `cd docker/hatchet && docker compose pull && docker compose up -d`.
4. Existing tokens and the generated config stay valid; the workers reconnected on their own.
5. Run `python -m pytest tests/integration -m "not mutations" --no-cov` from `backend/`.

## Deploy note: restart the background worker after a change to the run workflow

`manus-worker` and `manus-background-worker` register the `WorkflowExecution` definition (task options, the
idempotency key) when they start. The background worker re-registers its `WorkflowBackground-<id>` workflows only
when it restarts, so after any change to `build_workflow_execution` (the key, `max_reassignments_allowed`,
`eviction_policy`) restart **both** workers. Until then a published (background-tier) workflow keeps its old
definition: no idempotency key, so a duplicate trigger is only stopped by the `RunAlreadyStarted` guard in
`execute_steps`. This stays an open item in `doc/OPEN_TODOS.md` (no automatic re-registration).
