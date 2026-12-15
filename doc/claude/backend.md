# Backend Architecture

## Nautobot Services Architecture

**IMPORTANT:** Nautobot services wrap an **external API client** (not local database),
so the traditional Repository pattern doesn't apply. Use a modular service layer with
dependency injection.

### Directory Structure
```
backend/services/nautobot/
├── client.py                  # NautobotService API client (GraphQL + REST)
├── common/                    # Pure functions (no dependencies)
│   ├── validators.py          # is_valid_uuid, validate_ip_address, etc.
│   ├── utils.py               # flatten_nested_fields, normalize_tags, etc.
│   └── exceptions.py          # Custom exception hierarchy
├── resolvers/                 # ID/UUID resolution (read-only)
│   ├── base_resolver.py       # Shared GraphQL query logic
│   ├── device_resolver.py     # Device & device-type resolution
│   ├── metadata_resolver.py   # Status, role, platform, location
│   └── network_resolver.py    # IP, interface, namespace, prefix
├── managers/                  # Resource lifecycle (create/update)
│   ├── ip_manager.py
│   ├── interface_manager.py
│   ├── prefix_manager.py
│   └── device_manager.py
└── devices/
    ├── common.py              # Unified facade (recommended for device operations)
    ├── query.py
    ├── attribute_bag.py
    ├── types.py
    ├── creation.py
    ├── update.py
    └── interface_workflow/        # package: service.py + ip_ops / record_ops mixins, payload, state
```

### Usage Pattern

**✅ RECOMMENDED — Use Facade for Device Operations:**
```python
from services.nautobot import NautobotService
from services.nautobot.devices.common import DeviceCommonService

class MyDeviceService:
    def __init__(self, nautobot_service: NautobotService):
        self.nautobot = nautobot_service
        self.common = DeviceCommonService(nautobot_service)

    async def my_operation(self):
        device_id = await self.common.resolve_device_by_name("router1")
        status_id = await self.common.resolve_status_id("active")
        ip_id = await self.common.ensure_ip_address_exists(
            ip_address="10.0.0.1/24", namespace_id="...", status="active"
        )
```

**✅ ALTERNATIVE — Direct Injection (when you only need 1–2 specific components):**
```python
from services.nautobot.resolvers import DeviceResolver, MetadataResolver

class MySpecializedService:
    def __init__(self, nautobot_service: NautobotService):
        self.device_resolver = DeviceResolver(nautobot_service)
        self.metadata_resolver = MetadataResolver(nautobot_service)
```

### Nautobot DO / DON'T
- ✅ Use `DeviceCommonService` facade for device operations
- ✅ Use pure functions from `common/` for validation/transformation
- ✅ Follow Single Responsibility Principle in resolvers/managers
- ✅ Use `BaseResolver` for common GraphQL patterns
- ✅ All manager constructors use the `TYPE_CHECKING` pattern
- ❌ Put business logic in resolvers (read-only only)
- ❌ Bypass managers for create/update operations
- ❌ Create monolithic service classes
- ❌ Mix validation logic with API calls

### When to Create New Nautobot Services
1. Add to existing resolver for simple ID/name lookups
2. Add to existing manager for CRUD on an existing resource type
3. Create new resolver for a new domain of lookups (e.g., `VLANResolver`)
4. Create new manager for lifecycle management of a new resource type
5. Update `devices/common.py` to expose new methods through the facade

---

## Git Repository Architecture

**IMPORTANT:** There is exactly **one** git configuration system: the `GitRepository` DB
model. A Settings-KV-backed system (`sources.git.*`) was removed 2026-08-28 — never re-add
a KV-based or ad-hoc-string git config path. Any feature that needs a git remote creates
or uses a `GitRepository` row.

### Core Pieces

| Component | Purpose |
|-----------|---------|
| `backend/core/models/git.py` | `GitRepository` SQLAlchemy model: `name`, `category`, `url`, `branch`, `auth_type`, `credential_name`, `path`, `verify_ssl`, `git_author_name/email`, `is_active`, `sync_status` |
| `backend/models/git_repositories.py` | Pydantic models; `GitCategory` enum (`device_configs`, `cockpit_configs`, `templates`, `agent`, `csv_imports`, `csv_exports`, `workflows`, `workflow_steps`, `cicd_pipeline`, `batfish`); `GitAuthType` enum |
| `backend/services/git/repository_service.py` | `GitRepositoryService`: CRUD for `git_repositories` table; `_to_dict()` is the canonical shape every git operation consumes |
| `backend/services/git/service.py` | `GitService` (via `service_factory.build_git_service()`): clone/pull/push/commit/fetch. Takes a plain `repository: dict`, not an ORM object |
| `backend/services/git/auth.py` | `GitAuthenticationService`: resolves `credential_name` → username/token/ssh_key from `Credential` table. **Only `visibility="global"` credentials resolve in background jobs** |
| `backend/services/git/sync.py` | `git_checkout` / `agit_checkout` (pulls strictly unless `allow_stale`; `refresh=False` skips the pull) and `remove_and_clone`: "ensure local working tree exists" helpers |
| `backend/services/git/repo_lock.py` | `git_repo_lock(git_repository_id)` — per-repository Redis advisory lock **every git-mutating step must hold** across its `GitService` calls |
| `backend/workflow_steps/common/file_source_root.py` | `resolve_source_root(source=..., git_repository_id=..., stack=..., allow_stale=..., refresh=..., step_id=...)` — the root a **file-reading** step reads from (export directory or git checkout, lease held until the caller's `AsyncExitStack` closes); used by `read-from-file`, `read-config`, `enrich-attributes` |
| `backend/workflow_steps/common/git_repository_loader.py` | `load_git_repository(repository_id: int)` — the **one** resolver every workflow step uses to turn a `git_repository_id` config value into a `GitService`-ready dict |

### Workflow Steps and Git
Every git-consuming step stores `git_repository_id: int` in its plugin config — never a
string source id. Resolve it via `workflow_steps.common.git_repository_loader.load_git_repository`.

Deploys of a change request start with `from-change-request`, which holds the repository lease,
checks out `manus/cr-{id}` pinned to the reviewed commit and restores the configured branch. Every use of the shared working tree is a
bracket: `services/git/tree_scope.py` (`git_work_tree`, `git_branch_scope`). Read steps pull
strictly (`allow_stale_repository` opts out); `enrich-attributes` is the exception: `refresh_repository` (default off) reads the
local copy without a pull, records the commit it read as a run event (no git status check) and holds the lease all the same. A step that reads a file from the export directory or a repository
resolves the root with `file_source_root.resolve_source_root`, not a private copy. See `doc/CICD_PIPELINE.md`.

### Frontend
Settings → **Git Repositories**
(`frontend/src/components/features/settings/components/git-repositories-settings-canvas.tsx`)
is the only UI for creating/editing repositories.
`workflow-steps/shared/git-repository-select-dialog.tsx` (`GitRepositorySelectDialog`) is
the only picker workflow steps use. `workflow-steps/shared/git-source-config-panel.tsx` (`GitSourceConfigPanel`) is the
repository picker plus the `allow_stale_repository` switch (`showAllowStaleToggle`) for a read step, and, for a step that may read without a pull,
the `refresh_repository` switch (`showRefreshToggle`; the stale switch then shows only while refresh is on and is cleared when it goes off); the step's config
builder must keep both keys, or the next edit in the panel drops them.

### Git Repository DO / DON'T
- ✅ Add a `GitRepository` row for any new git-backed feature; reuse an existing `GitCategory` or extend the enum
- ✅ Reuse `GitService` / `GitRepositoryService` / `git_repository_loader`
- ✅ Hold `repo_lock.py`'s per-repository lock across any sequence of mutating `GitService` calls
- ✅ Reference credentials by name via `credential_name` on the `GitRepository` row
- ❌ Add a `sources.<type>.*`-style Settings KV entry for git configuration
- ❌ Store a git source as a bare string id/URL in workflow step config — always `git_repository_id: int`
- ❌ Write a second "resolve git config" helper — extend `git_repository_loader.py` instead
- ❌ Copy `_resolve_git_root` / `_resolve_filesystem_root` into a file-reading step — use `file_source_root.py`
- ✅ File history has one implementation: `services/git/file_browser_service.repo_file_history(repo, path)` (the workflow version history adapts it in `workflow_git_service.get_history`); do not write a second one
- ❌ Test `".git" in path` as a substring to skip the git directory (it also drops `.github`, `foo.git`); prune the directory named `.git`, or use `services/git/paths.py`

---

## Source Configuration Services and Routers

ISE, Catalyst Center, pyATS and Mattermost share `services/settings/source_config_base.py`
(`CredentialedHttpSourceService`: create/update/resolve, credential-type and transport checks);
Batfish uses `SourceConfigStore` from the same module. A concrete service only declares
`source_type`, `display_name`, `description_label`, its error classes, `validation_error`,
`default_verify_ssl`/`requires_username` and `_build_credentials`. The five `/sources/<type>`
CRUD routers come from `routers/source_crud_factory.py::build_source_crud_router`; each
`crud.py` keeps only its factory call plus its own `test-connection` route. To add a source,
declare a subclass and one factory call — do not copy the CRUD ladder.

TTP sources (`services/ttp/source_config_service.py`, router `routers/sources/ttp/`) are a further subclass.
**Never install or import `ttp` in the backend**: a TTP template is code and runs only in `ttp-shim`
(`doc/TTP_INTEGRATION.md`). Both kinds of parser template come from the one `templates` repository, opened with
`services/parsing/templates_repository.py::templates_checkout`.

Agent sources (`services/agents/source_config_service.py`, router `routers/sources/agent/`) also use
`SourceConfigStore` and the same CRUD factory, but have no URL-and-credential pair of their own: a transport,
an `agent_id` and a global `shared_secret` credential (`doc/AGENT_INTEGRATION.md`).

---

## Cross-cutting backend patterns

- **Per-user rate limits:** add `Depends(rate_limited("<bucket>", attempts=N, window_seconds=S))`
  (`core/rate_limit.py`) to any endpoint that opens SSH sessions, clones, renders or calls an external
  API. A bucket name is one budget.
- **Repository updates are whitelisted:** `repositories/updates.py::apply_updates` with a module-level
  `frozenset` of updatable fields (or `updatable_fields` on a `BaseRepository` subclass). Never
  `setattr` from `**kwargs`.
- **Request models forbid unknown fields** (`ConfigDict(extra="forbid")`); a ratchet test
  (`test_request_models_forbid_extra.py`) lists the legacy exceptions — never add to it.
- **Secrets in free text:** code that decrypts a secret must go through `unwrap_secret` or
  `CredentialsService.get_decrypted_*` / `get_ssh_key_path`, so it is registered for run-scoped
  redaction (`services/workflow_context/secret_fields.py`). Never log or return git URLs raw — use
  `services/git/scrub.py::scrub_url_credentials`.
- **Reading Nautobot for the AI assistant:** use the shared library `libs/nautobot_read` (queries, vocabularies,
  paging, validation), wrapped in `services/ai_assistant/tools/nautobot_tools.py`; do not write a second set of
  GraphQL queries or name resolvers for it. A new read is a function in `queries/`, a `Tool` there with its data
  class (`DataClass`, fail closed) and a test that the gate sends nothing. The library imports neither `mcp` nor
  `backend`. Deliberate exception: the inventory surface (`inventory_reader.py`), the device resolver
  (`device_access.py`) and the config-backup path template (`config_backup.py`) read through
  `NautobotSourceService`, the service the inventory page and the workflow steps use, so a device count or
  attribute bag matches what the builder shows (`AI_ASSISTANT.md` §15).
- **Swallowed exceptions:** `except …: pass` is a lint error (S110/S112); log at debug or add a
  `# noqa` with the reason.
- **Sending data to an external process** (the `route-to-agent` step): never send secrets. Apply the
  `SECRET_BAG_PATHS` / `SECRET_BAG_SUBTREES` / `is_secret_key_name` rules to paths and values, refuse a parent
  that would carry a secret along, and keep the destination out of the device. `doc/WORKFLOW-STEPS.md`
  "Calling an agent".
- **Failure records:** a step that fails a device or the whole step records *why* as a
  `models.failure.FailureInfo` (closed vocabulary, no free text) next to the readable message **where a failure code applies** (a pure config error has none; `test_device_error_failure_ratchet.py` and `test_failure_record_wrapper_ratchet.py` pin the sites that do not record one yet, so a new `DeviceError`, wrapper call or `Fail(code, message)` without `failure=` fails the test; the shared records are in `workflow_steps/common/failure_records.py`):
  `DeviceError(failure=...)`, `StepOutcome(failure=...)`, or raise with the client error in the cause
  chain. Classifiers live next to the client (`.failure` on the exception, `http_status`/`code` set at
  the raise site); never copy message text into the record. See `doc/ai_integration/AI_ASSISTANT.md` §19.
- **Exception text in a stored message:** `device_error_from_exception(exc, ..., keep_text=...)` keeps the text of a
  `ValueError` / `FileNotFoundError` and of the classes in `keep_text` (`partial_outcomes.NAUTOBOT_TEXT`: the Nautobot
  client sanitises its messages), and reduces anything else to the class name plus a `FailureInfo`; never write
  `message=str(exc)` for an arbitrary exception. `doc/WORKFLOW-STEPS.md` "Which exception text a failed device stores".
- **Domain errors before the catch-all:** a route that wraps its body in `except Exception` →
  `raise_internal_server_error(...)` puts `except DomainError: raise` in front of it, so a
  `core.domain_exceptions` error (400/403/404/409, for example `InvalidFilterInputError`, `ConflictError`)
  reaches the client with its message. Only `DomainError` subclasses do: an arbitrary `ValueError`
  from a deeper layer is still a sanitized 5xx and never reaches the client.
- **Router error mapping:** ISE routes use the `@ise_errors("<action>")` decorator
  (`routers/sources/ise/errors.py`) instead of repeating the except ladder.

## Backend INCORRECT Practices

- ❌ Creating SQLite databases for production (unit test in-memory SQLite is OK when not using PG-only features)
- ❌ Calling `sqlalchemy.text()` from routers, services, or Hatchet workers
- ❌ Composing runtime values into SQL via f-strings or string concatenation
- ❌ Bypassing repository layer for local database access
- ❌ Business logic in routers
- ❌ Creating monolithic God Object services
- ❌ Mixing validation/transformation logic with API calls
- ❌ Using f-strings in logging calls
- ❌ Embedding raw exception text (`str(e)`, `{exc}`, etc.) in `HTTPException(detail=…)` for 5xx responses — use `core.safe_http_errors.raise_internal_server_error`
- ❌ Putting `str(exc)` into a 4xx `HTTPException(detail=…)` when the handler catches a built-in exception (`ValueError`, `OSError`, …): pydantic's `ValidationError` is a `ValueError` and OS errors carry server paths. Use `core.safe_http_errors.client_error_message(exc)` (enforced by `scripts/check_http_4xx_leaks.py`); the project's own exception types may keep `str(exc)`
- ❌ Creating a second git-configuration storage path (Settings KV, ad-hoc string ids) instead of a `GitRepository` row
