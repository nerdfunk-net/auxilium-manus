# Database

## Schema (Key Tables)

**Domain tables (38):** `users`, `credentials`, `git_repositories`, `inventories`, `settings`,
`templates`, `workflows`, `workflow_runs`, `workflow_step_results`,
`workflow_run_device_groups` (fan-out child progress), `workflow_run_events` (live in-step
events), `change_requests`, `workflow_schedules`, `workflow_background_tier`,
`workflow_changes`, `workflow_ai_sessions`, `notifications`, `user_preferences`,
`job_statistics`, `device_data_records`, `report_data_records`, `report_datasets`, `report_definitions`, `report_snapshots`, `report_schedules`, `report_schedule_runs`, `secret_manager_connections`, `batfish_baselines` (the baseline snapshot of a Batfish network), `user_ai_settings`,
`ai_conversations`, `topology_maps` (saved Topology Map pages, `content` JSON), `ai_glossary_terms` (`kind`: inventory_filter / workflow_step), `ai_glossary_names` (unique per kind),
`client_ip_addresses`, `client_mac_addresses`, `client_hostnames`, `client_port_neighbors` (LLDP/CDP), `client_data_collections` (written by the
`collect-client-data` step: where a MAC / IP address was seen; `doc/CLIENT_DATA.md`)

**RBAC tables (5):** `roles`, `permissions`, `role_permissions`, `user_roles`, `user_permissions`

**`device_data_records`** (one value per `(device_name, storage_key)`) has `description` (nullable, from the
Store in DB step) and `secret_free` (nullable bool; only a `true` value is ever shared with a model); `doc/ai_toolchain/GENERIC_QUERY.md` §66.26.

**`job_statistics.statistic_name`** (String(100) NOT NULL, default `""`, indexed) is the optional name a `collect-statistics` node gives its measurement; the dashboard Job Statistics card picks a (workflow, statistic) pair by it (`doc/DASHBOARD.md`).

**`git_repositories`** has a partial unique index (`uq_git_repos_active_templates`): at most one active repository of
category `templates` (the user's TextFSM and TTP templates).

**`git_repositories.backup_marker_key`** (nullable, `device_configs` only) is the `Store in DB` storage key the backup
workflow writes after a backup; Ask the Net reads the time of the last backup from it (`doc/ai_toolchain/GENERIC_QUERY.md`).

**`git_repositories.config_path_running` / `config_path_startup`** (nullable, `device_configs` only) are
placeholder path templates for a device's config backup (`services/git/config_path_template.py`).

**`workflows.ai_released`** (bool NOT NULL, default false), `ai_released_by_id` (FK users, SET NULL),
`ai_released_at`, `ai_description` (text), `ai_result_node_id`, `ai_devices_input`, `ai_credential_inputs` (JSON list)
`ai_allow_free_ip` (bool NOT NULL, default false) and `ai_release_stamp` (hash that pins it) hold the release for Ask the Net
(`doc/AI_TOOL_CHAIN.md` §16); the workflow service clears all of them when the definition changes.
`workflow_runs.trigger_type` also takes `ai_assistant`; `workflow_runs.ai_result_node_id` is the result step the release designated when that run started. `workflow_changes.action` also takes `ai_released`, `ai_unreleased`, `ai_release_cleared`.

**`workflow_runs.parent_run_id`** (nullable self FK, `ON DELETE SET NULL`, indexed) links a run to the
run whose `start-workflow` step started it; `trigger_type` is then `workflow`.
**`workflow_runs.ancestor_workflow_ids`** (nullable JSON list) holds the workflow ids of every run above
it, root first. The recursion guard reads it because `parent_run_id` is cleared when an ancestor run is
deleted or purged.
**`workflow_runs.schedule_id`** (nullable FK to `workflow_schedules`, `ON DELETE SET NULL`, indexed) is the
schedule that fired the run (`start_scheduled_run`: cron / one-time fire and "Run now"). It is `NULL` for
runs started any other way and for scheduled runs from before the column existed. The schedule calendar
(`doc/SCHEDULES.md`) uses it to name the schedule of a past run.

## Migration System

Schema changes are applied by `AutoSchemaMigration` on start: `./doc/MIGRATION_SYSTEM.md`. There are no numbered migrations and no Alembic.

`core/database.py::init_db` runs `AutoSchemaMigration` under a Postgres
`pg_advisory_xact_lock` so concurrent replica boots serialize on `CREATE TABLE`/`ADD COLUMN`/
`CREATE INDEX`. It never drops or rewrites anything (see "What Gets Applied Automatically" in that file).

**`AutoSchemaMigration` ADD COLUMN limits:**
- NOT NULL columns need a scalar Python `default=` (not `server_default`) to back-fill rows
- JSON columns must be nullable
- A foreign-key column is added together with its `FOREIGN KEY … ON DELETE …` constraint, in the same transaction (O1-02); a constraint that cannot be created leaves no half-added column

## SQLAlchemy / Raw SQL Rules

- ✅ Prefer SQLAlchemy ORM/Core for all runtime data access
- ✅ Repository-layer `sqlalchemy.text()` allowed **only** under
  the allow-list in `backend/scripts/check_text_sql.py` (bound parameters, named constants for
  non-trivial SQL, no string composition of values, PostgreSQL integration coverage for
  dialect-specific behaviour)
- ✅ Health checks (`SELECT 1` in `core/database.py`) and migration/schema tooling are exempt
- ❌ Never call `text()` from routers, services, or Hatchet workers
- ❌ Never compose runtime values into raw SQL via f-strings or string concatenation
- ❌ Never bypass repository layer

## Model File Locations

SQLAlchemy models live in `/backend/core/models/` — one file per domain, all exported
from `/backend/core/models/__init__.py`:

| File | Models |
|------|--------|
| `base.py` | `Base` (declarative base) |
| `ai_conversations.py` | `AiConversation` |
| `ai_glossary.py` | `AiGlossaryTerm`, `AiGlossaryName` |
| `background_tier.py` | `WorkflowBackgroundTier` |
| `batfish_baselines.py` | `BatfishBaseline` |
| `change_requests.py` | `ChangeRequest` |
| `client_data.py` | `ClientIpAddress`, `ClientMacAddress`, `ClientHostname`, `ClientPortNeighbor`, `ClientDataCollection` |
| `credentials.py` | `Credential` |
| `device_data_records.py` | `DeviceDataRecord` |
| `git.py` | `GitRepository` |
| `inventories.py` | `Inventory` |
| `job_statistics.py` | `JobStatistic` |
| `notifications.py` | `Notification` |
| `rbac.py` | `Permission`, `Role`, `RolePermission`, `UserPermission`, `UserRole` |
| `report_data_records.py` | `ReportDataRecord` |
| `report_datasets.py` | `ReportDataset` |
| `report_definitions.py` | `ReportDefinition` |
| `report_schedules.py` | `ReportSchedule`, `ReportScheduleRun` |
| `report_snapshots.py` | `ReportSnapshot` |
| `runs.py` | `WorkflowRun`, `WorkflowStepResult`, `WorkflowRunDeviceGroup`, `WorkflowRunEvent` |
| `schedules.py` | `WorkflowSchedule` |
| `secret_manager.py` | `SecretManagerConnection` |
| `settings.py` | `Setting` |
| `templates.py` | `Template` |
| `topology_maps.py` | `TopologyMap` |
| `user_preferences.py` | `UserPreference` |
| `user_ai_settings.py` | `UserAiSettings` |
| `users.py` | `User` |
| `workflow_ai_session.py` | `WorkflowAiSession` |
| `workflow_changes.py` | `WorkflowChange` |
| `workflows.py` | `Workflow` |

## Requirements Checklist

- ✅ Define tables as SQLAlchemy models in `/backend/core/models/` (one file per domain)
- ✅ Export all models from `/backend/core/models/__init__.py`
- ✅ Add indexes, foreign keys, timestamps (`created_at`, `updated_at`)
- ✅ Use repository pattern (`BaseRepository` in `/backend/repositories/base.py`)
- ✅ Production: PostgreSQL only. In-memory SQLite acceptable in **unit** tests when
  queries do not rely on PostgreSQL-only features
- ❌ Never create SQLite databases for production use
