# Auxilium Manus - Technical Reference

## Overview
Auxilium Manus means "helping hand". The application is a NetDevOps workflow builder that
lets users select network devices from an inventory, design simple or complex workflows in
a visual canvas, and execute those workflows either manually or in the background.

Workflows consist of ordered and dependency-aware steps. The output of one step can become
the input of another step. Runtime data must distinguish between metadata (status,
timestamps, device identifiers, execution context) and content data (command output,
configuration backups, generated artifacts).

## Tech Stack

**Frontend:** Next.js 16.4 (App Router), React 19, React Flow, TypeScript 6,
Tailwind CSS 4, Shadcn UI, TanStack Query v5, Zustand, React Hook Form, Zod, Lucide Icons

**Backend:** FastAPI, Python 3.14, PostgreSQL, SQLAlchemy, Redis, JWT auth, Hatchet,
Netmiko, GitPython

**Integrations:** Nautobot API, Cisco Catalyst Center (REST Intent API) — read
`doc/CISCO_CATALYST_INTEGRATION.md` before changing it or adding Catalyst Center features/steps (the Ask the Net Catalyst Center tools: `doc/AI_TOOL_CHAIN.md` §42, §57-§60 and the live client lookup §64);
external **agents** (Route to Agent step, `/agent` reference agent) — read `doc/AGENT_INTEGRATION.md`
before changing `backend/services/agents/`, `route_to_agent`, `get_from_agent`, `agent/` (every agent below it) or `docker/redis/`;
the **Nautobot MCP server** (`mcp/nautobot/`) and the Nautobot reads of Ask the Net share `libs/nautobot_read/` — read
`mcp/nautobot/doc/DESIGN.md` (MCP server) and `doc/AI_TOOL_CHAIN.md` §31 (Ask the Net tools) before changing either;
**Cisco ACI** (APIC source and six steps: devices, details, policy, endpoints, subnet comparison, config backup) — read
`doc/CISCO_ACI_INTEGRATION.md` (design, status, what is not yet verified live) before changing
`backend/services/aci/` or any `*aci*` step; the Ask the Net tools (14 tools built): §47 of `doc/AI_TOOL_CHAIN.md`;
**feature learn** (Ask the Net `propose_feature_learn`, `compare_bgp_learns`, the shim's `POST /v1/learn-replay`, playbooks `learn-ospf-of-a-device` and `learn-bgp-of-a-device`) — read `doc/AI_TOOL_CHAIN.md` §49 before changing `services/ai_assistant/learn/` or `pyats-shim/app/replay*.py`;
**Contact the AI** (`contact-the-ai` step: a workflow prompt sent to the AI as the `WORKFLOW_AI_USER` service user, answer stored in `output_attribute`) — read
`doc/WORKFLOW-STEPS.md` "Asking the AI" and `doc/ai_integration/AI_ASSISTANT.md` §21 before changing `workflow_steps/contact_the_ai/` or its sharing rules;
**Send Webhook** (`send-webhook` step: author-chosen URL, method, auth, headers, body; `WEBHOOK_ALLOWED_TARGETS`, `core/outbound_targets.py`, `core/pinned_http.py`) — read `doc/WORKFLOW-STEPS.md` "Sending a webhook" and the Send Webhook paragraph of `doc/claude/auth.md` before changing it or the URL policy it uses;
**network discovery** (the `discover-network` step, `DeviceSessionPool.close_host`, the Ask the Net playbook `walk-the-network` and `include=['discovery']`) — read
`doc/WORKFLOW-STEPS.md` "Discovering the network" and `doc/AI_TOOL_CHAIN.md` §52 before changing it;
**client data** (the `collect-client-data` step and its Catalyst Center twin `get-catalyst-center-client-data`, tables `client_*`, `GET /client-data`, the Ask the Net tools `find_client` & co, permission `client_data:read`) — read `doc/CLIENT_DATA.md` and §48 of `doc/AI_TOOL_CHAIN.md` before changing it;
**reports from Ask the Net** (the `nautobot` report source, `propose_report` and its signed confirm token, ad-hoc snapshots, CSV export, the Reports-page assistant following the source picker) —
read §53 of `doc/AI_TOOL_CHAIN.md` and `doc/REPORTS.md` before changing `services/reports/sources/`, `services/reports/csv_export.py`, `services/ai_assistant/tools/report_*`, `report_run_*` or `report_reader.py`;
**TTP parsing** (parser `ttp`, the `ttp-shim` container, `sources.ttp`) — read `doc/TTP_INTEGRATION.md` first: **a TTP template is code; never install or run TTP inside the application**;
**custom TextFSM templates** (git category `templates`, `services/parsing/textfsm_templates.py`) — read `doc/WORKFLOW-STEPS.md` "Custom TextFSM templates" before changing how CLI output is parsed;
**Git Files page** (`/git-files`: browse, view, edit (commit + push), download, history and compare of the files of a `GitRepository`; `routers/git/browser.py`, `services/git/file_browser_service.py`, `file_save_service.py`, permission `git.files:write`) — read `doc/GIT_FILES.md` before changing it;
**Config Map page** (`/config-map`: a device's backed-up config as a collapsible mind map with SVG export; `routers/config_map.py`, `services/config_map/`) — read `doc/CONFIG_MAP.md` before changing it (secrets are removed by the shared `Redactor`; no config line may be dropped);
**Topology Map page** (`/topology-map`: chosen devices and their connections as a React Flow map, from Nautobot cables or live CDP/LLDP; `routers/topology_map.py`, `services/topology_map/`, `services/topology/` and `services/neighbors/` shared with Ask the Net; saved maps: `routers/topology_maps.py`, table `topology_maps`,
permission `topology_maps:*`, rules shared with workflows in `services/saved_items.py`; **Auto layout** templates, device function rules (`routers/topology_map_functions.py`, settings row `topology_map.device_functions`) and free labels / lines / frames) — read `doc/TOPOLOGY_MAP.md` before changing it;
**step permissions** (`required_permissions` / `conditional_permissions` of every step in `workflow_steps/registry.yaml`, `services/auth/step_permission_service.py`, the four enforcement points: save, run start / schedule fire, before each step; the webhook deploy runs as the user who staged the change request) — read `doc/claude/auth.md` "Step permissions" before adding or changing a step or a permission;
**file comparison from Ask the Net** (`compare_file_with_nautobot`, the shared CSV core `services/csv_lookup/` that the `enrich-attributes` step also uses, `services/git/safe_read.py`, the `compare_result` card) — read §61 of `doc/AI_TOOL_CHAIN.md` before changing it (the model must never read a value of the comparison)

## Architecture

### Core Principles
- **Complete separation**: Frontend (port 3000) ↔ Backend (port 8000)
- **API proxy pattern**: Frontend → Next.js `/api/proxy/*` → Backend (NEVER direct backend calls)
- **PostgreSQL single database** (43 tables, 5 of them RBAC), defined in `/backend/core/models/`; the list lives in `doc/claude/database.md`, not here
- **Layered backend**: Model → Repository → Service → Router
- **Feature-based organization**: Group by domain, not by technical role
- **Server Components default**: Use `'use client'` only when necessary

### Workflow Builder Product Direction
- **Primary UI**: Top menu bar and a large React Flow canvas where users design workflows
- **Device-first flow**: Users select inventory devices, then compose workflow steps for those devices
- **Visual workflow model**: React Flow for canvas state, node rendering, edges, connection validation
- **Executable workflow model**: Backend-owned JSON workflow definition separate from React Flow UI state
- **Run model**: Persist every workflow run separately (status, logs, step results, metadata, content data)
- **Background execution**: Hatchet for long-running orchestration, retries, step state; Redis for caching
- **Network execution**: Netmiko for SSH/CLI operations; Nornir/NAPALM/scrapli only when justified

### Workflow Domain Model

Keep these concepts separate in both frontend and backend code:

- **Canvas model**: React Flow nodes, edges, positions, viewport, selection state
- **Workflow definition**: Persisted business definition with steps, dependencies, input/output mappings
- **Workflow run**: One concrete execution with status, trigger source, user context, timestamps, logs
- **Step result**: Result of one step, split into metadata and content data
- **Artifact**: Durable content produced by a run (device config backups, reports)

### Recommended Libraries

**Frontend:** React Flow, Zustand (editor state), TanStack Query (server data), React Hook Form
+ Zod (forms), Shadcn UI + Tailwind, Recharts (charts), FullCalendar (schedule calendar), Monaco Editor
(advanced templates only), Mermaid (server-sent diagrams in Ask the Net only); the dashboard and its cards: `doc/DASHBOARD.md`

**Backend:** Hatchet (orchestration), PostgreSQL (definitions/runs/artifacts), Redis (cache/locks),
Pydantic (validation), Netmiko (network execution)

## CRITICAL: Architectural Standards

### Backend Layer Pattern
```
1. SQLAlchemy Model    → /backend/core/models/{domain}.py
2. Pydantic Models     → /backend/models/{domain}.py
3. Repository          → /backend/repositories/{domain}_repository.py
4. Service             → /backend/services/{domain}/{domain}_service.py
5. Router              → /backend/routers/{domain}.py
6. Register in main.py → app.include_router({domain}_router)
```

### Frontend Structure
```
/components/features/{domain}/
  ├── components/     # Feature-specific components
  ├── constants/      # Constants (if any)
  ├── hooks/          # Custom hooks (use-{name}.ts)
  ├── dialogs/        # Modal dialogs
  ├── tabs/           # Tab components
  ├── types/          # TypeScript types
  └── utils/          # Utility functions

/app/(dashboard)/{feature}/page.tsx  # Route stubs only
```

### Route File Rule — Stubs Only

`/app/(dashboard)/*/page.tsx` files MUST be pure route stubs:

```tsx
// CORRECT
import { MyFeaturePage } from '@/components/features/domain/my-feature-page'
export default function MyFeatureRoute() {
  return <MyFeaturePage />
}
```
- ❌ No logic, state, or hooks in route files
- ❌ No `'use client'` directive (add it to the feature component)
- ❌ No `components/` or `dialogs/` subdirectories inside route directories
- ✅ `export const metadata: Metadata` and Next.js segment config are allowed

### Naming Conventions
- **Database**: `snake_case` (tables: `job_templates`, columns: `created_at`)
- **Backend**: `snake_case` (files: `user_repository.py`, functions: `create_user()`)
- **Frontend**: `kebab-case` dirs and component files (`bulk-edit/`, `bulk-edit-dialog.tsx`)
- **Models**: `PascalCase` (`JobTemplate`, `UserProfile`)

### Database Requirements
- ✅ SQLAlchemy models in `/backend/core/models/` (one file per domain), all exported from `__init__.py`
- ✅ Indexes, foreign keys, timestamps (`created_at`, `updated_at`)
- ✅ Repository pattern (`BaseRepository` in `/backend/repositories/base.py`)
- ✅ Schema changes: edit the model; `AutoSchemaMigration` creates missing tables, columns (with their foreign keys), and indexes on start: `doc/MIGRATION_SYSTEM.md`
- ✅ `AutoSchemaMigration` (startup schema sync) runs under a `pg_advisory_xact_lock` — safety net only
- ✅ Prefer SQLAlchemy ORM/Core for all runtime data access
- ✅ Repository-layer `sqlalchemy.text()` only where `backend/scripts/check_text_sql.py` allow-lists it (bound parameters, named constants, no value composition)
- ❌ Never call `text()` from routers, services, or Hatchet workers
- ❌ Never compose runtime values into SQL via f-strings or string concatenation
- ❌ Never bypass repository layer

## Key File Locations

**Backend Core:**
- `/backend/core/models/` — SQLAlchemy table definitions (one file per domain)
- `/backend/core/database.py` — DB session, `get_db()` dependency
- `/backend/core/auth.py` — `verify_token`, `get_current_user`, `require_permission`,
  `require_any_permission`, `require_all_permissions`, `require_role`
- `/backend/main.py` — FastAPI app, router registration
- `/backend/core/production_guards.py` — refuses unsafe config outside `ENV=development`
- `/backend/core/safe_urls.py`, `safe_hosts.py` — outbound URL / Netmiko host policy (SSRF)
- `/backend/core/crypto_policy.py`, `secret_policy.py` — KDF floor / credential secret rules;
  `/backend/core/regex_isolated.py` — killable child for caller-supplied regex and Jinja; `core/isolated_process.py`
  (with `jinja_worker.py`) — the same for the author Jinja and replace rules of the workflow steps
- `/backend/services/git/paths.py`, `refs.py` — path containment and branch-name validation
- `/backend/core/client_ip.py` — trusted-proxy client IP resolution
- `/backend/core/rate_limit.py` — `rate_limited(...)` per-user dependency
- `/backend/core/vault.py`, `/backend/services/vault/` — OpenBao client; `/backend/services/secret_manager/` — Secret Manager connections
- `/backend/core/dev_tools.py` — `ENABLE_DEV_TOOLS` gate
- `/libs/nautobot_read/` — shared read-only Nautobot queries (DCIM/IPAM, vocabularies, paging), used by `mcp/nautobot/`, the Ask the Net tools (`services/ai_assistant/tools/nautobot_tools.py`) and a few workflow steps (`get-virtual-chassis`, `discover-network`, `get-device-location`, the contact reads of `assign-nautobot-contact` and `get-nautobot-attributes`); install (from `backend/`): `pip install -e ../libs/nautobot_read --config-settings editable_mode=compat`; `doc/AI_TOOL_CHAIN.md` §31
- `/backend/services/agents/` — app ↔ agent envelope, transports, client; `/agent/<name>/` — standalone agents (`example-agent` = reference agent, `ping-range` = fping range scan (needs `NET_RAW`), `get-ip-addresses`, `reachable-ip-inventory` = Get from Agent inventory of the reachable hosts of Nautobot prefixes with a tag (needs `NET_RAW`), `checkmk-sync` = compare / sync a Nautobot device with CheckMK (Route to Agent), `is_in_checkmk`, and `get_from_checkmk` = filtered CheckMK host list for Get from Agent, code extracted from cockpit-ng), each an independent copy

**Frontend Core:**
- `/frontend/src/lib/auth-store.ts` — Zustand auth state
- `/frontend/src/lib/query-client.ts` — TanStack Query configuration
- `/frontend/src/lib/query-keys.ts` — Query key factory (hierarchical)
- `/frontend/src/hooks/use-api.ts` — API calling hook
- `/frontend/src/hooks/queries/*` — TanStack Query hooks
- `/frontend/src/app/api/proxy/[...path]/route.ts` — Backend proxy
- `/frontend/src/components/ui/*` — Shadcn UI primitives

---

@doc/claude/auth.md
@doc/claude/database.md
@doc/claude/frontend.md
@doc/claude/backend.md
@doc/claude/development.md
