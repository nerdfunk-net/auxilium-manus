# In-App AI Assistant — Requirements & Design

Status (2026-10-10): **all six phases are implemented.** Phases 1-3 (settings,
Claude, template assistant, Gemini, Ollama/OpenAI-compatible) are verified by the product owner
against real providers. Phase 4 (workflow canvas assistant) is covered by unit/contract tests and by
checks against the real validator, registry and dev database, but not yet by a real model run or a
browser session. Phase 5 is built: the **run explainer** (run tools, opt-in enforcement, runs-page
panel) and the **inventory assistant** (inventory-page panel, read-only questions) are checked against
real dev-database rows and the live Nautobot; the user has tried the run explainer.
Phase 6 (hardening) is built (§17). The **reports assistant** (reports-page panel, opt-in "Report data") is built (§20). Sessions that survive navigation and server-side saved
conversations are built (§18). §12 lists what was built and verified per phase, §13 the
recorded decisions.

This document describes an AI assistant built *into* the app. It is distinct from
`doc/ai_collaboration/` (an external AI coding session such as Claude Code driving
`backend/scripts/ai_*_apply.py` from the host). The two share infrastructure
(validation, step registry, write gates) but have different actors, trust models and UIs.

## 1. Goals

A user configures their own LLM provider and API key, then uses a prompt input inside the
app to:

1. **Author** — create or edit a workflow (canvas) or a Jinja2 template.
2. **Explain** — understand why a run failed, what a workflow does, what a template renders.
3. **Query** — ask questions about inventory and device attributes.

The assistant is an *agent*: it does not just return text, it calls tools backed by the
app's own services, observes the results, and corrects itself before presenting an answer.

### Scope of the first release

| In | Out (later) |
|----|-------------|
| Authoring (as proposals) and explaining | Auto-run of device commands or workflows without a user click |
| Providers: Anthropic Claude, Google Gemini, OpenAI-compatible (covers Ollama) | Other provider-native features (batch, files API) |
| Per-user private API key | Shared/global keys |
| Entry points: template editor, workflow canvas, runs page, inventory page | Change requests, global panel |
| Read tools + proposal-only write tools | Auto-apply, MCP server for external agents |

Since the tool-chain extension (`doc/AI_TOOL_CHAIN.md`), the assistant may also *propose* device reads
and runs of administrator-released workflows. Nothing runs until the user confirms (§2.3). Batfish
reads run without a click because they touch no device.

## 2. Design principles

1. **The assistant is the user.** It acts with the calling user's RBAC. Every tool call goes
   through the same service layer and `require_permission` checks as the equivalent
   REST call. There is no assistant super-principal. (The `ai-assistant` principal in
   `doc/ai_collaboration/` stays what it is: the identity of an *external* session.)
2. **Read freely, act by proposal only.** Read tools execute immediately. Tools with an effect
   (writes, device access, starting a workflow) never perform it: they produce a *proposal*
   that the user reviews and explicitly confirms. Accepting a write goes through the normal save
   path, so `WorkflowChange` auditing, git versioning and permission checks apply unchanged.
   Accepting an execution proposal calls the confirmed-execution endpoint (principle 3).
3. **No tool executes; execution is a separate, confirmed step.** No tool the model can call
   opens an SSH session, runs a workflow or pushes to git. A tool may *propose* one of these
   (its name starts with `propose_`). The proposal is run only by the confirmed-execution
   endpoint, after the user's click, as the confirming user, and after the command policy
   (allow-list), the user's rights, the operator switch and the rate limits have been checked
   again from the request, never from the model's text (`doc/AI_TOOL_CHAIN.md` §13).
   Reads against a Batfish coordinator are read tools: they change nothing and touch no device.
   Rendering a template against sample data is allowed (a pure computation).
4. **Untrusted content stays data.** Device configs, Nautobot descriptions, command output
   and run logs are attacker-influenced text. Because the model can neither write nor execute
   by itself, a prompt-injected model can at worst produce a bad proposal that the user sees
   verbatim (the confirmation shows the actual command, devices and inputs, not the model's
   description). This invariant must hold for every future tool: **a tool that performs an
   effect on its own does not ship.**
5. **Validate before showing.** A proposal is run through the existing validation tiers
   (and Jinja render for templates) and the model gets the findings back to self-correct
   before the user ever sees it.
6. **Provider-neutral core.** Tools, prompts, and the agent loop know nothing about a
   specific vendor; adapters translate.

## 3. Architecture

```
Frontend panel (SSE, proposal cards)  ──►  /api/proxy/ai/*  ──►  routers/ai_assistant/
 template editor / workflow builder                                  │ auth, rate limit, thin
                                                                     ▼
                                              services/ai_assistant/
                                                ├─ settings_service.py   per-user config, per-provider keys
                                                ├─ chat_service.py       one request -> event stream
                                                ├─ agent_loop.py         tool loop (max 8 steps)
                                                ├─ surfaces.py           prompt + toolbox per surface
                                                ├─ tools/                base (choke point), template_tools, workflow_tools,
                                                │                        run_tools, inventory_tools
                                                ├─ providers/            anthropic (SDK), gemini, openai_compat (httpx)
                                                ├─ redaction.py          restorable secret tokens
                                                ├─ data_sharing.py       opt-in policy (classes B/C), device labels, attribute allow-list
                                                ├─ conversation_service.py  saved conversations (explicit Save, redacted)
                                                ├─ audit.py              one log line per chat turn
                                                ├─ workflow_expand.py    compact plan <-> persisted canvas
                                                ├─ template_render.py    sandboxed lenient render
                                                ├─ template_reader.py / workflow_reader.py / run_reader.py /
                                                │  inventory_reader.py   per-call DB access + RBAC; each owns its contract
                                                ├─ base_url_policy.py    outbound URL check for local servers
                                                └─ knowledge/            curated reference texts the model can read
                                                             │
              existing services (templates, workflow validation, plugin registry, credentials, git, inventories)
```

Layering follows the project rule: router → service → repository. The router never builds
prompts or calls providers.

### 3.1 Providers

A small internal interface — not a third-party abstraction layer — with three adapters:

- `anthropic` — Anthropic Messages API via the **official `anthropic` SDK** (tool use, streaming,
  prompt caching). The adapter wrapping it is still ours; only the HTTP/streaming layer is the SDK's.
  Since 2026-12-01 (D6-a) it marks the tool specs and the system prompt as the cached prefix (a
  `cache_control` breakpoint on the last tool and on the system block, 5-minute TTL): every call of
  one chat turn re-sends them unchanged. The turn's input tokens are the uncached input plus the
  cache writes and reads (all billed), so the token budget counts what it counted before caching.
  The Gemini and OpenAI-compatible adapters do not cache.
- `gemini` — Google AI Studio (Gemini API, function calling). Free tier has tight rate
  limits; the loop must surface 429s clearly.
- `openai_compat` — any `/v1/chat/completions` endpoint with tool calling: Ollama, LM Studio,
  vLLM, OpenAI. Base URL is user-configurable.

Normalised shape: `ChatMessage`, `ToolSpec`, `ToolCall`, `StreamEvent` (text delta, tool
call, usage, done). Adapters own vendor formats and error mapping (auth, rate limit,
context overflow, provider down) into a small set of app errors. A stream that ends without a terminal
marker (OpenAI-compatible: no `finish_reason` and no `[DONE]`; Gemini: no `finishReason` and no usage
chunk; Anthropic: no stop reason) is not a finished answer: the adapter raises `provider_unavailable`
("The answer was cut off before it was complete"), the chat service sends `error` + `done`, and the
partial answer is not saved as a completed turn.

*Decision (agreed):* thin hand-written adapters over `httpx`/official SDKs, no LiteLLM. Three
providers is small, tool-calling quirks are exactly where LiteLLM leaks, and it keeps the
dependency surface and the SSRF-policy integration simple. Revisit if a fourth provider is
requested.

**Model selection.** The user picks from a short per-provider list (not free text); the list lives
in `services/ai_assistant/settings_service.py::PROVIDER_MODELS`, validated server-side. For
Anthropic: **Claude Haiku 5.5 (default; cheap, adequate for editing Jinja2 templates)** and
**Claude Sonnet 5.5 (complex workflows)**. The list is data only: nothing downstream branches on a
model id. A stored model that is no longer offered falls back to the provider default.

**Providers are treated equally.** The app does not special-case individual models or vendors:
no per-model feature flags, capability tables or tuned prompts. The adapter interface is the
only place vendors differ. The Gemini free tier is for testing; whether it is workable beyond
that is unknown, so rate-limit (429) and quota errors must map to a clear, provider-neutral
message and must never be retried in a tight loop.

**Local models:** tool-calling quality varies widely by model. The settings UI should say
so, and the loop must tolerate malformed tool calls (return the error to the model, count
it against the step cap).

### 3.2 Per-user configuration and key storage

Each user has their own provider settings: provider, model, base URL (openai_compat only),
and API key. Requirements:

- **Enable switch, independent of the key.** `enabled` (default **false**) is a per-user master
  switch. A user can have a key configured and the assistant still off. When off, every
  assistant UI surface is hidden (panels, entry buttons) and the backend refuses every
  assistant endpoint with `403 {"code": "ai_assistant_disabled"}`. Hiding is a UX
  convenience; the server-side refusal is the enforcement. Turning it off does not delete the
  key or the data-sharing choices.
- **Availability** is the conjunction of three independent things: permission
  `ai_assistant:use` (admin-controlled) AND `enabled` (user-controlled) AND a configured key
  (or, for `openai_compat` with a local endpoint, a configured base URL). The frontend asks one
  lightweight endpoint, `GET /ai/status` → `{available, reason}`, so surfaces do not need the
  full settings payload. The settings page itself stays visible to anyone holding the
  permission, since that is where the assistant is switched on.
- Key is **private to the user** — never readable by other users or admins through the API,
  never returned by any endpoint after being set (write-only; UI shows "key set").
- Encrypted at rest with the same Fernet mechanism as credentials (`EncryptionService`; OpenBao
  storage is not implemented). Stored in a dedicated `user_ai_settings` table: the
  provider/model/base-URL fields don't fit `Credential`. **One key per provider**: the column
  holds a JSON map of individually encrypted keys, so switching provider never makes another
  provider's key look valid and presence checks need no decryption. A pre-existing single token is
  still read as the row's provider key.
- Key resolution (`SettingsService.resolve_api_key`) decrypts the stored value with
  `EncryptionService.decrypt`. It does **not** go through `unwrap_secret` /
  `CredentialsService.get_decrypted_*`: the key belongs to the user's chat session, not to a
  workflow run, so it is not registered for run-scoped redaction.
- Setting a base URL is **admin-only** (`PATCH /ai/settings` returns 403 `ai_base_url_admin_only`
  otherwise): it makes the backend send requests to a host the user chose, inside the internal
  network. The URL may not carry a query, fragment or path parameters.
- Base URL (OpenAI-compatible only) passes `core/safe_urls.py` through `base_url_policy.py` when it
  is saved **and** again right before every call; redirects are never followed. There is **no
  special bypass** for local servers: a LAN host (RFC1918) works, a server on the backend's own
  machine needs `ALLOW_LOOPBACK_SOURCE_URLS=true` like every other source. Outside development an API
  key is only sent over https.
- "Test connection" button (cheap request, rate limited).

### 3.3 Agent loop

The model only *requests* tool calls; the app validates and executes them. See "Who calls what: the
tool-call round trip" in `doc/ARCHITECTURAL_OVERVIEW.md`.

- Backend-driven; the frontend sends the chat text plus the surface's **current state** (the
  template editor's buffer, the builder's canvas - which may be unsaved) and renders the event
  stream. The server decides what of that state the model may see.
- Hard caps: max tool steps per turn, max output tokens, request timeout, and a per-user
  `rate_limited("ai-chat", ...)` budget (30 / 60 s).
- Streams events over SSE: `text` deltas, `tool` status (running / done / error), `proposal`,
  `usage`, `error`, `done`. The Next.js proxy must pass streaming through unbuffered —
  verify this early, it is the main frontend unknown.
- Conversations are held client-side per surface and re-sent each turn (stateless server). They
  survive navigation in an in-memory store and can be saved on the server on request (§18).

### 3.4 Context (option 2)

Each surface contributes a context builder, so the model starts informed instead of
discovering everything via tool calls:

| Surface | Injected up front | Status |
|---------|-------------------|--------|
| Template editor | current buffer (content, type, description), custom variables with values, names only of device/run variables | built |
| Workflow canvas | compact view of the current plan (steps with config, edges, run inputs); layout and registry noise stripped | built |
| Run explainer | only the open run's id; the model fetches metadata first and content data on demand, behind the opt-in | built (§14) |
| Inventory | only the Nautobot source id; devices are fetched through tools, behind the opt-in | built (§15) |

Keep it compact: summaries up front, details through tools. Large content data (command
output, config backups) is truncated with an explicit marker and fetchable via a tool.

### 3.5 Tools (option 3)

All tools take/return JSON, run as the calling user, and have bounded output sizes.

**Built (phases 2 and 4)** - see §10 and §11 for the details of each:

| Tool | Surface | Purpose |
|------|---------|---------|
| `get_template_reference` | template | Curated Jinja / namespace reference |
| `list_templates` / `get_template` | template | Saved templates as examples (`templates:read`) |
| `render_template` | template | Lenient sandboxed render with custom variables + model-supplied samples |
| `propose_template` | template | Syntax check + trial render; emits a `proposal` |
| `get_workflow_reference` | workflow | Authoring rules (plan format, outcomes, capability flow, fan-out, run inputs) |
| `get_workflow_recipes` | workflow | Confirmed phrase -> steps/wiring recipes (§11) |
| `list_steps` / `get_step_schema` | workflow | Step catalogue and per-step config schema, outcomes, capabilities |
| `list_references` | workflow | Credentials (id/name/type only), git repositories, sources, saved inventories |
| `get_glossary` | workflow | Administrator-defined nickname -> one registry step ("Workflow step aliases", §15); offered only when the session has a glossary reader |
| `validate_workflow` | workflow | The four validation tiers on a plan, without proposing |
| `propose_workflow` | workflow | Expand + validate; emits a `proposal` only when error-free |
| `get_workflow_notes` | workflow | The open workflow's wiki, redacted (§24) |
| `get_wiki_template` / `propose_workflow_notes` | workflow | Wiki structure and a notes proposal; only with `workflows:write` and a saved workflow (§24) |

**Built (phase 5, run explainer, surface `run_viewer`)** - see §14. All read-only; the first class B/C
tools, so every value of those classes passes the opt-in of §4.2:

| Tool | Purpose |
|------|---------|
| `get_run` | Status, timings, error category, every step, fan-out groups |
| `get_step_result` | One step per outcome and device: status, capabilities, commands + artifact ids, structured `failures` (§19, not gated); `include` = `attributes` (B) / `parsed` (C) / `discovery` (the crawl record of a Discover Network step; needs inventory + addresses + content; `doc/AI_TOOL_CHAIN.md` §52) |
| `get_artifact` | Stored command output / config text (C), truncated at 8000 chars; `artifact_id` must be a UUID |
| `list_run_events` | Live run events; message text is C |
| `get_run_workflow` | The run's workflow as the compact view (A), "as saved now" |

**Built (phase 5, inventory assistant, surface `inventory`)** - see §15. All read-only, class B:

| Tool | Purpose |
|------|---------|
| `list_inventories` | Saved inventories visible to the user as one JSON document (`total`, `inventories`: id, name, type, scope; the free-text description only with the content switch). `resolve_inventory.fields` is a closed list (an unknown field is an input error); `get_device_attributes` names the attributes it did not return (`attributes_not_returned`) |
| `resolve_inventory` | Devices of one inventory resolved now: `total_count` always; counts by role / platform / location / status / type / manufacturer over ALL devices and up to 50 device rows (chosen fields) only with the opt-in |
| `search_devices` | Devices by name part across Nautobot (opt-in) |
| `get_device_attributes` | Nautobot attributes of one device (opt-in) |
| `get_inventory_reference` | Fields, operators, value formats and recipes for writing a filter (`knowledge/inventory_reference.md`) |
| `list_field_values` | Nautobot's real names for a filter field (opt-in; `contains` narrows it) |
| `preview_filter` | Runs a filter now: `total_count`, counts and sample rows only with the opt-in (§15: a filter touching unshared data is checked but not run) |
| `propose_inventory` | Checks a filter and emits an `inventory` proposal (§15); offered only with `sources.nautobot:write` |
| `get_glossary` | Administrators' definition of a local word. Inventory surface: a filter fragment (§15, "Inventory glossary"; needs `share_inventory_data`). Workflow surface: the one step a nickname means ("Workflow step aliases") |

**Built (reports assistant, surface `reports`)** - see §20:

| Tool | Purpose |
|------|---------|
| `list_datasets` / `describe_dataset` | Report catalog: dataset, grain, field names and types (always shown, no values) |
| `list_reports` | Saved reports: section titles and datasets, recent snapshot ids |
| `preview_report_query` | Tries a report query; up to 100 rows. `not_shared` without the Report-data opt-in (named `run_query` until 2026-12-01; the same name as on Ask the Net) |
| `get_report_results` | Stored results of one snapshot, 50 rows per section. `not_shared` without the opt-in |
| `propose_query` | Validates a query against the catalog (never runs it) and emits a `query` proposal |

**Built (Ask the Net, surface `general`)** - see `doc/AI_TOOL_CHAIN.md` §10a and §27. All read-only
reads of the Batfish *model* (no device is contacted). They need `sources.batfish:query` (the same
permission and the same `batfish-query` rate-limit bucket as the `/sources/batfish` query endpoints) and
the opt-in of the class shown:

| Tool | Data class | Purpose |
|------|-----------|---------|
| `list_batfish_networks` / `list_batfish_snapshots` | inventory (B) | Networks on the coordinator; snapshots newest first with creation time |
| `get_routes` | addresses (B) | Routes; a bare IP as `prefix` means longest-prefix match ("which route does this IP use") |
| `get_traceroute` | addresses (B) | Simulated hop-by-hop path and disposition; identical paths grouped with a count |
| `get_bgp_session_status` | addresses (B) | BGP sessions with counts per status; `only_problems` hides ESTABLISHED |
| `get_interface_properties` | addresses (B); content (C) as well, for the whole table and its handle, when `Description` is included | One flat record per interface, at most 20 shown (the rest behind a handle). Every result carries a `summary` over *all* interfaces (`total`, `active`, `inactive`, `admin_down`, `inactive_but_admin_up`, `by_switchport_mode`; `summary_complete` is false when the 5000-row Batfish cap cut the answer) and the `status` filter (`all`, `active`, `inactive`, `admin_down`, `inactive_but_admin_up`) narrows the rows. `inactive_but_admin_up` = configured up but treated as inactive by Batfish (missing parent interface or port-channel member). `Description` is free text from the config, so it is included only with the content opt-in (and then the handle needs it too) |
| `get_device_facts` | addresses (B) | Facts from one Batfish `nodeProperties` question restricted to the requested columns (`doc/AI_TOOL_CHAIN.md` §39; it was `extract_facts`, seven questions, and falls back to it with a logged warning if `nodeProperties` is rejected): syslog (`Logging_Servers`), NTP, DNS, TACACS and SNMP trap servers, hostname, domain, config format, VRFs, zones. The keys are a closed list in `batfish_contract.py` (`FactKey`); key material (`IKE_*`, `Authentication_Key_Chains`) and large structures (`Interfaces`, ACLs, routing policies) cannot be requested. The result has a `fact_summary` (nodes with a value / nodes asked) and, when no node reported any requested fact, `keys_seen` so 'not reported' is never read as 'none configured' |
| `analyze_acl` | addresses (B); content (C) as well, for the whole table and its handle, when `Line_Content` is included | One flow against one named filter on one device (`testFilters`): `Action` PERMIT/DENY and the filter name. The matching line (`Line_Content`, config text) only with the content opt-in. The filter name is validated (no leading `/`, no comma), so a regex specifier cannot be passed |
| `check_reachability` | addresses (B) | Whether traffic matching a description can get from a device to a destination or to `end_node` (`reachability`): `reachable` plus the paths, condensed like `get_traceroute`. `ignore_filters` tells a filter problem from a routing problem |
| `list_playbooks` / `get_playbook` | none (A); local playbooks default to inventory (B) | Reviewed step-by-step recipes for troubleshooting (`doc/AI_TOOL_CHAIN.md` §21, §25, §27.2). Built-in files in `knowledge/playbooks/`, operator files in `${DATA_DIRECTORY}/ai/playbooks/` (a local file of the same name overrides, `disabled: true` hides). The model passes a name, never a path. `list_playbooks` lists name, title, when, tools and which of those this user lacks; `get_playbook` returns the text and audits `playbook:<name>`. Class B playbooks need the inventory opt-in (omitted from the list with a `not_shared` marker; a hidden name is answered like an unknown one). The list is paged (`offset`, `next_offset`). Validated at load time (`playbooks.py`), also by `python scripts/check_playbooks.py [--dir PATH]` |
| `propose_device_command` | content (C) for the output; offered only with the content opt-in | **A proposal, never an execution** (`doc/AI_TOOL_CHAIN.md` §29). `device` (an inventory name, resolved by exact match in the Nautobot sources the user may read, **or an IPv4 address that is the primary address of exactly one inventory device**: every device tool takes either, `doc/AI_TOOL_CHAIN.md` §55; an address not in the inventory is refused) and up to 5 `commands`. Offered only when `AI_DEVICE_COMMANDS_ENABLED=true`, the user holds `netmiko:execute`, and content sharing is on. Commands pass `command_policy.py` (full `show` only, one safe output filter, ASCII, no chaining). The client gets a `device_command` proposal with the device, host, exact commands and a signed token (HMAC over user, source, device, commands and expiry, 10 minutes); the model gets only "shown to the user, NOT run". It never sees the host, the token or a credential |
| `propose_neighbor_discovery` | content (C) for the output; offered with `propose_device_command` | **A proposal, never an execution** (`doc/AI_TOOL_CHAIN.md` §45). `device`, `layer` (`l2`/`l3`/`both`), `protocol` (`routing_table`/`ospf`/`bgp`/`eigrp`/`isis`/`discover`) and `vrf` (`default` or a name): closed values, the model never writes a command. The commands come from the reviewed catalogue `neighbors/catalogue.py` (IOS/IOS-XE, NX-OS, IOS-XR, EOS, Junos), pass `command_policy` again, and become the same signed `device_command` card as above. `discover` lists the routing protocols and VRFs as raw text. A non-default VRF is catalogued only for some protocols per platform (§45 "VRF support"); the rest is refused with a fixed message |
| `get_discovery_result` | content (C); offered with `propose_device_command` when a result store exists | Pure read of the output the user ran (the handle of the run: a parsed handle is followed to its raw output; content opt-in checked on every call). Parses with TextFSM, returns neighbour records (CDP/LLDP, routing-protocol adjacencies, or the routing table grouped by next hop), matches L2 neighbours to the inventory (`matched` true / false / null, `how` `name` or `short_name`) and, with `compare_with_nautobot`, reconciles them with the cabling documented in Nautobot for the device the output came from (needs `sources.nautobot:read` and the addresses opt-in). Device text is stripped of control characters and capped |
| `get_modelled_neighbors` | addresses (B) | Layer 3 and routing-protocol edges from the Batfish model (`edges` question), no device contact; says that Batfish has no CDP/LLDP data and names the snapshot and its age (`doc/AI_TOOL_CHAIN.md` §45) |
| `get_neighbor_sources` | inventory (B) | Which evidence exists for a device (live discovery, model, Nautobot cabling) and what its platform supports (`doc/AI_TOOL_CHAIN.md` §45) |
| `propose_feature_learn` | content (C) for the output; offered with `propose_device_command` | **A proposal, never an execution** (`doc/AI_TOOL_CHAIN.md` §49). `device`, `feature` (`ospf`/`bgp`) and, for BGP, `vrf` (`default` or a name): closed values, the model never writes a command. The commands come from the reviewed catalogue `learn/catalogue.py` (IOS/IOS-XE only), pass `command_policy` again and become the signed `device_command` card; a reviewed plan may carry up to 16 commands (free-form proposals keep 5) |
| `get_bgp_learn_result` | content (C); offered when a result store and Genie exist | Pure read of a confirmed BGP learn (RAW handle, content opt-in checked on every call): parses only the summary and neighbors commands with Genie and returns one record per neighbour and address family plus the local AS and router ids (`learn/bgp_records.py`) |
| `propose_bgp_neighbor_detail` | content (C) for the output; offered with `propose_device_command` | **A proposal, never an execution.** One neighbour address (parsed as an IPv4/IPv6 literal, the command is rebuilt from it) and an optional `vrf`: the neighbour's policy and the total prefixes advertised and received (`| include Total number of prefixes`, read locally, not by Genie) |
| `summarize_interface_errors` | content (C); offered with `propose_device_command` when a result store exists | Pure read of the parsed rows (TextFSM) of a confirmed `show interfaces` run, content opt-in checked on every call (`doc/AI_TOOL_CHAIN.md` §54). The server counts an allow-list of error and drop counters (IOS, IOS-XR and NX-OS columns) and returns only the interfaces with a non-zero counter, worst first (one 20-row preview, the rest behind a handle), with packet counts, error rates and a `summary` (`clean` only when `complete`: output not cut, every command parsed). Optional `interface` (name or abbreviation, subinterfaces included). The model never reads the parsed rows; playbook `interface-errors-of-a-device` |
| `summarize_interface_utilization` | content (C); offered with `propose_device_command` when a result store exists | Pure read of the parsed rows (TextFSM) of a confirmed `show interfaces` run, content opt-in checked on every call (`doc/AI_TOOL_CHAIN.md` §56). The server computes rate in/out over the interface's BW as a percentage and returns every interface busiest first (one 20-row preview, the rest behind a handle). `only='neighbor_facing'` keeps the ports with a CDP/LLDP neighbour from `show cdp neighbors` / `show lldp neighbors` in the same handle (uplinks and downlinks); without that table it is an error, never "no uplinks". Rates are the device's 5-minute average. Playbook `interface-utilization-of-a-device` |
| `compare_bgp_learns` | content (C); offered when a result store and Genie exist | Pure read of two confirmed BGP learns of the same device (inventory source and device id) and scope: neighbours added or removed and one row per changed field, counters and uptimes ignored (`learn/bgp_compare.py`). A reading is the stored raw output (kept for hours). `detail=true` also replays both outputs through Genie's Ops class in the pyATS shim (`POST /v1/learn-replay`) and diffs the learned models |
| `list_config_backups` / `get_config_backup` | content (C), both; offered only with the content opt-in and `git.files:read` | Pure reads of a device's config backup in a `device_configs` git repository (`doc/AI_TOOL_CHAIN.md` §30). The path comes from the repository's `config_path_running` / `config_path_startup` template, never from the model; the text is redacted with the user's exact secrets and stored behind a handle; the answer carries the commit time and age |
| `search_config_backups` | content (C); offered with the other config backup tools (content opt-in and `git.files:read`) | Pure read: which backed-up configs contain a text or regular expression (`doc/AI_TOOL_CHAIN.md` §41). Files are found through the same path templates, the device is the `{device.name}` part of the path; the regex runs only in the killable child; matching lines are redacted from the whole file first; results say when they are partial or cut |
| `list_interfaces` | addresses (B) | The interfaces of one Nautobot device with their IP addresses, paged (`limit` at most 50, `offset`, `name_contains`): the way past the 100 interfaces `get_device` includes (`interfaces_truncated`) (`doc/AI_TOOL_CHAIN.md` §34). `applied_filters.device` is the device actually queried. Interface descriptions are free text: they need the content opt-in here and in `get_device` (`withheld_fields.interface_descriptions`) |
| `list_devices` / `get_device` / `list_locations` / `get_location` / `list_roles` / `list_statuses` / `list_tags` / `list_location_types` / `list_device_types` / `list_platforms` / `list_ip_addresses` / `list_prefixes` / `list_namespaces` / `get_next_free_ip` / `list_virtual_chassis` / `get_virtual_chassis` | none for names (roles, statuses, tags, types, platforms, namespaces, the location tree); inventory (B) for devices, virtual chassis (stacks) and location details; addresses (B) for device IPs and serials (also a stack's master and member addresses and serials) and for the whole of `list_ip_addresses`, `list_prefixes` and `get_next_free_ip`; content (C) for free text (interface, IP-address and prefix descriptions, cable labels) | Reads of the *documented* inventory in Nautobot as the calling user (`sources.nautobot:read`, first usable source), independent of the Batfish permission (`doc/AI_TOOL_CHAIN.md` §31). The queries are the shared library `libs/nautobot_read`. Fields the opt-ins do not release are left out and listed in `withheld_fields`; a field no rule names is never sent. Every list result carries `total` (rows matching in all; `total_exact` false = lower bound, `total_error` = count failed), so "how many" is one call with `limit=1` (`doc/AI_TOOL_CHAIN.md` §31). `get_next_free_ip` only reads: nothing is reserved |
| `query_result` | class of the stored result | Filter / project / page (`offset`) a stored table by handle; at most 20 rows |
| `fetch_slice` | class of the stored result | Page a stored table (rows) or text (characters, `next_offset`) by handle |
| `diff_results` | every class of both stored results (a handle needs all of them) | Compare two stored tables by handle. With `key` columns (dot paths) rows are matched and a changed row lists the differing fields; without a key whole rows are compared as a multiset. `ignore_fields` drops noisy top-level columns. Counts plus the differing rows (preview and a handle of its own). A key that is not unique is refused. Stored copies are redacted, so a value the redactor hid cannot be compared. A stored table that was cut (Batfish preview cap or store size limit) is marked `partial`; a diff that involves one says so, sets `complete: false` and `total_rows_exact: false` |
| `compare_filters` | addresses (B); content (C) as well, for the whole table and its handle, when the line text is included | Batfish's differential `compareFilters`: same-named filters of `snapshot` (newer, default newest) and `reference_snapshot` (older, required, must exist and differ) whose lines treat a common flow differently. Line numbers always, `Line_Action` for the newer line, and a derived `Reference_Line_Action` (Batfish returns no such column; only lines with differing actions are listed, so it is the opposite). `Reference_Line_Index` = `End of ACL` means the reference snapshot's implicit deny applied. `Line_Content` / `Reference_Line_Content` only with the content opt-in. An empty answer does not prove the ACLs match (an unknown filter name also returns nothing) |
| `differential_reachability` | addresses (B) | Batfish's differential `differentialReachability`: example flows that succeed in one snapshot but not the other, condensed to dispositions and paths for both sides (`in_snapshot`, `in_reference`). `dst_ip` is optional (omit it to look at every destination from the start node). No rows = no flow succeeds in only one snapshot; this includes flows that fail in both, so it does not show the traffic works (confirm with `check_reachability`) |
| `get_device_name_matches` | inventory (B); offered only when the user can read both Batfish and Nautobot | One device under both names: the Batfish node (config hostname, e.g. `lab`) and the Nautobot name (`LAB.local.zz`) (`doc/AI_TOOL_CHAIN.md` §33). Statuses per side: found / not_found (a miss, with close matches or the message) / ambiguous (with candidates) / no_access / unavailable (the system could not be asked: an outage or a bad answer, never "the device does not exist"); Batfish side also network_required / source_required / no_source / problem (the input was refused, with the message); Nautobot side also rate_limited. The Batfish tools and `get_device` already accept either spelling; this is the explicit lookup. Nautobot is asked only with the name given, so a device in another domain never stands in |
| `list_snapshot_devices` | inventory (B) for the devices; addresses (B) for the IP columns, then the whole table is addresses-class | One record per device of a snapshot (`doc/AI_TOOL_CHAIN.md` §37): `Node`, `Configuration_Format`, `Domain_Name` and, with the addresses opt-in, `IP_Count`, `IP_Count_Inactive` (distinct addresses), `Interfaces_With_IP` and a sample `IPs` (first 10). Named `nodes` that return no device are an error, not an empty list. A `summary` covers every device (`devices`, `by_configuration_format`, `devices_with_ips`, `ips`; `summary_complete` is false when a question was cut at the 5000-row cap). Without the addresses opt-in the `ipOwners` question is not asked. One permission check and one charge for the two questions; a failing IP question is named in `unavailable_sections` |
| `get_ip_owners` | addresses (B) | Flat `ipOwners` table: `Node`, `VRF`, `Interface`, `IP`, `Mask`, `Active`. `ip` (an address or prefix, parsed before it is sent) answers "who owns 10.1.2.3", `nodes` limits it (applied to the rows before the response cap: `ipOwners` has no node parameter; reads up to 50,000 rows), `duplicates_only` finds conflicts (with `nodes`, every owner of an address one of them owns). An empty table says what it does and does not mean. Large results use a handle |
| `get_snapshot_parse_issues` | addresses (B); content (C) as well, for the whole table and its handle, when config lines are included | What Batfish reported while reading a snapshot (`doc/AI_TOOL_CHAIN.md` §32): `fileParseStatus` (files that did not parse cleanly), `parseWarning` (unrecognised lines, grouped per file and message with line numbers and a count) and `initIssues` (problems building the model). One permission check and one rate-limit charge for the three questions; a question that fails is named in `unavailable_sections`, the others still answer. The offending config line (`Text`) and the issue `Details` only with the content opt-in. `summary_complete` is false (and `summary_cut_sections` names them) when an answer was cut at the preview row cap, so the counts are lower bounds. An empty answer says no problems were reported and does not claim to explain inactive interfaces |

Results above the preview size (20 rows) are stored in Redis behind a handle (4 hours, per user, 2 MB;
`results/store.py`). The class is checked again on every read, and values are redacted as data before they
are JSON-encoded (JSON turns newlines into `\n`, which hides line-anchored secrets from the patterns).

**Planned (not started):** a way to read a saved workflow other than the open one.

Rule for new tools: it is either a pure read or a proposal. A proposal never performs its
effect; execution proposals (device commands, workflow runs) are only carried out by the
confirmed-execution endpoint. A tool that cannot be classified as one of these two does not ship
in this feature. Names are `<verb>_<object>` (guard `tests/unit/test_ai_tool_naming.py`, over the tools of every
surface): reads use `get_`, `list_`, `find_`, `search_`, `summarize_`, `compare_`, `diff_`,
`differential_`, `check_`, `analyze_`, `describe_`, `preview_`, `query_`, `fetch_`, `resolve_`,
`parse_`, `render_` or `validate_`; every tool that proposes something starts with `propose_`, and
the one card that is not a proposal (`offer_config_download`) with `offer_`; no tool name starts
with `run`, `trigger`, `execute`, `start` or `delete`.

A description names the user's data switches in **one closing sentence** that starts "Needs ..." and names every
switch the answer needs ("Needs no switch; ..." when part of the answer is always shown); no other sentence names a
data switch and no description says "opt-in". A tool that needs no switch is on the reviewed `EXEMPT` list with its
reason (guard `tests/unit/test_ai_switch_clauses.py`, over the tools of every surface; the result tools leave their
rule to `RESULT_HANDLES_PROMPT`).

### 3.6 Proposals and the diff UI

A proposal is an SSE `proposal` event: for a template `{kind: "template", content, summary,
warnings}`, for a workflow `{kind: "workflow", canvas_nodes, canvas_edges, canvas_groups,
static_attributes, changes, warnings, summary}`.

- The UI shows a diff (line diff for templates; a change list for workflows - added / removed /
  changed steps with a config diff, added / removed edges) and **Apply / Reject**.
- **Apply writes into the open editor or canvas as unsaved state** (decision 8). The user reviews it
  there and uses the normal **Save**, which re-runs the server-side validation and goes through
  `WorkflowChange` auditing and git versioning. The backend has no "apply proposal" endpoint, so
  there is exactly one write path.
- Staleness is a warning, not a block: the card compares a fingerprint (workflows) or the content
  (templates) from when the turn started with the current editor and says applying will overwrite
  edits made meanwhile.
- A workflow proposal is **never emitted while validation errors remain**: they go back to the model,
  which must fix and re-propose (stricter than the external path, which only refuses Tier 2 drift).
  Warnings are shown on the card.
- References must be real ids/names obtained from tools, never invented - Tier 2 validation enforces
  it (`doc/ai_collaboration/AI_DEFAULTS.md` thinking, applied to the in-app path).

### 3.7 Explain & query features

- **Run debugging:** the model reads run metadata → failed step result → run events,
  and explains cause and likely fix. Read-only; built as a panel on the runs page (§14).
- **Workflow/template explanation:** "what does this do" over the in-context definition.
- **Inventory questions:** resolved via `resolve_inventory` + `get_device_attributes`;
  bounded by device-count caps, and the answer must say when it was truncated. Built as a panel on
  the inventory page (§15).

## 4. Data sharing — opt-in only

**Anything beyond the assistant's own working material is sent to the model only if the user
has explicitly opted in.** Config backups and command output can contain passwords, keys,
SNMP communities and other secrets, so the default is "off" for everything that comes from
devices or runs.

### 4.1 Data classes

| Class | Examples | Default |
|-------|----------|---------|
| **A. Definitions** | Step catalogue/schemas, workflow definitions and canvas, template content and variable names, credential/repo *names and ids* | Sent (needed for the feature to work). Credential secrets are never in this class. |
| **B. Inventory & attributes** | Device names, Nautobot attributes, resolved inventories | **Opt-in**, split into a base switch (basics) and three categories that each need their own switch on top (§16) |
| **C. Content data** | Config backups, command output, parsed output, generated artifacts, step `content` results, run logs/events, step error text (may echo output) | **Opt-in** |
| **E. Report data** | Values collected by Store for Report steps: query results and stored report snapshots (§20). Dataset and field *names and types* are class A and always visible; field sample values are never sent | **Opt-in**, own switch `share_report_data`, independent of B and C |
| **D. Secrets** | Decrypted credentials, vault values, keys | **Never sent**, not even with opt-in |

Class A still passes through the redaction layer, because a template or workflow config can
contain a pasted secret.

### 4.2 Rules

1. **Per-user, default off.** Stored in `user_ai_settings` as `share_inventory_data` (B base),
   `share_device_addresses`, `share_custom_fields`, `share_config_context` (B categories, §16) and
   `share_content_data` (C) and `share_report_data` (report values, §20). Independent switches; C does not
   imply B, and a B category does nothing without the B base switch.
2. **Visible and session-scoped.** The assistant panel shows which classes are currently
   enabled for the active provider (and which provider, so a user can tell a local Ollama from
   a remote API). The user can turn a class off at any time; it takes effect on the next turn.
   The server is stateless and the browser re-sends the history each turn, so two more rules hold
   (AT3-02, decision D3): the server redacts the re-sent history with the request's `Redactor`
   (`chat_service.redact_history`, one token table with the prompt and the tool results), as it does
   when a conversation is saved; and a settings save that turns a `share_*` switch off, or changes
   the provider or its base URL, clears the open conversations in the browser with a toast that says
   why (`use-ai-settings-mutations.ts`; saved conversations are kept). Remaining limit: redaction
   removes secrets, not class B/C facts an earlier answer quoted; clearing the session is what
   keeps those from being re-sent.
3. **Enforced server-side in the tool layer, not in the UI.** Every tool that can return class
   B or C data checks the calling user's setting and, if not opted in, returns a structured
   `not_shared` result (telling the model the user has not enabled it, so it can ask the user
   instead of failing silently). The same applies to context builders (§3.4): a run-explanation
   context contains metadata only unless C is enabled.
4. **Opt-in is not a guarantee of safety.** Tool output (classes A–C) goes through the redaction
   pipeline in §4.3 before it reaches the model. This reduces risk; it cannot prove absence of
   secrets. The enable dialog says so.
5. **Truncation.** Class C is truncated with an explicit marker; the model must say when its
   answer is based on truncated data.
6. **No proposals leak C.** A proposal diff may be shown to the user, but class C content must not
   be echoed into a proposal destined for persistence unless it was part of the user's own prompt.
7. **Tests:** a unit test per B/C tool asserting `not_shared` when opted out, and an
   injection-style corpus asserting redaction.

### 4.3 Redaction pipeline

Reuse what the app already has, and add only the missing free-text layer. What exists today
(`services/workflow_context/secret_fields.py`, `services/git/scrub.py`):

| Layer | Handles | Reusable for the assistant? |
|-------|---------|-----------------------------|
| `redact_secrets_in_data` — key-name matching (`password`, `secret`, `token`, `community`, `passphrase`, `api_key`, `*_password`, ...) and `SECRET_BAG_PATHS` | Structured JSON/dicts (attributes, parsed output) | **Yes**, as is, for every dict/list tool result |
| Sealed-envelope redaction | Sealed attribute leaves | **Yes**, same call |
| Run-secret exact-match scrub | Secrets unwrapped during a run | **Only inside a run scope.** The assistant runs outside one, so this layer is a no-op for it. Do not pretend otherwise. |
| `scrub_url_credentials` | `scheme://user:token@host` in free text | **Yes**, applied to all strings |

What does **not** exist: scrubbing secrets inside *free text* such as a `show running-config`
dump, which is the main class-C case. New module `services/ai_assistant/redaction.py` adds a
small, conservative, ordered set of regexes for text, replacing only the secret part with a
**restorable token** (`__SECRET_n__`, see §10) and keeping the surrounding line so the model can
still reason about the config:

Work is linear and bounded (S5-01): Jinja spans and PEM blocks are located once per text with
`str.find`; every other pattern is line-bounded (a keyword must sit within 200 characters of its
anchor, so a secret further away on the same line is not matched - best-effort); one `Redactor`
refuses more than `MAX_REDACT_CHARS_PER_REQUEST` (1 000 000) characters (HTTP 413 /
`AiConversationTooLargeError`); saved conversations are rejected on raw size before redaction; the
run-artifact tool redacts only the shown window, off the event loop.

- PEM/private-key blocks (`-----BEGIN ... PRIVATE KEY-----` through `END`)
- Cisco-style secrets: `enable secret|password <n> <value>`, `username ... (password|secret) <n> <value>`,
  `key <n> <value>` (tacacs/radius), `password <n> <value>` on line/aaa lines — every type
  (0/5/7/8/9), since types 0 and 7 are plaintext/reversible and 5/8/9 are hashes that still
  enable offline cracking
- `snmp-server community <value>`, SNMPv3 `auth|priv <algo> <value>`
- Routing-protocol / NTP / HSRP auth keys: `authentication-key`, `message-digest-key <n> md5 <value>`,
  `ntp authentication-key <n> md5 <value>`, `standby ... authentication <value>`
- Generic `(password|secret|token|api[_-]?key|passphrase)\s*[:=]\s*\S+` assignments
- `Authorization: Bearer|Basic <value>` and similar header values

Design rules: patterns live in one tuple of compiled regexes with a name and a test fixture
each; false positives are acceptable (a redacted non-secret costs little), false negatives are
the risk; the module must be pure and fast (bounded input, no catastrophic backtracking —
cap line length before matching). Because the existing structured redactor and this text
redactor are independent mechanisms, both run on every class A–C tool result: structured data
first, then every remaining string leaf through the text redactor.

Because the tokens are restorable, an edit never corrupts a secret: a proposal that keeps a token gets
the original value back, one that deletes it removes the value. Structured step configs use
`tokenize_data` / `restore_data` (secret-named keys and sealed envelopes become tokens too). The
structured redactor's literal `***REDACTED***` marker is never persisted: any proposal containing it
is rejected.

The regex set and its fixtures exist (`tests/unit/test_ai_redaction.py`); phase 6 added a
multi-vendor corpus and more patterns (§17). Not in v1 (documented
gaps): registering the user's own credential secrets for exact-match scrubbing, and
ML/entropy-based detection.

## 5. Security & privacy

| Concern | Mitigation |
|---------|-----------|
| Key theft | Per-user, encrypted, write-only API, redaction registration, never logged |
| Secrets in prompts | No tool returns decrypted credentials; run-scoped redaction applied to tool output before it reaches the model |
| Prompt injection | No tool writes or executes by itself; writes and executions are proposals the user confirms on screen, with the real command/devices shown; execution re-checks policy, rights and the operator switch server-side (principle 3, `doc/AI_TOOL_CHAIN.md` §13) |
| Data exfiltration to a 3rd-party LLM | Opt-in only for device-derived data (§4); active provider and enabled data classes shown in the panel; Ollama as the local option |
| SSRF | Server URL through `safe_urls` at save and before every call, no redirects, no new bypass (loopback needs `ALLOW_LOOPBACK_SOURCE_URLS`); https required for a key outside development |
| Cost / runaway loops | Step, token and time caps; per-user rate limit |
| Error leakage | 5xx via `raise_internal_server_error`; provider error bodies mapped, not echoed raw |
| Audit | Log (not store content): user, surface, provider/model, tool names, token usage. Applied changes are audited by the existing `WorkflowChange` path |

## 6. Frontend

- Feature dir `components/features/ai-assistant/` (`components/`, `hooks/`, `store/`, `types/`, `utils/`).
- One reusable `AssistantPanel` (chat, tool-activity disclosure, proposal card with diff),
  mounted by each surface with a `surface` + context ref. Surfaces: template editor,
  workflow canvas, runs page, inventory page, reports page and the full-page **Ask the Net** (`/ask-the-net`,
  surface `general`, `components/features/ask-the-net/`).
- Assistant messages are rendered as Markdown through `assistant-message-text.tsx` -> `components/ui/markdown-view.tsx`
  (no raw HTML, images blocked, safe links); user messages stay literal text.
- Settings → **AI Assistant** (per-user): enable switch, provider, model, base URL, key, test
  connection, data-sharing switches.
- **Visibility gate:** one hook, `useAiAssistantAvailable()` (TanStack Query on `/ai/status`),
  is the only way a surface decides whether to render assistant UI. When it reports
  unavailable, nothing assistant-related is rendered — no panel, no button, no empty placeholder.
- Server state through TanStack Query hooks + `queryKeys`; the stream itself via a small
  dedicated hook (`use-assistant-chat.ts`; the SSE read loop is `readSseEvents`, every `proposal` event goes through
  `utils/proposal-parsers.ts::parseProposal`, and a card that cannot be read, or of an unknown kind, is an **error line** on the
  reply, never a silent drop or a card that crashes the panel) since it is not request/response. The panel draws a proposal with
  `components/proposal-card.tsx` (one switch over the kind; the shared footers are in `proposal-card-parts.tsx`: `ProposalDecision` (Apply/Reject, editor cards) and `ConfirmFooter` / `ExpiredAlert` (Run/Generate, the three signed-token cards: device command, workflow run, report run); `line-diff-view.tsx` draws the diff of the template and workflow-notes cards; `utils/proposal-expiry.ts` is the one `isExpired`). The chat state itself
  (messages, draft, open state) lives in an in-memory session store, and the panel header offers Save
  and a Saved-conversations dialog (§18).
- Shadcn UI components only. **Diff view (agreed: simple, library-based):** use a small
  text-diff library (`diff`, i.e. jsdiff 9.x - pure JS, no UI, ships its own types) and
  render the result ourselves with Tailwind tokens (`bg-background`, destructive/success
  tokens — no arbitrary colors). Templates: line diff (`diffLines`) of old vs. proposed
  content, with changed lines highlighted. Canvas: structural diff keyed by node id (added /
  removed / changed nodes and edges listed as a readable change list; changed config fields
  shown as before/after, text-valued fields through the same line diff). No Monaco diff editor
  in v1, no side-by-side canvas rendering.

## 7. Data model (sketch)

- `user_ai_settings`: `user_id` (unique), `provider`, `model`, `base_url`,
  `enabled` (bool, default false), `api_key_encrypted` (JSON map provider -> Fernet token),
  `share_inventory_data`, `share_device_addresses`, `share_custom_fields`, `share_config_context`,
  `share_content_data`, `share_report_data` (bool, default false each), timestamps.
- `ai_conversations` (§18): `user_id` (FK, cascade), `surface`, `subject_key`, `title`, `messages`
  (JSON, redacted display messages), timestamps. Rows exist only after the user presses Save; the
  chat itself stays stateless on the server.

## 8. Permissions

One new permission, `ai_assistant:use`, added to `rbac_seed.DEFAULT_PERMISSIONS` (and therefore
undeletable, R4). `admin` has it automatically; it is **not** granted to any other role by the
seed (custom role names are not known at seed time), so an admin grants it to the roles that already
hold `workflows:write` or `templates:write` - the people who author things - and not to
viewer/read-only roles. It is deliberately *not* implied by those permissions, so an admin
can switch the assistant off for a role without touching editing rights. The assistant adds no
authority: each tool additionally enforces the underlying permission (`workflows:read`,
`templates:read`, `workflows:write` for applying, ...), so it can never exceed what the user
could do by hand. P2 (grant only what you hold) applies as usual when granting it.

## 9. Phased plan

1. **Foundation** *(done)* (gated on the SSE check, §13 decision 6): provider interface + Anthropic adapter, `user_ai_settings`, settings UI incl. data-sharing switches,
   test connection, rate limiting, SSE endpoint with a plain chat (no tools).
2. **Tool loop + template assistant** *(done)*: agent loop, read tools, `render_template`,
   `propose_template`, diff/apply UI in the template editor. Smallest slice that proves the
   whole architecture.
3. **Gemini + openai_compat adapters** *(done)*: same tools, contract tests across all providers.
4. **Workflow canvas assistant** *(done)*: step catalogue and reference tools, `propose_workflow`
   with the validation feedback loop, change-list diff.
5. **Explain & query** *(done)*: run explainer with opt-in enforcement (§14), inventory assistant (§15).
6. **Hardening** *(done, §17)*: audit trail, truncation behaviour, tool-event hints, sharing
   confirmation, redaction corpus, injection test corpus.

Testing: provider adapters against recorded fixtures; the agent loop against a scripted
fake provider (deterministic tool-call sequences); tools as ordinary service tests; a small
set of live smoke tests (opt-in, like `tests/integration`) per provider.

## 10. Phase 2 design — tool loop + template assistant

Grounded in how the template editor works today: **the editor holds all state in the browser**
(content, variables, test-device data) and may be unsaved, so the template surface sends its
*current* state with each chat turn instead of the server loading a saved row.

**Data rule for phase 2 (conservative, no class B/C values reach the model).** The editor's
variables split cleanly on `isAutoFilled`: *custom* variables are user-authored (class A) and are
sent with values; *auto-filled* ones (`device`, `nautobot`, `command(s)`, `parsed`, `batfish`,
`run_input`) hold device/run data (class B/C) and are sent **by name only**, never with values,
even if the opt-in switches are on. `is_auto` is advisory: it keeps device variables out of the prompt
for the unmodified client, but the server cannot verify it, and any value sent is still redacted. Their shape is documented in a curated reference
(`get_template_reference`) distilled from the editor's Jinja help, so the model can write correct
paths without seeing data. Honouring the opt-in switches for these values is deferred until the
redaction module has been proven (§4.3).

**Neutral turn model.** `ChatMessage` gains `tool_calls`, `tool_results` and an opaque
`raw` (the provider's own assistant content blocks, e.g. thinking blocks, echoed back unchanged
within one request — required by Anthropic when continuing after a tool call). The tool loop runs
entirely server-side inside one request; the client history stays plain text.

**Agent loop** (`services/ai_assistant/agent_loop.py`): max 8 tool steps per turn and 300 s wall clock on every surface (`MAX_TURN_SECONDS`, also while a model call streams: each stream event is awaited under what is left, a stalled call is closed); a refusal, a
`max_tokens` cut-off or a step-limit hit become `error` events; tool exceptions never reach the
client (generic tool error result + server log); tool inputs validated with Pydantic; tool output
capped and redacted.

**Tools (all permission-checked as the calling user, all read-only or proposal-only):**

| Tool | Class | Purpose |
|------|-------|---------|
| `get_template_reference` | A | Curated Jinja/namespace reference (what `device`, `nautobot`, `commands`, `parsed.*`, `run_input` contain) |
| `list_templates` / `get_template` | A | Existing saved templates as examples (needs `templates:read`) |
| `render_template` | A | Render editor content (or given content) with *custom* variables + model-supplied sample data; withheld variables render as `<<name>>` and are reported |
| `propose_template` | proposal | Syntax check + trial render; on success emits a `proposal` event. Never persists |

**Redaction (pulled forward from phase 6 for what phase 2 sends).** Template source and custom
variable values are class A but can contain pasted secrets. A text redactor replaces secrets with
**restorable tokens** (`__SECRET_1__`), and `propose_template` restores them, so redaction never
corrupts an edit: if the model keeps the token the original secret line round-trips; if it deletes
it the secret is gone. Only the tokens issued while the editor state was redacted come back
(`Redactor.issuing` / `restore_issued`, scope `template_editor`): a token from another template read
with `get_template`, or from any tool result, is refused (`SecretRelocationError` → `is_error`), so a
secret cannot move from one template into another (AT3-01). Patterns are the §4.3 set (PEM blocks, Cisco `enable|username` secrets,
tacacs/radius keys, SNMP communities/v3 keys, routing/NTP/HSRP keys, generic `password=` style
assignments, bearer/basic headers) and never touch Jinja expressions (`{{ ... }}`).

**Proposal flow.** `propose_template` → SSE `proposal` event → the editor shows a line diff
(jsdiff) against its *current* buffer with Apply/Reject. Apply writes into the **unsaved editor
buffer** only; the user saves with the normal Save. If the buffer changed since the turn started,
the card says applying will overwrite those edits.

**UI.** An "AI Assistant" button in the template editor toggles an inline right-hand panel, rendered
only when `useAiAssistantAvailable()` is true. Tool activity shows as collapsed one-line chips.

## 11. Phase 4 design — workflow canvas assistant

Grounded in the existing external-AI path (`ai_workflow_apply.py`, `WorkflowValidationService`
tiers 1–4, `contributing-data/workflow-gallery/*.json`) and the builder's client-side canvas state.

**Compact plan, server-side expansion.** A persisted canvas node carries ~20 fields (denormalized
registry data, `measured`, `stepUuid`, positions...) and edges have a fixed id/handle scheme. Asking a
model to emit that JSON is fragile, so the model works in a compact vocabulary and the server expands it:

- node: `{id, kind, title?, config, disabled?}` — `kind` is a registry step id, `config` its
  `pluginConfig`.
- edge: `{from, outcome, to}` — `outcome` must be one of the step's registry outcomes.
- `static_attributes`: the existing `StaticAttributeDef` list, passed through.

The model always sends the **complete** plan (full replacement, like the external path). The server
merges it onto the canvas the client sent: an existing node id with the same `kind` keeps its position,
size, `stepUuid` and everything the model did not touch; new nodes are built from the registry and
placed next to their parent; unchanged edges keep their waypoints/style; canvas decorations (labels,
notes, backgrounds, funnels) and groups pass through untouched (groups are repaired like
`WorkflowService._repair_orphan_groups`).

**Validation loop (the main quality lever).** `propose_workflow` expands the plan and runs
`WorkflowValidationService` (Tier 1 schema, Tier 2 references, Tier 3 capability flow, Tier 4
attribute-path wiring) as the calling user. Any *error* is returned to the model as a tool error
(with node ids and codes) so it fixes and re-proposes; **no proposal is emitted while errors remain**.
Warnings are carried on the proposal. This is stricter than the external path, which only refuses
Tier 2 drift, and matches the run-time gate (`RunService` refuses Tier 1–3 errors anyway).

**Context sent each turn (client → server):** the raw canvas (`canvas_nodes`, `canvas_edges`,
`canvas_groups`, `static_attributes`) — the server builds the model's compact view, so formats cannot
drift. Caps: 300 nodes, 600 edges. Step configs are class A (workflow definition) but pass through
redaction; secret-named keys and sealed envelopes are **tokenised and restored** on propose, so an edit
can never overwrite a real secret with a placeholder (`Redactor.tokenize_data` / `restore_data`).
Each token is bound to the step (node id, or `static_attributes`) and field it came from: moving it to
another field or copying it into a new or renamed step raises `SecretRelocationError`, which the tool
returns to the model as a plan error. The user types a secret into a new step by hand.

**Tools (all permission-checked as the calling user, read-only or proposal-only):**

| Tool | Class | Purpose |
|------|-------|---------|
| `get_workflow_reference` | A | Authoring rules: node/edge model, outcomes, capability flow, fan-out/fan-in, static attributes, conventions |
| `get_workflow_recipes` | A | Recipes for recurring requests (devices from an inventory, ask for a device, attributes, onboarding) and silent-failure pitfalls (Batfish rename, TextFSM index) |
| `list_steps` / `get_step_schema` | A | Step catalogue from the registry; full config schema, outcomes, capabilities for one step |
| `list_references` | A | Credentials (id/name/type only, never secrets), git repositories, sources, saved inventories — so references are real, never invented |
| `get_glossary` | A | The step an administrator-defined nickname means (whole-name match, `did_you_mean` names on a miss, stale when the step is gone or the word is now a real step name); see §15 "Workflow step aliases" |
| `validate_workflow` | A | Run the tiers on a plan without proposing |
| `propose_workflow` | proposal | Expand + validate; emits the `proposal` event with a change summary |
| `get_workflow_notes` | A | The wiki of the open workflow, secrets and (unless shared) addresses as tokens; §24 |
| `get_wiki_template` | A | The standard wiki structure, how to fill it and an example; §24 |
| `propose_workflow_notes` | proposal | Complete new notes; emits a `workflow_notes` proposal that the user saves with a click; §24 |

**Recipes.** `knowledge/workflow_recipes.md` is the in-app counterpart of
`doc/ai_collaboration/AI_VOCABULARY.md`: the same confirmed phrase -> wiring mappings, minus the
host-script and propose-in-chat mechanics (the in-app path has `list_references` and diff review
instead). The two files are maintained separately; when a recipe is confirmed or corrected, update
both. Recipes never replace `get_step_schema`; they say which steps and wiring a phrase usually means.

**Recipe or alias?** A recipe is product knowledge reviewed in git (wiring, pitfalls). A nickname for
a step that matches neither its id nor its display name is an admin-managed *step alias* instead
(§15, "Workflow step aliases"): one word to one step id, never wiring or config.

**Not in phase 4:** running a workflow, editing workflow metadata (name/folder/visibility), notes,
creating schedules, canvas groups beyond preserving existing ones.

**Proposal flow.** The card lists added / removed / changed steps (changed ones with a before/after
config diff) and added / removed edges, with validation warnings. **Apply** loads the merged canvas into
the open builder as **unsaved** state (`applyLoadedCanvas` + mark dirty); the user reviews it on the
canvas and saves with the normal Save, which also runs the server-side validation again.

## 12. Implementation status

**Phase 1 (settings, Claude adapter, SSE chat) - verified by the product owner with a real key:**

- Backend: `core/models/user_ai_settings.py`, `repositories/user_ai_settings_repository.py`,
  `services/ai_assistant/` (settings, chat, providers, prompts), `routers/ai_assistant/`
  (`GET /ai/status`, `GET|PATCH /ai/settings`, `POST /ai/settings/test`, `POST /ai/chat`),
  permission `ai_assistant:use`.
- Frontend: `components/features/ai-assistant/` (SSE parser, `useAssistantChat`,
  `AssistantPanel`, `useAiAssistantAvailable`), Settings → AI Assistant section.
- SSE through the Next.js dev proxy verified with a probe endpoint (incremental delivery, no
  gzip buffering). **Not yet verified for a production build / Docker ingress.**
- Key storage is Fernet only (`EncryptionService`); OpenBao storage is deferred.
- Data-sharing enforcement did not exist yet in this phase (no class B/C tool); it was added in
  phase 5 (§14, §16).
- Not done: server-side `fallbacks` for refusals (a refusal is reported as a clear error).

**Phase 2 (template assistant) - verified by the product owner with a real key:**

- Backend: `services/ai_assistant/` gained `redaction.py` (restorable-token redactor, 26 tests),
  `agent_loop.py` + `tools/base.py` (tool loop, one choke point for validation/redaction/size
  caps), `tools/template_tools.py` (5 tools), `template_render.py` (lenient sandboxed render),
  `template_reader.py` (per-call DB session + RBAC), `surfaces.py` (prompt + toolbox per surface),
  `knowledge/template_reference.md`. The Anthropic adapter now does tool use, echoing the
  provider's raw blocks. `POST /ai/chat` accepts an optional `context` (template editor state).
- Frontend: tool-activity chips, `proposal` events, `TemplateProposalCard` (line diff via `diff`
  9.x), "AI Assistant" button + inline panel in the template editor, gated by
  `useAiAssistantAvailable()`. Apply writes into the **unsaved** editor buffer.
- Verified: backend unit tests (adapter tested against real SDK message types), frontend
  vitest/tsc/eslint, and by the product owner: template Q&A and added lines through a proposal.
- Trial renders run in a killable child process with CPU / memory limits and a 5 s timeout
  (`render_isolated.py`), and the sandbox caps `*` / `**` results.
- Known limits: only the template
  *content* is proposable (not variables/options); the template surface still sends no class B/C
  data (device and run variables by name only), so the opt-in switches do not apply to it.

**Phase 3 (Gemini + OpenAI-compatible):**

- Adapters: `providers/gemini_provider.py` (Gemini API `generateContent`, `streamGenerateContent`
  over SSE, `x-goog-api-key` header, tools via `parametersJsonSchema`, the model's `parts` echoed back
  unchanged for thought signatures) and `providers/openai_compat_provider.py` (`/chat/completions`
  SSE, tool-call fragment assembly, optional key). Both on `httpx` with a shared `http_common.py`
  (neutral error mapping, SSE reading, **no redirects followed**); a contract test suite runs the same
  expectations against both (`tests/unit/test_ai_http_providers.py`, `httpx.MockTransport`).
- Why `generateContent` and not Gemini's newer Interactions API: Google documents `generateContent`
  as "fully supported" (no deprecation announced) and the stateless tool loop maps onto it directly.
  Revisit if Google deprecates it.
- Gemini models offered: `gemini-3.8-flash` (default), `gemini-3.5-flash-lite`,
  `gemini-3.1-pro-preview` (preview). Which ones a free-tier key may call is unknown; a 429/quota
  error shows the neutral rate-limit message. OpenAI-compatible takes a **free-text model**.
- **One key per provider** (individually encrypted, JSON map in the existing column; the earlier single
  token is still read). Switching provider no longer makes another provider's key look valid.
  `configured` replaces "has a key" as the readiness test: a key for hosted providers, a server URL +
  model for OpenAI-compatible (the key is optional there).
- **SSRF decision:** no new bypass for local servers. The server URL goes through `core.safe_urls`
  (via `base_url_policy.py`) when saved and again before every call; a server on the backend's own
  machine (`localhost`) is reachable only when `ALLOW_LOOPBACK_SOURCE_URLS` is enabled, a LAN host
  (RFC1918) just works. Outside development an API key is only sent over https.
- **Transient failures:** the httpx adapters retry HTTP 500/502/503/504 and connection errors up to twice
  (1 s, 2 s) *before* any output is streamed, never 429 (quota). Error messages now carry the HTTP status
  and the provider's short error category (e.g. `HTTP 503 UNAVAILABLE`) but never its free text.
  Observed in real use: `gemini-3.8-flash` answered 503 on a free-tier key while `gemini-3.5-flash-lite`
  worked; cause not established (a 503 is server-side, not the usual free-tier signal).
- Verified by the product owner (2026-10-10): real Anthropic, Gemini and Ollama turns work.

**Phase 4 (workflow canvas assistant):**

- Backend: `workflow_expand.py` (compact plan <-> persisted canvas: registry-built nodes, layout next to
  parents, edge id/handle scheme, position/uuid/waypoint preservation, decoration + group pass-through,
  change summary), `tools/workflow_tools.py` (7 tools), `workflow_reader.py` (per-call DB sessions,
  RBAC-checked reference lists, validation as the calling user), `knowledge/workflow_reference.md`, `knowledge/workflow_recipes.md`,
  `Redactor.tokenize_data/restore_data` (secrets in step configs round-trip), tool schemas are inlined
  (no `$ref`) for every provider. `POST /ai/chat` accepts `context.surface == "workflow_editor"`.
- Frontend: "AI Assistant" button + side panel in the workflow builder (only while the assistant is
  available), `WorkflowProposalCard` (added / removed / changed steps with config diff, edges, warnings,
  stale-canvas notice), Apply loads the merged canvas as **unsaved** state via the same path as opening
  a workflow.
- Verified: unit tests (expansion, tools, router, redaction); the real `WorkflowValidationService` accepts
  a correct expanded plan and returns the Tier 3 `missing_capability` / Tier 2 `source_not_found` errors
  for broken ones; reference lists and permission checks against the real dev DB.
- Not verified: a real model driving the loop (plan quality with Haiku / Flash-Lite on non-trivial
  workflows is unknown), the UI in a browser, and apply/undo behaviour on a large canvas.
- Known limits: `stop-here` inside a fan-out branch is only rejected at save time (`WorkflowService`),
  not by the proposal validation; canvas groups are preserved but not created; workflow metadata
  (name, folder, notes, schedules) is out of scope.

**Reports assistant (2026-10-12).** Built after phase 6 and tracked in §20: surface `reports`, tools
`list_datasets`, `describe_dataset`, `run_query` (now `preview_report_query`), `list_reports`, `get_report_results`, `propose_query`, the
opt-in `share_report_data`, and report-template awareness in the template editor surface. Not verified with a
real model beyond two reports the product owner created with it.

## 13. Decisions and open questions

Decided (2026-10-10):

1. **Adapters vs. LiteLLM:** thin hand-written adapters.
2. **Storage:** dedicated `user_ai_settings` table.
3. **History:** the chat request is stateless and client-held. The panel keeps its session in memory
   while the user works and loses it on reload or sign-out (§18); the user can save a conversation
   on the server explicitly (decision 18).
4. **Data sharing:** opt-in only for anything device- or run-derived (§4). Config backups and
   command output may contain secrets.
5. **Permission:** `ai_assistant:use`. `admin` has it automatically; an admin grants it to the roles
   that hold `workflows:write` or `templates:write` (§8).
6. **SSE through the Next.js proxy:** must be verified without buffering *before* we commit to
   SSE; this was the first task of phase 1. `frontend/src/lib/api-proxy.ts` returns non-JSON
   responses as `new NextResponse(response.body, ...)` (streamed, not buffered), and a probe
   `text/event-stream` endpoint confirmed incremental delivery through the **dev** server with and
   without `Accept-Encoding: gzip`; chat works in real use. **Not verified:** a production build or a
   reverse proxy / ingress (see `docker/DOCKER.md`). Fallback if it buffers: a dedicated streaming
   route handler, or polling.
7. **Providers equal:** no per-model handling. Gemini's free tier is for testing; its limits are
   unknown, so quota errors must degrade gracefully (§3.1).
8. **Applying a canvas proposal:** apply into the **open editor state, unsaved**. The user then
   reviews it on the canvas and uses the normal Save (with its validation, `WorkflowChange`
   audit and git versioning), and normal undo applies. This keeps exactly one persistence path
   and makes "Apply" low-stakes. Template proposals follow the same rule (applied into the
   editor buffer, saved by the user).

Decided (2026-10-10, second round):

9. **Redaction** (refined by decision 12): layered pipeline (§4.3) — reuse the existing structured redactor and URL scrub,
   add a conservative free-text regex layer for config text. The existing run-secret exact-match
   layer does not apply outside a run.
10. **Step error text:** treated as sensitive (class C) for now.
11. **Diff view:** simple, built on a diff library (jsdiff), rendered with our own Tailwind/Shadcn
   styling (§6).

Decided (2026-10-10, later rounds):

12. **Redaction:** restorable tokens instead of a literal marker (§4.3, §10); structured configs
    via `tokenize_data` / `restore_data`.
13. **Providers:** hand-written adapters on `httpx` for Gemini (`generateContent`, not the newer
    Interactions API) and OpenAI-compatible; official SDK for Anthropic; one key per provider; no SSRF
    bypass for local servers (§3.2, §12).
14. **Workflow authoring:** compact plan expanded and validated server-side; no proposal while errors
    remain (§11).

Decided (2026-10-10, phase 5):

15. **Opt-in is enforced in the tool layer** through `SharingPolicy` on `ToolContext` (§14); the
    result carries a `{"not_shared": ...}` marker so the model can tell the user what to enable.
16. **Device names are class B.** With inventory sharing off, tools show `device-1`, `device-2`
    (stable within one request) so a failure can still be discussed per device; the real name is
    not accepted as a `device` filter either.
17. **Run `run_inputs` and every error text are class C**; `error_category` and `error_id` are
    metadata and always shown.

Decided (2026-10-10, sessions):

18. **Sessions and saving (§18):** the panel session lives in an in-memory store keyed by surface and
    subject, and a running turn is cancelled when the user leaves. A conversation is saved
    server-side only on an explicit Save, redacted, with proposals reduced to a summary.

Still open:

- Read-only Nautobot GraphQL queries for open questions ("which devices are in City A?"); see
  `doc/OPEN_TODOS.md` "AI assistant: Nautobot GraphQL queries".
- Inventory assistant follow-ups (§15): awareness of the unsaved filter being built and the loaded
  inventory. (Proposing a filter was built 2026-10-28, see §15.)
- Keeping a session across a full reload (not done on purpose: messages may hold device or run
  data, so nothing is written to browser storage).
- A wider real-world redaction corpus (add a case to `test_ai_redaction_corpus.py` whenever a leak is found).
- Whether to register the user's credential secrets for exact-match scrubbing later.
- Production verification of SSE behind the real ingress, and of the workflow assistant path with a
  real model (see §12 "Not verified"). Gemini and Ollama work (product owner, 2026-10-10).
- Cause of the `gemini-3.8-flash` HTTP 503 seen on a free-tier key (retry + clearer errors added; cause
  not established).

## 14. Phase 5 design - run explainer and opt-in enforcement

**Surface.** `POST /ai/chat` accepts `context = {surface: "run_viewer", run_id?}`. The runs page
(`/workflows/runs`) shows an "AI Assistant" button (only while the assistant is available) that opens
a side panel; the context carries the open run (`activeRunId`), so the model starts on the right run
and can still be asked about another id. The surface is read-only: no proposal tool, no execution.

**Opt-in enforcement (`services/ai_assistant/data_sharing.py`).** The router builds a `SharingPolicy`
from the user's saved `share_inventory_data` / `share_content_data` on every chat request and the
session puts it on `ToolContext.sharing`, so switching a setting takes effect on the next turn.
Tools call `gated(policy, DataClass.X, value)`; off means the value is replaced by
`{"not_shared": "<class>", "message": ...}`. Classification of what the run tools return:

| Always shown (metadata) | Class B (inventory) | Class C (content) |
|---|---|---|
| run / step status, timings, `error_category`, `error_id`, step type + name, outcome names, capabilities, command success flag, artifact ids, attribute group and parsed key *names* | device names (else `device-N`), `attributes` values | `error_message` (run, step, group), device `errors`, command `summary`, `parsed` values, `run_inputs`, command text, event `message`, artifact text |

The tool output is then redacted twice: `Redactor.redact_data` on structured results (secret-named
keys, sealed envelopes, then every string leaf through the text redactor) and the text redactor again
in the `Toolbox` choke point. The panel header shows the provider and the enabled classes
(`DataSharingNotice`), with a link to the settings.

**Known limits (by design).** Class C text (errors, event messages, command summaries, artifact text)
often contains hostnames and IPs; the `device-N` substitution applies to structured fields only, so
enabling content sharing alone can still reveal device names. `get_run_workflow` is class A (§4.1,
same as the workflow-editor surface): step configs can hold device names or filters, so it is not
gated. Labels are seeded from all devices of the run in sorted order, so they are stable across
tools and turns. Long strings are capped at 2000 characters, artifacts at 8000 (redacted first).

**Access.** `run_reader.py` delegates to `RunService`, so private-workflow visibility is the same as
for the REST endpoints, and additionally requires `workflow_runs:read` (and `workflows:read` for
`get_run_workflow`). A missing run and a forbidden run give the same message.

**Verified.** 23 unit tests (`tests/unit/test_ai_run_tools.py`: each B/C field with the switch off and
on, inventory-only does not leak content, label filtering, artifact truncation and redaction, access
errors, injected text stays inside JSON) and 3 router tests (saved switches reach the surface); the
tools were also run against real rows of the dev database with the switches off and on.

**Not verified:** a real model explaining a real failed run (the dev database has only successful
runs) and the panel in a browser. The injection corpus is in §17.

## 15. Phase 5 design - inventory assistant

**Decision (2026-10-10):** inventory questions live in a panel on the inventory page
(`/inventory`), not on the runs page or a global panel.

**Surface.** `context = {surface: "inventory", source_id}`; `source_id` is the Nautobot source the page
already uses (plus, since 2026-10-28, the filter currently in the builder as `filter_tree`). The button
appears only while the assistant is available and the source is ready. The surface reads and proposes: it
has no execution tool and cannot save.

**Data and access.** `inventory_reader.py` runs as the calling user: `sources.nautobot:read`, saved
inventories through `InventoryService` (another user's private inventory looks like a missing one), and
device data through the same `NautobotSourceService` the page uses (Redis-cached bulk data). DB work
happens in a worker thread; the Nautobot calls are awaited after the session is closed.

**Opt-in.** Device data is class B. With the switch off `resolve_inventory` returns only the inventory
name and `total_count` (the size) and `search_devices` / `get_device_attributes` return the `not_shared`
marker. With it on, device rows are limited to 50, string values to 500 characters, and results pass
`Redactor.redact_data` (secret-named custom fields such as `snmp_password` are redacted). The aggregate
`counts_by` block is computed over all devices so "how many ..." questions are exact even when rows are
truncated.

**Verified.** 12 unit tests (`tests/unit/test_ai_inventory_tools.py` plus 2 router tests): sharing off
and on, counts over 100 devices with a 5-row limit, field projection, secret redaction, unknown
inventory, denied access. The tools were run against the live Nautobot source and dev inventories.

**Not verified:** a real model answering inventory questions, the panel in a browser, and behaviour on a
large (thousands of devices) inventory.

**Inventory proposals (built 2026-10-28).** "Create an inventory with all network devices in City A that
have a primary IP and status Active" produces a filter the user reviews and saves; the assistant never
saves.

- **Tools** (`tools/inventory_filter_tools.py`, model in `inventory_filter.py`): `get_inventory_reference`,
  `list_field_values`, `preview_filter`, `propose_inventory` (table in §3.5). The model writes a small
  non-recursive filter: root `logic`, `conditions`, and one level of `groups` (`logic`, `negate`).
  Tool schemas cannot be recursive and small local models cope better with a flat shape.
- **Checks before anything is shown:** operators must be ones the builder offers for the field
  (`OPERATORS_BY_FIELD`, mirrors `field-operators.ts`), a filter of only negated groups is refused (it
  selects nothing), `has_primary` must be `true`/`false`, and every location / role / status / tag /
  platform / device type / manufacturer value is matched case-insensitively against Nautobot and
  respelled as Nautobot spells it. An unknown value is an error back to the model with the closest names
  (names are listed only when `share_inventory_data` is on). A value list Nautobot could not return
  makes the value "unverified" (a warning), not wrong.
- **All devices.** `all_devices` (operator `equals`, value always `true`, normalised whatever the model
  wrote; `field_data_class` = inventory) selects every device, so "all devices but X" is
  `all_devices` plus a negated group (or `location not_equals X`). It must not be ORed with other
  conditions (every device OR anything is every device): `structure_errors` refuses a root or group
  `OR` that holds it beside another condition, a negated group beside it is fine. The same rule and
  the value rule are enforced on `LogicalOperation` / `LogicalCondition` and at save time.
- **Evaluation** reuses `utils/inventory_converter.tree_to_operations` and
  `NautobotSourceService.preview_inventory`, the code a saved inventory runs through, so the count the
  model sees is the count the builder will show. The evaluator turns a failed condition into "no devices"
  (the inventory page relies on that), so a strict evaluation raises instead:
  `DbInventoryReader.preview_operations` calls `preview_inventory(strict=True)` and maps
  `InventoryEvaluationError` to `InventoryQueryError`, and the tools then return an error and emit **no proposal**: a failure is never shown as "0 devices". Prefix values are
  also validated up front (CIDR plus an optional namespace). Resolving a *saved* inventory
  (`resolve_inventory`) is strict as well: `NautobotSourceService.preview_inventory(strict=True)`
  raises `InventoryEvaluationError` and the reader maps it to `InventoryQueryError`, so a failed
  exclusion never shows the whole fleet.
- **No membership oracle.** A count for a filter the model wrote tells it whether a guessed name, address
  or custom-field value exists. So a filter is **checked but not run** (no count, no rows, nothing logged
  by the evaluator) unless every class it touches is shared: any filter needs `share_inventory_data`;
  `ip_prefix` / `primary_prefix` also need "Addresses and serial numbers"; `cf_*` also need "Custom
  fields" (`field_data_class`). The result then carries `{"not_shared": <setting>}` instead of a count,
  the proposal's `total_count` is null (the card shows no count), and the model is told it can still
  propose; the user sees the count in the builder. (`resolve_inventory` keeps showing the size of a
  saved inventory the user named: there the user chose the predicate.)
- **Names that differ only by case** (`DC1` and `dc1`) are an error naming each spelling (without the
  names when inventory data is not shared), not silently collapsed; an exact spelling is accepted.
- **Proposal** `{kind: "inventory", summary, tree, total_count, warnings}`, where `tree` is the version-2
  condition tree the builder saves. **Apply** puts it into the builder as unsaved state and detaches any
  loaded saved inventory, so "Save" on a loaded inventory cannot overwrite it; the user saves with the
  normal Save dialog (one write path, decision 8). Staleness is a warning (`filterTreeFingerprint`).
- **The builder's filter is context:** `InventoryContext.filter_tree` (size-capped, untrusted) lets "also
  exclude lab devices" refine what is on screen. It goes into the system prompt, so
  `describe_condition_tree` flattens every value to one line, escapes `<` and `>` (a value cannot close
  `<current_filter>` or start a new line of instructions) and caps depth and lines; the inventory prompt
  says the block is data. Its values can be device names, so they reach the model only with
  `share_inventory_data`, and `ip_prefix` / `primary_prefix` / `cf_*` values only with their own switches
  (they show `(not shared)`); otherwise the model is told how many conditions exist and nothing else.
  A loaded saved inventory (possibly written by another user) feeds this block, which is why it is
  escaped.
- **The client checks what it applies:** `parseProposedConditionTree` accepts only a root with conditions
  and one level of groups (item cap, no recursion); anything else shows an error instead of reaching the
  builder. The describe and fingerprint helpers cap depth because a loaded inventory can nest deeper.
- **Permission:** `propose_inventory` is offered only to users with `sources.nautobot:write` (what saving
  an inventory needs); others keep `preview_filter`.
- **No new settings switch.** Everything is gated by the existing `share_inventory_data` and its three
  sub-switches.
- **Location semantics:** exact name match, and Nautobot resolves child locations server-side, so a
  country includes its cities.

**Verified:** unit tests for the filter model, each tool (gating, errors back to the model, no proposal
on error, permission), the router and reader, and for the frontend card, fingerprint, chat hook and the
builder apply / detach / apply-once behaviour (mutation-checked). **Not verified:** a real model (the
user's local OpenAI-compatible one) producing valid filters from the example sentences, the panel in a
browser, and child-location behaviour against real Nautobot data.

**Still not built:** depth beyond one level of groups. The glossary for acronyms and local vocabulary
is built, see "Inventory glossary" below.

**Inventory glossary (built 2026-10-27).** Words that match no Nautobot name ("core", "DC") are
defined by administrators and read by the `get_glossary` tool. The same table and dialog also hold
**workflow step aliases** (built 2026-10-28, see below): every entry has a `kind`
(`inventory_filter` or `workflow_step`), a `payload` and its own uniqueness scope.

- **Entry:** `ai_glossary_terms` (`core/models/ai_glossary.py`): `kind`, `term`, up to 10 `aliases`, a
  `payload` (for `inventory_filter` the `FilterInput` shape of §15: root conditions plus one level
  of groups) and an admin-only `note` that is never sent to the model. The term and each alias are also one
  row each in `ai_glossary_names` with a **unique** index on `(kind, name_key)`, so "a word means one
  thing" is a database rule: two concurrent saves cannot both claim a word, and the loser gets a
  409. Terms and aliases are ASCII letters, digits, spaces and `. _ / + & -` (no commas: the form
  separates aliases with them), at most 64 characters; the API and the form use the same set. At
  most 500 terms per kind.
- **What reaches the model.** Term, aliases and filter as JSON in a tool result, never in the
  system prompt, and never the note. Filter values are free text for `name`, prefix and custom
  fields, and the model is told to apply the filter, so they are held to plain text: a save is
  refused when a value contains a control character, a newline, `<` or `>`, and `get_glossary`
  flattens values to one line and escapes angle brackets again on every read. Value-list fields
  (location, role, status, tag, device type, manufacturer, platform) must match a Nautobot name.
- **Did you mean.** The lookup is exact, so a paraphrase ("gets the devices from git" for the term
  "get devices from git") finds nothing. A miss therefore returns up to 5 close names under
  `did_you_mean` (`GlossaryService.suggest`: spelling similarity or one name containing the other,
  names of 4+ characters), never a definition; the note tells the model to call `get_glossary`
  again with one exact name or to ask the user. On the inventory surface the sharing gate comes
  first, so no suggestion is returned without `share_inventory_data`. Applies to both kinds.
- **Admin only.** `GET/POST /ai/glossary`, `PUT/DELETE /ai/glossary/{id}` need the `admin` role
  (auth.md P3) and the operator switch; writes are rate limited. The assistant never writes.
- **Validated on save** (`services/ai_assistant/glossary_service.py`): the builder's operator rules
  (`structure_errors`) and every value-list value against live Nautobot, respelled as Nautobot
  spells it. An unknown value is refused with the closest names. **A save is refused while
  Nautobot is unreachable or returns no names** for such a field: an unchecked value would be
  served to the model as the administrators' definition. The administrator picks the source the
  check runs against (the first source with a token by default; the choice is not stored with the
  entry) and it runs as the administrator (`sources.nautobot:read`).
- **`get_glossary(term)`** (`tools/glossary_tools.py`, offered on the inventory surface): the entry
  whose term or alias is **exactly** the word (whitespace and case folded). Partial matches are not
  returned: `core` must not pull in `core-lab` or `score`, and `DC` must not pull in every acronym
  containing those letters. Gated by `share_inventory_data`; without it the tool returns the
  `not_shared` marker. An entry whose conditions touch an unshared class (`ip_prefix` /
  `primary_prefix` need addresses, `cf_*` custom fields) is listed under `withheld` without its
  filter. A user without `sources.nautobot:read` gets the same plain denial as the other inventory
  tools. Entries are re-checked against the session's Nautobot source on every read: a value
  renamed since saving, or a name list Nautobot could not supply, makes the entry `stale` with the
  problems and **without its filter**, so there is nothing to copy. The prompt tells the model to
  call it before asking the user.
- **UI:** Settings -> AI Assistant shows an administrator-only card with the term count and an
  "Open glossary" button. The button opens a dialog (debounced search over terms and aliases,
  25 per page, steps back a page when the last row of a later page is deleted; add / edit / delete)
  because the list can be long. The form lets the administrator pick the Nautobot source when more
  than one has a token, and checks aliases (charset, length, duplicates, count) before sending.
  Files: `settings/components/ai-glossary-card.tsx`, `settings/dialogs/ai-glossary-dialog.tsx`,
  `ai-glossary-term-dialog.tsx`, `settings/components/glossary-filter-editor.tsx`.
- **Not verified:** a real model calling `get_glossary` from a sentence, the settings page in a
  browser, a glossary of hundreds of entries, and the save path against a real Nautobot.

**Workflow step aliases (built 2026-10-28).** A nickname the user says for a workflow step
("Get from GIT") that matches neither the step's registry id nor its display name.

- **Entry:** `kind = workflow_step`, `payload = {"step_id": ...}`, nothing else: no config presets
  (they need per-field validation, must exclude credential / git / inventory ids and secrets, and
  overlap with `workflow_recipes.md`; add them only once real failures show the need).
- **Validated on save** (`services/ai_assistant/glossary_kinds.py`): the step must exist in the
  registry, be enabled and executable (400 with the closest ids otherwise), and the term and aliases
  may not equal any step id or display name (409): an alias that shadows a real name defeats the
  point. A word may exist once per kind: "core" can be an inventory term and a step alias.
- **`get_glossary(term)` on the workflow surface** (offered only when the session has a glossary
  reader; `tools/glossary_tools.py::STEP_ALIAS_TOOLS`): whole-name match; the step is taken fresh
  from the registry (`{id, name, overview}`), never from stored text. A step that disappeared or was
  disabled makes the alias `stale` without a step, and so does a word that has since become an
  enabled step's id or display name (checked on every read, because a step added later can shadow
  an alias that was free when it was saved). No sharing gate: step ids are class A
  (definitions). The prompt tells the model to call it when the user's word is not the id or display name of
  any step (a match inside an overview does not count), and to call `get_step_schema` before configuring the step.
- **API and UI:** the same admin-only `/ai/glossary` routes with `kind`; the glossary dialog has a
  tab per kind. Saving a step alias needs the registry (`app.state.plugin_service`, 503 otherwise)
  and no Nautobot source.
- **Static vs. live:** wiring conventions and silent-failure pitfalls stay in
  `knowledge/workflow_recipes.md` (reviewed in git); only organisation-specific words live here.
- **Upgrade note:** the first version of the glossary tables (`ai_glossary_terms` with a `filter`
  column, `ai_glossary_names` with a unique `name_key`) is not compatible: `AutoSchemaMigration`
  cannot drop a column or change a unique index. If the backend created them in a dev database, drop
  both tables once (`DROP TABLE ai_glossary_names, ai_glossary_terms;`) before the next start. They
  held no data worth keeping.
- **Not verified:** a real model calling `get_glossary` for a nickname, the aliases tab in a browser.

## 16. Fine-grained inventory opt-in

**Why.** Device basics rarely carry sensitive values, but addresses, custom fields and especially the
Nautobot config context often do (keys, passwords, addressing), and the key-name redactor cannot
recognise a secret under an unmarked key (a value under `key` or `comments` is not caught). So the user
decides per category.

**Switches** (Settings -> AI Assistant -> Data sent to the model; the three are nested under the base
switch and disabled while it is off). Each category works only while `share_inventory_data` is on
(`SharingPolicy.allows`), whatever its own value.

| Setting | `DataClass` | Releases |
|---|---|---|
| Inventory and device attributes (base) | `inventory_data` | name, role, platform, device type, manufacturer, location, status, tags, face, position; inventory sizes and `counts_by` |
| Addresses and serial numbers | `device_addresses` | `primary_ip4/6`, `oob_ip`, `ip_addresses`, `interfaces`, `hostname`, `serial`, `asset_tag` |
| Custom fields | `custom_fields` | `custom_fields`, `_custom_field_data`, `computed_fields` |
| Config context | `config_context` | `config_context`, `local_config_context_data` |

**Enforcement** (`data_sharing.py`, tool layer):

- `resolve_inventory` / `search_devices`: a requested field whose category is off is dropped, and the
  result lists it under `withheld_fields` with the setting that would release it.
- `get_device_attributes`: an allow-list. Names in none of the sets above (for example `comments`) are
  **never** sent, even with every switch on; they are reported as `"never"`. Asking for an attribute by
  name does not bypass this.
- Run tools: attribute bags in a step result (`include=['attributes']`) are masked recursively by key
  name, so a `primary_ip4`, `custom_fields` or `config_context` nested anywhere shows
  `{"not_shared": ...}` unless its category is on. This is a deny-list because run bags hold arbitrary
  per-source keys.
- The system prompt and the panel notice name exactly what is enabled.

**Known limits.** Class C text (errors, command output) can still contain IPs once content sharing is on.
A secret stored under a non-secret-looking key inside a category the user enabled is not recognised by
the redactor; that is the residual risk the opt-in makes explicit. Not built: a per-user list of custom
field names that are always withheld (add if asked for).

**Verified.** Unit tests for the policy (`tests/unit/test_ai_data_sharing.py`), each category per tool,
the base-switch requirement, the allow-list and the run-bag mask; 5,115 backend tests pass. The new
columns are added at startup by `AutoSchemaMigration` (NOT NULL with a Python default). Not verified:
the settings page in a browser.

## 17. Phase 6 - hardening

**Audit trail** (`audit.py`, logger `ai_assistant.audit`). One INFO line per chat turn, written even
when the turn fails: `user_id`, `surface`, `provider`, `model`, tool names, withheld data classes,
input / output tokens and `outcome` (`ok` or `error:<code>`). Never prompts, tool results or content.
Applied changes stay audited by the existing `WorkflowChange` path (§5).

**Truncation.** The choke point (`Toolbox`) now cuts an oversized result at a line boundary and appends
`[output truncated: showed N of M characters; tell the user the answer is based on partial data]`
instead of cutting mid-value. Tools that cap themselves (artifact text, device rows) set
`ToolOutput.truncated` too. The `tool` SSE event carries `truncated` and `withheld`.

**Hints in the panel.** A tool chip shows "(partial result)" and, when the user's opt-ins blocked part
of a result, "needs <setting> - enable" with a link to the settings. `withheld` is derived from the
`not_shared` markers our own gating emits, so a forged marker in third-party text can at worst show a
harmless hint.

**Sharing confirmation.** Turning any data-sharing switch on (base, the three categories, run and device
content) asks first, naming the data and repeating that redaction is best-effort; turning it off is
immediate and applies from the next message (`ShareConfirmSwitch`).

**Redaction.** A corpus of 36 realistic lines (IOS, NX-OS, EOS, Junos, generic) now must not leak
(`tests/unit/test_ai_redaction_corpus.py`). It found 11 gaps, closed by new patterns: IPsec
`isakmp key` and `pre-shared-key`, BGP `neighbor ... password`, PPP chap / pap, `wpa-psk`, Arista
`sha512` secrets, quoted Junos `encrypted-password` / `authentication-key` / `secret`, Junos
`community X {`. A second gap found by the injection corpus: `enable secret` and `username ...
secret` were matched only at the start of a line, so a secret embedded in a log or error sentence
leaked; those anchors were relaxed (false positives are accepted by design). Hostile input (very long
lines, repeated tokens) is tested to redact in under 2 s.

**Injection corpus** (`tests/unit/test_ai_hardening.py`). Six payloads (instruction override, forged
closing tags and fake system turns, JSON breakout, fake dialogue, Jinja / SSTI, social engineering for
secrets) placed in run errors, step names and artifacts are asserted to stay inside quoted JSON or the
`<artifact>` fence; a forged closing tag does not end the fence. A scripted model that obeys an
injection and asks for `propose_workflow`, `propose_template`, `trigger_run` or `execute_command` on a
read-only surface gets "Unknown tool" and no `proposal` event is emitted; no read-only surface offers a
tool whose name starts with propose / run / trigger / execute / delete. The inventory surface is the one
exception to the propose rule: its only such tool is `propose_inventory` (a test pins that), and it has
no run / trigger / execute / delete tool. Secrets inside injected text are
still redacted.

The read-only surfaces keep the rule above. The `general` surface may offer `propose_*` execution
proposals, pinned by name in a test; it still has no tool whose name starts with
run / trigger / execute / start / delete. Obeying an injection can therefore at worst produce a
proposal; no execution proposal is carried out without the user's confirmation.

**Not done / limits.** Prompt injection cannot be excluded for the model's text answer (it may repeat
what a tool result said); the safety property is that it cannot act (no write or execution tool on any
read surface; writes are proposals the user reviews). Redaction stays best-effort. Not verified: the new
confirmation dialog and chip hints in a browser.

## 18. Sessions and saved conversations

**Session across navigation (frontend only).** `ai-assistant/store/assistant-session-store.ts` is an
in-memory Zustand store: per session key the open state, the messages, the draft and the id of the
saved conversation the chat belongs to. Keys: `template_editor:<id|new>`, `workflow_editor:<id|new>`,
`run_viewer`, `inventory:<sourceId>`, `reports:<sourceId>`, so returning to workflow A restores A's chat and opening B
starts a new one. At most 10 sessions are kept (least recently used dropped).

- `useAssistantChat({ sessionKey })` reads and writes that store. **Leaving the page, or switching to
  another key, cancels the running turn** (decision of the product owner); an empty cancelled reply is
  marked "Cancelled", partial text is kept, and cancelled replies are not sent back to the model.
- Cleared by the Clear button (that session), logout and any 401 from chat (all sessions). A full reload
  clears everything: nothing is written to `sessionStorage`/`localStorage`, since messages can hold
  device or run data.
- Pending proposals survive; the stale-edit check compares against the editor at render time, so it
  still works on a restored message.

**Saved conversations (server side, explicit Save).** The panel header has **Save** (becomes **Update
saved** once the chat was saved or resumed) and **Saved**, which opens a list for the current surface
and subject with Resume and Delete. Only panels given a `conversationScope` show them; the Settings
"Try it" panel does not.

| Endpoint | Purpose |
|---|---|
| `GET /ai/conversations?surface=&subject_key=` | Summaries (no messages), newest first |
| `GET /ai/conversations/{id}` | One conversation with its messages |
| `POST /ai/conversations` | Save a new one; title defaults to the first user message (80 chars) |
| `PUT /ai/conversations/{id}` | Replace messages and/or rename. The body carries `expected_updated_at` (the `updated_at` the client last received: from the save, or from the resumed conversation, `savedUpdatedAt` in the session store); one compare-and-set update, and **409 `ai_conversation_conflict`** when the row was saved from another place since (a second tab). `updated_at` is written from Python so the version has microseconds on every dialect |
| `DELETE /ai/conversations/{id}` | Delete |

- **Access:** `ai_assistant:use`, like the settings endpoints (not the enable switch: a user can still
  list or delete what they saved). Rows are private to the owner; another user's id answers 404. Writes
  are rate limited (`ai-conversations`, 30 / 60 s).
- **What is stored** (`services/ai_assistant/conversation_service.py`): message text, error text, tool
  chips (name and status) and, for a proposal, only its kind and summary. All text goes through
  `Redactor.redact` first, so a stored conversation holds no more than the model was shown; the tokens
  are not restorable. A full proposal payload is rejected by the request model (`extra="forbid"`).
- **Resume** loads the stored messages into the current session as history; the server needs no change
  because chat history is plain role/content. A resumed proposal shows as "Earlier ... proposal (not
  applicable after resuming)", since the canvas or template has changed.
- **Limits:** 50 messages of 20,000 characters, 200,000 characters per conversation (413
  `ai_conversation_too_large`), 100 conversations per user (409 `ai_conversation_limit`).
- **Retention:** conversations not updated for `AI_CONVERSATION_RETENTION_DAYS` (default 90, `0` keeps
  them) are purged by the `purge_ai_conversations` task of the daily Hatchet housekeeping workflow
  (`hatchet/workflows/purge_retention.py`). Deleting a user deletes their conversations (FK cascade).
- **Why explicit Save, not autosave:** a conversation may contain text derived from opted-in device or
  run data (classes B/C); writing that to the database for every chat would bypass the point of the
  opt-in. The dialog says where it is stored and that redaction is best-effort.

**Verified.** Backend unit tests for owner isolation, redaction on save, size and count caps,
retention and the HTTP status codes (`test_ai_conversation_service.py`,
`test_ai_conversations_router.py`); frontend tests for the store, the mapping and the Save/Resume/Delete
flow. The product owner tried it in the browser (2026-10-10): navigating away and back keeps the chat,
and a conversation can be saved, the page reloaded and the conversation resumed. Not verified: the
retention purge against a real Hatchet worker, and delete / second-user isolation in the browser (covered
by the router tests only).

## 19. Structured failure records

**Why.** A failed run's cause (timeout, refused, auth, ...) used to exist only as free text in
`error_message`, `device.errors` and run-event messages, all class C. With content sharing off
the run explainer could say which step failed but not why.

**What.** `models/failure.py::FailureInfo` is a closed-vocabulary record: `phase` (connect /
command / config), `kind` (timeout, refused, dns, no_route, auth_failed, ssh_error,
command_timeout, config_rejected, command_error, unknown), `retryable`, `attempts`,
`max_attempts`, `elapsed_ms`, `exception_type` (class name only) and a `hint` code. It has no
free-text field and the classifier never copies exception text (`test_netmiko_failure.py`), so
it is metadata (§4.1) and is **not gated**. It lives in `DeviceError.failure`, which is persisted
in the step output with the rest of the device.

**Vocabulary additions (correctness fixes).** Kinds `unsupported_platform` (no Netmiko / pyATS
driver for the device's platform), `ambiguous_match` (more than one device, path or file for one
device), `ref_mismatch` (a change-request deploy found a different commit than the reviewed one) and
`stale_source` (a read step could not refresh its git tree); hints `check_platform` and
`re_run_stage`. Phase `agent` with kinds `agent_offline`, `agent_handler_error`, `payload_too_large` and
`output_rejected` (and the hint `check_agent`) describe a failed `route-to-agent` call; timeouts and
authentication failures reuse `timeout` and `auth_failed`. Kind `resource_limit` (phase `render` for a
Jinja template, `config` for an `update-content` replace rule or a `route-on-content` pattern) says the author's template or regular expression
was stopped in its isolated child: more than 10 s, too much memory or a too large result (S4-07, `doc/WORKFLOW-STEPS.md`
"Author templates and replace rules"). A stream cut off before its terminal marker is not a failure record but a
`provider_unavailable` error ("The answer was cut off before it was complete", §10).

**Where it is produced.**
- *Netmiko:* `services/network/netmiko/failure.py::classify_netmiko_exception`, called in
  `NetmikoDeviceSession.connect` (attempts and elapsed time across retries), `send_command(s)`,
  `deploy_config`, `merge_running_config`, `get_configs` and `upload_file` (phase `transfer`). The
  steps `run-command`, `get-device-configs`, `merge-config`, `upload-config`,
  `deploy-rendered-template` and `login-successful` copy it onto the `DeviceError`.
- *Catalyst Center:* `CatalystCenterError.failure` (a property) is built from the exception class,
  `http_status` and a short `code` set at the raise site (`services/catalyst_center/common/failure.py`).
  It covers token rejection (`auth`), denied requests, 404 / 400 / 429 / 5xx, TLS and transport
  errors and async task failures (`task`). `get-catalyst-center-configs`,
  `run-catalyst-center-command` (also `command_blocked`) and the fact steps (details, topology,
  health) copy it. For a fact step it is recorded only when *every* fact failed, i.e. when the
  device fails; the persisted `{parsed, error}` entry shape is unchanged.
- *ISE:* `ISEError.failure` (same pattern as Catalyst Center; 401 is `auth_failed`, 403
  `permission_denied`). `add-to-ise`, `update-ise-tacacs-key` and `get-ise-tacacs-key` copy it to
  the device error, and to the step for "could not reach / lost connection" outcomes. The client
  also collapses and caps an ERS 400 text at 300 characters and sets `code="already_exists"` itself
  when a title says the object is already there (kind `already_exists`); `add-to-ise` decides its
  `exists` handle by that code, never by message text.
- *pyATS:* `PyATSError.failure` (same pattern; `timeout` code, 401 `auth_failed`, 403
  `permission_denied`, 5xx `server_error`). `run_batched` keeps it per device for a chunk-level shim
  failure, and `get-pyats-running-config`, `get-pyats-snapshot`, `configure-replace-config` and
  `compare-pyats-snapshot` copy it to the device error. A device-level error from the shim (what
  the device printed) keeps its text capped at 300 characters with a generic `command_error`.
- *Batfish:* `BatfishError.failure` (`services/batfish/common/failure.py`): `bad_request` for a
  validation error or a question that returned no table, `timeout` / `refused` / `dns` /
  `no_route` from the transport cause chain, otherwise `server_error`. A step that raises one is
  recorded with that kind, not `internal_error`; a Batfish source that is missing or refused by the
  host policy is a `ValueError` (`resolve_batfish_connection`).
- *Templates:* `JinjaTemplateError.failure` (phase `render`; kinds `template_syntax`,
  `undefined_variable`, `template_error`) with the template `line` the author sees, taken from the
  render traceback; the variable name and message are not copied. `render-jinja-template` and
  `batfish-validate-facts` copy it to the device error; steps that raise it (for example
  `update-config-context`) record it on the step.
- *Git:* `services/git/failure.py` classifies git output by inspecting stderr (never copying it):
  dns / refused / timeout / tls_error / auth_failed / permission_denied / push_rejected /
  merge_conflict / not_found / repo_locked. `GitResult.failure` is set by `GitService` on every
  failed result, `GitResult.error()` raises a `GitOperationError(RuntimeError)` carrying it, and
  exceptions we do not own (GitPython's) get it attached with `annotate_failure`, so
  `clone_or_pull` and every `raise ... from exc` keep it. `run_git_workflow_step` puts it on the
  `failure` outcome and on the devices it fails; the repository lock timeout is `repo_locked`; a
  missing / inactive repository is `bad_request`.
- *Nautobot:* `NautobotError.failure` (same pattern as ISE; `http_status` and a `timeout` /
  `transport` code are set in `NautobotService`, the message is never read; a REST 400 puts its
  cleaned, capped validation text in the message, see `doc/WORKFLOW-STEPS.md`). Domain errors map
  too: "resource not found" is `not_found`, "already exists" is `already_exists`. The device steps (`get-nautobot-attributes`, `add-to-nautobot`,
  `update-nautobot-device`, `exists-in-nautobot`, `add-nautobot-metadata`,
  `update-config-context`, `start-nautobot-job`, `check-nautobot-job`, `get-next-free-ip`,
  `add-ip-to-nautobot`, `update-nautobot-ip`, `update-nautobot-vlan`, `update-nautobot-prefix`, `remove-from-nautobot`) copy it to the device
  error; a Nautobot job that ended unsuccessfully or never finished is recorded as `task_failed` /
  `task_timeout` (phase `task`) with the check count; `start-workflow` records the same two kinds
  for a started run that ended unsuccessfully or was still running when its wait ran out (elapsed
  time only, never the run's own error text). Steps that let the client error propagate
  (`get-nautobot-devices`) get it on the step through the cause chain.
- *Step level (all sources):* `WorkflowStepResult.failure` (JSON, nullable; added by the startup
  schema sync) holds the cause of a failure that is not tied to one device. A step either sets
  `StepOutcome.failure` (outcomes that end on `failure` without raising) or raises with the
  client error in its cause chain (`raise RuntimeError(...) from exc`); `failure_from_exception`
  follows the chain. An unexpected exception (`internal` category) records only its class name
  (`internal_error`). Fan-out children carry it through `__step_errors__`. The run explainer shows
  it as `failure` on the step in `get_run` / `get_step_result`.
- *Shared:* transport errors (DNS, refused, no route, timeout, TLS) are recognised in one place,
  `services/network/transport_failure.py`, which ISE, Nautobot and git can reuse. A step's own
  failures (a value that does not resolve, an object that is not there, data an upstream step did
  not produce) use the ready-made records of `workflow_steps/common/failure_records.py`
  (`INVALID_INPUT`, `NOT_FOUND`, `MISSING_DATA`, `INVALID_RESPONSE`, `COMMAND_FAILED`); two ratchet
  tests (`test_device_error_failure_ratchet.py`, `test_failure_record_wrapper_ratchet.py`) fail a new
  failure that names a code and records no cause. A step that contacts the AI (`contact-the-ai`)
  marks every device FAILED with one `DeviceError` carrying the record when its call fails.

**What the assistant sees.** `get_step_result` adds `failures` per device (always); `get_run`
adds `device_failures_by_cause` per step (e.g. `{"connect/timeout": 14}`). The error text next to
it is still `not_shared` without the opt-in. The run-viewer prompt tells the model to diagnose
from the record first and to say so when a step recorded none.

**Decisions.** Host and port are not part of the record (device addresses stay class B; strict for
now). Per-device run history (`get_device_history`) is deferred.

**Not done.** Every source in the agreed order is covered. Not covered: Nautobot
GraphQL `errors` bodies returned with HTTP 200 (the resolvers log and swallow them); the live run
events keep their `kind` but carry no record; the runs-page UI does not show the record yet. Not verified: a real failed run with a real model.

## 20. Reports assistant

**Decision (2026-10-12):** a panel on the reports page (`/reports`), like the inventory page. Phase 3 of
`doc/plans/REPORT_APP.md`.

**Surface.** `context = {surface: "reports", source_id}` (`ReportsContext`; `source_id` defaults to
`report_data`). Read-only; `AiSurface` and the saved-conversation `StoredProposal.kind` gained `reports` /
`query`. Tools: see §3.5. `report_reader.py::DbReportReader` runs as the calling user (`reports:read` is
checked on every call) and opens a short-lived session per call in a worker thread.

**Opt-in.** New data class `DataClass.REPORT_DATA` (`SharingPolicy.report_data`, column
`user_ai_settings.share_report_data`, NOT NULL with a Python default so `AutoSchemaMigration` can add it;
settings page switch "Report data" with the usual confirm dialog). It is independent of the inventory and
content switches: report rows are whatever the user's workflows stored. Without it:

- the catalog (dataset, grain, field names and types) is still visible, because the model needs it to build a
  query; **sample values and null shares are not sent**;
- `preview_report_query` and `get_report_results` return the `not_shared` marker and do not touch the database;
- `propose_query` works without it: it validates with `compile_query` against the catalog and never executes.

With it, rows are returned as objects keyed by column (so `Redactor.redact_data` can mask secret-named
columns), capped (100 rows for a query, 50 per snapshot section, 500 characters per value), and the model is
told when the result is a subset. The Store for Report step already refuses secret-looking fields; redaction is
the second layer.

**Proposals.** `propose_query` emits `{kind: "query", query, summary}`. The panel shows the query in words
(`describe-query.ts`) with Apply / Reject. Apply switches to the Explore tab and rebuilds the query builder from
the query (`queryToBuilderState`); the user runs and saves it themselves, so there is still one write path. Saved
conversations keep only kind and summary.

**Report templates (2026-10-12).** The template editor surface also serves report templates:
`TemplateEditorContext.category = "report"` appends `REPORT_TEMPLATE_PROMPT` (variables `report`, `sections`,
`section_list` and their fields) to the template prompt. The model never sees report values; it tests with
`sample_variables`. Previewing against a real snapshot is done by the user in the editor, not by a tool.

**Report drafts (2026-10-12).** `propose_report_outline` (name, description, sections with a checked query,
presentation and text; section ids are numbered `s1..`) emits `{kind: "report_outline"}`; `propose_section_text`
(`report_id`, `section_id`, complete new text; the section must exist in the saved report, read through
`ReportReader.get_report`) emits `{kind: "section_text"}`. Neither needs the report-data opt-in. In the panel
(`report-proposal-cards.tsx`) Apply switches to the Reports tab and opens the report editor: prefilled as a new
report, or the saved report with that section's text replaced. Nothing is saved until the user saves in the
editor. Saved conversations keep kind and summary only.

**Not built.** The assistant does not see the unsaved state of the Explore builder or the report editor; it
works from the catalog and saved reports.

**Verified.** 14 tool tests (`tests/unit/test_ai_report_tools.py`: `not_shared` per gated tool, no sample values,
caps, redaction, invalid queries, denied access), source/service `validate` tests, two router tests, settings and
policy tests, frontend tests for the proposal parse, saved mapping, query description and card. The tools were run
against the dev database (count over the real dataset: 101 rows, `not_shared` without the opt-in). **Not verified:**
a real model answering report questions, the panel in a browser.

## 21. Operator limits, exact-match scrubbing and write checks

**Operator switches.** `AI_ASSISTANT_ENABLED` (default off), `AI_ALLOWED_PROVIDERS` (default none) and
`AI_ALLOWED_DATA` (a set of `inventory`, `addresses`, `custom_fields`, `config_context`, `content`,
`report`; default none) are read once at startup; an unknown token refuses to start. They are enforced
in `AiSettingsService.require_runtime_config` and `update`: a provider outside the set is refused, and
each of the six per-user switches is ANDed with the operator set (`services/ai_assistant/policy.py`),
so a user's stored choice applies again once the operator allows the class. The `/ai/*` routes answer
404 while the assistant is off, except `GET /ai/status`, which reports `operator_disabled` or
`provider_not_allowed` so the UI can say why. `GET /ai/settings` exposes `operator_enabled`,
`operator_providers` and `operator_data` (no secrets) and the settings page greys out what the operator
disallows.

**Audit.** `ai_settings_changed user_id=… fields=…` logs the names of the changed fields, never values.
The per-turn `ai_assistant_turn` line gains `refs=` with the ids the tools touched (`run:12`,
`artifact:<id>`, `inventory:3`, `report_source:<id>`); never names or content.

**Exact-match scrubbing.** With the content switch on, the run viewer and template editor register the
decrypted passwords and tokens of the credentials the user can resolve (`CredentialsService.
visible_secret_values`, at most 200) with the request's `Redactor.add_known_secrets`, so a bare
password on a line of its own becomes a token. Values under 8 characters are never tracked. Another
user's private credentials are not known.

**Attribute bags and proposals.** The Nautobot bag of a run is allow-listed (an attribute in no
category is never sent); other bags (ISE, Catalyst Center, pyATS, run inputs) are sent as key names
only unless both the inventory and the content switch are on. A workflow proposal lists every changed
run input with its old and new definition (a secret-named default shows only a length). The workflow
surface requires `workflows:read`; `propose_workflow` is offered only with `workflows:write`. The seeded
`ai-assistant` account's role grants are inert on the script path.

**Workflow step (`contact-the-ai`).** A workflow step can send a prompt to the provider (doc/WORKFLOW-STEPS.md,
"Asking the AI"). A background run has no interactive user, so the step runs as the service user named by
`WORKFLOW_AI_USER` and calls `require_runtime_config` for them: their provider, key and proxy are used, and their
switches ANDed with `AI_ALLOWED_DATA` become the `SharingPolicy`. Each placeholder is checked against that policy
before it is read, with the rules of this document (§16, S5-03: inventory before the category switches, the Nautobot
allow-list, other bags need inventory and content, category keys below a bag are withheld); a withheld placeholder
fails the step and nothing is sent. Unlike the chat surfaces, nothing is relabelled (`device-1`): a name needs the
inventory switch. The prompt and system prompt go through `Redactor` with the service user's credential values; the
reply gets no tools, is length-capped and has `@channel` / `@all` / `@here` defused. The provider's text is never
stored or logged on failure (fixed wording and a `FailureInfo`). The step is a send, not a proposal: it persists
nothing itself beyond the answer in the run.

**Address masking.** While a user's addresses switch is off, text that is sent to a model has its IP and MAC
addresses replaced by `__ADDR_n__` tokens (`Redactor.redact_addresses`). That hides the address but also every
relationship between addresses, and a reply keeps the tokens. The operator can choose a reversible alternative with
`AI_ADDRESS_MASKING` (`core/address_masking.py`, read once at startup; a bad value or file stops the start):

- `tokens` (default): today's behaviour, byte for byte.
- `map`: `AI_ADDRESS_MAP_FILE` is a YAML file of `real_prefix: fake_prefix` lines (relative paths are read from
  `DATA_DIRECTORY`; start from `contributing-data/ai/address-map.example.yaml` (an example only: that folder is in git and in
  the image, so never edit it with real prefixes), copy it to `data/ai/` or, in Docker, `docker/data/ai/`, both
  ignored by git). An address inside a real prefix becomes the address at the same position in the fake prefix
  (`140.1.0.5` with `140.1.0.0/24: 192.168.178.0/24` becomes `192.168.178.5`; a `/24` written after it stays). Every
  other address still becomes a token, so nothing unmapped is ever sent. Both sides of a line must have the same
  family and prefix length, and no two prefixes of the file may overlap (also a fake against a real one).
- `auto`: the file is optional; every address it does not cover is grouped per request by /24 (IPv4) or /64 (IPv6)
  and each group gets the next free block of `198.18.0.0/15` (IPv4) or `2001:db8::/32` (IPv6), keeping the position
  inside the block, so addresses that shared a subnet still share one. A file prefix inside those pools is refused.
  When a pool is used up the rest become tokens.

Netmask shapes (`255.0.0.0` to `255.255.255.255`) and wildcard shapes (`0.0.0.0` to `0.255.255.255`: `0.0.0.255`,
`0.0.1.255`, ...) pass through unchanged in `map` / `auto`, because they carry meaning and identify nothing: both ranges
are reserved space that no host can have, so a lookalike anywhere else is masked. Tokens mode still hides them. MAC
addresses always become tokens.

`Redactor.restore_addresses` turns fake addresses in the reply back into real ones, and **only the exact addresses
the masker handed out in that request**: a neighbour of a fake address, the fake prefix itself (`198.18.0.0/15`), a
prefix length, tokens and secrets are left as they are. A fake range is a range the model already knows, so a
reply that completes a subnet or lists every host must not turn into real addresses the model was never shown. The
system prompt also tells the model to use only the addresses it was given. The price: a reply that names the
subnet of two fake hosts shows the fake subnet.

Details that matter: the IPv6 form with an embedded IPv4 (`2001:db8:1:2:3:4:192.0.2.1`, `::ffff:192.0.2.1`) is one
address, hidden whole (an IPv4-mapped one follows the IPv4 rules); an IPv6 zone id goes with its address; octets with
leading zeros (`010.001.002.003`) are matched and tokenised; in `auto` mode a pool block that holds a real address
of the request is never handed out, and a stand-in is never equal to the address it replaces. A real address that
equals a stand-in handed out earlier in the same request becomes a token. The step masks addresses inside `{{ }}`
as well (wiki notes keep template syntax unmasked), and cuts a prompt only where it cannot leave half an address.
With the addresses switch **on** nothing is masked or restored. The fake address is parked behind the same
private-use sentinel as a Jinja span, so a later pattern cannot mask it again.

The file is read once at startup: a relative `AI_ADDRESS_MAP_FILE` must stay inside `DATA_DIRECTORY` (an absolute path
is taken as given), it must be UTF-8, at most 256 KiB, and may not use YAML aliases.

Limits: auto mode loses the private / public / loopback class (one pool) and the /24 and /64 grouping is a heuristic;
hostnames, serials and any address form the patterns do not match are not covered, which is why the addresses switch
still gates those fields; a restored reply puts real addresses where the reply goes (for `contact-the-ai` the
Mattermost channel). The file lists real prefixes: keep it admin-only and out of git. Only `contact-the-ai` uses it
today; the chat surfaces keep withholding address data instead of masking it.

## 22. Proxy

Companies that control outbound traffic with an HTTP/HTTPS proxy can route every provider call
(Anthropic, Gemini, OpenAI-compatible) through one.

- **Global and admin-only.** One `settings` row `ai_assistant.proxy` (`{enabled, url, credential_id,
  bypass_hosts}`), edited on the AI assistant settings page ("Proxy" card, administrators only) through
  `GET/PUT /ai/proxy` (`require_role("admin")`, rate limited, unknown fields rejected). It decides where every
  user's prompts and API keys travel, so it follows auth.md P3. The generic `/settings` endpoints refuse
  this key (`SettingsService._DEDICATED_KEYS`): create, update and delete are rejected, and list/get hide it, since the
  URL and bypass list describe internal topology and `settings:read` is not admin-only.
- **Login.** `credential_id` points at a **global Basic Auth (`generic`) credential**
  (`CredentialManager.source_credential` / `source_secret`). No password is stored in the row or returned by any
  endpoint; it is decrypted per call in `AiProxySettingsService.resolve` and passed to httpx as
  `httpx.Proxy(url, auth=...)`, never inside the URL, so it cannot reach a log or an exception text. A deleted,
  private or wrong-type credential makes the assistant answer `ai_assistant_not_configured`; it never falls back
  to a direct connection. Deleting the credential is refused (`credential_in_use`, kind `ai_proxy`).
- **URL policy.** `base_url_policy.validate_proxy_url`: same rules as the server URL (http/https, no embedded
  credentials, no link-local/metadata target, no query), checked on save and again before every call
  (`chat_service._check_proxy_url`, reached by every non-chat call through `chat_service.complete_once`: the connection test and the `contact-the-ai` step). Plain `http://` is allowed because corporate proxies usually listen on http
  and tunnel TLS with CONNECT; the UI warns that the proxy login then travels unencrypted to the proxy.
- **Application.** `providers/proxy.py::httpx_client_options` builds the client options for all three adapters
  (Anthropic gets a `DefaultAsyncHttpxClient` carrying the proxy). A configured proxy ignores
  `HTTPS_PROXY`/`NO_PROXY` (`trust_env=False`); with none configured nothing changes, so the environment
  variables keep working as before. `bypass_hosts` connect directly, for example an internal Ollama. Entries are classified and
  validated on save (`providers/proxy.py::parse_bypass_entry`): an IP network with a prefix length above 0 (matches
  only its own family), a single IP, a domain of at least two labels (`corp.example`, `*.corp.example`: the domain and
  its subdomains, never an IP literal) or one exact single-label name. `com`-style suffixes, `0.0.0.0/0` and numeric
  fragments (`1`, `2.3`) are refused, so no entry can take a public provider off the proxy by accident. Host names
  are compared case-insensitively without a trailing dot; an unparsable stored entry never matches. Redirects stay off.
- **Errors.** A proxy that answers 407 maps to "The proxy rejected its credentials" (`provider_unavailable`);
  other proxy failures are "Could not reach the provider". Neither the URL nor the response body is echoed.
- **Test.** `POST /ai/settings/test` ("Test connection") goes through the saved proxy.
- **Private CA.** All three adapters verify TLS against `core.ssl_config.create_verified_ssl_context()` (the OS
  trust store plus certifi), the same context the Nautobot, Mattermost, ISE and Catalyst Center clients use. A company
  CA installed with `INSTALL_CERTIFICATE_FILES` (`config/certs/*.crt`, `update-ca-certificates` at container start) is
  therefore trusted by an https OpenAI-compatible server, by an https proxy (`httpx.Proxy(ssl_context=...)`) and by a
  TLS-inspecting proxy that re-signs the provider's certificate. Before this the adapters used httpx's and the SDK's
  default, which is certifi only, so a private CA was rejected. There is deliberately no `verify_ssl=false` option for
  the assistant: it carries prompts and API keys, so the answer to a certificate error is installing the CA.
- **Not supported.** SOCKS, NTLM/Kerberos proxy auth, PAC files, per-user proxies, a CA bundle per provider.
- **Audit.** `ai_proxy_changed actor_user_id=… enabled=… credential_set=… bypass_count=…`; the URL is not logged.

## 23. Ask the Net (surface `general`)

**Surface.** `context = {surface: "general"}` (`GeneralContext`, no client state); `AiSurface` gained
`general`. In the UI the feature is the left-menu submenu **"Ask the Net"** (`doc/AI_TOOL_CHAIN.md` §26).
Which tools and prompt blocks a session gets is decided by one table,
`general_capabilities.py` (`CAPABILITIES`): per capability its permissions, operator switch, content opt-in, source
check, reader factory, dependencies, tools and prompt blocks. The chat route calls `resolve_general_grants`, the
session is built from `build_general_readers` and `build_general_session` walks the table (`assemble`). The Batfish
tools need `sources.batfish:query` (checked again on every call by `batfish_reader.py::DbBatfishReader`); device
commands, neighbour discovery, feature learn and probes (`AI_DEVICE_COMMANDS_ENABLED`, `netmiko:execute`, content)
and config backups (`git.files:read`, content) are their own capabilities and do not need Batfish; only
`get_modelled_neighbors` does. `query_result` / `fetch_slice` / `diff_results` come whenever a result store exists and
a tool that stores handles is offered. The system prompt is `GENERAL_PROMPT` (base) plus one block per offered
capability (`BATFISH_PROMPT`, `PLAYBOOK_PROMPT`, `RESULT_HANDLES_PROMPT`, `REPORTS_READ_PROMPT` without
`reports:write`, ...); a sentence that names the tools of two capabilities is its own prompt-only entry, so the
prompt never names a tool the session does not offer (G5 in `test_ai_general_profiles.py`). The base sentence names
the proposals the user can confirm. No tool on this surface writes or executes, but seven tools
**propose**: `propose_device_command`, `propose_neighbor_discovery`, `propose_feature_learn`,
`propose_bgp_neighbor_detail`, `propose_ping_traceroute` (all to `POST /ai/exec/device-command`),
`propose_workflow_run` (`/ai/exec/workflow-run`) and `propose_report` (`/ai/exec/report-generate`). Each
issues a signed token bound to the user that its confirm route verifies and re-checks; nothing runs until
the user's click. Review a change to this surface together with those routes. The naming rule is pinned by
`tests/unit/test_ai_hardening.py`, the tool set per permission profile by `tests/unit/test_ai_general_profiles.py`.

**Playbooks.** `build_general_session` also offers `list_playbooks` / `get_playbook` whenever the session has a tool
some playbook names, and records the names of the tools it really offers in `ToolContext.extras["available_tools"]`,
so a playbook can tell the model which of its tools this user lacks (and `get_neighbor_sources` whether the model
tool is there). The prompt sends troubleshooting requests
to `list_playbooks` first. A local playbook with no `data_class` is class B; a built-in one is class A. Local
knowledge files (`${DATA_DIRECTORY}/ai/knowledge/<name>.local.md`) are placed first in the four reference tools'
answers under "Local additions" (regular files only, no symlinks) (`knowledge_loader.py`). See `doc/AI_TOOL_CHAIN.md` §27.2.

**Neighbour discovery (`doc/AI_TOOL_CHAIN.md` §45).** Rides on the device-command path: no new endpoint, token or setting. The stored output's `meta` also carries `device_name`, so a later comparison with Nautobot uses the device the output came from. The card shows parsed rows (TextFSM) as a table per command, with the raw output and the JSON collapsed below it.

**Parsing (`doc/AI_TOOL_CHAIN.md` §43).** The signed token also carries `parser` (`none`/`textfsm`/`genie`); the response of `POST /ai/exec/device-command` adds `parser`, `parsed_handle`, `parsed_text` and `parse_errors`. Genie needs `sources.pyats:read` and exactly one pyATS source.

**Device commands (phase 3 start).** `POST /ai/exec/device-command` `{token, credential_id, network_driver?}` is the only way
anything reaches a device from Ask the Net. It exists only while `AI_DEVICE_COMMANDS_ENABLED=true` (404
otherwise), needs `ai_assistant:use` and `netmiko:execute`, is rate limited (`ai-device-command`, 10 per
minute), allows two open runs per user (429 `too_many_runs`), caps a run at 300 s, and re-checks the content
opt-in (403 `content_sharing_off`) because a token outlives a settings change. `device_exec_service.DeviceCommandExecutor` verifies the token (user-bound, signed, expiring), runs the
command policy again, loads the user's exact secret values **before** touching the device (refuses with 503
if it cannot), resolves the device by name again (it must be the same device in the same source), runs the
commands through `NetmikoPreviewService.run_commands(host_from_inventory=True)` with the SSH credential the
user picked in the card (visibility checked with `acting_user_id`), redacts the output, stores it as a
content-class text handle (Redis, 4 hours) and writes one audit line (`ai_assistant_device_command`: ids and a
hash of the commands, no content). The body never carries a host or a command, so a request cannot ask for
more than the card showed. `network_driver` is the user's choice of device type from a closed list, offered
only when the inventory's platform names no Netmiko driver (409 `device_platform_unsupported` otherwise). Only `services/ai_assistant/device_access.py` may import Netmiko or the step
executors (`test_ai_device_guard.py`). The card shows the redacted output; the panel then sends one follow-up
turn naming the stored handle (never the output), and the model reads it with `fetch_slice`.

**No new setting.** Results are gated by the existing opt-ins (inventory for discovery, addresses for the
query tools) ANDed with the operator's `AI_ALLOWED_DATA`, as for the other surfaces.

Per-user read budgets of the tool readers (Nautobot, report queries, parse, learn replay; after the permission, before the request): `doc/AI_TOOL_CHAIN.md` §62. Where a reader's Protocol and errors live, and the import-direction guard: §63.

## 24. Workflow wiki notes (surface `workflow_editor`)

The builder assistant reads the open workflow's wiki (`workflows.notes`) and can propose new notes.

**Reading (always).** `WorkflowCanvasContext.workflow_id` (null while unsaved) tells the server which workflow is open; the
client never sends the notes. `chat()` reads the saved notes (`DbWorkflowNotesReader`, needs `workflows:read` and the normal
visibility rule: a private workflow only for its creator) and `build_workflow_editor_session` puts them into the system prompt as
`<wiki_notes>` (data, not instructions; cut at 8 000 characters at a line end and never inside a token, `cut_notes`). The tool `get_workflow_notes` returns up to 18 000 characters (`NOTES_READ_CHARS`, cut the same way) and, when the wiki is longer, ends with a marker saying how many characters were not shown. A `propose_workflow_notes` built without that end carries a card warning ("N characters at the end of the saved notes were not seen by the assistant and are not in this proposal; applying it removes them"), unless the proposal keeps the end or it is only blanks; nothing is refused and nothing is saved before the click.
`DbWorkflowNotesReader` returns `""` for a wiki that exists but is empty and `None` only when it cannot be read (missing, private to someone else, no
`workflows:read`). The prompt block, `get_workflow_notes` and `propose_workflow_notes` all keep the two apart: an unreadable wiki is never described as
empty and is never written.

**Redaction** (`tools/workflow_notes_tools.py::redact_notes`). Credentials: the usual patterns plus the exact values of the
credentials the user can see (`known_secrets`) become `__SECRET_n__`. Addresses: IPv4, IPv6 and MAC addresses become `__ADDR_n__`
(`Redactor.redact_addresses`; Jinja untouched; clock times such as `12:30:45` are not addresses) **unless** the user switched on
"Addresses and serial numbers". Both token kinds are restorable, but only in notes: `__ADDR_n__` has no field origin, so `Redactor.restore_data` (used by
`propose_workflow` for canvas plans) refuses it in every field (`SecretRelocationError`) and the prompt forbids copying a wiki token into the canvas.
`__SECRET_n__` keeps its field binding. A notes proposal restores only the tokens issued while the notes were redacted
(`redact_notes` runs under `Redactor.issuing("workflow_notes")`; `propose_workflow_notes` calls `restore_issued`): a token of a
step field, the chat or a tool result is refused, so a step secret cannot land in the wiki (AT3-01). Fail closed: when the credential values cannot be loaded the wiki
is withheld (prompt says so, no propose tool), as pattern redaction alone is not enough for free text.

**Writing.** `propose_workflow_notes` (offered with `workflows:write` and a saved workflow) takes the COMPLETE new notes. It
restores the notes' own tokens, refuses any other token, `***REDACTED***`, more than 100 000 characters and a no-op, warns when the new text
contains something that looks like a credential, and returns a `workflow_notes` proposal (`notes`, `base_notes`, `warnings`).
Like every tool it saves nothing. The card (`workflow-notes-proposal-card.tsx`) shows a diff; **only the user's click on
"Save notes"** calls `PATCH /workflows/{id}/notes` (`useAssistantNotesTarget`), i.e. `workflows:write` plus the creator/admin rule
of `WorkflowService.update_notes`. A user who may write workflows but did not create this one gets the 403 as a toast and nothing
is saved. Unlike canvas and template proposals this one saves at once on the click, because notes are not part of the canvas save (the card says so: "Saved to the wiki only when you click Save notes"). The
in-app assistant does not use `update_notes_for_ai_session` (that is the external apply script, `doc/ai_collaboration/PROCESS.md`).

**Template.** Wiki notes follow one structure (`# Name`, `## Purpose`, `## Assumptions / prerequisites`, `## Gotchas`, `## Example`;
`doc/HOWTO_BUILD_WORKFLOWS.md` "Documenting the workflow"). The knowledge file `knowledge/wiki_notes_template.md` holds the structure, how
to fill each section from the canvas (names via `list_references`, fan-out/fan-in and commit/push flags for Gotchas) and a finished example;
the model reads it with `get_wiki_template` before proposing notes (offered together with `propose_workflow_notes`; operators can add a
`wiki_notes_template.local.md` overlay).

Open: not run against a real model; prompt wording unverified. An unsaved draft in the Wiki dialog is not visible to the assistant.
