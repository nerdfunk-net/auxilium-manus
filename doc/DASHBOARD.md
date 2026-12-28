# Dashboard

The dashboard (`/dashboard`) is a per-user grid of **cards** (widgets). Every signed-in user sees it; each
card reads its own data through the backend and fails on its own if the user lacks the permission. A user
edits the layout (drag, resize, remove, add, rename a card), and the layout is stored per user.

Read this file before adding a card or changing the dashboard. Tables of the existing cards and endpoints are
kept complete on purpose: **update them in the same change** that adds or changes a card.

Related docs: `doc/SCHEDULES.md` ("Schedule calendar"), `doc/claude/frontend.md` (TanStack Query and React
rules that apply here), `doc/claude/backend.md` (layer pattern), `doc/claude/database.md`.

## Contents

1. [How it works](#how-it-works)
2. [File map](#file-map)
3. [Core types and concepts](#core-types-and-concepts)
4. [Cards today](#cards-today)
5. [Backend endpoints](#backend-endpoints)
6. [Layout, grid and editing](#layout-grid-and-editing)
7. [Charts, colours and styling](#charts-colours-and-styling)
8. [How to add a card](#how-to-add-a-card)
9. [How to change what exists](#how-to-change-what-exists)
10. [Rules and pitfalls](#rules-and-pitfalls)
11. [Verification](#verification)

## How it works

```
/dashboard (route stub) -> DashboardPage
   |-- useDashboardLayoutQuery   GET  /dashboard/layout   (saved layout or null -> DEFAULT_LAYOUT)
   |-- DashboardToolbar          Edit / Done, Add card, Reset, Refresh
   |-- DashboardGrid             react-grid-layout, one WidgetShell per card in the layout
   |     `-- WidgetShell         header (icon, title, edit/remove in edit mode) + the card component
   |           `-- <definition.component settings onSettingsChange />   (from WIDGET_REGISTRY)
   `-- AddWidgetDialog           category tree + preview, adds a card id to the draft layout
Saving: Done -> PUT /dashboard/layout {layout}. Card settings save immediately (same PUT).
```

- The **layout document** is one opaque JSON blob per user (`user_preferences.dashboard_layout`). The backend
  stores whatever the frontend sends (`DashboardLayoutUpdate.layout: dict[str, Any]`); it does **not** know the
  card ids. Everything about cards lives in the frontend registry.
- A card is a React component that fetches its own data with a TanStack Query hook. Most cards call a
  `GET /dashboard/...` endpoint; two use `GET /statistics/...`.
- Cards that are in the saved layout but no longer in the registry are skipped silently (`DashboardGrid`
  returns `null` for an unknown id), so removing a card from the code is safe.

## File map

Frontend, `frontend/src/components/features/dashboard/` (everything below is relative to it unless noted):

| Path | Role |
|---|---|
| `dashboard-page.tsx` | State: saved layout vs. draft layout, edit mode, add / remove / reset / settings handlers, refresh |
| `components/dashboard-grid.tsx` | `react-grid-layout` (`Responsive`): breakpoints, columns, row height, margin, renders cards |
| `components/widget-shell.tsx` | Card chrome (header, title edit, remove); `variant: "tile"` hides the header outside edit mode |
| `components/dashboard-toolbar.tsx` | Edit/Done, Add card, Reset, Refresh buttons |
| `components/widget-tree.tsx` | Left side of the Add card panel: categories (foldable) and their cards |
| `components/widget-preview.tsx` | Right side: small static illustration per card; `PREVIEW_KIND` maps every `WidgetId` to one |
| `components/kpi-tile.tsx` | KPI tile UI plus `percentDelta` / `pointsDelta` helpers |
| `components/runs-chart-controls.tsx` | Shared granularity tabs + range select of the two run charts, with `parseGranularity` / `parseRange` |
| `dialogs/add-widget-dialog.tsx` | The Add card panel (tree left, preview + description + Add button right) |
| `registry/widget-registry.tsx` | **`WIDGET_REGISTRY`**: the one place a card is declared |
| `constants/widget-categories.ts` | `WidgetCategory` and the ordered category list (`kpis`, `charts`, `activity`, `planning`) |
| `constants/default-layout.ts` | `DEFAULT_LAYOUT`, generated per breakpoint by `layoutFor(cols)` |
| `utils/widget-instances.ts` | Instance ids of `multiInstance` cards: `baseWidgetId`, `nextInstanceId`, `isRenderableInstance`, `addInstanceToLayout`, `removeInstanceFromLayout` |
| `widgets/job-statistics-*.ts(x)` | Job Statistics card: widget and pure pair selection (`-utils`: key, label, `resolveSelection`, `isListed`) |
| `types/dashboard.ts` | `WidgetId`, `WidgetDefinition`, `WidgetSettings`, layout document types |
| `types/dashboard-api.ts` | Response types of the `/dashboard/*` endpoints |
| `types/statistics-api.ts`, `types/dashboard-layout-api.ts` | `/statistics/*` types, layout get/put payloads |
| `widgets/report-data-*.ts(x)` | Report Data card: widget and pure settings logic (`-utils`); the builder dialog and renderer come from `features/reports/` |
| `widgets/device-data-*.ts(x)` | Stored Data card: widget, settings form (`-config`), donut, pure logic and tests (`-utils`) |
| `widgets/*.tsx` | One file per card (`kpi-widgets.tsx` holds the five KPI cards); `*-utils.ts` hold pure logic with tests |

Elsewhere in the frontend:

| Path | Role |
|---|---|
| `frontend/src/app/(dashboard)/dashboard/page.tsx` | Route stub (no logic) |
| `frontend/src/hooks/queries/use-dashboard-*.ts`, `use-job-statistics-*.ts` | One TanStack Query hook per endpoint; layout query + mutation |
| `frontend/src/lib/query-keys.ts` | `queryKeys.dashboard.*` and `queryKeys.statistics.*` |
| `frontend/src/components/ui/chart.tsx` | Shadcn-style Recharts wrapper (`ChartContainer`, tooltip, legend) |
| `frontend/src/components/features/schedules/` | The calendar used by the Schedule Calendar card (also on `/schedules`) |
| `frontend/src/app/globals.css` | Colour tokens, including `--chart-1..8` |

Backend, `backend/`:

| Path | Role |
|---|---|
| `routers/dashboard.py` | All `/dashboard/*` routes (thin: auth, query params, call the service) |
| `routers/statistics.py` | `/statistics/jobs` and `/statistics/jobs/{id}/pie` (Job Statistics card) |
| `services/dashboard/dashboard_service.py` | `DashboardService`: schedules, recent runs, notifications, run KPIs, both run time series |
| `services/dashboard/schedule_calendar.py` | `build_schedule_calendar` (past runs + planned fires), `CalendarRangeError` |
| `services/dashboard/device_data_card.py` | Pure aggregation of the Stored Data card (`aggregate`, `leaf_paths`, `MAX_RECORDS`, `MAX_GROUPS`) |
| `services/dashboard/time_buckets.py` | UTC buckets shared by the time series: `bucket_start`, `next_bucket`, `as_utc`, `RANGE_SPAN` |
| `models/dashboard.py` | Pydantic response models; `RunsGranularity` and `RunsRange` literals |
| `models/user_preferences.py`, `services/users/user_preference_service.py` | Layout get/put (opaque JSON) |
| `repositories/run_repository.py`, `schedule_repository.py`, `notification_repository.py`, `device_data_records_repository.py` | All SQL. The run-based visibility rule lives in the run and schedule repositories; the Stored Data reads in `device_data_records_repository.py` have none (see the rules below) |
| `tests/unit/test_dashboard_*.py` | Service tests on in-memory SQLite |

## Core types and concepts

`types/dashboard.ts`:

```ts
export type WidgetId = "schedules" | "recent-runs" | ... ;   // union of every card id

export interface WidgetDefinition {
  id: WidgetId;
  title: string;              // default title (the user can rename a card)
  description: string;        // shown in the Add card panel
  icon: LucideIcon;           // header icon and tree icon
  category: WidgetCategory;   // tree group in the Add card panel
  defaultSize: { w; h; minW; minH };   // in grid units (see "Layout, grid and editing")
  variant?: "card" | "tile";  // "tile": no header outside edit mode (KPI tiles)
  component: ComponentType<WidgetComponentProps>;
}

export interface WidgetComponentProps {
  settings?: WidgetSettings;                      // Record<string, unknown>, this card's saved settings
  onSettingsChange?: (patch: WidgetSettings) => void;   // merges the patch and saves immediately
}
```

- **Card id**: a kebab-case string, also the key in the layout, in `widgetSettings` and in `WIDGET_REGISTRY`.
  Never rename an id that has shipped: saved layouts refer to it.
- **One instance per card, unless `multiInstance`**: a card id appears at most once on a dashboard (the Add card
  panel marks added cards and disables adding them again). A definition with `multiInstance: true` (`job-statistics`,
  `device-data`, `report-data`) may be added any number of times. A layout item id is then an **instance id**: the card id for the
  first instance (what older layouts saved) or `<cardId>#<n>` (`device-data#2`); `widgetSettings` is keyed by the
  instance id, a further instance starts titled "<Title> <n>", and removing a card drops its settings. Only
  `utils/widget-instances.ts` knows the format (`baseWidgetId`, `nextInstanceId`, `addInstanceToLayout`,
  `removeInstanceFromLayout`). A `multiInstance` card must read only its `settings` props (no module state, no query
  key from the card id alone).
- **Settings**: free-form per card, validated by the card itself (see `parseGranularity` / `parseRange`). The
  key `title` is reserved for the user's custom title and handled by `WidgetShell`.
- **Layout document** (`DashboardLayoutDoc`): `{ version: 1, layouts: { lg|md|sm|xs|xxs: [{ i, x, y, w, h,
  minW?, minH? }] }, widgetSettings?: { [instanceId]: settings } }` (`i` is an instance id, see above). A card is "on the dashboard" when its id is in
  `layouts.lg` (else `md`).

## Cards today

Default size is `w x h` grid units (lg has 10 columns, a row is 60 px). "In default layout" cards are placed
by `constants/default-layout.ts`; the others are added through Add card.

| Card id | Title | Category | Component | Data (hook -> endpoint) | Permission | Default size | Default layout | Settings |
|---|---|---|---|---|---|---|---|---|
| `kpi-runs` | Workflow Runs | kpis | `KpiRunsWidget` | `useDashboardRunKpisQuery("7d")` -> `GET /dashboard/run-kpis` | `workflow_runs:read` | 2x2 tile | yes | - |
| `kpi-success-rate` | Success Rate | kpis | `KpiSuccessRateWidget` | same query | `workflow_runs:read` | 2x2 tile | yes | - |
| `kpi-failed` | Failed Runs | kpis | `KpiFailedWidget` | same query | `workflow_runs:read` | 2x2 tile | yes | - |
| `kpi-workflows` | Active Workflows | kpis | `KpiWorkflowsWidget` | same query | `workflow_runs:read` | 2x2 tile | yes | - |
| `kpi-schedules` | Active Schedules | kpis | `KpiSchedulesWidget` | same query (`active_schedules`) | `workflow_runs:read` | 2x2 tile | yes | - |
| `runs-over-time` | Runs over Time | charts | `RunsOverTimeWidget` (dynamic) | `useDashboardRunsTimeseriesQuery` -> `GET /dashboard/runs-timeseries` | `workflow_runs:read` | 10x7 | yes | `granularity`, `range` |
| `runs-by-status` | Runs by Status | charts | `RunsByStatusWidget` (dynamic) | `useDashboardRunsStatusTimeseriesQuery` -> `GET /dashboard/runs-status-timeseries` | `workflow_runs:read` | 10x7 | no | `granularity`, `range` |
| `job-statistics` | Job Statistics | charts | `JobStatisticsWidget` (dynamic) | `useJobStatisticsJobsQuery`, `useJobStatisticsPieQuery` -> `GET /statistics/jobs`, `/statistics/jobs/{id}/pie?statistic=` | `workflow_runs:read` | 5x6 | no | `workflowId`, `statistic` |
| `recent-runs` | Recent Runs | activity | `RecentRunsWidget` | `useDashboardRecentRunsQuery` -> `GET /dashboard/recent-runs?limit=` | `workflow_runs:read` | 5x6 | yes | `runCount` |
| `notifications` | Notifications | activity | `NotificationsWidget` | `useDashboardNotificationsQuery` -> `GET /dashboard/notifications` | `workflow_runs:read` | 5x6 | no | - |
| `device-data` | Stored Data | charts | `DeviceDataWidget` (dynamic) | `useDashboardDeviceDataQuery`, `...KeysQuery`, `...PathsQuery` -> `GET /dashboard/device-data`, `/device-data/keys`, `/device-data/paths` | `workflow_runs:read` | 5x6 | no | `storageKey`, `mode`, `attributePath`, `matchValue`, `deviceName` |
| `report-data` | Report Data | charts | `ReportDataWidget` (dynamic) | `useDashboardReportDataQuery` -> `POST /reports/sources/{source}/query` (the Reports app's endpoint, no `/dashboard/*` route) | `reports:read` (the `nautobot` source also needs `sources.nautobot:read`) | 5x6 | no | `query` (a Reports `ReportQuery`), `presentation` |
| `schedules` | Schedules | planning | `SchedulesWidget` | `useDashboardSchedulesQuery` -> `GET /dashboard/schedules` | `workflows:read` | 5x6 | yes | - |
| `schedule-calendar` | Schedule Calendar | planning | `ScheduleCalendarWidget` (dynamic) | `useDashboardScheduleCalendarQuery` -> `GET /dashboard/schedule-calendar` | `reports:read`, **or** `workflows:read` with `workflow_runs:read` | 10x10 | no | - (the calendar keeps its own view state) |

Behaviour details worth knowing:

- **KPI tiles**: current vs. previous window of 7 days (fixed: `useKpis()` in `widgets/kpi-widgets.tsx`). Count
  change is `percentDelta(current, previous, upIsGood)` (failed runs use `upIsGood = false`); success rate uses
  `pointsDelta`. No previous value shows "new" or nothing. All five tiles share one query key, so they cost one
  request.
- **Recent Runs**: the newest `runCount` runs (10, 25, 50 or 100; default 10) across all visible workflows, scrolling
  inside the card. The row button opens that workflow's runs page (`workflows/hooks/use-open-workflow.ts`, also used by
  `/schedules`; it asks before unsaved builder edits are discarded). There is deliberately no "View all runs" link:
  `/workflows/runs` shows only the workflow loaded in the builder.
- **Runs over Time**: stacked bars per workflow; top 7 workflows by run count keep their own colour, the rest
  are folded into "Other" (`workflow_id` 0, colour `--chart-8`). Colours are assigned by sorted workflow id.
- **Runs by Status**: stacked area, series `success`, `failed`, `cancelled`, `active`; any status that is not
  finished (`pending`, `running`, `paused`, anything unknown) counts as `active`.
- **Both run charts**: buckets are **UTC** (hour / day / ISO week starting Monday / month) and the axis is
  continuous (empty buckets are filled with zeros). Granularity `hour|day|week|month`, range `24h|7d|30d|90d`.
- **Schedule Calendar**: see `doc/SCHEDULES.md` "Schedule calendar" (past runs with real start and stop,
  planned fires with start only; times in the browser's time zone).
- **Stored Data**: generic card over the `store-in-db` records (`device_data_records`, one row per device name and
  storage key). The user picks the storage key, a dotted attribute path inside the stored JSON (same path syntax
  as the workflow steps, with `list[0].field` to reach into a list; empty = the stored value itself) and a mode:
  `count_by_value` (devices per value as a donut; with `matchValue` a single number of devices whose value equals
  it), `count_records`, `sum` / `avg` / `min` / `max` (strings holding a finite number count; booleans, text, NaN
  and infinity are skipped), `value` (one device, or the most recently stored record). Only scalar values are
  returned: a dict or list at the path is skipped (`skipped`) and `value` is null for it. The path box suggests
  scalar leaf paths of the newest 50 records (a field only older rows have is not suggested; keys with `.` or
  brackets are not addressable and not suggested). Each mode reads only what it needs: `count_records` is a
  `COUNT`, `value` reads one row, the other modes stream the newest 20000 records (index
  `ix_device_data_records_key_updated`), so those two can be partial: `truncated` is set when the cap cut the read
  or when more than 20 values were folded into the `other` bucket. `count_records` and `value` are always exact. The
  form stays open until the user presses Done, and changing the storage key clears path, filter and device. The
  table has no owner or visibility, see the visibility rule below. Several instances per dashboard (`multiInstance`), each with its own settings.
  A `storage_key` with a per-device placeholder is a different key per device, which this card cannot add up.
- **Report Data**: one Reports section on the dashboard. The user defines a Reports query (dataset, `latest` or
  `history` scope, filters, group by, metrics: count, count distinct, sum, avg, min, max, per-bucket trends) in the
  Reports query builder (`SectionQueryDialog`, with live preview) and picks how it is drawn (`SectionResult`: single
  number, bar, line or table). The query is saved in the card settings; when it is saved without an explicit
  presentation one is derived (no metrics = table, no group by = number, one group field = bar, or line for `time_bucket`, more than one group field = table: the chart draws one axis and numeric series only, so Bar and Line are not offered then). Saving a new query clears a saved presentation.
  It reads `report_data_records`, the **append-only history** of the `store-for-report` step, so it can show trends; the
  Stored Data card reads the latest value of `store-in-db`. There is no dashboard-specific backend: the card calls
  the Reports query endpoint, so validation, the 15 s statement timeout, the 5000-row limit (`truncated` is shown),
  and the rate limit (60 queries per minute and user, shared with the Reports page) are the Reports app's. A saved
  query that no longer fits the data (dataset or field renamed) shows the backend's 422 text inside the card.
  `doc/REPORTS.md` "Query spec" lists what a query can do. Several instances per dashboard (`multiInstance`).
- **Job Statistics**: the pie of the latest run of one *statistic* of one workflow. A statistic is the optional `statistic` name of the
  `collect-statistics` step (stored per row in `job_statistics.statistic_name`, "" = unnamed); give the success node and the failed node of a
  measurement the same name. The dropdown lists every (workflow, statistic) pair (`GET /statistics/jobs`, one item each, with the counts of that
  statistic's latest run); the pick is saved as `workflowId` + `statistic`. The latest run is per statistic: a newer run that did not record it
  does not replace it. `GET /statistics/jobs/{id}/pie` takes `?statistic=` (omitted = every row of the latest run, `""` = unnamed rows only); the
  card always sends one. A card saved with only `workflowId` takes the first statistic of that workflow. Several instances per dashboard
  (`multiInstance`), one pair each. Nodes with the same name in one workflow are added together.

## Backend endpoints

All under `/api` (the frontend calls them through `/api/proxy/*`). Every `/dashboard/*` data route also
requires a signed-in active user (router-level `get_current_user`).

| Route | Permission | Query parameters | Service method |
|---|---|---|---|
| `GET /dashboard/layout`, `PUT /dashboard/layout` | signed in only | body `{layout}` | `UserPreferenceService` |
| `GET /dashboard/schedules` | `workflows:read` | - | `DashboardService.list_schedules` |
| `GET /dashboard/recent-runs` | `workflow_runs:read` | `limit` 1-100 (default 20) | `list_recent_runs` |
| `GET /dashboard/notifications` | `workflow_runs:read` | `limit` 1-100 (default 10) | `list_notifications` |
| `GET /dashboard/runs-timeseries` | `workflow_runs:read` | `granularity`, `range` | `runs_timeseries` |
| `GET /dashboard/runs-status-timeseries` | `workflow_runs:read` | `granularity`, `range` | `runs_status_timeseries` |
| `GET /dashboard/run-kpis` | `workflow_runs:read` | `range` (default `7d`) | `run_kpis` |
| `GET /dashboard/schedule-calendar` | `reports:read`, or `workflows:read` and `workflow_runs:read` (each kind of event by its own permission) | `start`, `end` (ISO; 422 if `end <= start` or longer than 100 days) | `schedule_calendar` |
| `GET /dashboard/device-data`, `/device-data/keys`, `/device-data/paths` | `workflow_runs:read` | `storage_key`, `mode`, `attribute_path`, `match_value`, `device_name` (paths: `storage_key`) | `device_data`, `device_data_keys`, `device_data_paths` |
| `GET /statistics/jobs`, `GET /statistics/jobs/{workflow_id}/pie` | `workflow_runs:read` | pie: `statistic` (omitted = every row of the latest run, empty = unnamed rows) | `JobStatisticsService` |

Backend rules every dashboard read follows:

- **Layers**: router (thin) -> `DashboardService` (or a module in `services/dashboard/`) -> repository. Routers
  never import repositories (`scripts/check_router_repositories.py`); no `text()` anywhere
  (`scripts/check_text_sql.py`).
- **Visibility**: a card that reads run or schedule data shows only workflows that are `public` or created by
  the user (`or_(Workflow.visibility == "public", Workflow.creator_id == user_id)`). Reuse the filter of
  `RunRepository.list_recent_runs` / `list_run_times_since`; do not invent a new one.
  Report schedule events of the Schedule Calendar follow no owner rule: reports are shared by permission, so
  `reports:read` shows them all.
  **Exception: the three `/dashboard/device-data*` routes (Stored Data card).** `device_data_records` is a
  global table keyed by device name and storage key; it has no workflow id, owner or visibility column, so there is
  nothing to filter on and no join to a workflow. Every holder of `workflow_runs:read` can list the keys and read
  scalar values under them, including values written by a private workflow. To limit what leaks, the card never
  returns a dict or list (so never a stored document), cuts text at 200 characters, and reads at most 20000 records
  per key. It cannot see whether a value was stored with `allow_secret_storage` (cleartext), so a workflow author who
  turns that on for a key makes the scalar values under it readable on the dashboard.
- **Portability**: the time series group in Python (`services/dashboard/time_buckets.py`) instead of
  `date_trunc`, so the service is unit-tested on SQLite. Run retention keeps the row count bounded
  (`RUN_RETENTION_DAYS`, default 90).
- **Caps**: whatever can grow (calendar occurrences: 500 per schedule, 2000 total; chart series: 7 + Other) is
  capped and the response says so (`truncated`).
- **Response models** are Pydantic classes in `models/dashboard.py`; reuse `RunsGranularity` / `RunsRange`
  for the shared query parameters (FastAPI turns a bad value into 422).
- A built-in exception text never goes into `HTTPException(detail=...)` (see `doc/claude/backend.md`).

## Layout, grid and editing

Grid (`components/dashboard-grid.tsx`): `react-grid-layout` `Responsive`.

| Breakpoint | lg | md | sm | xs | xxs |
|---|---|---|---|---|---|
| Min width (px) | 1200 | 996 | 768 | 480 | 0 |
| Columns | 10 | 8 | 6 | 4 | 2 |

`rowHeight` is 60 px and the margin is 16 px, so a card `h` units high is about `60h + 16(h-1)` px. The page
is desktop-first (see `doc/claude/frontend.md`); small breakpoints exist so nothing breaks.

Edit flow (`dashboard-page.tsx`):

- **Edit** copies the saved layout into a *draft*; moving or resizing updates only the draft.
- **Done** saves the draft (`PUT /dashboard/layout`) and leaves edit mode. **Reset** puts `DEFAULT_LAYOUT`
  into the draft (it is saved on Done).
- **Add card** opens `AddWidgetDialog`; adding appends `{ i: instanceId, x: 0, y: Infinity, ...defaultSize }` to
  **every** breakpoint of the draft (a card that is not `multiInstance` is added once; the grid renders a `#n` id only for a `multiInstance` card).
  **Remove** (X in the card header) filters the instance id from every breakpoint and drops its `widgetSettings`. Add card preselects the first card that is
  not on the dashboard yet; a `multiInstance` card shows a count (×N) instead of the check mark. There is no cap on instances per dashboard: every Report Data card
  sends its own Reports query (rate limited per user, see above).
- **Card settings** (`onSettingsChange`, and the custom title) are saved **immediately**, outside the draft,
  and also written into the draft if one is open, so a later Done cannot overwrite them with stale values.
- **Refresh** invalidates every card's query by key in `handleRefresh` (schedules, recent runs, notifications,
  both run time series, run KPIs, schedule calendar, the three device-data keys, the report-data query, `queryKeys.statistics.all`): **a new data query must be
  added there** or the Refresh button will not reload it. (Until 2026-12-07 the KPI tiles, notifications and
  job statistics were missing from it.)
- The saved layout is read with `staleTime: Infinity`; a user without a saved layout gets `DEFAULT_LAYOUT`.
- `DEFAULT_LAYOUT` only affects users **without** a saved layout and the Reset button. Existing users keep
  their layout, so a new card never appears on its own: users add it through Add card.

`DEFAULT_LAYOUT` is generated by `layoutFor(cols)`: a KPI row (tiles wrap where the grid is narrow), the
runs chart full width, then Schedules and Recent Runs side by side (stacked on narrow grids).
`constants/default-layout.test.ts` checks that all expected cards are present, fit the width and do not overlap.

## Charts, colours and styling

- **Chart library**: Recharts 3 through `components/ui/chart.tsx` (`ChartContainer`, `ChartTooltip`,
  `ChartTooltipContent`, `ChartLegend`, `ChartLegendContent`). Give `ChartContainer` a `config`
  (`{ [seriesKey]: { label, color } }`); it exposes each colour as `var(--color-<seriesKey>)` for the series,
  gradients and tooltips. Give the container `className="min-h-0 w-full flex-1"` inside a `flex h-full flex-col`.
- **Colours**: categorical palette `--chart-1` ... `--chart-8` in `globals.css` (light and dark values). Use
  them for series; use `--success-foreground`, `--error-foreground` (and the `*-border` / surface tokens) for
  status colours. Never hard-code hex values in a card.
- **Series keys**: a Recharts `dataKey` must be a string; prefix numeric ids (`w${workflowId}`).
- **Gradients** (area charts): `<defs><linearGradient>` per series with `stopColor` from the config variable,
  opacity about 0.55 to 0.05 (see `runs-by-status-widget.tsx`).
- **Card chrome** is `WidgetShell`: `rounded-xl`, soft shadow, bordered header with an icon in a tinted square,
  content padding `p-5` (tiles `p-4`). A card component renders only its content and fills the height
  (`h-full`); it must not draw its own card border.
- **Loading / error / empty** states: a centred `Loader2` spinner while loading, a `text-sm text-destructive`
  line with the error message on failure, a `text-sm text-muted-foreground` sentence when there is no data.
  Reuse that pattern (see `recent-runs-widget.tsx`).
- **Lists** (recent runs, schedules, notifications): `divide-y` rows with `hover:bg-muted/50`, scrollable inside
  the card (`overflow-y-auto`).
- **Heavy libraries** (Recharts, FullCalendar) are loaded with `next/dynamic` (`ssr: false`) in the
  registry, so they cost nothing on a dashboard that does not show the card.
- **Frontend rules** from `doc/claude/frontend.md` apply: Shadcn UI + Tailwind tokens only, constants for default
  props, memoised hook returns and `useMemo` for derived data, no manual `useState + useEffect` for server data.

## How to add a card

Example used below: a card "Top failing workflows". Steps 1-4 are only needed when the card needs new data.

### 1. Backend: repository query (only if new data is needed)

Add one method to the matching repository (`repositories/run_repository.py` for run data), with the visibility
rule, bound parameters and a time window if the data grows:

```python
def list_failed_run_workflows_since(self, user_id: int, *, since: datetime) -> list[tuple[int, str, int]]:
    stmt = (
        select(Workflow.id, Workflow.name, func.count(WorkflowRun.id))
        .join(Workflow, WorkflowRun.workflow_id == Workflow.id)
        .where(or_(Workflow.visibility == "public", Workflow.creator_id == user_id))
        .where(WorkflowRun.status == "failed", WorkflowRun.created_at >= since)
        .group_by(Workflow.id, Workflow.name)
        .order_by(func.count(WorkflowRun.id).desc())
        .limit(10)
    )
    return [(row[0], row[1], int(row[2])) for row in self.db.execute(stmt)]
```

### 2. Backend: response model and service method

`models/dashboard.py`: a Pydantic response model. `DashboardService`: a method that calls the repository and
shapes the response. **Write the service test first** (`tests/unit/test_dashboard_<name>.py`, in-memory SQLite,
copy the setup of `test_dashboard_runs_status_timeseries.py`: create `User`, `Workflow`, `WorkflowSchedule` and
`WorkflowRun` tables, because `workflow_runs.schedule_id` is a foreign key). Test: the result, an empty range,
a private workflow of another user being hidden (cards over run or schedule data; the Stored Data card has no
workflow to hide, see the visibility rule), and any cap. If a service file grows past ~300 lines, put the
logic in its own module under `services/dashboard/` and let `DashboardService` delegate (as for the calendar).
Use `services/dashboard/time_buckets.py` for anything bucketed by time.

### 3. Backend: route

`routers/dashboard.py`:

```python
@router.get(
    "/top-failing-workflows",
    response_model=DashboardTopFailingResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],   # the data's own permission
)
def get_dashboard_top_failing(
    range: RunsRange = Query("7d"),  # noqa: A002 - public query parameter name
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardTopFailingResponse:
    return service.top_failing(current_user.id, range)
```

Use `require_all_permissions([...])` when the card mixes data that needs several permissions.

### 4. Frontend: types, query key, hook

- `types/dashboard-api.ts`: the response interface (snake_case like the API).
- `lib/query-keys.ts`: add a key under `queryKeys.dashboard` (keep the `all` prefix so it can be invalidated
  as a group).
- `hooks/queries/use-dashboard-top-failing-query.ts`: copy `use-dashboard-run-kpis-query.ts` (simple) or
  `use-dashboard-runs-status-timeseries-query.ts` (with `placeholderData: keepPreviousData` for a parameter
  that changes). `staleTime: 30 * 1000`.
- `dashboard-page.tsx` -> `handleRefresh`: invalidate the new key.

### 5. Frontend: the card component

`widgets/top-failing-widget.tsx` (`"use client"`), named export `TopFailingWidget`, props
`WidgetComponentProps` (omit the props you do not use). Fill the card height, handle loading / error / empty,
read settings defensively:

```tsx
export function TopFailingWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  const range = parseRange(settings?.range);                    // never trust saved settings
  const { data, isLoading, error } = useDashboardTopFailingQuery(range);
  ...
}
```

Keep pure logic (mapping the response to chart rows, colours, totals) in `widgets/top-failing-utils.ts` and
test it. For a chart reuse `RunsChartControls`, `formatBucketLabel` (`runs-over-time-utils.ts`) and the
`ChartContainer` pattern of an existing chart card. For a KPI tile use `KpiTile` and add the card to
`widgets/kpi-widgets.tsx`.

### 6. Frontend: register the card

1. `types/dashboard.ts`: add the id to the `WidgetId` union.
2. `registry/widget-registry.tsx`: add an entry (use `next/dynamic` with `ssr: false` for a heavy dependency):

   ```tsx
   "top-failing": {
     id: "top-failing",
     title: "Top Failing Workflows",
     description: "Workflows with the most failed runs in the last 7 days",
     icon: AlertTriangle,
     category: "charts",                       // one of widget-categories.ts
     defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
     component: TopFailingWidget,
   },
   ```
   Use `variant: "tile"` and `KPI_TILE_SIZE` for a small headerless tile.
3. `components/widget-preview.tsx`: add the id to `PREVIEW_KIND` (`kpi | bars | area | donut | calendar | list`),
   or add a new illustration kind (a small SVG/CSS function and one entry in `PREVIEWS`).
4. New category? Add it to `WidgetCategory` and `WIDGET_CATEGORIES` in `constants/widget-categories.ts`; the tree
   shows only categories that have cards.
5. Default dashboard? Only if the card belongs in the out-of-the-box layout: add its id to `layoutFor` in
   `constants/default-layout.ts` and to `EXPECTED_IDS` in `default-layout.test.ts`. Otherwise leave it out.

TypeScript enforces the checklist: `WIDGET_REGISTRY` is `Record<WidgetId, WidgetDefinition>` and `PREVIEW_KIND`
is `Record<WidgetId, PreviewKind>`, so a new id without registry entry or preview does not compile, and
`add-widget-dialog.test.tsx` checks that every card has a known category and a preview.

### 7. Tests and docs

- Backend service test (step 2). Frontend: unit test the `*-utils.ts`; component tests only where the card has
  logic (mock the query hook). If the card shows a new Add card entry, the dialog tests already cover the shape.
- Update **Cards today**, **Backend endpoints** and the file map in this document; if the data is user-visible
  behaviour (like the calendar), add a short section to the relevant feature doc.

## How to change what exists

| Change | Where |
|---|---|
| Card title, description, icon, size, category | its entry in `WIDGET_REGISTRY` (the user's custom title is `settings.title` and wins in the header) |
| Default position / order of cards | `layoutFor` in `constants/default-layout.ts` (+ its test); affects only new users and Reset |
| Grid columns, row height, margin, breakpoints | constants at the top of `components/dashboard-grid.tsx`; update `layoutFor` callers in `default-layout.ts` if the columns change |
| Add a setting to a card | read it with a `parseX(settings?.x)` function that falls back to a default, write it with `onSettingsChange({ x })`; document it in **Cards today** |
| KPI window (fixed 7 days today) | `useKpis()` in `widgets/kpi-widgets.tsx` passes `"7d"`; the endpoint already takes `range`; make it a setting like `runs-over-time` does, and update the captions (`CAPTION`) |
| Series colours of a chart | `buildChartConfig` (`runs-over-time-utils.ts`), `STATUS_CHART_CONFIG` (`runs-by-status-utils.ts`), tokens in `globals.css` |
| Time buckets / ranges | `services/dashboard/time_buckets.py` (`RANGE_SPAN`, `bucket_start`, `next_bucket`) and the `RunsGranularity` / `RunsRange` literals in `models/dashboard.py` and `types/dashboard-api.ts` and `components/runs-chart-controls.tsx` |
| Permission of a card | the `dependencies=[...]` of its route; the card then shows the 403 message in its own error state |
| Remove a card | delete its registry entry, id, preview entry, component, hook and (if unused) the endpoint; saved layouts that still list the id are ignored silently. Remove it from `default-layout.ts` and its test, then grep for the id |
| Rename a card id | do not; add a new id and remove the old one (saved layouts and settings use the id) |
| Look of the card frame / header | `components/widget-shell.tsx` |
| Add card panel | `dialogs/add-widget-dialog.tsx` (layout, selection), `components/widget-tree.tsx` (tree), `components/widget-preview.tsx` (illustrations) |
| Calendar look | `features/schedules/components/schedule-calendar.css` (FullCalendar `--fc-*` variables mapped to app tokens), `schedule-calendar-events.ts` (event colours and titles) |

## Rules and pitfalls

- **One place declares a card**: `WIDGET_REGISTRY`. Do not special-case a card id anywhere else (grid, shell,
  page); extend `WidgetDefinition` (like `variant`) if a card needs different chrome.
- **Never use the Shadcn CLI** (`npx shadcn ...`): the project has no `components.json`, so the CLI re-initialises
  the whole app (Base UI, palette, `card.tsx`, `utils.ts`, a Recharts downgrade). Write a missing primitive by
  hand in the Radix style. Add libraries with a plain `npm install` (FullCalendar was added that way).
- **Constants for default props**: `const EMPTY: Row[] = []` outside the component, never `= []` or `= {}` in a
  parameter list or a hook default (`doc/claude/frontend.md`, infinite-loop rules). The query hooks use
  `DEFAULT_OPTIONS`-style constants for that reason.
- **Layout and settings are user data in a JSON blob**: anything read from `settings` may be missing, from an
  older version or hand-edited; parse it with a fallback, never cast it.
- **A new card does not appear for existing users** until they add it; do not try to migrate their layout.
- **Refresh**: new queries go into `handleRefresh`, otherwise Refresh skips them.
- **Backend model change = test setup change**: tests that build a SQLite schema from a hand-picked table list
  must include every table a foreign key points to (`WorkflowSchedule` for `WorkflowRun`).
- **UTC**: chart buckets and their labels are UTC (`formatBucketLabel` formats with `timeZone: "UTC"`); the
  calendar uses the browser's time zone. Say which one a new card uses.
- **Permissions are per card, not per page**: the dashboard route needs no permission; a user without
  `workflow_runs:read` sees the permission error inside each run-based card. A card for a permission-gated
  feature should degrade the same way (error text inside the card), not throw.
- **Dialog state**: `AddWidgetPanel` is mounted only while the dialog is open, so its selection resets on every
  open; keep per-open state inside it, not in `AddWidgetDialog`.
- **File size**: keep a card file small (the repo limit is 800 lines, aim for far less); move logic into
  `*-utils.ts` and sub-components.
- **Ruff / Prettier**: format only the files you create or touch; never pass a directory (many existing files
  are not formatter-clean).

## Verification

Backend (from `backend/`, project venv active):

```bash
ruff check <touched files>
python -m pytest tests/unit -q --no-cov -k dashboard
python scripts/check_router_repositories.py && python scripts/check_text_sql.py && python scripts/check_http_4xx_leaks.py
pyright routers/dashboard.py services/dashboard
```

Frontend (from `frontend/`):

```bash
npx tsc --noEmit
npx eslint src/components/features/dashboard src/hooks/queries/<your hook>
npx vitest run src/components/features/dashboard      # then `npm test` for the whole suite
```

In the browser (`/dashboard`, signed in): Edit -> Add card -> pick the new card (check the preview and the
category) -> Add -> Done; reload and confirm it stays; change its settings and reload; check Refresh, Reset,
removing it, a user without the permission (error inside the card), and dark mode.

A backend change that adds a column or table is applied at startup by `AutoSchemaMigration`
(`doc/MIGRATION_SYSTEM.md`); restart the API and the Hatchet worker after pulling such a change.
