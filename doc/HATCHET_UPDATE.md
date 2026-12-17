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
   capability names are not in the notes; read them from the dashboard first.
3. **Engine-side idempotency** (`idempotency=` on `hatchet.workflow()`, TTL-based or status-based). Seen
   in the SDK signature only. It could make the engine refuse a second dispatch of the same run; today
   only the application does. Read the documentation before using it.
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
  `execute_steps` turns into "The run was delivered to a worker twice; it was not executed again". The
  devices were safe, but the run failed with a message that does not say a worker was lost, and the
  first worker, if only its heartbeat was starved, kept running unnoticed.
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

## Upgrade procedure used

1. Stop the development workers (the integration suite refuses to start while another worker is active).
2. Back up the `hatchet_postgres_data` volume (`hatchet-migrate` migrates the schema forward and there is
   no easy way back).
3. `cd docker/hatchet && docker compose pull && docker compose up -d`.
4. Existing tokens and the generated config stay valid; the workers reconnected on their own.
5. Run `python -m pytest tests/integration -m "not mutations" --no-cov` from `backend/`.
