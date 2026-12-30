# Development Reference

## Environment Variables

**Backend** (`.env`). `ENV` defaults to `production`; local development sets `ENV=development`
(see `backend/.env.example`), and `backend/.env` is only read when it does:
```bash
SECRET_KEY=change-in-production  # JWT signing
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
DATABASE_HOST=localhost
DATABASE_PORT=5432
DATABASE_NAME=manus
DATABASE_USERNAME=postgres
DATABASE_PASSWORD=password
INITIAL_USERNAME=admin
INITIAL_PASSWORD=admin
ENABLE_DEV_TOOLS=true  # development-only; omit in production (OIDC test dashboard)
VAULT_ENABLED=false    # optional OpenBao secret storage; see doc/VAULT_INTEGRATION.md
AI_ASSISTANT_ENABLED=false     # operator switch for the AI assistant (off by default)
AI_ALLOWED_PROVIDERS=          # anthropic,gemini,openai_compat (none by default)
AI_DEVICE_COMMANDS_ENABLED=false  # Ask the Net may propose read-only 'show' commands for a device (user confirms each one; needs netmiko:execute); also gates neighbour discovery and feature learn (OSPF/BGP)
DISCOVER_NETWORK_FOLLOW_ENABLED=false  # Discover Network step may log into devices found through CDP (inside the permitted CIDR prefixes of the workflow; offers the workflow SSH credential to them); default true in development only, allowed in production (doc/WORKFLOW-STEPS.md)
AI_DNS_LOOKUP_ENABLED=false  # Ask the Net resolves names / IP addresses through DNS (backend host resolver; get_dns_lookup, AI_TOOL_CHAIN §50)
AI_DNS_ALLOWED_SUFFIXES=     # comma-separated domains a NAME lookup may target (empty = reverse lookups only); stops data leaving in DNS names
WEBHOOK_ALLOWED_TARGETS=     # Send Webhook: comma-separated CIDR blocks / IPs / host names (.corp.example = suffix) a workflow author's URL may reach; empty = anything the outbound URL policy allows (private ranges too); loopback / link-local / metadata always refused (core/outbound_targets.py)
AI_NAUTOBOT_READ_PER_MINUTE=60  # Ask the Net per-user read budgets (calls per window, positive integers; doc/AI_TOOL_CHAIN.md §62):
REPORTS_QUERY_PER_MINUTE=60     #   also the size of the REST report query endpoint (one bucket)
AI_PARSE_PER_MINUTE=12
AI_LEARN_REPLAY_PER_10_MINUTES=4  # two slots per BGP model comparison: at least 2
AI_CATALYST_READ_PER_MINUTE=20
AI_ACI_READ_PER_MINUTE=20
AI_DATASET_QUERY_PER_MINUTE=30
AI_ALLOWED_DATA=               # inventory,addresses,custom_fields,config_context,content,report (none by default)
AI_ADDRESS_MASKING=tokens      # tokens | map | auto: how IP addresses are hidden in text sent to a model while the addresses switch is off (core/address_masking.py, AI_ASSISTANT.md §21)
AI_ADDRESS_MAP_FILE=           # YAML "real_prefix: fake_prefix" lines for map / auto (relative = from DATA_DIRECTORY); lists real prefixes, keep it out of git
WORKFLOW_AI_USER=             # username whose AI settings the contact-the-ai workflow step uses in background runs (unset, unknown or inactive user = the step fails); use a dedicated service user, doc/WORKFLOW-STEPS.md
MANUS_PROCESS_ROLE=web         # web | worker: a worker needs no INITIAL_PASSWORD / OpenBao management role
SESSION_MAX_AGE_HOURS=12        # absolute session lifetime (see doc/claude/auth.md)
REFRESH_TOKEN_MAX_AGE_HOURS=12   # defaults to SESSION_MAX_AGE_HOURS; must not exceed it
MAX_REQUEST_BODY_BYTES=26214400  # 413 above this declared Content-Length; 0 disables
RUN_RETENTION_ENABLED=true        # default on: purge finished runs (and their artifacts) older than RUN_RETENTION_DAYS=90
GIT_REPO_LOCK_REQUIRED=true      # default outside development: a git step without its Redis lock fails (retryable) instead of running unlocked
RATE_LIMIT_FAIL_CLOSED=false     # Redis down: false = in-process login/refresh limits, true = refuse (see auth.md)
RUN_REAPER_CRON_SCHEDULE=*/10 * * * *  # reaper that finalises runs stuck active after a lost worker
RUN_REAPER_GRACE_MINUTES=15      # a run must be active this long before the reaper looks at it
MANUS_ENV_FILE=                  # read this file instead of backend/.env in a development run (tests use /dev/null)
MANUS_STRICT_CONTEXT=1           # CI: a step output that breaks the fan-out context rules fails the run instead of being merged
AI_CONVERSATION_RETENTION_DAYS=90  # purge saved AI assistant chats not updated for N days; 0 keeps them
REPORT_DATA_RETENTION_DAYS=365  # purge report_data_records older than N days (newest collection per device/dataset kept); 0 keeps all
CLIENT_DATA_KEEP_SESSIONS=5     # collect-client-data: each device keeps its newest N collections (min 1)
CLIENT_DATA_RETENTION_DAYS=90   # purge client data older than N days (each device's newest collection kept); 0 keeps all
CLIENT_DATA_UPLINK_MAC_THRESHOLD=10  # a switch port that learned more distinct MACs than this is flagged as an uplink (min 1)
CLIENT_DATA_MAX_ROWS_PER_TABLE=200000  # collect-client-data: a device table (ARP or MAC) above this many rows fails that device, nothing stored (min 1)
STEP_OUTPUT_VALUE_MAX_BYTES=65536   # a persisted step-output value above this becomes a "too large" marker (live context unaffected)
STEP_OUTPUT_MAX_BYTES=8388608       # total persisted size per step result; the largest values are replaced until it fits
DATABASE_POOL_SIZE=10               # SQLAlchemy pool; default 10 (web) / 20 (MANUS_PROCESS_ROLE=worker)
DATABASE_MAX_OVERFLOW=10            # default 10 (web) / 20 (worker)
DATABASE_POOL_TIMEOUT=30            # seconds to wait for a connection
# Sizing: worker connections ~ Hatchet worker slots x steps that hold a session at once
# (live-event writers, step runner) plus fan-out children; raise the pool before the slots.
```

**Frontend** (`.env.local`):
```bash
BACKEND_URL=http://localhost:8000  # Used by Next.js proxy
PORT=3000
ENABLE_DEV_TOOLS=true  # development-only; omit in production
```

## Development Workflow

```bash
# IMPORTANT: Always use the project virtual environment.
# The venv is at /.venv/ (project root, not backend/), using Python 3.14.
source ../.venv/bin/activate  # run once to activate

# Terminal 1 - Backend
cd backend && python start.py

# Terminal 2 - Hatchet worker (auto-restarts on .py changes)
cd backend && python scripts/run_worker_dev.py

# Terminal 3 - Frontend
cd frontend && npm run dev

# Default credentials: admin/admin
# Frontend: http://localhost:3000 (PORT in frontend/.env.local overrides it)
# Backend:  http://localhost:8000 (BACKEND_PORT in backend/.env overrides it)

# Shared Nautobot query library (once, and after a pull that changes it); the backend imports it.
# Run from backend/ like everything else in this block (the venv is already active):
pip install -e ../libs/nautobot_read --config-settings editable_mode=compat
# its own checks, also from backend/ (CI runs them on Python 3.12, the project venv is 3.14):
# (no `-e .` here: it would replace the compat install above, which Pyright needs)
(cd ../libs/nautobot_read && pip install -r requirements-dev.txt &&
  ruff check . && python -m pytest -q --cov=nautobot_read --cov-fail-under=100)

# Python linting (Ruff — run before larger backend changes)
# From backend/: scope to touched files only, never bare repo-wide `ruff format .`
ruff check .          # check
ruff check . --fix    # auto-fix where safe

# Dev test deps (once):
pip install -r requirements-dev.txt  # ruff, pip-audit, pyright

# Tests
python -m pytest
# or: python -m unittest discover -s tests

# Workflow-step tests share builders and typed fakes (tests/unit/_step_helpers.py: make_run /
# make_pool reject attributes the real object lacks, strict_xfail marks a test that documents a
# known defect and must carry its finding id; tests/unit/test_strict_xfail_hygiene.py enforces it).
# A test that patches a common/ helper or the step's own private function is re-pointed when that
# helper is refactored: replace the patch by a fake with the real contract in _step_helpers.py
# (FakeNautobotGraphQL runs the real device resolver; test_nautobot_writers_real_resolver.py).
# Every run records branches (branch = true in pyproject.toml, so the 81 % gate counts statements
# and branches together). After the full run, the branch ratchet of the steps (guard 11: fails below
# BRANCH_FLOOR, and one point or more above it, then raise the floor):
python scripts/check_branch_coverage.py
# Per-file branch report of the steps:
python -m pytest --cov=workflow_steps --cov-report=term-missing:skip-covered --cov-fail-under=0 -q

# CI checks (run locally before pushing):
pip-audit -r requirements.txt -r requirements-dev.txt --ignore-vuln PYSEC-2026-2858
pyright

# Integration tests (opt-in; real Nautobot / Gitea / Postgres / Cisco device)
# NOT part of default run or coverage ratchet — needs backend/.env.test (gitignored)
# See backend/tests/integration/README.md
python scripts/init_test_db.py                                  # once
python -m pytest tests/integration -m "not mutations" --no-cov
python -m pytest tests/integration -m mutations --no-cov --run-mutations

# CI (.github/workflows/backend-ci.yml) runs ruff, pyright (advisory), pip-audit, the guards and
# pytest with the coverage ratchet, then scripts/check_branch_coverage.py; run the same locally
# before pushing. Structure ratchets of the steps live in tests/unit (two-sided: no new violation,
# no stale legacy entry; no private outcome helper at all, W1-01): DeviceError/wrapper failure records,
# object_session, import boundaries, strict-xfail hygiene, sealed envelopes only via seal_secret,
# exception text in a stored message only from a narrowed class (test_exception_text_sites_ratchet.py),
# functions over 50 lines (test_step_function_length_ratchet.py; the same for services/ai_assistant: test_ai_function_length_ratchet.py, with an 800-line module cap), common/ symbols without a
# production user, and registry / dispatch table / packages / frontend loaders in step.
# Other workflows: docker-ci.yml (docker/check-compose.sh, docker/check-image.sh: run them locally
# after a change under docker/), audit.yml (weekly pip-audit and npm audit), secret-scan.yml
# (gitleaks with .gitleaks.toml: gitleaks detect --source . --no-git --redact -v).

# Agents (agent/<name>/ is standalone, one directory per agent: example-agent, get-ip-addresses, ping-range, reachable-ip-inventory; Python 3.12 deps; each has its own ruff.toml, the CI matrix is .github/workflows/agent-ci.yml)
cd agent/<name> && pip install -r requirements-dev.txt && ruff check . && python -m pytest
# agent/<name>/manus_agent/envelope.py is a generated copy of backend/services/agents/envelope.py:
# change the backend file, regenerate the copy, never run ruff --fix on it (test_agent_envelope_sync.py)

# TTP shim (ttp-shim/ is standalone, Python 3.12, its own venv; CI: .github/workflows/ttp-shim-ci.yml). Read
# doc/TTP_INTEGRATION.md first. Run the tests as a non-root user: root is exempt from the process limit.
(cd ../ttp-shim && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q)

# Nautobot MCP server (mcp/nautobot/ is standalone, Python 3.12, its own venv; the CI is .github/workflows/mcp-ci.yml:
# the library job, the server tests, the image smoke test and pip-audit). Read mcp/nautobot/doc/DESIGN.md first.
cd mcp/nautobot && pip install -r requirements-dev.txt && ruff check . && python -m pytest -q --cov=nautobot_mcp --cov-fail-under=100
# ./check-image.sh builds the image (named build context for libs/nautobot_read) and smoke-tests it; needs Docker

# Regression guards (run from backend/):
python scripts/check_asyncio_run.py
python scripts/check_http_500_leaks.py
python scripts/check_http_4xx_leaks.py   # no 4xx detail=str(exc) for a built-in exception
python scripts/check_router_repositories.py
python scripts/check_text_sql.py
python scripts/check_flag_parsing.py   # step flags only via workflow_steps/common/step_flags.py
python scripts/check_dead_symbols.py   # no dead symbol in services/ai_assistant (vulture; reviewed list inside)
```

## Operator scripts

- `python scripts/link_oidc_identity.py <username> <provider_id> <subject>` — bind an existing local
  user to an IdP identity (the only way; OIDC login never matches by username). Ends the user's sessions.
- `python scripts/check_playbooks.py [--dir PATH]` — validate the Ask the Net playbooks (built-in and
  `${DATA_DIRECTORY}/ai/playbooks`) before relying on an edit; `knowledge/README.md` has the format.
- `python scripts/purge_retention.py`, `python scripts/repair_database.py` — see their docstrings.

## Common Tasks

### Adding New Backend Endpoint
1. Define SQLAlchemy model in `/backend/core/models/{domain}.py` and export from `__init__.py`
2. Create Pydantic models in `/backend/models/{domain}.py`
3. Create repository in `/backend/repositories/{domain}_repository.py`
4. Create service in `/backend/services/{domain}/{domain}_service.py`
5. Create router in `/backend/routers/{domain}.py` (flat) or `/backend/routers/{domain}/`
   (package for complex domains), with auth dependencies
6. Register router in `/backend/main.py`

### Adding New Frontend Page
1. Create route stub in `/app/(dashboard)/{path}/page.tsx` (no logic, no `'use client'`)
2. Create feature page component in `/components/features/{domain}/`
3. Add query keys to `/lib/query-keys.ts`
4. Create TanStack Query hooks in `/hooks/queries/use-{domain}-query.ts`
5. Add the sidebar link to its group (Workspace or Tools) in `/components/layout/sidebar-navigation.ts`
6. Use query hooks in components (NOT manual `useState + useEffect`)

Dashboard cards (the `/dashboard` grid, its Add card panel, the `/dashboard/*` endpoints): read
`doc/DASHBOARD.md` first; it has the card checklist.

Dashboard routes share `DashboardShell` with `AppSidebar`. Settings sections use
`/settings/[section]`. Workflow runs live at `/workflows/runs`. Timed runs live at
`/schedules`, for workflows and for reports (see `doc/SCHEDULES.md`). Staged changes live at `/change-requests`
(see `doc/CICD_PIPELINE.md`).

Agents (Route to Agent step, `sources.agent.*` sources, `/agent`, Redis ACL users): read
`doc/AGENT_INTEGRATION.md` first. `docker/redis/start.sh` generates the Redis ACL file at every start; loading
an ACL file resets the `default` user to `nopass`, so never replace it with a bare `--aclfile`.

AI collaboration: a seeded `ai-assistant` RBAC principal plus a per-workflow
`WorkflowAiSession` consent flag gate `backend/scripts/ai_workflow_apply.py`.
Read `doc/ai_collaboration/PROCESS.md` first.

In-app AI assistant (chat panels in the template editor, the workflow builder, the runs page and the
inventory page; per-user provider and key; proposals applied as unsaved state; device and run data
sent only with the user's opt-in): `backend/services/ai_assistant/`,
`backend/routers/ai_assistant/` (package: `chat`, `settings_routes`, `results`, `exec_routes`; shared
`deps`), `frontend/src/components/features/ai-assistant/`. Read
`doc/ai_integration/AI_ASSISTANT.md` first. Tools there must be pure reads or proposals - never
persist or execute.

Ask the Net (`/ask-the-net`, surface `general`: free questions about the network, answered from a Batfish
snapshot with read-only tools, plus device configs from the git backup (§30) and user-confirmed read-only
device commands (§29) and neighbour discovery (§45); frontend `components/features/ask-the-net/`): read
`doc/ai_toolchain/REFERENCE.md` first (rules for a tool, surfaces, gates, budgets and the generated catalogue of every tool; after adding a tool run `backend/scripts/gen_ai_tool_catalogue.py`); for a feature read its newest section, found by number in the index `doc/AI_TOOL_CHAIN.md` (§29 device commands, §30 config backups, §45 neighbours; the design log is `doc/ai_toolchain/LOG.md`), and `doc/OPEN_AI_TODOS.md` for what is open. A new assistant surface touches
`models/ai_assistant.py`, `models/ai_conversations.py`, `routers/ai_assistant/chat.py`, `services/ai_assistant/surfaces.py`
and the frontend `AssistantContext` types. Tool results above 20 rows are stored in Redis behind a handle
(`services/ai_assistant/results/`).

### Adding New Permission
1. UI: `/settings/users` → Permissions tab lists the catalog; create from Roles tab's
   "Manage permissions" dialog (or `POST /api/rbac/permissions`), then grant to a role
2. Code: Use `require_permission("resource", "action")` in routers
3. A permission a **workflow step** needs goes in `DEFAULT_PERMISSIONS` (`services/auth/rbac_seed.py`)
   and in the step's `required_permissions`; put it on `PROTECTED_STEP_PERMISSIONS`
   (`services/auth/rbac_service.py`) if it moves secrets, pushes configuration to devices or sends
   data out of the host (`doc/claude/auth.md` "Step permissions")

### Adding a New Workflow Step

> **Read BOTH documents before implementing or changing any step:**
> - `doc/WORKFLOW-STEPS.md` — full spec: contracts, registry, execution path, fan-out
>   behaviour, branch-level concurrency
> - `doc/WORKFLOW-STEPS-STYLE_GUIDE.md` — frontend styling: shared canvas node,
>   `ConfigPanel` rules, fan-out config block

Each workflow step is a self-contained Python package under
`backend/workflow_steps/{step_id}/`. Execution path:
`StepRunner → STEP_REGISTRY → workflow_steps/{step}/executor.py`

**Backend (5 files/entries):**
1. `backend/workflow_steps/{step_id}/__init__.py` — empty
2. `backend/workflow_steps/{step_id}/executor.py` — business logic:
   ```python
   async def execute(*, config: dict, context: WorkflowContext, run: WorkflowRun,
                     artifact_service, node_id, device_sessions) -> list[StepOutcome]: ...
   ```
   `device_sessions` is a run-segment-scoped `DeviceSessionPool`; non-SSH steps accept it
   but never use it (import `DeviceSessionPool` under `TYPE_CHECKING`).
3. `backend/workflow_steps/{step_id}/config.py` — `def get_config() -> dict` (if step has config)
4. `backend/services/execution/step_registry.py` — add one import + one dict entry
5. `backend/workflow_steps/registry.yaml` — add registry entry, **including `required_permissions`**
   (`[]` if the step touches nothing outside the run) and, if the need depends on configuration,
   `conditional_permissions`: `doc/WORKFLOW-STEPS.md` "Step permissions"

**Frontend (2–3 files):**
6. `frontend/src/components/features/workflow-steps/{step-id}/index.tsx` — `ConfigPanel` only
7. `frontend/src/lib/plugin-ui-registry.ts` — add entry to `PLUGIN_UI_REGISTRY`
8. (Optional) `workflow-node.tsx` — one `nodeIconsByKind` entry if the default icon is wrong

**Rules:**
- ✅ Shared code first: before writing a helper in a step package, check "Shared building blocks" in
  `doc/WORKFLOW-STEPS.md` (a task → `common/` module table, kept complete by guard 13); logic a second
  step needs moves to `common/` instead of being copied. The "Structure guards" table there lists guards 1-13
- ❌ No business logic in `step_registry.py` — dispatch table only
- ❌ No custom canvas render branch per step in `workflow-node.tsx`
- ❌ External code must never import `workflow_steps` packages directly
- ✅ Raise `ValueError` for config/input errors, `RuntimeError` for execution failures
- ✅ Parse and validate the config **before** the `if not context.devices` check (an empty branch is a no-op `success`,
  a router answers every handle it declares): `tests/unit/test_empty_branch_validates_config.py`
- ✅ Every failure that names a code records its cause (`failure=`, see `workflow_steps/common/failure_records.py`);
  never store `str(exc)` of an arbitrary exception (`device_error_from_exception`, `doc/WORKFLOW-STEPS.md`)
- ✅ If the step needs git: store `git_repository_id: int` in config, resolve via
  `workflow_steps.common.git_repository_loader.load_git_repository`
- ✅ If the step reads a file from the export directory or a git repository: take the root from
  `workflow_steps.common.file_source_root.resolve_source_root`; offer `allow_stale_repository` (parsed with
  `parse_bool_flag`) and in the panel render `GitSourceConfigPanel` with `showAllowStaleToggle`
- ✅ If the step writes to `device.parsed`: use
  `services.workflow_context.node_result.set_node_result(device.parsed, node_id, key, value)`
  — never a flat `f"{node_id}.{key}"` string key (dots are nesting separators in
  `resolve_device_attribute`/`resolve_device_value`)

## Security Checklist
- ✅ Change `SECRET_KEY` and default admin password before production
- ✅ All backend endpoints use JWT auth
- ✅ Frontend always uses `/api/proxy/*` (never direct backend)
- ✅ Validate inputs with Pydantic models
- ✅ Check permissions with `require_permission()`
- ✅ Use HTTPS in production
- ✅ Never commit `.env` files
- ✅ **5xx errors:** Never put raw exception text in `HTTPException(detail=…)`. Use
  `core.safe_http_errors.raise_internal_server_error` so clients only see
  `{message, error_id}`; correlate via logs.

## Key Patterns Summary

**Backend:**
- Repository pattern for local PostgreSQL access
- Resolver + Manager pattern for external APIs (Nautobot, CheckMK)
- Service layer for business logic; thin routers delegate to services
- Dependency injection for auth/permissions
- SQLAlchemy ORM/Core for runtime data access

**Frontend:**
- Feature-based organization (`components/features/{domain}/`)
- Server Components by default; `'use client'` only when necessary
- API calls via `/api/proxy/*` only
- TanStack Query for server state; Zustand for client-only state
- Shadcn UI for all components; react-hook-form + zod for forms

**Database:**
- Single PostgreSQL database
- Use the full migration framework (`doc/MIGRATION_SYSTEM.md`)
- Models split by domain in `/backend/core/models/`

**Authentication:**
- JWT tokens in HTTP-only cookies
- Permission format: `resource:action`
- Backend: `Depends(require_permission("resource", "action"))`
- Frontend: `hasPermission(user, "resource", "action")` from `lib/permissions.ts`

## Python Conventions

For Hatchet workflows and workers: add inline documentation comments when modifying
queue configurations, workflow decorators, or worker settings.

## Task Completion

When removing features or debugging issues, always complete the full cycle:
1. Remove all related code
2. Update configuration files
3. Clean up imports/dependencies
4. Verify no references remain with grep
