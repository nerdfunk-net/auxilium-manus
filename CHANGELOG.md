# Changelog

All notable changes to Auxilium Manus. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/) once 1.0 is reached. Until then a minor
version may contain breaking changes, which are listed under "Upgrade notes".

The version is defined in `backend/core/version.py` and `frontend/package.json`; a unit test fails
when they differ or when this file has no entry for the current version.

## [0.1.0] - unreleased

First public version: a visual NetDevOps workflow builder (React Flow canvas, Hatchet execution,
Netmiko, Nautobot, Cisco Catalyst Center, ISE, Batfish and pyATS integrations, reports, schedules,
change requests, optional AI assistant, Route to Agent). See `README.md` for the feature overview.

### Upgrade notes

Notes for databases and setups created before this version. A fresh installation needs none of them.

- **Workflow steps now need the permissions of what they do (breaking for custom roles).** Until now any
  user with `workflows:execute` could run every step: SSH to devices, replace a device configuration,
  write to Nautobot, push to git, read or write secrets, send webhooks and mail, whether or not they held
  the permission that guards the same capability elsewhere (`netmiko:execute`, `git.files:write`, ...).
  Each step now declares what it needs and the user the run acts for must hold it: when a workflow is saved
  (for the steps the save adds or changes), when a run starts, when a schedule is created and **at every
  fire**, and just before each step executes. A custom role that runs such workflows fails with a
  *missing_step_permission* finding or a *Permission denied* step until an administrator grants the
  permissions (Settings → Users → Roles → Manage permissions, or `POST /api/rbac/roles/{id}/permissions`).
  The `admin` role gets every new permission at the next start; `viewer` and `ai-assistant` get none.
  17 permissions are new (`nautobot.data:write` / `:delete`, `nautobot.jobs:execute`,
  `sources.ise:reveal_secret`, `sources.catalyst_center:execute`, `sources.pyats:execute`,
  `devices.config:replace`, `client_data:write`, `device_data:read` / `:write`,
  `secret_manager.secrets:read` / `:write`, `webhooks:send`, `mail:send`, `change_requests:create`,
  `export_files:read` / `:write`); the step to permission map is in `doc/plans/ENFORCE_RBAC.md` and
  `doc/claude/auth.md` "Step permissions". Steps that read stored data need the matching permission too:
  `render-jinja-template` and `update-config-context` need `templates:read`, `compare-data` needs
  `export_files:read` or `git.files:read` depending on where its reference is, `set-default-attributes` needs
  `git.files:read` in git mode, and `undefined-and-unused` needs `sources.batfish:query`. A schedule whose creator no
  longer holds what its workflow needs is disabled at its next fire (or when someone clicks "Run now") instead of running.
- **A webhook auto-deploy runs as the user who staged the change request.** It used to run as nobody. That
  user must still be active, hold `workflows:execute` and hold what the deploy workflow's steps need;
  otherwise the change request stays staged with the reason in `deploy_error` and the git host receives
  `403 {"status":"not_deployed"}`. A change request staged by a run without a user can no longer be
  auto-deployed and waits for a person to approve it. A workflow run that is in flight when this is
  installed and has no user fails at its next step.
- **Direct writes to some repositories need the admin role.** In a repository of category `templates`,
  `agent`, `workflow_steps`, `workflows` or `cicd_pipeline` the Git Files editor now needs the `admin` role
  in addition to `git.files:write`, and so do the workflow steps that push to a repository's configured
  branch (`git-push`, `store-artifact` with a git destination, `backup-aci-config`) for the user the run
  acts for. A workflow that does this as a non-admin fails with *git_write_not_permitted* (a schedule
  of such a creator is disabled at its next fire); change the repository's category, run it as an
  administrator, or use `open-change-request` (reviewed branch).

- **Redis ACL file.** `docker/docker-compose.yml` starts `manus-redis` through `docker/redis/start.sh`, which
  writes an ACL file at every start (the `default` user with `MANUS_REDIS_PASSWORD`, plus users from the
  optional, git-ignored `docker/redis/agents.acl`). It replaces `--requirepass`; behaviour for the application
  is unchanged. `docker/redis/agents.acl.example` and `doc/AGENT_INTEGRATION.md` describe the agent users.
- **`workflow_runs.run_mode` column.** Databases created before the debug-mode removal still have
  this column as `NOT NULL` without a default, so every workflow trigger fails with a
  not-null violation. The automatic schema sync never drops columns. Once, after a `pg_dump`:
  `cd backend && python scripts/database/sync.py --migrate --drop-columns --table workflow_runs`
  (preview first with `python scripts/database/sync.py --table workflow_runs`).
- **Shared Nautobot library.** The backend imports `nautobot_read` from `libs/nautobot_read/`. Images and CI install it;
  an existing local venv needs it once: from `backend/`, `pip install -e ../libs/nautobot_read --config-settings
  editable_mode=compat` (without it the backend fails to import `services/ai_assistant`). The MCP server's venv needs
  `pip install -e ../../libs/nautobot_read -e .`.
- **Ports.** The code defaults are now 3000 (frontend) and 8000 (backend). A `backend/.env` without
  `BACKEND_PORT` therefore starts on 8000; set `BACKEND_PORT` (and `BACKEND_URL` in
  `frontend/.env.local`) if you rely on other ports.
- **Hatchet stack.** `docker/hatchet/.env` needs `HATCHET_ADMIN_EMAIL` and `HATCHET_ADMIN_PASSWORD`
  (8-64 characters with an upper-case letter, a lower-case letter and a digit). Existing Hatchet
  volumes keep their current account. The engine's gRPC port is no longer published; use
  `docker-compose.dev.yml` for a backend on the host. Create tokens with
  `docker/hatchet/create-token.sh`.
- **Run retention is on by default.** `RUN_RETENTION_ENABLED` now defaults to `true`: finished runs
  and their artifacts older than `RUN_RETENTION_DAYS` (90) are deleted. Set it to `false` to keep
  everything. Deleting a workflow now also removes the files of its runs.
- **Redis outage.** Login and token-refresh rate limits fall back to in-process counters instead of
  blocking logins. Set `RATE_LIMIT_FAIL_CLOSED=true` to refuse those requests instead.
- **Workers drain for up to 10 minutes** on `docker compose stop` (`stop_grace_period: 10m`).
- **Node.js 26** is the runtime of the image and the CI.
- **Credentials in use cannot be deleted** any more: `DELETE /credentials/{id}` answers `409` with
  the list of workflows, repositories, sources and templates that use it; `?force=true` overrides.
- **Key rotation.** There is no re-encryption tool for `CREDENTIAL_ENCRYPTION_KEY`; see
  `SECURITY.md`, "Rotating `CREDENTIAL_ENCRYPTION_KEY`".
