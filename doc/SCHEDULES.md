# Schedules

The **Schedules** app (`/schedules`, sidebar entry gated on `workflows:execute` or `reports:read`)
runs a workflow on a timer with per-schedule parameters — chiefly *which
inventory* and *which SSH credential*. One workflow definition can back many
schedules (e.g. one per site), so you no longer copy a workflow ten times to
back up ten locations.

This complements `doc/ARCHITECTURAL_OVERVIEW.md` → "Scheduling" (the Hatchet
registration/firing mechanics, unchanged) and `doc/WORKFLOW-STEPS.md` →
"Static attributes" (the `reference` parameter type). Read those for the parts
this doc doesn't repeat.

## Data model

`WorkflowSchedule` (`backend/core/models/schedules.py`):

- `workflow_id` — plain indexed FK, **not** `UNIQUE`. Many schedules per
  workflow.
- `name` — operator label, unique only by convention.
- `run_inputs` — JSON `{attr_name: value}`, this schedule's static-attribute
  values.
- `created_by_id` — the "run as" user. `scheduled_trigger.dispatch` sets the
  run's `triggered_by_id` from it, so credential/inventory resolution is scoped
  to this user.
- `schedule_type` / `cron_expression` / `run_at` / `enabled` / `hatchet_*_id` —
  as before.

> **Migration note.** The legacy `UNIQUE (workflow_id)` constraint must be
> dropped by a one-off `ALTER TABLE workflow_schedules DROP CONSTRAINT <name>`
> (`\d workflow_schedules` in psql to find the exact name — typically
> `workflow_schedules_workflow_id_key`). `AutoSchemaMigration` adds the new
> `name` / `run_inputs` columns automatically on startup but does **not** drop
> constraints.

## API — `backend/routers/workflow_schedules.py`

| Method | Path | Permission | Notes |
|---|---|---|---|
| GET | `/api/schedules?workflow_id=` | `workflows:execute` | all schedules on workflows the user can see |
| POST | `/api/schedules` | `workflows:execute` **+ `workflows:publish`** | also publishes the workflow to the background tier |
| GET/PUT/DELETE | `/api/schedules/{id}` | `workflows:execute` | |
| POST | `/api/schedules/{id}/run` | `workflows:execute` (rate limited, 10/min per user) | "Run now": see below |

**Run now.** `ScheduleService.run_now` (through the dispatch breaker, so an engine outage fails fast) starts the schedule's workflow once through the same
`services/execution/schedule_fire.py::start_scheduled_run` the Hatchet trigger uses (pre-run
validation, the schedule's stored `run_inputs`, `trigger_type="scheduled"`). Differences from a
fire: only the schedule's **creator (or an administrator, logged)** may click it, because the stored
inputs carry the creator's sealed secrets; the run belongs to the user who clicked (references
resolve for them), the schedule is left untouched (`last_triggered_at` stays, a
one-time schedule is not consumed; the one exception is an active schedule whose creator lost a step
permission, which is disabled and refused, see "Step permissions" below) and a disabled schedule can still be run. A run that cannot start
is stored as `failed` and the response says so (`status`, `error_message`).

Ownership: a schedule fires as its creator and only the creator (or an administrator, logged)
edits, disables, deletes or runs it. At every fire `hatchet/workflows/scheduled_trigger.py` re-validates
that the creator is active, still holds `workflows:execute` and can still see the workflow; otherwise
the schedule is disabled (and its Hatchet trigger removed) instead of run. Deactivating a user disables, and deleting a user deletes,
their schedules.

**Step permissions.** `workflows:execute` is not enough: every step declares the permissions it needs and
the **creator** must hold them (`doc/claude/auth.md` "Step permissions"). Creating or updating an *active*
schedule is refused (`400`, naming the steps and permissions) when its creator lacks one, or is not an administrator and the
workflow pushes to a sensitive repository's configured branch; an admin editing
someone else's schedule is checked against the creator, who fires it. A disabled schedule can always be
saved and switching one off is never blocked. At every fire the same check runs before the run is created:
a creator who has lost a permission, or who is not an administrator and whose workflow pushes to the
configured branch of a sensitive repository (`templates`, `agent`, `workflow_steps`, `workflows`,
`cicd_pipeline`), gets the schedule **disabled** and no run (`creator_missing_permissions` in the task
output). "Run now" of an *active* schedule runs the same check against the creator first: if it fails, the schedule is
**disabled**, no run is created and the request is refused (`400`, naming the steps and permissions). "Run now" of a
disabled schedule goes through the pre-run validation and ends as a `failed` run with the finding
(`missing_step_permission`, `git_write_not_permitted`) for the user who clicked. Permissions are read again
before each step of a running schedule, so a revocation stops it at the next step.

`ScheduleService` (`backend/services/execution/schedule_service.py`) keys CRUD
by schedule id, validates `run_inputs` against the workflow's
`static_attributes` (`resolve_run_inputs` for shape + `validate_reference_inputs`
for existence/access, scoped to `created_by_id`), and registers each schedule
with Hatchet under `cron_name = f"workflow-{workflow_id}-schedule-{schedule_id}"` (an edit registers
the new entry under the same name plus a short random suffix).

Registration is all-or-nothing. A create stores the row disabled, registers with Hatchet and only then
enables it; if registration fails the row is removed again, so nothing half-created remains, and the
background-tier publish that the call performed is undone as well (a tier it created is removed; one that
already existed stays, with its previous concurrency limit). When the engine cannot be reached (a transport
error or a 5xx from Hatchet) the API answers `503` "The workflow execution engine is unavailable", the same
as a manual trigger; a 4xx from Hatchet stays a `500`. An edit
registers the new Hatchet entry first and removes the old one afterwards; if registration fails the
schedule is stored **disabled** (it cannot fire and the list says so) and the old entry is removed. A
fired one-time schedule keeps its past `run_at`: it can be renamed or have its inputs changed without a
new date; re-enabling it, or changing its timing, needs a future `run_at`. A fire whose run cannot be
dispatched creates a `failed` run (see CF-01), it does not vanish.

## Overlap protection = background tier

Creating a schedule calls `BackgroundTierService.publish(workflow_id,
concurrency_limit)` (limit from the editor dialog, **default 1**). With
`concurrency_limit: 1`, a fire that lands while the previous run is still
draining is queued by Hatchet instead of starting a second, overlapping device
fan-out. This is why `POST /api/schedules` needs `workflows:publish`, and why
publishing takes effect only after the dynamic worker restarts (see
`doc/ARCHITECTURAL_OVERVIEW.md` → "Background-tier workflows").

Editing a schedule's concurrency limit re-publishes (idempotent). Deleting the
last schedule does **not** unpublish — that's a separate explicit action in the
workflow builder's Properties panel.

## Making a workflow schedulable with dynamic inventory + credential

1. In the workflow builder → Properties (nothing selected) → **Run parameters**,
   declare two `reference` attributes, e.g. `target_inventory`
   (`ref_kind: inventory`) and `ssh_creds` (`ref_kind: credential`).
2. On `get-nautobot-devices`, set **Inventory source: from run parameter** and
   point it at `target_inventory`.
3. On each SSH step (`get-device-configs`, `run-command`,
   `deploy-rendered-template`, `login-successful`, `upload-config`,
   `add-pyats-testbed`), set **Credential: from run parameter** → `ssh_creds`.
4. Save the workflow.
5. In the Schedules app, create one schedule per site: pick the workflow, pick
   the inventory and credential in **Parameters**, set the timer, save.

## Ask at run (Set Default Attributes)

A workflow with a `set-default-attributes` step that asks fields has one `attributes` input per such step; the
editor shows those fields, labelled with the step's title, and stores the answers in `run_inputs`. A **new**
schedule stores every shown field, so each firing replaces the device values with them. An **existing** schedule
stores only what it already had or what is changed on it (a rename or a timing change adds nothing); until then
the step's saved values apply and follow its Overwrite switch. A custom field with a secret-looking name is shown
redacted and kept on save. Removing the step's last Ask toggle removes the input, and a schedule that still
stores it fails until saved again. Details: `doc/WORKFLOW-STEPS.md` "Static attributes".

## Frontend

- Route stub: `frontend/src/app/(dashboard)/schedules/page.tsx`.
- Feature: `frontend/src/components/features/schedules/` —
  `schedules-page.tsx` (List / Calendar tabs; the list has enable toggle + run now + delete),
  `components/schedule-calendar.tsx` (the Calendar tab and the dashboard card, see "Schedule calendar"),
  `dialogs/schedule-event-dialog.tsx` (event details), `dialogs/schedule-editor-dialog.tsx`
  (workflow picker → `ScheduleParameterFields` → `ScheduleTimingFields` +
  concurrency limit), hooks `use-schedules-query.ts` / `use-schedule-mutations.ts`.
- Reuses `useSavedInventoriesQuery`, `useCredentialsQuery` (filtered to
  `type === "ssh"`), and `workflows/utils/schedule-cron.ts`.
- The old in-builder `WorkflowSchedulePanel` (one schedule, no parameters) was
  removed; `WorkflowStaticAttributesPanel` stays — it *declares* the parameters
  the Schedules app then *fills*.

## Ask the Net

The assistant lists workflow and report schedules (`list_workflow_schedules`, `list_report_schedules`, read only;
`doc/AI_TOOL_CHAIN.md` §65). `services/ai_assistant/schedule_reader.py` applies the permissions and visibility of this
page itself, so change it together with a change to who may see a schedule or what a reader is shown.

## Schedule calendar

A calendar of the schedules: the **Calendar** tab on `/schedules` and the dashboard card
**Schedule Calendar** (`schedule-calendar`, added through "Add card", not part of the default layout).
Both are the same component, `features/schedules/components/schedule-calendar.tsx` (FullCalendar 6,
MIT, standard plugins only: day grid, time grid, list). Times are shown in the browser's time zone.

- A run that **already happened** is an event with its real start (`started_at`, else `created_at`) and
  stop (`finished_at`; none while it runs), coloured by status.
- A run that **has not started** is an event at its scheduled start only (dashed outline, no end:
  the run length is unknown). A `once` schedule gives its `run_at`; a `cron` schedule is expanded with
  croniter in UTC. Disabled schedules and `once` schedules whose time has passed produce no planned
  event (the run itself is shown instead).
- Backend: `GET /dashboard/schedule-calendar?start=&end=` (workflow events need `workflows:read` **and** `workflow_runs:read`, report
  events `reports:read`;
  range at most 100 days, otherwise 422), `services/dashboard/schedule_calendar.py`. Same visibility rule
  as the other dashboard reads (public workflow or its creator). Planned occurrences are capped (500 per
  schedule, 2000 in all) and the response says `truncated`.
- Past runs are attributed to their schedule through `workflow_runs.schedule_id` (set when a schedule
  fires, `doc/claude/database.md`); older scheduled runs have none and show the workflow name only.

## Report schedules

The same page also generates saved reports on a timer, without a workflow. A report schedule has a report, a
cron or one-time timer and two optional deliveries:

- **Email:** recipients (the report's default recipients are proposed), the report text as the body, optional PDF and CSV.
- **Mattermost:** a message only, with `{report_name}` and `{generated_at}` replaced. The report is never posted.

The snapshot is always stored under Reports. An **incomplete** (`partial`) report is kept but not delivered, and
nobody is notified. A failed email also stops the Mattermost message. Every execution is recorded with its reason
(`report_schedule_runs`, the newest 50 per schedule; the list shows a failed last execution, the History dialog all).
For a failure notification, or to report right after a collection, use a workflow with `generate-report` instead.

**Permissions.** `reports:read` lists the schedules and their history; without `reports:write` the email's recipients,
subject, note and the failure reasons are not returned. Creating, changing and running need `reports:write`. The
creator, whom the schedule runs as, also needs the permission of every source the report reads, `mail:send` **and**
`reports:send` for email and `sources.mattermost:read` for Mattermost: checked at save, at "Run now", at every fire,
and again right before generating, mailing and posting. A fire that fails the check disables the schedule, removes its
Hatchet trigger and records why. Only the creator (or an administrator, logged)
edits, deletes or runs a schedule; "Run now" runs as the creator too. Deactivating a user disables their report
schedules, deleting the user or the report removes them.

**Execution.** `hatchet/workflows/report_schedule_trigger.py` (`ReportScheduleTrigger`): one execution per schedule
at a time, **no retries** (a retry could mail twice); a second delivery of the same engine run is
ignored. Restart the worker after an upgrade so that it registers the task.

**Timeouts.** A worker thread cannot be killed, so nothing is generated, mailed or posted later than 10 minutes after
the execution began, after the task was cancelled, or once its history entry was closed. The task timeout is 20 minutes,
so an abandoned thread can no longer send when the next execution gets the slot. A queued execution waits up to 2 hours.
Only finished history entries are pruned.

| Method | Path (`/api/report-schedules`) | Permission |
|---|---|---|
| GET | `` , `/{id}/runs` | `reports:read` |
| POST / PUT / DELETE | ``, `/{id}` | `reports:write` |
| POST | `/{id}/run` (10/min per user) | `reports:write` |

Code: `services/reports/scheduling/` (`schedule_service.py`, `fire.py`, `delivery.py`, `authorization.py`); the
Hatchet register/delete logic is shared with workflow schedules (`services/execution/hatchet_triggers.py`). The
calendar (`GET /dashboard/schedule-calendar`) needs `reports:read` **or** `workflows:read` with `workflow_runs:read`,
and shows each kind only to a user who may read it (`target: "report"` for reports).
