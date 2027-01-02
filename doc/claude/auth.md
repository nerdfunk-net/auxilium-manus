# Authentication & Authorization

## JWT Token Structure
```python
{
  "sub": "username",
  "user_id": 123,
  "iat": 1234567890,      # mint time (Unix seconds)
  "sid_iat": 1234567890,  # REQUIRED; original login time; carried UNCHANGED through every refresh
  "jti": "…",             # random per-token id (minted, not yet consumed)
  "tv": 0,                # REQUIRED; user.token_version at mint time
  "exp": 1234567890,      # clamped so it never outlives sid_iat + SESSION_MAX_AGE_HOURS
}
```
Permissions are **not** embedded in the JWT. Authorization is evaluated per-request
against the database via `RBACService.has_permission(user_id, resource, action)` — there
is no caching and no JWT permission claim to keep in sync.

**Logout is global.** `POST /auth/logout` bumps `token_version`, so it ends *every* session of that user on every device. The one exception is the browser idle timeout: it calls `/api/auth/logout?scope=local`, which only clears this browser's cookie (all tabs share one activity clock in `localStorage`). That is the deliberate, conservative choice: per-session logout would need a Redis denylist lookup on every request (`jti` is minted so one can be added later).

**Revocation (`token_version`).** `users.token_version` is an int column embedded in every
access token as `tv`. Bumping it invalidates every outstanding token for that user. It is
bumped by: `AuthService.bump_token_version` (`POST /auth/logout`), `AuthService.change_password`
(self-service change — folded into the same write), and `UserService.update_user` /
`set_active` on an admin password change, username change, or deactivation.
`core/auth.py::_load_active_user` rejects (401) a token whose `tv` is missing, not an int
(`bool` excluded) or differs from the row's `token_version`, and one whose `sid_iat` is missing or
not a number (T3: both claims are mandatory, fail closed). `AuthService.refresh_access_token` is
equally strict. Tokens minted before S5 are no longer accepted; the client is sent to login. Tests
that stub `verify_token` must use `tests/unit/_auth_helpers.py::token_payload` (guarded by
`test_no_minimal_token_stubs.py`).

**Absolute session lifetime (`SESSION_MAX_AGE_HOURS`, default 12, floor 1).** `REFRESH_TOKEN_MAX_AGE_HOURS` defaults to the same value and may not exceed it (T4). Measured from
`sid_iat`, which `create_access_token` preserves across refreshes. `_load_active_user` and
`refresh_access_token` both reject a session older than this regardless of per-token `exp`.
A successful `POST /auth/change-password` returns a fresh `SessionResponse` (new token,
`sid_iat = now`); `app/api/auth/change-password/route.ts` re-sets the auth cookie so the
forced-change flow does not bounce the user back to login.

**Login rate limiting (T1).** `POST /auth/login` uses two independent *failure* budgets:
per client IP (20 failures/60s) and per username (100 failures/15min); a success clears only
the username bucket. Client IP comes from `core/client_ip.py::resolve_client_host` —
honoured only when the direct peer is in `TRUSTED_PROXY_IPS` (IPs or CIDRs).
The budgets are counted in Redis; when Redis is unreachable the login, refresh, OIDC-login and webhook
limiters count in-process instead (exact with one web process, per replica with several) and log an error.
`RATE_LIMIT_FAIL_CLOSED=true` refuses those requests instead, which blocks every login and token refresh
until Redis is back (access tokens last one hour); use it only behind several replicas.
See `docker/DOCKER.md` "Client IP and login rate limiting".

## RBAC Data Model
Five tables in `/backend/core/models/rbac.py`: `roles`, `permissions`, `role_permissions`,
`user_roles`, `user_permissions`. `user_permissions` holds per-user overrides (explicit
allow or deny for one `resource:action`) that sit above role-derived grants.

Precedence: **user-level override (allow or deny) > role-derived grant > default-deny.**
See `backend/services/auth/rbac_service.py::RBACService.has_permission`.

## RBAC Grant Policy (P1–P8)

`RBACService` enforces a delegation-bound model (no privilege amplification):

| # | Rule |
|---|---|
| P1 | An actor may never change their own roles/overrides, or delete/deactivate themselves. |
| P2 | An actor may grant only permissions they currently hold. `admin` bypasses. |
| P3 | Any change touching `rbac.*`, `users`, `system.*`, `secret_manager.*`, or `sources.*:write` / `sources.*:delete`, or `git.repositories:write` / `git.repositories:delete`, or `workflows:release_ai`, or `sources.ise:reveal_secret`, `devices.config:replace`, `export_files:write` or `webhooks:send` (step permissions, below) requires `admin`. |
| P4 | Any change to a user who currently holds `admin` requires `admin`. |
| P5 | System roles (`is_system=True`) cannot be renamed, deleted, or have `is_system` changed. |
| P6 | The last **active** user holding `admin` cannot lose it (role removal, deactivation, deletion). Deactivated admins do not count. |
| P7 | Internal callers (seed, lifespan) pass `actor_user_id=None` and bypass P1–P4. |
| P8 | Password reset or username change of another user requires target's permissions to be a subset of the actor's with no protected permission (else requires `admin`). |
| T2 | Nobody (admins included) may change their own password or username via `PUT /users/{id}`; self-service is `POST /auth/change-password`. |
| R3 | Reactivating a user follows P4 (only `admin` may reactivate an administrator). |
| R4 | Permissions seeded in `rbac_seed.DEFAULT_PERMISSIONS` cannot be deleted (409). |
| R5 | Deleting a role held by an administrator requires `admin` (P4). |

Every mutating `RBACService`/`UserService` method takes `actor_user_id: int | None`; routers
pass `current_user.id` and map `AccessDeniedError` → 403. See
`backend/services/auth/rbac_service.py` and `backend/services/users/user_service.py`.

## The `viewer` role

`viewer` (the default role of an approved SSO user) is a small, explicit set - workflows, runs,
Nautobot inventory, change requests, reports, templates, workflow-step catalog, and read access to
repository files (`VIEWER_PERMISSIONS` in `services/auth/rbac_seed.py`). No users,
roles, credentials, settings, sources or repository configuration. The seed re-asserts exactly this
set at every start, so operators who need more create a custom role. Role-level deny is not a
thing: a role grants only; allow and deny overrides exist per user. The encrypt/decrypt test routes
need `workflows:execute` to use a stored shared secret.

A page that uses a Nautobot source reads its id, URL and readiness from
`GET /sources/nautobot/configured-sources` (`sources.nautobot:read`, so viewers can use the inventory page and the
template editor), never from `GET /settings` (`settings:read`). The response has `source_id`, `url` and
`token_configured` only (a row without a URL is left out, as the settings parser always did); the settings form still edits the `sources.nautobot.*` rows, and a write there refreshes the
page-side query (`use-settings-mutations.ts`).

**ACI sources.** `sources.aci` (`read` / `write` / `delete`) follows the same rules: writes and deletes are admin-only (P3), the seeded
`viewer` role has no `read`, and `POST /sources/aci/test-connection` needs `write`. The password is a global credential referenced by id;
no response or query carries it. The ACI workflow steps read only (nothing is written to the APIC); `backup-aci-config` writes to a git
repository and needs that repository's own rules. The Ask the Net ACI tools (14 tools, `doc/AI_TOOL_CHAIN.md` §47) need `sources.aci:read` checked on every call, so a
viewer has none (`doc/CISCO_ACI_INTEGRATION.md`). The user's inventory switch gates every ACI tool; the
addresses switch gates management addresses and serials (and lookups by them) and the endpoint and subnet tools as a whole; the content
switch gates descriptions. Each call is charged to the per-user bucket `ai-aci-read` (20 per minute), its cost once per APIC it reads.

**TTP sources.** `sources.ttp` (`read` / `write` / `delete`) follows the same rules: writes are admin-only (P3), the
seeded `viewer` role has no `read`, and `test-connection` needs `write` and is rate limited. `read` also lists the TTP
template file names (never their text). A TTP template is code and runs only in the `ttp-shim` container; whoever can
push to the Templates repository decides what runs there (`doc/TTP_INTEGRATION.md`).

**Agent sources.** `sources.agent` (`read` / `write` / `delete`) follows the same rules: writes are admin-only
(P3), the seeded `viewer` role has no `read`, and `POST /sources/agent/test-connection` needs `write` and is
rate limited. The shared secret is a global `shared_secret` credential referenced by id; no response or query
carries it (`doc/AGENT_INTEGRATION.md`).

**Git Files page** (`/git-files`, `doc/GIT_FILES.md`). `git.files:read` browses, views, downloads and compares (the seeded `viewer` role holds it, so it can read every active repository's files).
`git.files:write` edits a file: it commits and pushes to the repository's configured branch with the repository's credential, so it is **not** in `VIEWER_PERMISSIONS`; grant it to a role deliberately
(the P2 delegation rule applies; it is not on the P3 admin-only list yet). In a repository of a **sensitive category** (`templates`, `agent`, `workflow_steps`, `workflows`, `cicd_pipeline`;
`services/git/write_policy.py`) a direct edit also needs the `admin` role (403 otherwise; the page hides Edit). Only `templates` has a verified consumer: its TextFSM and TTP templates are
loaded by the parsers and a TTP template is code that runs in the `ttp-shim`. Reading stays `git.files:read`. The workflow steps that push to a repository's configured branch (`git-push`, `store-artifact` with a git destination, `backup-aci-config`; they declare
`writes_git_repository` in the registry) are held to **the same rule for the user the run acts for**: finding `git_write_not_permitted` at run start, the schedule precheck at every fire (the schedule is disabled), and a
`permission` failure right before the step. `open-change-request` is outside it on purpose: it pushes a per-change branch that is reviewed before anything merges. Every request is rate limited per user.

**Ask the Net config backups.** `list_config_backups` / `get_config_backup` / `search_config_backups` (all devices, `doc/AI_TOOL_CHAIN.md` §41) read a device's config from a
`device_configs` git repository. A search over selected devices (`location`, `role`, `term`, `match='absent'`) also needs
`sources.nautobot:read` and the inventory switch, checked before anything is read, and its stored table records both. They need `git.files:read` (checked on every call, which the seeded `viewer` role
holds) and the user's content opt-in (checked by every one of them, the repository list too); no operator switch. The path comes from the repository's
`config_path_running` / `config_path_startup` template, which only an admin can set (P3), never from the model
(`doc/AI_TOOL_CHAIN.md` §30).

**Released workflows** (`workflows:release_ai`, protected by P3: only an admin grants it, no seeded role holds it).
A holder may release a non-private workflow they manage (creator or admin) for Ask the Net, with a description
and one designated result step; `PUT/DELETE /workflows/{id}/ai-release`. Any change to the saved canvas, edges,
groups or inputs, or making the workflow private, clears the release (notes, name and folder do not). The release is also
**hash-pinned** (`ai_release_stamp`, over the workflow, the release settings and every workflow it starts with
`start-workflow`): it counts only while the stamp still matches, so editing a child, a save that raced the release or a
confirmation made before a re-release cannot run a version nobody reviewed. A proposal is used once (random token id, recorded in Redis; if Redis is down the confirm is refused with 503, never started unrecorded). A release pins at most 50 workflows. The
assistant lists/describes only released workflows the user may see **and** may run (`workflows:execute`); the four tools are offered only together with the run tools, so the user also needs `workflow_runs:read`,
proposes a run (signed token, 10 minutes, bound to the user) and the user's click calls
`POST /ai/exec/workflow-run`, which starts it **as that user** through `RunService.trigger_ai_run`
(`trigger_type="ai_assistant"`, which the public run API cannot set) and re-checks the release. Secret,
credential-reference and `attributes` (Ask at run) inputs are never settable by the model. **Devices and credentials** (`doc/AI_TOOL_CHAIN.md` §16.10):
the release names the text input a Get from User step reads (`ai_devices_input`); the assistant passes device *names*
or, only if the releaser switched on `ai_allow_free_ip`, a single IPv4 literal (`parse_ipv4_literal`, then
`validate_netmiko_preview_host` incl. the `allow_netmiko_arbitrary_hosts` switch outside development). The server
builds the `name,ip[,driver]` lines (`services/workflow/device_lines.py`, shared with `start-workflow`); the model never
writes that input. Credential run inputs the releaser marks (`ai_credential_inputs`) are filled by the **confirming
user** on the card with one of their own SSH credentials: `credentials` in `POST /ai/exec/workflow-run`, checked by the
reference resolver as that user (`RunService.trigger_ai_run`). `get_run_result` reads only the designated step,
through the `get_step_result` gates (content opt-in, redaction, truncation). `doc/AI_TOOL_CHAIN.md` §16.

**Ask the Net device commands** (`propose_device_command` and the other proposals on this path: neighbour discovery, feature learn,
ping / traceroute; `doc/AI_TOOL_CHAIN.md` §29). The only way the assistant reaches a device. The model only proposes; the card is offered
with the operator switch `AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute` and the content opt-in. Naming the device needs the inventory switch, and an IPv4 reference the addresses switch too (checked before the device is
looked up): in every proposal of this path (neighbour discovery, feature learn, ping / traceroute) and in `get_neighbor_sources`; `get_discovery_result`
matches neighbours to the inventory only with the inventory switch, and by their address only with the addresses switch (it says what it left out). The user's click calls
`POST /ai/exec/device-command` (`netmiko:execute` again, per-user bucket `ai-device-command`, 10 per minute), which verifies the signed
token (device, commands and user, 10 minutes), re-checks the content opt-in, and runs the read-only commands with an SSH credential the
user picks from their **own** credentials (checked against them). At most two runs per user are open at once (counted per web process);
a run is cut after 300 s (longer only for long-read commands, at most 600 s). **The confirmation is not single-use:** within its
10 minutes the same request re-runs the same read-only commands, bounded by the bucket and the two open runs (`doc/SECURITY-NOTES.md`).

**Ask the Net Batfish tools** (14 tools plus `get_device_name_matches`, `doc/AI_TOOL_CHAIN.md` §27). Offered with
`sources.batfish:query` (checked on every call by `DbBatfishReader`, which also charges the per-user bucket `batfish-query`,
30 per minute, shared with the REST query endpoints). Data switches: listing networks, snapshots and snapshot devices needs inventory;
every query tool (routes, traceroute, reachability, BGP sessions, interfaces, facts, IP owners, filters, parse issues) needs addresses;
the content switch adds interface descriptions, the matched ACL lines and the parse-issue text. Device commands, neighbour discovery, feature
learn and ping / traceroute do **not** need `sources.batfish:query` (they are their own capability: `AI_DEVICE_COMMANDS_ENABLED`,
`netmiko:execute`, the content opt-in); of the neighbour tools only `get_modelled_neighbors` does.

**Ask the Net read budgets** (`doc/AI_TOOL_CHAIN.md` §62). Besides the chat budget, the readers that reach a shared backend charge a per-user
bucket after the permission and before the request: `ai-nautobot-read` (60 per minute, the Nautobot tools and the inventory surface, not shared with
REST), `reports-query` (60 per minute, shared with the REST query endpoint), `ai-parse` (12 per minute), `ai-learn-replay` (4 per 10 minutes, one
slot per replay), on top of `ai-catalyst-read`, `ai-aci-read` and `batfish-query` above. The sizes shown are the defaults; all but
`batfish-query` are operator settings (`AI_NAUTOBOT_READ_PER_MINUTE`, `REPORTS_QUERY_PER_MINUTE`, `AI_PARSE_PER_MINUTE`,
`AI_LEARN_REPLAY_PER_10_MINUTES`, `AI_CATALYST_READ_PER_MINUTE`, `AI_ACI_READ_PER_MINUTE`; `doc/claude/development.md`). A user without the permission never uses a slot.

**Ask the Net stored results** (`query_result`, `fetch_slice`, `diff_results`, the result downloads under `/ai/results/{handle}/*`). No
permission of their own. A handle is stored under the user who produced it (another user's handle reads as unknown) together with every
data class its rows were read under; each read requires all of them to be switched on now, so turning a switch off closes the handles
that need it. Handles expire after 4 hours. A handle also remembers the permissions its data was produced under (`sources.batfish:query`, `netmiko:execute`, `git.files:read`, with `sources.nautobot:read` for a file comparison; a diff needs the union of both tables') and every read re-checks them, in a tool and in the download routes alike, so a role that lost one closes the handle. A result stored before this was recorded carries none and needs none until it expires.

**Ask the Net run tools** (`list_runs`, `get_run`, `get_step_result`, ...). The same tools as the runs-page assistant. They
need `workflow_runs:read` (checked on every call) and follow run visibility; the user's inventory and content opt-ins gate
device names and run content (`doc/AI_TOOL_CHAIN.md` §40).

**Ask the Net Nautobot tools** (`list_devices`, `list_ip_addresses`, `list_locations`, ...). They need `sources.nautobot:read`
(checked on every call, which the seeded `viewer` role holds) and a configured Nautobot source; the user's data opt-ins
gate the fields (inventory for devices, addresses for IPAM and addresses/serials, content for free text such as
interface, IP-address and prefix descriptions). They run on the source's shared
Nautobot token, so what the token may read is what a user with the permission can ask for (`doc/AI_TOOL_CHAIN.md` §31).

**Ask the Net output parsing** (`parse_command_output`, the `parser` of a device command, `doc/AI_TOOL_CHAIN.md` §43). TextFSM needs nothing beyond the content opt-in. Genie also needs `sources.pyats:read` (checked on every call; the seeded `viewer` role does not hold it) and exactly one configured pyATS source; it sends the redacted output to that source's shim.

**Ask the Net Catalyst Center tools** (`find_catalyst_center_device`, `get_catalyst_center_device_details`; sites, site devices, device and
site health, SD-Access fabric, virtual networks, border handoffs and transits: `list_catalyst_center_sites`, `list_catalyst_center_devices`,
`get_catalyst_center_device_health`, `list_catalyst_center_site_health`, `list_catalyst_center_fabric`, `list_catalyst_center_virtual_networks`,
`list_catalyst_center_border_handoffs`, `list_catalyst_center_transits`). They need
`sources.catalyst_center:read` (checked on every call; the seeded `viewer` role does not hold it, so it has no such tools)
and report a missing source to the user. The user's inventory switch gates every tool, the addresses switch the
addresses and serials (and lookups by them) and the neighbour addresses of a border handoff, the content switch interface descriptions
(`doc/AI_TOOL_CHAIN.md` §42, §57-§60). Nothing is written to the controller.

**Ask the Net live client lookup** (`find_catalyst_center_client`, `doc/AI_TOOL_CHAIN.md` §64). Needs `sources.catalyst_center:read` (checked on every call; the seeded `viewer` role does not hold it) and the user's inventory **and** addresses switches (checked before any request); one `ai-catalyst-read` slot per controller, four more if the controller cannot filter on the key and the window is scanned. Nothing is written or stored.

**Ask the Net ping and traceroute** (`propose_ping_traceroute`, `doc/AI_TOOL_CHAIN.md` §51). A proposal on the device-command path: operator switch `AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in and the user's click; the commands come from a reviewed per-platform list, IPv4 literal targets only.

**Client data** (`client_data:read`). The REST API (`GET /client-data`, `/client-data/history`, `/client-data/devices`) and the Ask the Net
tools `find_client`, `list_clients`, `get_client_history`, `get_client_data_coverage` show where a MAC or IP address was last seen (device, port,
VLAN, VRF) from the `collect-client-data` step. The permission is **not** in `VIEWER_PERMISSIONS`: an admin grants it to a role. The tools are
offered with the permission alone, `DbClientDataReader` checks it on every call, and the user's inventory switch and addresses switch gate the
rows (coverage needs the inventory switch only). `doc/CLIENT_DATA.md`, `doc/AI_TOOL_CHAIN.md` §48.

**Ask the Net DNS lookup** (`get_dns_lookup`, `doc/AI_TOOL_CHAIN.md` §50). No RBAC permission: the operator switch `AI_DNS_LOOKUP_ENABLED` offers it, the
user's inventory **and** addresses switches gate it (checked before any lookup), and a name lookup works only under the operator's
`AI_DNS_ALLOWED_SUFFIXES` (a query leaves the host, so the model must not choose the domain). Reverse lookups of special-purpose addresses are refused.

**Ask the Net neighbour tools** (`propose_neighbor_discovery`, `get_discovery_result`, `get_modelled_neighbors`,
`get_neighbor_sources`, `doc/AI_TOOL_CHAIN.md` §45). Discovery is a proposal on the device-command path: it needs the
operator switch `AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in and the user's click; the commands
come from a reviewed catalogue, never from the model. `get_discovery_result` is a read of the user's own stored output
(content opt-in checked on every call); comparing it with Nautobot cabling (always for the device the output came from, never one the model
names) also needs `sources.nautobot:read` and the addresses switch. `get_modelled_neighbors` needs Batfish access and the addresses switch.

**Ask the Net schedules** (`list_workflow_schedules`, `list_report_schedules`, `doc/AI_TOOL_CHAIN.md` §65). Pure reads with the rules of the Schedules page, checked on every call: workflow schedules need `workflows:execute` and follow workflow visibility, report schedules need `reports:read`. Run input values and recipients are never read into an answer; no data switch applies.

**Discover Network and `walk-the-network`** (`discover-network` step, `doc/WORKFLOW-STEPS.md`; playbook, `doc/AI_TOOL_CHAIN.md` §52). Following the
neighbours CDP reports needs the operator switch `DISCOVER_NETWORK_FOLLOW_ENABLED` (not `ALLOW_NETMIKO_ARBITRARY_HOSTS`, which startup refuses outside
development), the workflow author's permitted CIDR prefixes (/8 or more specific) and the host policy; the run's SSH credential is offered to every
followed host. Ask the Net only proposes a *released* workflow (`workflows:release_ai`, P3) and the user's click starts it as that user (§16);
`get_run_result` / `get_step_result` with `include=['discovery']` return the crawl record only when the inventory, addresses **and** content switches are on.

**Ask the Net feature learn** (`propose_feature_learn`, `propose_bgp_neighbor_detail`, `get_bgp_learn_result`,
`compare_bgp_learns`, `doc/AI_TOOL_CHAIN.md` §49). The two proposals are on the device-command path: operator switch
`AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in and the user's click; the commands come from a reviewed
catalogue and the VRF name and neighbour address are checked and substituted by the server, never written by the model.
`get_bgp_learn_result` and `compare_bgp_learns` read the user's own stored output (content opt-in checked on every call) and
need Genie: `sources.pyats:read` (the seeded `viewer` role does not hold it), exactly one pyATS source and an output that was
confirmed with parser `genie`. Two readings are compared only when they came from the same inventory source and device id.
`compare_bgp_learns(detail=true)` sends the redacted outputs to the shim's `POST /v1/learn-replay`; the replay request carries no device
credentials and the diff text is redacted again before it reaches the model.

**Ask the Net access.** The page and its sidebar entry need `ai_assistant:use` only (and the user's own assistant settings; the AI status says why it is
unavailable). There is no separate "Ask the Net" permission and Batfish access is not required: `POST /ai/chat` needs `ai_assistant:use`, and the general
surface offers each tool group only to a user who holds that group's permission (`sources.batfish:query`, `sources.nautobot:read`, `reports:read`, ...),
checked again on every call. One table decides this, `services/ai_assistant/general_capabilities.py` (permissions, operator switch, content opt-in, source
check and dependencies per capability); the chat route only asks it. Config backups (`git.files:read` + content) and device commands (`AI_DEVICE_COMMANDS_ENABLED`
+ `netmiko:execute` + content) are their own capabilities, not part of the Batfish tools; `query_result` / `fetch_slice` come whenever a result store exists and a
tool that stores handles (Batfish, device commands, config backups) is offered; the playbooks come with any tool a playbook names. Three things are **not** a
permission: the DNS lookup (`get_dns_lookup`, `doc/AI_TOOL_CHAIN.md` §50) is offered by the operator switch `AI_DNS_LOOKUP_ENABLED` alone and is limited by the
user's inventory and addresses switches; released workflows only come with the run tools (`workflows:execute` held alone attaches only the workflow schedules); and
`sources.nautobot:read` attaches the Nautobot tools only when a Nautobot source is configured. A user with the assistant and none of the permissions that attach
tools alone (`ASK_THE_NET_DATA_PERMISSIONS`; `git.files:read` and `netmiko:execute` count only while the user shares content) sees a note that Ask the Net cannot
look anything up in Batfish, Nautobot, runs, schedules or reports for them; the note does not claim "general knowledge only", because the DNS tool may still be there. The
system prompt names only tools the session offers (a guard test, G5).

**Ask the Net interface errors** (`summarize_interface_errors`, playbook `interface-errors-of-a-device`, `doc/AI_TOOL_CHAIN.md` §54). A pure read of the parsed rows of a
`show interfaces` run the user confirmed: it needs the content opt-in (checked on every call) and the user's own result handle, whose recorded permission (`netmiko:execute`) is checked again; nothing else. The run itself is the
device-command path: operator switch `AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in and the user's click. Every device tool takes an inventory name **or an
IPv4 address** (`resolve_device_ref`, §55): an address is matched against the management addresses in the inventory under `sources.nautobot:read` and is never used as a host that
is not in it.

**Ask the Net port panel** (`render_port_panel`, `doc/AI_TOOL_CHAIN.md` §67). The same gates as the interface errors above and no permission of its own: a pure read of the parsed rows of a confirmed `show interfaces` run, content opt-in checked on every call, the user's own result handle (its recorded permission `netmiko:execute` is checked again). The panel is stored behind a handle the model cannot read; `GET /ai/results/{handle}/ports` re-checks the content switch and `netmiko:execute`. The Nautobot device type (for the template) is read only with `sources.nautobot:read`.

**Ask the Net topology diagrams** (`render_topology`, `render_walk_topology`, `doc/AI_TOOL_CHAIN.md` §69). No permission of their own. `render_topology` reads the user's own confirmed neighbour discoveries: content **and** inventory switches, the handles' recorded `netmiko:execute`. `render_walk_topology` reads a run's Discover Network record with the gates of `get_step_result` (`workflow_runs:read`, run visibility, inventory, addresses and content switches). The drawing is stored behind a handle the model cannot read; `GET /ai/results/{handle}/topology` re-checks the switches and the permission.

**Ask the Net interface utilization** (`summarize_interface_utilization`, playbook `interface-utilization-of-a-device`, `doc/AI_TOOL_CHAIN.md` §56). The same gates as the interface errors above and no permission of its own: a pure read of the parsed rows of a confirmed `show interfaces` run (plus `show cdp neighbors` / `show lldp neighbors` in the same card for uplinks and downlinks), content opt-in checked on every call, the user's own result handle (its recorded permission `netmiko:execute` is checked again). The run is the device-command path (`AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, the content opt-in, the user's click).

**Ask the Net reports** (`list_report_sources`, `list_report_datasets`, `preview_report_query`, `list_report_templates`, `propose_report`, `doc/AI_TOOL_CHAIN.md` §53).
Offered with `reports:read` (checked on every call); `propose_report` only with `reports:write`; the template list also needs `templates:read`.
The Nautobot report source also needs `sources.nautobot:read` (a failed section otherwise). What the model reads is gated by the user's switches
(Nautobot rows: inventory, plus addresses for serials and for the `interfaces`, `ip_addresses` and `prefixes` datasets, plus content for their `description`; `report_data` rows: report data). The user's click calls
`POST /ai/exec/report-generate` (`ai_assistant:use` + `reports:write`, signed user-bound token, 10 minutes, not single-use) and the report is generated **as that user**. A stored snapshot with a Nautobot section needs `sources.nautobot:read` to be read (REST and the assistant),
and the Reports-page assistant applies the same data-switch rule to Nautobot rows (`doc/AI_TOOL_CHAIN.md` §53).

**Ask the Net datasets** (`list_query_datasets`, `describe_query_dataset`, `query_dataset`, `doc/AI_TOOL_CHAIN.md` §66).
Offered with `sources.nautobot:read` (a configured source); each dataset has its own base permissions, checked on every call:
`config_backups` needs `git.files:read` and `sources.nautobot:read` (with `workflow_runs:read`, `device_data:read` and the content switch, a query about the backup state also says which of its devices failed in the last backup run), `devices` only `sources.nautobot:read`, `device_data` needs `device_data:read`, `sources.nautobot:read` and the content switch besides the
inventory switch (a query names its `storage_name`; secret-looking names, records not marked `secret_free`, values the redaction would change,
long texts and structures are never read), `runs` needs `workflow_runs:read` and `sources.nautobot:read`
and follows run visibility (public workflows and the user's own); `prefixes` and `ip_addresses` need `sources.nautobot:read` and the addresses switch instead of the inventory switch; its `backup_workflow` / `stored_backup_marker` also need `git.files:read`, `failure_code` / `failure_message`
the content switch. In `devices` the
custom fields (`cf_*`, `device_type_cf_*`, `location_cf_*`, with their label, description and choices) need the custom field switch, serial / asset tag / address the
addresses switch (device `comments` are never read); nothing of Nautobot is read before the base rights and switches pass, for `describe_query_dataset` too. The
custom field definitions are read only with the custom field switch and only when a query can use them.
A glossary word (`term`, `get_glossary`) is evaluated by the server like a builder filter, only if the user shares every
data class the filter touches. The fields `last_checked` / `checked_age_days` also need `device_data:read` (the seeded
`viewer` role does not hold it). Every field named in a column, filter, group, metric or order is checked, and one refused field
refuses the whole query before anything is read; an empty `select` returns the readable fields and names the others. The user's
inventory switch gates every query, the content switch the backup fields. Stored results record those classes and permissions.
Rate bucket `ai-dataset-query` (`AI_DATASET_QUERY_PER_MINUTE`, 30), on top of `ai-nautobot-read`.

**Ask the Net file comparison** (`list_file_repositories`, `compare_file_with_nautobot`, `doc/AI_TOOL_CHAIN.md` §61). Offered with `git.files:read` **and** `sources.nautobot:read` (a configured source), both checked on every call; the seeded
`viewer` role holds both. Only repositories of category `csv_imports` / `csv_exports` are readable. **No data switch applies, because the model never sees a value** (counts only): the two lists go
from the server to the user's card through `GET /ai/results/{handle}/compare`, which re-checks both permissions and resolves only the caller's own handle. The one file content the model may get is the
column-name list of a "column not found" error, with the content switch. Rate bucket `ai-file-compare`.

**Topology Map** (`/topology-map`, `doc/TOPOLOGY_MAP.md`). Reading and drawing need no permission of their own: every route needs `sources.nautobot:read` (the seeded `viewer` role holds it), and a live CDP/LLDP
read (`POST /topology-map/neighbors/live`) also needs `netmiko:execute`, runs catalogued commands with an SSH credential checked against the calling user, and returns parsed neighbour fields only.
Per-user buckets `topology-map-read` (60 per minute), `topology-map-live` (20), `topology-map-draw` (120), `topology-map-save` (60) and `topology-map-functions` (60). No AI setting applies.
Saved maps (`/topology-map/maps`) also need `topology_maps:read` (the seeded `viewer` role holds it), `write` or `delete`; a private map is its creator's alone, and only the creator
or an administrator changes or deletes a map. A public map shows its stored neighbour names and addresses to every reader.

The auto layout's device function rules (`/topology-map/device-functions`) hold for the whole installation: reading needs `sources.nautobot:read` and `topology_maps:read`, changing also `settings:write`. Applying them (`POST /topology-map/device-functions/resolve`) needs the read permissions only and reads role, tags and custom fields of the named devices from the map's Nautobot source.

**Contact the AI step** (`contact-the-ai`, `doc/WORKFLOW-STEPS.md`). A step permission, `ai_assistant:use`, for the user the run acts for (see "Step permissions"). It runs as the
operator-designated service user `WORKFLOW_AI_USER`, so that user's AI key, provider and sharing switches (and the operator's `AI_ALLOWED_DATA`) decide
what the prompt may contain (each placeholder is checked with the assistant's data-sharing rules before it is read); the triggering user's own settings are never used. Every prompt is redacted; an unset, unknown or inactive user (looked up case-insensitively) or a withheld placeholder ends the step on `failure`.

**Send Webhook step** (`send-webhook`, `doc/WORKFLOW-STEPS.md` "Sending a webhook"). It needs the step permission `webhooks:send` (admin-granted only, P3) for the user the run acts for, so only a holder can add or run it and choose the URL the backend calls; the `ai-assistant` account holds none, and a step it writes is checked for the human who enabled the session. That is why the destination is policed as well: the outbound URL policy (no loopback / link-local / metadata), the address that was checked is the address dialled (no DNS rebinding), redirects are not followed, and the operator setting `WEBHOOK_ALLOWED_TARGETS` (CIDR blocks, IPs, host names; empty = private ranges stay open) can limit it further. Credentials come only from Settings -> Credentials by name: `basic` needs a `generic` credential (`CredentialManager.generic_only`), `bearer` / `header` a `token` credential (`CredentialManager.token`); an `ssh` credential is never sent to an author's URL, and `Authorization` cannot be typed into the headers.

**Ask the Net / builder assistant wiki notes** (`get_workflow_notes`, `propose_workflow_notes`, `doc/ai_integration/AI_ASSISTANT.md` §24). Reading
needs `workflows:read` and the workflow's visibility; the text is redacted (credentials always, addresses unless the user shares them). Proposing is
offered with `workflows:write`; a proposal saves nothing: the user's click calls `PATCH /workflows/{id}/notes`, which applies the creator/admin rule.
A notes proposal (and a template-editor proposal) turns back into secrets only the tokens of its own text; a token of a step field,
another template or a tool result is refused.

**Assistant glossary** (inventory terms and workflow step aliases). `ai_glossary_terms` is global
and its words steer the model, so every `/ai/glossary` route, for both kinds, needs the `admin` role (P3 style); the seeded `viewer` and other roles have no
access. The assistant reads entries through the `get_glossary` tool as the calling user.

## Step permissions (what a workflow may do for a user)

`workflows:execute` lets a user start a workflow; **what its steps may do is checked separately, against the user the run acts for**
(`triggered_by_id`: the person who started it, a schedule's creator, the user who staged a change request). Design and decisions: `doc/plans/ENFORCE_RBAC.md`.

**Declaration.** Every step in `workflow_steps/registry.yaml` declares `required_permissions` (`resource:action`, all required; `[]` is a decision: the step touches nothing outside the run)
and, for what depends on its configuration, `conditional_permissions` (data, not code: a `config_key`, one of `equals` / `none_of` / `is_true` / `is_set`, the `default` the step itself uses, and
`require`). `test_registry_required_permissions.py` pins every declaration, checks each rule's key and default against the step's own `get_config()`, and requires every permission to be seeded.
`test_registry_permissions_match_executors.py` checks the declarations against the steps' own imports: a step that imports a helper which reads a stored template, a repository, the export
directory, a configured source or a secret store must declare a permission that guards it, and a step that declares nothing may import nothing that reaches outside the run (a reviewed exception needs a reason).

**One resolver.** `services/auth/step_permission_service.py` (`required_permissions`, `missing_for_canvas`, `missing_for_changed`, `StepPermissionService.denial_for_step`). It evaluates the saved
configuration only, so it runs at save time without touching anything. A user's permissions are role grants merged with per-user overrides (the same precedence as `has_permission`); nothing for
no user, an unknown user or an inactive one. A step that needs nothing never reads them.

**Where it is enforced**

| Moment | Where | Effect |
|---|---|---|
| Save | `WorkflowService._assert_may_save_steps` (`create_workflow`, `_apply_update`: update, restore, AI session) | `400` for the steps the save **adds or changes** (kind or configuration) that the saver may not run. Moved, relabelled, unchanged and removed steps are not checked. An AI-assisted edit is checked for the human who enabled the session (`enabled_by_id`), never for the `ai-assistant` account. |
| Run start | `WorkflowValidationService.validate`: finding `missing_step_permission` (an error, on the node) | Blocks manual, AI, child, scheduled, "Run now" and change-request runs through the existing pre-run gate; shown in the editor's validation dialog. |
| Schedule | `ScheduleService.create_schedule` / `update_schedule` (an *active* schedule, checked for its creator), and `hatchet/workflows/scheduled_trigger.py` at **every fire** | A creator who lost a permission can no longer fire it: the schedule is disabled, no run is created (`creator_missing_permissions`); "Run now" of an active schedule does the same (disabled, no run, `400`). A disabled schedule can always be saved; switching one off is never blocked. |
| Git writes | `writes_git_repository` steps: `StepPermissionService.git_write_denial` (finding `git_write_not_permitted` at run start; the per-step check below) | A repository of a sensitive category (see the Git Files page, above) needs the admin role for the user the run acts for. A schedule whose creator is not an admin and targets one is **disabled at its next fire** (no run, like a lost permission); "Run now" disables it too and starts no run. The same rule is applied when a workflow is saved (for the steps the save adds or changes), when an active schedule is created or enabled, and by the webhook auto-deploy precheck. |
| Every step | `StepRunner._execute_step` → `_assert_may_execute` | Right before the executor, for first walks, post-join resumes and fan-out children. Nothing is cached, so a revocation stops the next step. The user must still be active even for a step that needs nothing; a run for no user (deleted since it started) executes nothing. `StepPermissionDenied` is recorded as error category `permission` and failure `permission_denied` / `check_permissions`. |

A run is always for a user: `approve` and `deploy` of a change request refuse to run as nobody, and a webhook auto-deploy runs as the staging user (above).

**The permissions the steps add** (seeded, admin only until granted; the P3 ones are marked): `nautobot.data:write` / `:delete`, `nautobot.jobs:execute`, `sources.ise:reveal_secret` (P3),
`sources.catalyst_center:execute`, `sources.pyats:execute`, `devices.config:replace` (P3), `client_data:write`, `device_data:read` / `:write`, `secret_manager.secrets:read` / `:write` (P3, the `secret_manager.`
prefix), `webhooks:send` (P3), `mail:send`, `change_requests:create`, `export_files:read`, `export_files:write` (P3). The rest of the map reuses existing permissions
(`netmiko:execute`, `git.files:*`, `git.operations:execute`, `sources.*:read` / `:write` / `:query`, `credentials:read` / `:reveal`, `reports:write`, `ai_assistant:use`, ...); the full step to permission map is
section 4.2 of the plan. `sources.ise:write` and `sources.batfish:write` are admin-granted (P3) and also let a holder edit the source settings, so `add-to-ise`, `update-ise-tacacs-key` and
`batfish-init-snapshot` run only for users an administrator has granted them to.

**Frontend.** The Steps library marks a step the user lacks a permission for (lock, tooltip) and does not add it; the step details list the permissions, including the conditional ones in words.
This is UX only: the server decides at all four moments above.

**Adding a step or a permission.** Declare `required_permissions` (and `conditional_permissions` if the need depends on configuration) in the registry entry; a test fails otherwise. A new
permission goes in `DEFAULT_PERMISSIONS` (`services/auth/rbac_seed.py`); put it on the P3 list (`PROTECTED_STEP_PERMISSIONS` in `rbac_service.py`) if it moves secrets, pushes configuration to devices
or sends data out of the host.

## Run control, change requests, schedules

**Report schedules** (`/report-schedules`) run as their creator, who needs `reports:write`, the permission of every
source the report reads, `mail:send` and `reports:send` for email and `sources.mattermost:read` for Mattermost, checked
at save, "Run now", every fire and right before generating and delivering. Only the creator (or an admin, logged) edits, deletes or runs one (`doc/SCHEDULES.md`).

**Child runs.** A `start-workflow` step starts another workflow as the *triggering user of the
calling run* (`RunService.require_child_target`: the workflow must be visible to them and they need
`workflows:execute`; a run without a triggering user cannot start one). It cannot be used to run
something the user could not run by hand. The child's owner is therefore the same user, so cancelling
the calling run cancels the child (`parent_run_id`) under the same owner-only rule.

Only the person who started a run (`triggered_by_id`, else the workflow's creator) may cancel it,
approve its Wait & Run batches or delete it; an administrator may cancel or delete (never approve)
as a logged exception. Approving a change request runs only the deploy workflow staged with it, as the
approver, who therefore needs `change_requests:approve` **and** `workflows:execute` and access to
that workflow. A signed git webhook with `webhook_auto_deploy` deploys as **the user who staged the change request** (the user of the run
that opened it, `ChangeRequestService.auto_deploy`), who must still be active, hold `workflows:execute` and hold what the deploy workflow's steps need; otherwise nothing moves,
the request stays staged with the reason in `deploy_error` and the host gets `403 {"status":"not_deployed"}`. Nobody is recorded as its approver. A schedule fires as its creator and is re-validated at every fire (creator active,
holds `workflows:execute`, can see the workflow) or it is disabled; deactivating a user disables, and
deleting a user deletes, their schedules; only the creator (or an admin, logged) edits or deletes one.
Administrators may manage any workflow; deleting a user hands their workflows to the acting admin.

**No per-object owner check.** Templates, report definitions, global inventories and global
credentials have none: whoever holds the write or delete permission can change another user's item.
A template edit changes what other users' workflows deploy; `credentials:write` lets a holder replace
a global credential's secret or make it private, which breaks every workflow, source and repository
that uses it. **Deleting a credential that something still uses is refused** with `409` and
`{code: "credential_in_use", dependants: [{kind, id, name}]}` (git repositories, secret-manager
connections, templates, sources, the mail settings, the AI assistant proxy, workflow canvases; finder in
`services/credentials/usage.py`). `DELETE /credentials/{id}?force=true` deletes anyway; the delete
dialog offers that after showing the list. **Refresh tokens are not single-use** (a deliberate trade-off): a stolen token can be
refreshed in parallel with its owner until logout or the session cap; refresh is rate limited.

**Settings every session needs.** The idle-logout timeout and `switch_to_runs_on_start` are read from
`GET /general/client-settings`, which any signed-in user may call (no `general_settings:read`); it never includes the
export directory. The admin form keeps using `GET/PUT /general/settings`.

## Permission Pattern
Format: `{resource}:{action}` (e.g., `users:read`, `settings:write`, `credentials:delete`)

## Backend Auth Dependencies
```python
from core.auth import verify_token, require_permission, require_role

# Basic auth
@router.get("/data")
async def get_data(user: dict = Depends(verify_token)):
    pass

# Permission required
@router.post("/users", dependencies=[Depends(require_permission("users", "write"))])
async def create_user():
    pass

@router.get("/workflows", dependencies=[Depends(require_permission("workflows", "read"))])
async def get_workflows():
    pass

# Role required
@router.delete("/critical")
async def delete_critical(user: dict = Depends(require_role("admin"))):
    pass
```

## Frontend Auth
```typescript
import { useAuthStore } from '@/lib/auth-store'
const user = useAuthStore(state => state.user)

// API calls always go through the Next.js proxy on the same origin.
fetch('/api/proxy/users')
```

**Proxy-only auth rule:** Browsers must never call the FastAPI backend directly.
Frontend requests go to `/api/proxy/*`; the Next.js server forwards them to `BACKEND_URL`
and attaches the HTTP-only auth cookie as a backend `Authorization` header.

## OIDC Identity Binding

An OIDC login is matched to a local user by `(oidc_provider, oidc_subject)` **only** —
never by username. `oidc_subject` stores the IdP's `sub` claim; `OIDCService.extract_user_data`
refuses a token without one. The pair has a unique partial index on `users`.

If an IdP-presented username collides with a row this identity isn't already bound to,
`provision_or_get_user` raises `OIDCIdentityConflictError` (403) — an IdP-controlled claim
must never be able to take over an existing local account. See
`backend/services/auth/oidc_service.py::provision_or_get_user`.

**Linking an existing local account.** Nothing links by username, so an admin binds an
existing user to an IdP identity deliberately, from the host:
`cd backend && python scripts/link_oidc_identity.py <username> <provider_id> <subject>`.
It refuses an identity already bound to another user and bumps `token_version`, which ends the
user's existing sessions. There is intentionally no API for this (T6).

**Auth-request hardening.** Authorization requests carry a `nonce` and PKCE
(`code_challenge`/`code_challenge_method=S256`). `routers/oidc.py` stores
`{redirect_uri, nonce, code_verifier}` as the Redis state value; the callback verifies
`code_verifier` and `nonce` (constant-time compare; missing/mismatch → `OIDCError`).
The callback body is `{code, state}`; the token exchange uses the redirect URI stored with the state
(a supplied `redirect_uri` is only an equality check). `client_secret` resolves from `OIDC_<PROVIDER_ID>_CLIENT_SECRET` (provider id upper-cased,
non-alnum → `_`) with the YAML `client_secret` as fallback; an empty secret raises before
the HTTP call.

## Password Policy and Forced Change

`backend/core/password_policy.py::validate_password` — 12–128 characters,
small common-password denylist, must not equal the username (NIST 800-63B style).
Enforced in `UserService.create_user`/`update_user` and `AuthService.change_password`;
Pydantic models mirror the length bounds for a fast 422. Outside development,
`core/production_guards.py` rejects a `SECRET_KEY` under 32 chars or an `INITIAL_PASSWORD`
below the policy minimum at startup.

Every user has `must_change_password: bool`. It is set on the seeded admin and whenever
an admin sets someone's password; cleared by a successful `POST /auth/change-password`
(rate-limited, keyed `change-password:<user_id>`). `core/auth.py::get_current_user` and
`_require_active_user_id` both 403 with `{"code": "password_change_required"}` when the
flag is `True` (checked via `is True`, so a test double never trips it accidentally). Only
`get_current_user_allow_password_change` — used by `/auth/me`, `/auth/change-password`, and
`/auth/refresh` — skips the check. Frontend: `useApi`'s `buildApiErrorMessage` recognizes
the 403 code and opens a forced, non-dismissable `ForcedChangePasswordDialog` in `DashboardShell`.
A voluntary change is on the Profile page (`/profile`, every signed-in user); both use `ChangePasswordForm`.
