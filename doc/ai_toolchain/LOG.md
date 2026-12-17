# AI tool chain: Design log (frozen)

The design notes of 2026-10-28 to 2026-10-31 (§1-§26) and the status, handover and review records of 2026-11-01 and 2026-11-02. Nothing here is updated: the current rules are in `REFERENCE.md`, the notes of a feature are in its family file, what is open is in `doc/OPEN_AI_TODOS.md`. The Batfish MCP study (§15) and the on-hold baseline tools (§22, §23) stay here with their banners.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 1. Goal

A general assistant that can, on request:

- run a (read-only) command on one or more network devices,
- download configs and parse them (TextFSM / existing parsers),
- chain such results into authoring work (create a Jinja2 template, propose a config change),
- **start workflows that an administrator has released for the assistant** (§16). Such workflows
  encapsulate more complex procedures that were designed, tested and approved in advance, so the
  assistant can rely on them working and on the shape of their result,
- later: troubleshoot across many devices (multi-hop fault finding) with chains well beyond
  eight tool calls.

Two ways to act, deliberately kept apart:

| Way | For | Who defines it | Risk profile |
|---|---|---|---|
| **Ad-hoc tools** (run a read-only command, fetch and parse a config) | exploration, one-off questions | developers (tool code, allow-list) | bounded by the command policy (§13) |
| **Released workflows** | repeatable, complex or state-changing procedures | workflow authors, approved by an admin | bounded by the review the admin did |

Constraint from the product owner: **no dedicated workflow is created or started for the ad-hoc
tools.** The code already exists in the workflow steps and must be reused. Starting an *existing,
released* workflow is a separate capability and is allowed (§16).

## 1a. Guiding principle: tools first

The tools matter at least as much as the agent loop, and in practice more.

- **The loop is replaceable, the tools are not.** The loop was ~106 lines (~230 now) and can later be swapped for
  PydanticAI (§7). The tools hold the app logic: what may run, with whose rights, what the result looks
  like, what the model gets to see.
- **Safety lives in the tools.** The model can only do what a tool allows. Allow-list, confirmation,
  rights check and redaction sit in the tool layer and the choke point (§13). A weak loop yields bad
  proposals; a badly built tool can be a vulnerability.
- **Answer quality depends on the tools.** Whether a multi-device investigation works depends on
  condensed results, handles and fan-out inside tools (§6), not on the loop. A mediocre model with good
  tools beats a strong model with tools that flood the context.
- **Most of the work is tool infrastructure**: run shell, Hatchet task, handle storage, command policy.

Consequences for the work plan:

1. Build and test the tools first, **without an LLM**: inputs, rights, `not_shared`, truncation, policy
   bypasses (§12.6, §13.5).
2. Make them callable by hand early (a test harness or internal endpoint) to design handles and
   previews before a model is involved.
3. Treat tool names, descriptions and input fields as prompt engineering: few, clearly separated tools
   work better than many overlapping ones.
4. Tune the model and loop afterwards. Test with the smallest model the app must support; weak local
   models misfill parameters even with good tools (see "Local models" in `AI_ASSISTANT.md` §3.1).

## 2. Facts about the current code (verified by reading)

> **Historical (2026-12-01):** facts of 2026-10-28. The loop (`agent_loop.py`, now ~230 lines) is bounded by a per-surface `RunBudget` (steps, tokens, seconds; `general` 16 steps, clamped to `HARD_MAX_TOOL_STEPS = 24`): see §28 "Facts".

| Topic | Finding |
|---|---|
| Loop | `services/ai_assistant/agent_loop.py` is ~106 lines, max 8 tool steps per turn. |
| Providers | Hand-written adapters (`anthropic`, `gemini`, `openai_compat`, ~1000 lines incl. `http_common`, `proxy`); decision "no LiteLLM / no abstraction layer" is in `AI_ASSISTANT.md` §3.1. |
| Tool choke point | `services/ai_assistant/tools/base.py` (rights, redaction, size caps, audit). Tools live in `tools/*.py`. |
| Output contract | SSE events `text`, `tool`, `proposal`, `done` (`events.py`, `chat_service.py`). |
| Step executors | `async def execute(*, config, context, run, artifact_service, node_id, device_sessions) -> list[StepOutcome]`. `StepRunner._execute_step` only looks the executor up in `STEP_REGISTRY` and calls it, so any caller can do the same. |
| What an executor needs | a `WorkflowContext` with devices, a `WorkflowRun` (it reads `run.id`, `run.run_inputs`, `run.triggered_by_id`; artifacts, step results and run events hang off `run.id`), a `DeviceSessionPool`, an `ArtifactService`. |
| Hatchet | Existing workflows (`DeviceGroupExecution`, `dispatch`, `cache_devices`, ...) all wrap workflow runs. A new, thin Hatchet task needs no `Workflow` row and no canvas. |
| TextFSM | Lives in `services/network/netmiko/service.py` and `connection.py`; "run command + parse" can bypass the step wrapper. |

## 3. Invariants this feature touches (decision required)

`AI_ASSISTANT.md` currently states:

- **Rule 3, "No execution tools":** no tool can run a workflow, open an SSH session or push to git.
- **Rule 4, "Untrusted content stays data":** configs, command output and run logs are
  attacker-influenced text. Safety rests on writes being proposal-only and there being no
  execution tools; a prompt-injected model can at worst produce a bad proposal.

A tool that runs a command on a device breaks both, and so does a tool that starts a workflow (§16). Gerätetext -> model -> SSH command is a textbook
prompt-injection path. **Rules 3 and 4 and the sentence "Tools must be pure reads or proposals" must be
amended in `AI_ASSISTANT.md` before any code is written**, with the mitigations below as the new
invariant.

*Status 2026-10-28: done. Principles 2 to 4, §3.5 (tool rule and naming), the §5 prompt-injection row,
the §17 injection paragraph and the `tools/base.py` docstring now state: no tool executes; effects are
`propose_*` proposals carried out by the confirmed-execution endpoint. The hardening test for the
`general` surface is still to be written with the first tool.*

### Mitigations (proposed; details in §13)

1. **No free command text where avoidable.** Prefer a catalog of named actions
   (`get_device_config`, `run_show_command(device, command, parse)`). Free text only against an
   allow-list (read-only `show ...`; no config mode, `reload`, `copy`, `write`, pipes that write).
2. **User confirmation as the default.** The model does not execute. A tool emits an *execution
   proposal* ("run `show ip int brief` on r1, r2"); the user's click starts the Hatchet task. This keeps
   Rule 4's property: the model never runs anything by itself. A possible later relaxation
   (auto-run of allow-listed read-only commands under an opt-in) is a separate decision.
3. **The assistant is the user.** The task carries the caller's `user_id`; it checks
   `workflows:execute` (or a new `ai_assistant:run_commands`), resolves credentials with
   `acting_user_id`, and is rate limited (`rate_limited(...)`). No super-principal.
4. **Opt-in and redaction unchanged.** Device output is data class C: only after the user's
   data-sharing opt-in, always through the redaction pipeline and size caps.
5. **Errors:** fixed client messages plus an error id, never `str(exc)`.

## 4. Execution path

> **Superseded (2026-12-01)** by §19 D4 and §29: a confirmed command runs in the confirm endpoint `POST /ai/exec/device-command`; there is no Hatchet task `AiToolExecution` and no `propose_execution` tool.

```
tool (propose_execution)  ->  SSE proposal  ->  user confirms  ->  POST /ai/exec
      -> Hatchet task "AiToolExecution" (thin, own @hatchet.task)
         -> build WorkflowContext from inventory devices
         -> call STEP_REGISTRY[step] or the netmiko service directly
         -> persist result (artifact / handle, see §6)
      -> result handle returned to the chat (SSE/polling)
```

Open design point, **the run shell** (deep dive in §14). Executors need a `WorkflowRun`. Options:

- **A (preferred):** a lightweight `WorkflowRun` with `trigger_type="ai_assistant"` and no
  `workflow_id`. Artifacts, secret redaction (`secret_fields`), run events, retention and audit work
  unchanged. Needs: `workflow_id` nullable, and a check of every place that assumes
  `run.workflow_id` (UI lists, reaper, retention, schedules).
- **B:** a separate `ai_task_runs` table plus a small stand-in object implementing what executors read.
  Less coupling, but artifacts and events must be re-plumbed.

A throwaway, never-committed `WorkflowRun` is not enough: artifacts and step results need a real `run_id`.

## 5. Why not PydanticAI as a replacement right now

PydanticAI is sensible in principle, but replacing the loop does not shrink the code:

- The loop was 106 lines (~230 now, with the per-surface budget). The large parts of the assistant are app-specific and would stay or be
  rebuilt: SSRF policy for base URLs (`base_url_policy.py`), error mapping (429, context overflow,
  truncated stream -> `provider_unavailable`), per-user keys and proxy key, redaction and opt-in per
  data class, SSE events and the proposal concept.
- It is an abstraction layer, i.e. the thing the "no LiteLLM" decision argued against (tool-calling
  quirks, local models with weak tool calls, dependency surface).
- New dependency with its own release cadence. **Python 3.14 compatibility is unchecked.**
- The central safety property ("every tool goes through one choke point") is easier to guarantee in
  our own 106 lines.

What it would give: typed tool args/outputs with validation retries, ready streaming and tool loop,
and multi-agent / graph primitives. Typed tool args are available cheaply without it (§7).

**Decision (proposed):** extend the existing loop first; do not replace it. Reassess PydanticAI
when a concrete need appears (see §8 triggers).

## 6. Designing so that long chains and many devices stay possible

The requirement: do not block the path to PydanticAI, and allow chains beyond eight steps over many
devices later. The real bottleneck there is **context size and state**, not the choice of library. These
rules apply to either loop.

### 6.1 Result handles instead of raw output in the prompt

> **Superseded in part (2026-12-01)** by §19 D6: a handle belongs to the user (Redis, 4 h), not to a conversation, and is stored with every data class its rows were read under. Ownership is the store key plus `results/access.py::load_stored_result`, not the choke point.

A config can be thousands of lines; 50 devices cannot be pasted. Every execution tool returns a
bounded summary plus a **handle**:

```json
{ "handle": "res_8f3a", "kind": "parsed_table", "device": "r1",
  "rows": 214, "preview": [ ... first N rows ... ], "truncated": true }
```

Raw output and parsed data are stored as artifacts bound to the AI task run (§4, option A). Follow-up
tools take handles, not payloads: `query_result(handle, filter, fields, limit)`,
`diff_results(handle_a, handle_b)`, `fetch_slice(handle, offset, limit)`. This is the existing
"large content is truncated with an explicit marker and fetchable via a tool" principle, made
systematic. Handles must be validated against the caller (same user, same conversation) in the choke point.

### 6.2 Condensing tools

Prefer tools that return answers, not output: "next hop for X", "interfaces with errors",
"BGP neighbours not established". They cut steps and tokens, and help any loop.

### 6.3 Parallelism for many devices

A tool accepts a device list and fans out inside one tool call (bounded concurrency, per-device
result record, partial failures reported per device). One step then covers 50 devices; the model
does not issue 50 calls. For truly large sweeps (hundreds of devices) hand the work to Hatchet and
return a handle that is polled.

### 6.4 Configurable step budget and cheap extensions

The cap of 8 stays the safe default but becomes a per-surface setting (e.g. the "general" surface
gets a higher cap, with a hard ceiling and a total token/time budget). Bundling tools
(`get_and_parse_config`) reduce steps without raising the cap.

### 6.5 State outside the prompt

For chains that outgrow one chat turn: a persisted *task scratchpad* (conversation-scoped record of
hypotheses, visited devices, finding summaries, handles). The model reads/writes it through tools
(`note`, `get_notes`). Old tool results can then be dropped from the prompt (summarise + keep handles)
without losing the thread. This also gives the resume point if a turn is interrupted.

### 6.6 Long-running work as Hatchet tasks

A long investigation that must survive a closed browser tab runs as a Hatchet task that calls the
same tool functions and writes progress to the scratchpad / conversation. Same code, different driver.

## 7. Loop-agnostic structure (the "do not block PydanticAI" rules)

> **Correction (2026-12-01, re-verified against `tools/base.py` 2026-12-03)** to rule 3 (and §12.6 rule 4): the choke point (`tools/base.py`) does input validation, error containment, redaction of the output and the size cap. Rights are checked by the readers on every call, data switches by each tool, handle ownership by the result store, audit refs by each tool (`doc/claude/auth.md`).

Keep these seams stable so the loop can be swapped behind them:

1. **Tools are plain functions with Pydantic input/output models**, in `tools/*.py`, knowing nothing
   about the loop. The loop derives the provider tool schema from the model (JSON Schema). A
   PydanticAI agent can register the same functions unchanged.
2. **Validation errors go back to the model** as tool errors and count against the step cap
   (already required for local models); this replaces PydanticAI's validation-retry feature.
3. **One choke point** (`tools/base.py`) does rights, opt-in, redaction, size caps, audit, handle
   ownership. No such logic inside the loop. If PydanticAI is adopted, tools are registered through a
   thin adapter that calls this choke point.
4. **A narrow runner interface** between `chat_service` and the loop, roughly
   `run(messages, toolbox, limits, user_ctx) -> AsyncIterator[AssistantEvent]`. Providers and the
   event stream (`text`, `tool`, `proposal`, `done`, plus new `exec_proposal`/`progress`) are the
   contract. Chat service, persistence and frontend depend only on this.
5. **Providers stay behind the adapter interface.** If PydanticAI is adopted it should sit on top
   of our adapters or our already policy-checked HTTP client, not bypass SSRF policy, user keys or the
   proxy key.
6. **No vendor- or model-specific branches** (existing rule).

With these, the swap is local to the runner implementation; tools, safety, run shell and handles move
over unchanged.

## 8. When to reconsider PydanticAI (triggers)

Start a small spike only when at least one is true, with concrete failing examples:

- Tasks routinely need multi-agent delegation (planner / parser / author) with hand-offs.
- Plans need persisted graph state with branching and resume that the scratchpad (§6.5) handles badly.
- Typed outputs and validation retries become a recurring source of bugs that §7.1/§7.2 do not fix.
- A fourth provider is requested (the "revisit if" condition of the no-abstraction decision).

Spike checklist: Python 3.14 compatibility and pinned version, a custom model wrapping our adapters,
all tools through the choke point, identical SSE events, 429/overflow/truncation mapping, SSRF policy
intact, no extra network egress.

## 9. Worked examples

> **Superseded (2026-12-01):** the tools named here were built under other names and shapes: device commands §29 (`propose_device_command`), config backups §30, parsing §43.

- **Fetch config -> parse -> Jinja2 template** (short chain, 3-4 steps, works with the current loop):
  `get_device_config(r1)` returns a handle + preview; `parse_output(handle, template)` returns a parsed
  handle + preview; `propose_template(...)` emits a template proposal. User confirms the execution
  proposal at step 1 and the template diff at the end.
- **Fault finding across devices** (grey zone): small scope (3-5 devices, 5-10 calls) fits a raised
  step cap. Large scope needs §6.1 handles, §6.2 condensing tools, §6.3 fan-out and §6.5 scratchpad.
  Either way the autonomy of the model raises the weight of the allow-list, rate limits and
  confirmation (§3).

## 10. Implementation order (tools §12, security §13, run shell §14; step 0 in §10a; layout §17)

> **Superseded (2026-12-01):** the order of work became §19.1; what was built is recorded from §27 onwards.

0. **First increment: Batfish read tools (§15.4, §10a).** Proves the tool layer without touching a
   device. Needs no change to Rules 3 and 4 as long as the tools only read from the Batfish service;
   they still need the data-class opt-in and redaction.
1. Amend `AI_ASSISTANT.md` invariants (Rules 3 and 4) with §3 (before any SSH tool).
1b. Released-workflow tools (§16): list, describe, start, status and result. Independent of the run shell
   (they create ordinary runs), so they can ship before the ad-hoc execution tools.
2. Run shell decision (§14): recommended is a real `WorkflowRun` under a hidden system workflow; do
   **not** make `workflow_id` nullable (§14.1 lists what depends on it).
3. Result handles + artifact storage + `query_result` / `fetch_slice` (§6.1). If step 0 is done, the
   handle mechanism already exists and is reused here.
4. Execution proposal flow + thin Hatchet task + allow-list + rights + rate limit.
5. Tools: `get_device_config`, `run_show_command`, `parse_output`.
6. Per-surface step budget, fan-out inside tools, condensing tools.
7. Scratchpad and (optional) Hatchet-driven long investigations.
8. Runner interface extraction (§7.4) if not already clean; PydanticAI spike only on §8 triggers.

### 10a. Step 0 in detail: Batfish read tools as the first increment

Why first: these tools read from a Batfish service and open no SSH session, so they carry the lowest
risk of all execution-like tools, and they exercise everything the later tools need.

What step 0 proves, in order:

1. **Tool module and registration:** a new `tools/batfish_tools.py` with typed Pydantic inputs
   (`extra="forbid"`, bounded lists) and a "general" surface in `surfaces.py` that offers them.
2. **Standard result envelope:** `{rows, total_rows, truncated}` plus a preview size constant, shared
   helpers next to `tools/base.py` (§15.2 items 2 and 8).
3. **Handles:** results above the preview size are stored and referenced by handle; `query_result` and
   `fetch_slice` work on them; ownership is checked on every use (§6.1, §12.6). For step 0 the storage
   can be a per-conversation store (no run shell needed because nothing is executed on a device);
   decide here whether it moves to run artifacts later (§14).
4. **Redaction and opt-in:** each tool is labelled with its data class (topology, configs are class B/C)
   and returns `not_shared` when the user has not opted in (`run_tools.py` pattern).
5. **Audit and limits:** ids only in `audit_refs`; `rate_limited(...)` on the endpoint; per-turn step
   cap as today.
6. **Tests without an LLM:** invalid input, opted-out sharing, truncation and handle ownership,
   authorisation failure (§12.6).

Candidate tools, in order of value (names follow §15.4; wrap the existing Batfish service code, do not
call Batfish a second way):

| Tool | Notes |
|---|---|
| `get_routes` | `prefix_match_type=LONGEST_PREFIX_MATCH` answers "which route does this IP use" |
| `get_traceroute` | `trace_format=summary` by default, `max_traces` bounded |
| `get_bgp_session_status` | status per session, condensed |
| `get_interface_properties` | projected to useful fields |
| `analyze_acl` / `check_reachability` | bounded result, summary first |
| catalog tool (later) | allow-listed questions only, each with a data-class label and size policy |

Preconditions to check first: which Batfish reads exist as services versus only as step executors
(`batfish_*` steps); where the snapshot comes from (a snapshot made by a workflow run, selected by id,
or created from inventory) and who may use it. The assistant must not take a filesystem path or a
network destination from the model (§15.3).

Exit criteria for step 0: the model can answer "which route does 10.1.2.3 use on r1, and where does a
packet to it go?" with at most 3 tool calls, no result above the preview size enters the prompt, and an
opted-out user gets `not_shared` for every tool.

## 11. Open questions

Decided on 2026-10-28, see §19: confirmation policy, run shell, permission, execution location, handle
storage, released-workflow rules. Still open:

- Exact allow-list grammar for device commands, and where it is enforced (choke point plus the
  execution module, §13.2).
- Retention and size limits for handles (§19 D6); behaviour when Redis is unavailable.
- Does the "general" surface need its own prompt and toolbox in `surfaces.py`? (Probably yes: new
  builder and prompt; check whether `surface` is a closed set, §18 fact 8.)
- The items in §14.7, §16.9 and §17.5 that §19 does not settle.
- Exact permissions and rate limits of `routers/netmiko.py` (to be read before phase 3, §18 fact 11).

## 12. Tools (deep dive)

> **Superseded in part (2026-12-01):** §12.2-§12.4 propose tools that were never built under these names (`propose_show_command`, `propose_get_config`, `propose_execution`, `propose_config_change`, `list_inventory`, `resolve_ssh_credential`); see `propose_device_command` (§29) and `get_config_backup` (§30). No tool changes a configuration. §12.6 rule 4: see the correction at §7.

### 12.1 What exists

A tool is `Tool(name, description, input_model, handler)` (`tools/base.py`). `Toolbox.execute`
already is the choke point: it validates the input with the Pydantic model (errors go back to the model
as text), runs the handler, contains every exception (logged, generic message to the model),
redacts the output, detects `not_shared` markers and truncates at `MAX_TOOL_OUTPUT_CHARS` (20 000).
`ToolContext` carries `user_id`, `redactor`, `sharing` (the opt-in) and `audit_refs`, and is built per
request. The handler contract is `async (ToolContext, args) -> ToolOutput`, where `ToolOutput` has
`content` (to the model), `proposal` (to the client only), `truncated` and `withheld`.
The module docstring states the rule "pure read or proposal; nothing here executes or touches a
device". The new tools change that rule (§13).

### 12.2 Tool classes

| Class | Examples | Executes? | Goes through |
|---|---|---|---|
| Read | `list_inventory`, `query_result`, `fetch_slice`, `get_notes` | no | today's path |
| Proposal | `propose_template`, `propose_config_change`, **`propose_execution`** | no | proposal event, user confirms |
| Execution (new) | `get_device_config`, `run_show_command`, `parse_output` | yes, on the user's click | Hatchet task (§4), never inline in the handler |

Important: the **handler of an execution tool does not touch a device**. It validates and returns an
`exec_proposal`; the device access happens in the Hatchet task after the user's confirmation (or, if
auto-run is later allowed, after the policy check in §13). This keeps `Toolbox.execute` free of
long-running I/O (the loop has a request timeout) and keeps the loop-agnostic property (§7).

### 12.3 Proposed tool set (first increment)

| Tool | Input (Pydantic) | Result to the model |
|---|---|---|
| `propose_show_command` | `devices: list[str]` (max N), `command: str`, `parse: bool` | proposal only; after confirmation the result arrives as a handle message (§12.5) |
| `propose_get_config` | `devices`, `format: running\|startup` | same |
| `parse_output` | `handle`, `parser: textfsm\|genie`, `template?` | new handle + preview + row count |
| `query_result` | `handle`, `filter?`, `fields?`, `limit` | bounded rows |
| `fetch_slice` | `handle`, `offset`, `limit` | bounded text |
| `diff_results` | `handle_a`, `handle_b` | bounded diff |
| `propose_template` / `propose_config_change` | existing / new | proposal with diff |

Naming: tools that need a click are named `propose_*` so the model and the UI see that they do not
return data immediately. The model gets the data in a later turn (see 12.5).

### 12.4 Reuse of existing code

Per task the Hatchet task calls one of:

- the step executor from `STEP_REGISTRY` (`run-command`, `get-device-configs`) with a config built by
  the tool layer from the validated tool input, **never** from raw model text (so `execution_mode`,
  `write_config_after_execution`, `auto_confirm_prompts`, `dry_run` and similar flags are fixed by the
  tool, not model-controlled; `run-command` has a `config_mode` that can write config and must be
  unreachable), or
- the netmiko service directly (`services/network/netmiko/service.py`) for "command + TextFSM", which
  avoids the `WorkflowContext` plumbing for plain reads.

Prefer the second where the step wrapper adds nothing; prefer the executor where artifacts,
credentials resolution (`resolve_ssh_credential`) and per-device outcomes are wanted. Decide per tool
and write the choice in the tool module docstring.

### 12.5 Asynchronous results and the conversation

A confirmed execution produces a result that arrives after the model turn ended. Options:

- **A (preferred):** the Hatchet task writes the result handle(s) + preview to the conversation as a
  *tool-result message* tied to the original tool call id; the UI shows progress via `progress`
  events, and the loop continues in the next turn ("continue" is automatic when the result lands, or
  the user sends the next message). Needs: a conversation store that accepts a late tool result
  (`ai_conversations` / `conversation_service.py`) and a resume path in `chat_service`.
- **B:** the execution proposal is awaited inside the turn (the SSE stream stays open while the user
  confirms and the task runs). Simple, but ties the turn to a held connection and the loop timeout,
  and breaks for long tasks. Use only for a first prototype.

### 12.6 Tool design rules

1. Input models `extra="forbid"`, bounded lists (max devices per call), bounded string lengths,
   enums instead of free text wherever possible.
2. Output always bounded; large data becomes a handle (§6.1). The preview size is a constant, not a
   parameter.
3. Every device-related value passes `ctx.sharing` (class B/C), like `run_tools.py`.
4. IDs and handles the model supplies are **re-authorised on every use** (ownership check in the
   choke point; *read since 2026-12-03: the result store and the reader do it, see the correction under §7*); the model never receives a capability it can pass on to another user.
5. No tool returns secrets; credential references are by name (`resolve_ssh_credential`), the secret
   is resolved inside the task and registered for redaction (`unwrap_secret`).
6. Each tool has a unit test for: invalid input, opted-out sharing (`not_shared`), truncation, and
   authorisation failure.
7. **Naming (pinned by `tests/unit/test_ai_tool_naming.py` over every surface; the verb list is in
   `AI_ASSISTANT.md` §3.5):** reads use a read verb (`get_`, `list_`, `find_`, `search_`, `preview_`, ...);
   every tool that proposes an effect starts with `propose_`; no tool name starts with `run`, `trigger`,
   `execute`, `start` or `delete`. Hence
   `get_traceroute` (not `run_traceroute`) and `propose_workflow_run` (not `start_workflow`). Names of
   the Batfish MCP server's tools in §15 are quoted from that project and are not ours.
8. **Switch clause (pinned by `tests/unit/test_ai_switch_clauses.py` over every surface):** a description names the
   data switches its answer needs in one closing "Needs ..." sentence; a tool that needs none is on a reviewed exempt
   list (`AI_ASSISTANT.md` §3.5).

## 13. Security (deep dive)

> **Superseded in part (2026-12-01)** by §19 D1/D3/D4 and §29 (§13.2 layers 4-7, §13.4, §13.5): no Hatchet task, no stored confirmation hash, no `exec_proposal` event and no `ai_assistant:run_commands` permission. A signed token is verified in `POST /ai/exec/device-command`; the permission is `netmiko:execute` (`doc/claude/auth.md`).

### 13.1 Threat model

Assets: device access (SSH credentials, write access to network gear), device data (configs,
topology), other users' data, the Redis/DB state.

Attackers: (1) **Prompt injection** through anything the model reads: device banners, interface
descriptions, config comments, SNMP locations, Nautobot fields, run logs, file contents. (2) A
legitimate low-privilege user trying to escalate through the assistant. (3) A confused model making a
wrong but "valid" call (large blast radius, repeated calls, wrong device).

Core property to preserve: **the model's text never becomes a device-side effect without a gate that
the model cannot satisfy by itself.**

### 13.2 Layers

| Layer | Control | Where |
|---|---|---|
| 1. Capability | Execution tools are offered only if the operator enabled them, the user has the permission, and the surface is allowed. Off by default. | settings/policy (`policy.py`), `surfaces.py` |
| 2. Command policy | Allow-list of read-only commands; deny list for config mode, `reload`, `copy`, `write`, `delete`, `erase`, `debug`, `terminal`, redirections and pipes that write, command chaining characters (`;`, `&&`, newline). Matching on the normalised command, per device platform. | one module, called from the tool **and** again in the Hatchet task (defence in depth: the task never trusts the queue payload) |
| 3. Fixed flags | The tool builds the step config; mode flags are constants. No model-controlled `config_mode`. | tool module |
| 4. Confirmation | The click starts the task; the confirmation shows the exact devices and command. The task stores a hash of what was confirmed and refuses a payload that differs. | `POST /ai/exec`, task |
| 5. Authorisation | `user_id` from the JWT of the confirming request (not from the payload), `workflows:execute` or `ai_assistant:run_commands`, device visibility via the user's inventory access. | router + task |
| 6. Credentials | Resolved with `acting_user_id`; only credentials that user may use. Secrets never in the prompt, the payload, logs or results (redaction + `secret_fields`). | `resolve_ssh_credential` |
| 7. Limits | Max devices per call, max commands per call, per-user `rate_limited("ai_exec", ...)`, per-conversation budget, per-device timeout, Hatchet execution timeout, `device_sessions` pool closed after the task. | router + task |
| 8. Output | Class C data only after opt-in; redaction on every result; handle storage per user. | choke point |
| 9. Audit | One audit record per confirmed execution: user, conversation id, device ids, command hash, task id, outcome. Ids only, no content (existing `audit_refs` principle). A `WorkflowChange`-style record is not needed for reads. | `audit.py` |

### 13.3 Prompt injection specifically

- The tool descriptions and the system prompt tell the model that tool output is untrusted data
  (already the case); this is **not** a control, only a hint.
- Real controls are layers 2 to 4: even a fully compromised model can only *propose* an allow-listed
  read command on devices the user can already access, which the user then sees verbatim.
- The confirmation UI must show the **actual command and devices**, not the model's description of
  them, and must not render untrusted text as markdown/links in that dialog.
- Output that came from a device is wrapped/marked as data when it is put back into the conversation
  (existing practice for run logs); a handle preview is treated the same.
- Chained attacks: a result handle from device A being used by a tool call on device B is allowed
  (read-only), but a *write* path (`propose_config_change` and later deploy) always goes through the
  existing save path with RBAC and `WorkflowChange`. The assistant has **no** deploy tool; deployment
  stays a normal workflow run by the user.

### 13.4 Auto-run of allow-listed reads (later, optional)

If confirmation proves too slow for investigations (many reads across devices), allow auto-run only
when all hold: per-user opt-in in AI settings, operator switch, command on the strict read allow-list,
device count within a small limit, and rate limit/budget per conversation. Everything else still needs
a click. This is a separate decision (open question in §11) and must be documented in
`AI_ASSISTANT.md` as a deliberate exception to the rule that the model never executes.

### 13.5 Changes to existing documents and checks

- `AI_ASSISTANT.md` Rules 3 and 4 and the `tools/base.py` docstring ("nothing here executes ... touches
  a device") are rewritten to: *the model never executes; confirmed, policy-checked read tasks run in
  a Hatchet task as the user.*
- New permission, if chosen: `ai_assistant:run_commands`. It is not in the viewer set
  (`VIEWER_PERMISSIONS`); document it in `doc/claude/auth.md`.
- Guard scripts: extend or add a check that `services/ai_assistant/` imports netmiko/steps only through
  the one execution module, so no other tool can open a device session (same idea as
  `check_text_sql.py`).
- Tests: command policy table tests (allowed, denied, bypass attempts: case, whitespace, unicode
  homoglyphs, `|` and `;`, abbreviations like `conf t`, `wr`), payload-tamper test (confirmed hash
  mismatch), RBAC test (user without permission cannot confirm), secret-leak test on results.

## 14. Run shell (deep dive)

> **Not built (2026-12-01):** deferred by §19 D5.

### 14.1 What the executors really require

Verified in the code:

- `WorkflowContext` requires `run_id: str` and `workflow_id: str` (`models/workflow_context.py`).
- Executors read `run.id`, `run.run_inputs` and `run.triggered_by_id` (`get-device-configs`,
  `run-command`: credential resolution runs `acting_user_id=run.triggered_by_id`). A few common helpers
  read `run.workflow_id` and load the workflow (`workflow_steps/common/notification_context.py`).
- Artifacts are keyed by the **run uuid** (`FilesystemArtifactService`: `meta["run_id"]` is the uuid);
  retention deletes by `delete_for_run(run_uuid)` and purges as **orphan** every artifact whose run uuid
  is not in `valid_run_uuids` once it is older than a grace period. So artifacts of a run that has no
  row in `workflow_runs` would be deleted by the orphan sweep.
- Log-attribute files live under `<root>/<workflow_id>/<run_uuid>/` (`log_attribute_files.py`).
- `workflow_runs.workflow_id` is `NOT NULL`, FK to `workflows.id`, `ondelete=CASCADE`.
- `RunService` calls `_assert_workflow_access(run.workflow_id, user_id)` in about a dozen places (read,
  cancel, delete, events, artifacts), plus the dashboard, schedules and the AI `run_reader`.

### 14.2 Option A: real `WorkflowRun` with a hidden system workflow

Instead of making `workflow_id` nullable (which breaks all the above), create **one system workflow
per user** (or one global), e.g. name `__ai_assistant__`, flagged so it is hidden from lists, and
create the AI task runs as normal `WorkflowRun` rows with `trigger_type="ai_assistant"` under it.

- Pros: no schema change to `workflow_runs`; artifacts, orphan sweep, retention, redaction, run events,
  audit and `_assert_workflow_access` work unchanged; the existing runs page can show these runs
  (filter by `trigger_type`) so users can inspect what the assistant did; `delete_run_dir` paths stay valid.
- Cons: a "fake" workflow object must be excluded from workflow lists, schedules, exports and the
  git-versioned workflow store; per-user ownership of the hidden workflow must be settled
  (a per-user row keeps `_assert_workflow_access` meaningful; a global one needs an explicit rule).
- Needs: a flag column on `workflows` (e.g. `is_system`/`hidden`, **nullable-safe add** via
  `AutoSchemaMigration`) and filters in the workflow list/schedule/export queries; a new
  `trigger_type` value (the column is `String(20)`, no enum; `ai_assistant` is 12 chars); a repository
  method `create_ai_task_run(user_id, device_ids)`.

### 14.3 Option B: separate `ai_task_runs` table

A new table (`user_id`, `conversation_id`, `status`, `task_ids`, timestamps, `uuid`) and a small adapter
object exposing what the executors read (`id`, `uuid`, `run_inputs`, `triggered_by_id`,
`workflow_id`).

- Pros: no fake workflow, no pollution of workflow queries, clean ownership by user and conversation.
- Cons: artifacts need the run uuid to be in `valid_run_uuids` for the orphan sweep, so the retention
  service must be extended to include these uuids; run events, log-attribute paths and the runs UI
  must be re-plumbed or duplicated; any executor or helper that does `isinstance`/ORM access on
  `WorkflowRun` or `object_session(run)` (both seen in the executors) would break with an adapter,
  because `object_session(run)` returns the DB session from the ORM instance.

`object_session(run)` is used by `get-device-configs` and `run-command`; this alone argues for a real
ORM row, i.e. option A, or an ORM-mapped class for B.

### 14.4 Option C: no run at all for plain reads

For "command + TextFSM" and "get config" the netmiko service can be called directly (§12.4) with
credentials resolved by the tool layer. Results are stored as AI-owned artifacts. No `WorkflowRun`.
Cons: two code paths for storing results, no run-level audit, and artifact ownership/retention must be
built for AI artifacts separately. Reasonable as a first spike for single-device reads, not as the
end state.

### 14.5 Recommendation

**Option A with a hidden system workflow per user**, revisited after a spike that checks:

1. which workflow queries need the hidden flag (lists, schedules, exports, dashboard, git versioning),
2. that `_assert_workflow_access` passes for the owner and rejects others,
3. that retention, the reaper (`run_reaper`) and `purge_retention` treat the runs correctly
   (they must not be reaped as "stuck" while a long investigation runs; they must be purged after
   `RUN_RETENTION_DAYS`),
4. that the runs page filters or labels `ai_assistant` runs.

Granularity: **one run per confirmed execution** (not per conversation), so the retention and the
reaper rules fit short-lived runs; the conversation links to the run ids (`audit_refs`). Result handles
(§6.1) point to artifacts of those runs.

### 14.6 Hatchet side

- A new, thin `hatchet.workflow(name="AiToolExecution", input_validator=...)` in
  `backend/hatchet/workflows/`, registered in the worker like the others; input carries only
  `run_id`, `user_id`, `confirmation_hash`, the validated tool name and arguments; no secrets, no free
  command text beyond the already policy-checked argument.
- Inline comment on queue/worker settings is required by the project rules for Hatchet code
  (`doc/claude/development.md`, "Python Conventions"). The task sets `execution_timeout` and uses
  bounded concurrency per user so one user cannot saturate the worker slots.
- The task opens its own DB session (`SessionLocal`), runs the executor/service, always closes the
  `DeviceSessionPool`, writes the result handle, and finalises the run status. On any exception: fixed
  message plus `error_id`, the stack in the worker log (same pattern as `run_device_group`).
- Cancel: the same owner-only cancel rule as any run (`triggered_by_id`).

### 14.7 Open points specific to the run shell

- Hidden workflow per user vs one global system workflow (ownership and access rule).
- Whether `WorkflowContext.workflow_id` gets the hidden workflow id or a fixed string such as
  `"ai-assistant"` (helpers that load the workflow by id would fail on the string).
- Whether AI runs appear in the user's run list by default.
- Retention class for AI task runs (shorter than workflow runs?).

## 15. Reference study: the Batfish MCP server

> **History (D12-d, 2026-12-02):** a study of another project, kept for the record. It is not a plan; the tools it inspired are in the catalogue of `REFERENCE.md`.

Source: `batfish/pybatfish`, `pybatfish/mcp/server.py` (~1770 lines, Apache-2.0, marked **beta**;
FastMCP, stdio transport, entry point `batfish-mcp`). It is not in `batfish/batfish`. Read at the
default branch on 2026-10-28. We use it for ideas on tool design only; we do not adopt its code, its
transport or its trust model.

### 15.1 Tool surface (about 40 tools)

| Group | Tools |
|---|---|
| Sessions / snapshots | `register_session`, `list_sessions`, `get_server_info`, `list_networks`, `set_network`, `delete_network`, `list_snapshots`, `init_snapshot`, `init_snapshot_from_text`, `delete_snapshot`, `fork_snapshot`, `generate_dataplane` |
| Diagnostics of parsing | `get_parse_warnings`, `get_init_issues`, `get_file_parse_status`, `get_vi_conversion_status`, `get_vi_conversion_warnings`, `get_undefined_references`, `get_defined_structures`, `get_unused_structures` |
| Forwarding analysis | `run_traceroute`, `run_bidirectional_traceroute`, `check_reachability`, `detect_loops`, `analyze_acl`, `search_filters`, `compare_filters` |
| Routing | `get_routes`, `compare_routes`, `get_bgp_rib`, `get_evpn_rib`, `get_lpm_routes`, `get_bgp_session_status`, `get_bgp_session_compatibility`, `get_bgp_peer_configuration`, `get_bgp_process_configuration` |
| Inventory | `get_node_properties`, `get_interface_properties`, `get_ip_owners`, `get_edges` |
| Escape hatch | `list_questions`, `run_question` |

### 15.2 Patterns worth copying

1. **Mostly one tool per intent, plus a generic escape hatch.** Frequent questions get a dedicated tool
   with named, typed parameters; everything else goes through `run_question(question, parameters)` with
   `list_questions` for discovery, and unknown names are rejected with a pointer to `list_questions`.
   This keeps the tool list from growing without bound while nothing is unreachable.
   *For us:* dedicated tools for the 5 to 10 common reads, one catalog-style tool for the rest. Our
   escape hatch must be an allow-listed catalog (§13), never free text.
2. **Output shaping is a parameter of the tool**, not a global cap. `max_rows` turns a bare array into
   `{"rows", "total_rows", "truncated"}`, so the model sees that data was cut and by how much.
   `run_traceroute(trace_format=text|structured|summary, max_traces)`: `summary` collapses identical
   (disposition, node path) traces into counts. That is a **condensing tool** in the sense of §6.2.
   *For us:* make `{rows, total_rows, truncated}` our standard result envelope and add summary modes
   where raw data is large. Their `max_rows` default is 0 = unlimited; ours must default to a safe cap
   (their server has no equivalent of `MAX_TOOL_OUTPUT_CHARS`).
3. **Hide deprecated or redundant columns** (`_drop_legacy_nexthop_columns`): less noise and fewer
   tokens for the model, no loss of information. *For us:* project parsed output to the useful fields.
4. **Explicit state in every call.** Every analysis tool takes `network` and `snapshot` and sets them
   on the session itself (`_analysis_session`), so the model never relies on hidden "current snapshot"
   state and calls are order-independent. *For us:* tools take explicit device list / handle, never an
   implicit "current device".
5. **Docstrings are the prompt.** Each tool has a docstring with a purpose sentence, `:param` lines with
   examples (`'10.0.0.1'`, `'bgp,ospf'`, `'1024-65535'`) and a `:return:` shape, and the server has an
   `instructions` string telling the model where to start. *For us:* same discipline for `Tool.description`
   and for the field `description=` in the Pydantic input models.
6. **Diagnostics as first-class tools** (`get_parse_warnings`, `get_init_issues`, undefined references):
   the model can check whether its input was understood before reasoning about results.
   *For us:* a "was the output parsed?" signal on parse results (parser used, rows, unparsed lines).
7. **Bidirectional / compare variants** (`run_bidirectional_traceroute`, `compare_routes`,
   `compare_filters`) fold a common two-call pattern into one call and save steps (§6.4).
8. **Small helper layer** for JSON handling (`_df_to_json`, `_json_default` sorts sets, strings the rest)
   so tool bodies stay short. *For us:* shared result-serialisation helpers next to `tools/base.py`.

### 15.3 What we deliberately do differently

| Their choice | Our choice | Why |
|---|---|---|
| Every parameter is a string, including lists and JSON objects (`nodes: str`, `extra_args: str = "{}"`) parsed in the tool | Typed Pydantic input models (lists, enums, bounded ints) with `extra="forbid"` | validation errors go back to the model (§12.6); fewer malformed calls from weak models |
| `max_rows=0` means unlimited, truncation is opt-in | Output always bounded, handles for the rest (§6.1) | a multi-device run would flood the context |
| No users, rights, redaction, audit; trust model of a local stdio process | RBAC per call, opt-in data classes, redaction, audit, rate limits (§13) | multi-user server with device access |
| Process-global session registry (`_session_configs`, `_session_cache`) | Request-scoped `ToolContext`, handles owned per user | tenancy and testability |
| `init_snapshot(snapshot_path)` reads an arbitrary local path | No tool takes a filesystem path from the model | path traversal / data exfiltration; snapshots come from our own steps (`batfish_init_snapshot`) |
| `register_session(host, ...)` lets the model point the server at another host | No tool lets the model choose a network destination | SSRF policy (`core/safe_urls.py`); sources are admin-configured |
| Errors are raised exceptions, FastMCP renders them | `ToolOutput(is_error=True)` with a fixed message, details in the log | no internal text to the model or client |
| Pure analysis server: no tool changes a device | Same for the first increment; writes only as proposals | §13 |

### 15.4 Overlap with our existing Batfish steps

We already have `batfish_init_snapshot`, `get_batfish_devices`, `batfish_node_properties`,
`batfish_interface_properties`, `batfish_routing_table`, `batfish_ospf_facts`, `batfish_bgp_facts`,
`batfish_path_check`, `batfish_acl_check`, `batfish_extract_facts`, `batfish_validate_facts`. The
assistant tools should wrap the same service code, not call Batfish a second way. Candidate first set,
roughly in the order of value: `get_routes` (with `prefix_match_type=LONGEST_PREFIX_MATCH` for "which
route does this IP use"), `get_traceroute` (summary mode), `get_bgp_session_status`,
`get_interface_properties`, `analyze_acl`, `check_reachability`, plus a catalog tool for the rest.
These are reads against a Batfish service, so they are the lowest-risk execution-like tools: they touch
no device. They are a good **first increment to prove the tool layer** (handles, envelope, redaction,
audit) before the SSH-based tools exist. Batfish data still counts as data class B/C (topology,
configs) and goes through the opt-in.

### 15.5 Open questions from this study

- Which Batfish reads does the existing code already expose as services (versus only as step
  executors)? Wrap services where they exist; extract a service where only an executor exists.
- Snapshot lifecycle for the assistant: reuse a snapshot made by a workflow run (by handle/id) or let a
  tool create one from the current inventory? The reference server leaves this to the model; we should not.
- Do we expose a generic `run_question` catalog at all? Useful for reach, but every entry then needs a
  data-class label and a size policy (§12.6).

## 17. Code layout

### 17.1 Rule

Tools are **thin adapters**; logic lives in **services** that workflow steps and tools both call.
Tools do not live next to `workflow_steps/`, and they never import it.

- `workflow_steps/` is a plugin system (`executor.py`, `config.py`, `registry.yaml`,
  `step_registry.py`, a frontend `ConfigPanel`, a canvas node). A tool has a different consumer and
  different needs (Pydantic input, data class, redaction, handles). A second registry beside it would
  duplicate the concept.
- `services/*` must not import `workflow_steps.*` (enforced in
  `services/workflow/workflow_validation_service.py`; CLAUDE.md: "External code must never import
  `workflow_steps` packages directly"). A tool that called an executor directly would break that rule.
  The only legitimate path to an executor is the run engine (`StepRunner -> STEP_REGISTRY`).
- Executors carry workflow concepts (`WorkflowContext`, `WorkflowRun`, `node_id`, `StepOutcome`) that
  a one-command tool does not need.

A tool therefore does: validate (Pydantic) -> check rights and data class -> call a service ->
return the result envelope (§15.2) or a handle (§6.1). Anything beyond that is a smell.

### 17.2 Proposed tree (all Python under `backend/`)

> **Superseded (2026-12-01):** the built layout differs (no `execution/` package); the modules are listed in §27 and the newer sections. `routers/ai_assistant.py` is now the package `routers/ai_assistant/` (`api`, `chat`, `deps`, `exec_routes`, `results`, `settings_routes`).

```
backend/
  services/
    network/netmiko/         # exists: send_command(s), get_running_config, textfsm      (tools + steps)
    batfish/                 # exists: BatfishService (routes, reachability, bgp, ospf, ...) (tools + steps)
    ai_assistant/
      agent_loop.py, chat_service.py, providers/, ...      # exist
      tools/
        base.py                    # choke point (exists)
        batfish_tools.py           # new: adapter on services/batfish
        device_tools.py            # new: propose_show_command, propose_get_config, parse_output
        result_tools.py            # new: query_result, fetch_slice, diff_results
        released_workflow_tools.py # new: list/describe/start/status/result (section 16)
        workflow_tools.py          # exists: authoring (proposals); keep separate from the above
      results/                     # new: handle store, result envelope, preview size constants
      execution/                   # new: command policy (allow-list), confirmation hash, task payload
  hatchet/workflows/
    ai_tool_execution.py           # new: thin task (section 14.6)
  routers/
    ai_assistant.py                # exists; add confirm/exec endpoint here or in routers/ai_exec.py
  repositories/
    ai_result_repository.py        # only if handles are stored in the database
  core/models/
    ai_results.py                  # only if handles are stored in the database
```

Frontend (confirmation dialog, execution proposal card, progress, result view) goes under
`frontend/src/components/features/ai-assistant/`, next to the existing panels, with query hooks in
`hooks/queries/` and keys in `lib/query-keys.ts` (project rules, `doc/claude/frontend.md`).

If the number of tools grows, split `tools/` into subpackages (`tools/batfish/`, `tools/devices/`,
`tools/workflows/`); one module per domain, not per tool.

### 17.3 What can be reused as is, and what must be extracted

Checked by reading the code:

| Need | Status |
|---|---|
| Batfish reads | `services/batfish/client.py::BatfishService` already offers `routes`, `reachability`, `test_filters`, `node_properties`, `interface_properties`, `ospf_*`, `bgp_*`, `bgp_session_status`, `file_parse_status`, `undefined_references`, `unused_structures`, `generic_question`, `list_snapshots(_with_metadata)`. **Reusable as is.** No `traceroute` method yet: add it to the service (not to a step). |
| Batfish snapshot choice | `workflow_steps/common/batfish_context.py` resolves the snapshot from an upstream step via `WorkflowContext`: workflow-specific, **not reusable**. The tool needs its own snapshot selection on top of `list_snapshots_with_metadata` (§15.5). |
| Run a command | `services/network/netmiko/service.py::NetmikoService.send_command(s)` supports TextFSM (`use_textfsm`); device type via `services/network/netmiko/platform.py`. **Reusable.** An ad-hoc path with host validation and credential-by-id already exists: `NetmikoPreviewService` (§18, fact 5). |
| Fetch configs | `NetmikoService.get_running_config` / `get_startup_config` / `get_configs`, and `NetmikoPreviewService.get_configs`. **Reusable.** |
| Per-device loop, retry, outcome shaping | in `workflow_steps/run_command/exec_mode.py` (~300 lines) and `get_device_configs/executor.py`. Tied to `DeviceContext`, `StepOutcome`, `fail_device`, `record_dry_run`; **stays in the steps**. The tool calls `NetmikoService` directly (§18, fact 3). |
| TextFSM/Genie normalisation | `workflow_steps/run_command/enrichment.py` works on `DeviceContext`. For tools, call the netmiko TextFSM path and shape the result in the tool; do not import the step module. |
| Credential resolution for the acting user | `workflow_steps/common/credential_resolver.py` is already a thin shim over `services/credentials/manager.py::CredentialManager(db, acting_user_id=...)`. **No extraction needed**: tools call `CredentialManager` (its docstring says new code should). |
| Run creation | `RunService.trigger_run` / `_create_and_dispatch_run` (services/execution): reusable for released workflows (§16). |

So the refactoring is smaller than first assumed (see §18): **at most a shared per-device fan-out
helper, and a traceroute method on `BatfishService`.** Everything else is reuse.

**Extraction means moving, not copying.** The forbidden import direction does not cause duplicate
code as long as shared logic is moved into a service and the step is changed, in the same PR, to call
that service:

```
before:  step ──> workflow_steps/common/credential_resolver.py
after:   step ──┐
                ├──> services/credentials/ (resolver)
         tool ──┘
```

- A step gets thinner, not heavier; this is the layering the project already prescribes
  (Model -> Repository -> Service -> Router; logic in services).
- What stays separate on purpose is the adapter layer, because step and tool serve different
  contracts: step config in / `StepOutcome` + `DeviceContext` out versus Pydantic tool input in /
  result envelope or handle out (plus redaction, data class, audit). That is small mapping code, not
  duplicated domain knowledge.
- Copying part of an executor into a tool is the failure mode to avoid. Countermeasures: the import
  check in §17.4, a review rule (needing something that exists only in a step means: move it to a
  service first, point the step at it, in the same PR) and service-level tests that both callers share.
- Relaxing the rule so tools may import `workflow_steps.common.*` is rejected: the rule is documented
  and tested in the project, and the import would tie the assistant to plugin internals that change
  more often than services do.

### 17.4 Guard rails for the layout

- Add a check script (same style as `scripts/check_text_sql.py`) that fails when
  `services/ai_assistant/` imports `workflow_steps`, `netmiko` or `paramiko` directly, or opens an
  SSH session outside `services/ai_assistant/execution/` plus the Hatchet task. The command policy and
  the one execution module are then the only way to reach a device.
- Tool modules import only: `tools/base.py`, services, `core.*`, models. No router, no repository
  (the `check_router_repositories.py` spirit), no direct `sqlalchemy.text()`.
- One test module per tool module, runnable without a model (§1a, §12.6).
- Documentation: register new tools in `doc/ai_integration/AI_ASSISTANT.md` §3.5 (tool table) and add
  the rights/permission entries to `doc/claude/auth.md` when they exist.

### 17.5 Open points

- (Resolved by §18 fact 4: `CredentialManager` already takes `acting_user_id`; no extraction.)
- Do handles live in the database (new table, repository, retention) or as artifacts of a run
  (§14)? This decides whether `results/`, `ai_result_repository.py` and `core/models/ai_results.py`
  exist.
- Does `routers/ai_assistant.py` get too large? A separate `routers/ai_exec.py` for confirm, status and
  cancel keeps rate-limit buckets and permissions separate. *(Done 2026-12-01: `routers/ai_assistant/` is a package;
  the confirm routes are `exec_routes.py`, chat `chat.py`, downloads `results.py`, shared dependencies `deps.py`.)*

## 18. Pre-checks before implementation (plan item 0.3), facts by reading the code

> **Historical (2026-12-01):** facts of 2026-10-28; several changed since. Re-read the code before relying on one.

Read on 2026-10-28; nothing was run. Each fact says what it changes in this document.

1. **Run status and result reading already exist as tools.** `services/ai_assistant/run_reader.py::DbRunReader`
   delegates to `RunService` (so visibility rules are the REST ones), requires `workflow_runs:read`, and
   uses a short `SessionLocal()` per call in `asyncio.to_thread`. `tools/run_tools.py` offers `get_run`,
   `get_step_result`, `get_artifact`, `list_run_events`, `get_run_workflow` (class B/C gated by the
   opt-in). *Effect:* for §16 `get_run_status` is `get_run`; `get_run_result` can reuse
   `get_artifact`. What is missing is only the "designated result" concept and the start tool.
2. **`object_session(run)` is used by about 16 executors** (for example `get_device_configs`,
   `secret_get`, `add_to_ise`, `deploy_rendered_template`) to obtain the DB session, and they raise
   `RuntimeError("... WorkflowRun has no active DB session")` without one. *Effect:* an adapter object
   instead of an ORM row cannot work (confirms §14.3). It only matters if executors are called, which
   §17 avoids; service-based tools need no `WorkflowRun` at all.
3. **`run-command`'s `exec_mode.py` need not be split.** It is bound to `DeviceContext`, `StepOutcome`,
   `fail_device`, `record_dry_run` and `ParsedRunCommandConfig`. Its core is
   `resolve_connection_device_type(...)` plus `NetmikoService.send_commands(..., use_textfsm=...)`, both
   in `services/`. `models.workflow_context` lives outside `workflow_steps/` and is importable.
   *Effect:* the tool calls `NetmikoService` directly; no extraction. `run-command` also has a
   `config_mode` that writes configuration (`write_config_after_execution`, `auto_confirm_prompts`);
   the tool must not expose any of it.
4. **Credential resolution needs no extraction.** `workflow_steps/common/credential_resolver.py` is a
   shim over `services/credentials/manager.py::CredentialManager(db, acting_user_id=...)`; global
   credentials plus the acting user's private ones resolve. *Effect:* §17.3 corrected above.
5. **Ad-hoc device and Batfish access without any run already exists in the Template Editor.**
   - `services/network/netmiko/preview_service.py::NetmikoPreviewService` (`run_commands`, `get_configs`)
     with host validation (`core/safe_hosts.py::validate_netmiko_preview_host`), credential by id with
     `acting_user_id`, router `routers/netmiko.py`.
   - `services/batfish/preview_service.py::BatfishPreviewService` (`run_routes`, `run_reachability`,
     `run_test_filters`, `run_generic`, facts), router `routers/sources/batfish/query.py` with
     `sources.batfish:query` permission, rate limits, `PREVIEW_ROW_LIMIT` (context var, capped by
     `MAX_PREVIEW_ROWS`) and `assert_batfish_network_exists`.
   *Effect:* (a) the app already accepts the principle "a user runs an ad-hoc read without a workflow
   run"; the new assistant tools can wrap these services, so **§14.4 option C (no run) becomes the
   natural start for ad-hoc tools** and the run-shell decision (§14) can be deferred until persistent
   audit or artifacts are needed; (b) their permissions, rate limits and host validation are the
   baseline the assistant tools must at least match; (c) the rule text in `AI_ASSISTANT.md` ("no tool can
   open an SSH session") concerns the assistant, not the app. Not yet verified: exact permission and
   rate limits on `routers/netmiko.py`, and whether the preview service stores anything.
6. **Batfish.** `BatfishService` takes a `BatfishConnection` (from
   `BatfishSourceConfigService.resolve_connection(source_id)`) and a network name; sessions are cached
   per `(host, port, network)`; the snapshot is passed explicitly on every question. Ad-hoc generic
   questions go through `query_helpers.py::GENERIC_QUESTION_ALLOWLIST` (BGP, OSPF, edges, named
   structures, ipOwners, undefined/unused references, filterLineReachability, switchedVlanProperties).
   **No traceroute** exists (not a method, not in the allow-list). Snapshot names are caller-chosen
   (workflow runs use `run-<uuid>`), so selection must sort by `creationTimestamp`
   (`list_snapshots_with_metadata`). The `viewer` role has `sources.batfish:read` but not `:query`.
   *Effect:* §10a: add traceroute to the service plus a bounded wrapper; reuse the preview service
   and its row cap for the first tools; define which permission the assistant tools require
   (`sources.batfish:query`); decide the snapshot selection rule (§15.5).
7. **`trigger_type`.** The API model is `TriggerType = Literal["manual", "scheduled", "webhook"]`
   (`models/runs.py`); `"workflow"` is set internally (`start_child_run`); the column is `String(20)`.
   *Effect:* `"ai_assistant"` (12 chars) needs the `Literal` extended or a dedicated server-side start
   method; screens that switch on `trigger_type` (dashboard, runs list) were not inspected.
8. **Conversations.** `ai_conversations` stores `messages` as JSON per `user_id`, `surface`
   (`String(32)`) and `subject_key`; surfaces are assembled in `surfaces.py` (one builder and prompt
   per surface). A late tool result (§12.5) needs a stored-message shape; not inspected in detail.
   *Effect:* the "general" surface is a new builder plus prompt; check whether `surface` values are
   validated against a closed set.
9. **No hidden/system flag on `workflows`.** `core/models/workflows.py` has none (columns: name,
   creator, visibility, canvas, static_attributes, `is_version_controlled`, ...). *Effect:* §14.2
   needs a new column and filters in workflow list/schedule/export queries; those queries were not
   inspected. With fact 5 this option is needed later than assumed.
10. **Run creation for released workflows** is `RunService.trigger_run(workflow_id, data, user_id)`:
    `_assert_workflow_access` (private workflows only for the creator), `resolve_run_inputs`,
    `_create_and_dispatch_run`. *Effect:* §16.5 holds as written; the permission check for
    `workflows:execute` is done by the router, so the new endpoint must repeat it.
11. **Not yet checked** (open before the matching phase): retention and run reaper behaviour for a
    non-workflow run source; exact router permissions/limits in `routers/netmiko.py`; UI places that
    list runs by `trigger_type`; closed set of `surface` values; `MAX_PREVIEW_ROWS` value.

### 18.1 Consequences for the plan

- Phase 1 (Batfish) is cheaper: services, allow-list, row cap and permission exist; add traceroute.
- Phase 3 (ad-hoc devices): no credential extraction, no executor split, and the run shell can start
  as option C; §14 becomes a later decision.
- Phase 2 (released workflows) is unchanged except for the `TriggerType` extension.
- The new risk to name: the assistant must not become a way around the rights, limits and host
  validation that the preview endpoints enforce; it must be at least as strict.

## 19. Decisions (proposal accepted 2026-10-28)

Principle: proceed in small, reversible steps from low risk to high risk, and use only paths the app
already guards. Costly decisions are deferred until real use informs them.

| # | Topic | Decision | Reason |
|---|---|---|---|
| D1 | Access to devices and Batfish | Wrap `NetmikoPreviewService` and `BatfishPreviewService`; no run (option C of §14.4). | The Template Editor already has this path with host validation, per-user credentials, allow-list, row cap and rate limits (§18 fact 5). No second security logic, no hidden system workflow. |
| D2 | Confirmation | Batfish reads run without a click. Everything that opens an SSH session needs the user's click. Auto-run of device reads is not part of the first version; if ever, behind a per-user opt-in. | Batfish touches no device and has an allow-list. SSH is the prompt-injection path (§3); the click is the one control the model cannot satisfy itself. |
| D3 | Permission | No new permission at first. Required: the same permission as the matching preview endpoint, an operator switch (off by default, in the style of `AI_ALLOWED_DATA`) and the data-class opt-in. A dedicated permission can follow on demand. | A new permission adds RBAC maintenance (P1 to P8). The operator switch is the honest emergency brake. |
| D4 | Where execution runs | After the click, in the exec endpoint, for small sets (about 10 devices, hard time limit, to be fixed in config). Hatchet only for large sets and long runs. The contract (payload, handle, confirmation hash) is designed so the same code runs in a Hatchet task later. | Preview endpoints work this way; fewer moving parts, faster feedback, easier tests. A deliberate concession to simplicity versus the initial Hatchet idea (§4, §14.6). |
| D5 | Run shell | Deferred. Until then an audit record with ids only (`audit_refs`). Decide §14 when artifacts must persist or runs get long. | Real requirements will make the choice easier. |
| D6 | Handles (§6.1) | Short-lived store with expiry (hours), per user, not in the database; Redis is the candidate. An expired handle returns a clear "expired, fetch again" message. | No migration, no retention job; matches intermediate results. Move to DB or run artifacts if results must live for weeks. Limit the size per handle. |
| D7 | Released workflows: version | ~~Any edit of a released workflow clears the release (no hash pinning).~~ **Replaced:** the release is hash-pinned (§16, `doc/claude/auth.md`). | ~~Simple to explain and safe; the admin re-releases deliberately.~~ |
| D8 | Released workflows: result | At release the admin marks one step output or artifact as the assistant result. Without it only status and step summary are returned. | The model gets a defined return value. |
| D9 | Released workflows: visibility and start | Only non-private workflows can be released. Starting always needs the user's click in the first version. | A private workflow is accessible to its creator only. A workflow may change devices. |
| D10 | PydanticAI | Not now. Spike only on the triggers in §8. | The loop was ~106 lines (~230 now); the work is in the tools; seams in §7 keep the switch local. |

### 19.1 Order of work (from the plan)

1. Plan item 0.2: amend Rules 3 and 4 in `AI_ASSISTANT.md` (also the `tools/base.py` docstring).
2. Phase 1: Batfish read tools (traceroute added to the service, preview service wrapped, result
   envelope and handles, "general" surface). §10a.
3. Phase 2: released workflows (§16, with D7 to D9).
4. Phase 3: device tools with click confirmation and small sets (D2, D4); run shell and Hatchet when
   real tasks require them.
5. Phase 4 and 5 on demand (§6, §8).

### 19.2 What we deliberately do not do (first versions)

- No auto-run of SSH commands.
- No new table for handles or results while short-lived storage is enough.
- No free `run_question` catalogue for Batfish at the start, only named tools.
- No calls from the assistant into executors (§17).

### 19.3 Assumptions to verify before the matching phase

- Permission and limits of `routers/netmiko.py` equal what D3 assumes ("same permission as the
  preview endpoint") before phase 3.
- Redis is sufficient for the expected handle sizes; otherwise cap sizes or switch the store (D6).
- Running device work inside the exec endpoint stays within request timeouts for the chosen set
  size (D4); otherwise lower the limit or move to Hatchet earlier, which brings §14 forward.

## 20. Handover: continuing locally

> **Historical (2026-12-01):** "no feature code exists yet" and the branch named below are the state of 2026-10-28; see §27 and the newer sections.

State on 2026-10-28: design and decisions are complete (§19); the invariants in
`doc/ai_integration/AI_ASSISTANT.md` and the `tools/base.py` docstring are amended; **no feature code
exists yet.** Branch: `claude/ai-assistant-hatchet-tasks-na2e5h` (based on `main`, documentation and
docstring changes only).

### 20.1 Getting the work onto the Mac

```bash
git fetch origin claude/ai-assistant-hatchet-tasks-na2e5h
git switch claude/ai-assistant-hatchet-tasks-na2e5h     # or: git switch -c <name> origin/<branch>
# local setup as in doc/claude/development.md (venv at ../.venv, Python 3.14, backend/.env)
```

Everything needed is in the repository: this file is the single source for the reasoning and the
decisions. Nothing lives only in the cloud session. Not saved (and not needed): the two read-only
clones of `batfish/batfish` and `batfish/pybatfish` used for the study in §15; re-clone
`batfish/pybatfish` and read `pybatfish/mcp/server.py` if the reference is needed again.

### 20.2 Read first, in this order

1. `doc/AI_TOOL_CHAIN.md` §1, §1a, §19 (goal, principle, decisions), then §18 (facts) and §10/§10a (order).
2. `doc/ai_integration/AI_ASSISTANT.md` principles 2 to 4, §3.5, §5, §17.
3. Code: `services/ai_assistant/agent_loop.py`, `tools/base.py`, `tools/run_tools.py` (pattern for
   class B/C tools), `services/batfish/preview_service.py`, `query_helpers.py`,
   `routers/sources/batfish/query.py`.

### 20.3 Next step: Phase 1, Batfish read tools (§10a)

Order inside phase 1:

1. Add a traceroute to `services/batfish/` (service level, not in a step); decide allow-list vs. a
   dedicated method (§18 fact 6).
2. Result envelope `{rows, total_rows, truncated}` and helpers next to `tools/base.py` (§15.2).
3. Handle store with expiry and ownership check (D6), plus `query_result` / `fetch_slice`.
4. `tools/batfish_tools.py`: typed Pydantic inputs, wrap `BatfishPreviewService`, data class labels,
   `get_traceroute`, `get_routes`, `get_bgp_session_status`, `get_interface_properties` first.
5. A `general` surface in `surfaces.py` (builder plus prompt); check whether `surface` is a closed set.
6. Tests without an LLM (§12.6) and the hardening test for the `general` surface (allowed
   `propose_*` names pinned; nothing starting with run/trigger/execute/start/delete).
7. Acceptance (§10a): "which route does 10.1.2.3 use on r1, and where does a packet to it go?" in at
   most 3 tool calls, tested with the smallest supported model.

Before starting, verify the assumptions in §19.3 and the "not yet checked" list in §18 fact 11 that
phase 1 touches (`MAX_PREVIEW_ROWS`, closed `surface` set).

### 20.4 Checks to run locally (from `doc/claude/development.md`)

`ruff check` on touched files, `python -m pytest` (at least `tests/unit/test_ai_hardening.py` and the
AI assistant tests), the guard scripts in `backend/scripts/` (`check_text_sql.py`,
`check_router_repositories.py`, `check_http_500_leaks.py`, `check_http_4xx_leaks.py`), `pyright`.
The cloud session could not run tests (no venv); the docstring change in `tools/base.py` is untested.

### 20.5 Prompt to resume with Claude Code on the Mac

> Read `doc/AI_TOOL_CHAIN.md` (especially §19 decisions, §18 facts, §10a and §20) and
> `doc/ai_integration/AI_ASSISTANT.md` principles 2 to 4. We are at Phase 1: Batfish read tools for the
> `general` surface. Follow §20.3 step by step, starting with a plan and the checks in §20.3 and §18
> fact 11. Do not call executors from `workflow_steps`; wrap the Batfish preview service. No tool may
> execute or write by itself; names follow the rule in `AI_ASSISTANT.md` §3.5.

## 22. Baseline comparison tools (Git-based)

> **On hold (D12-d, 2026-12-02):** the baseline tools of §22 and §23 are not built and are designed from the pyATS side (see the correction below). Kept here as history; no part is a plan.

Status: proposal, discussed 2026-10-30. No code. Replaces the earlier idea of storing baselines in the
database: **everything lives in Git, nothing in PostgreSQL.**

> **Update:** §23 refines this section (a simpler tool set: the tools only *diff* stored snapshots; two
> workflows create them) and lists the open points with owners. Where §22.4/22.5/22.6 and §23 differ,
> §23 is the newer proposal.

> **Correction (2026-11-01, product owner): the baseline is not a Batfish feature.** §22 and §23 were written on
> the assumption that a baseline is built from Batfish data (snapshots = `batfish-extract-facts` output plus
> configs, facts compared with `validate_facts`, a `batfish` Git category for baselines). That assumption was
> wrong and came from the product owner's own earlier statement. The baseline feature belongs to the **pyATS
> side** (Genie "learn" snapshots: `get-pyats-snapshot`, `compare-pyats-snapshot`, `store-artifact` with
> `content_source=pyats_snapshot`; see `doc/PYATS_INTEGRATION.md` "Genie-native snapshot comparison") and is to be
> implemented later. **Treat §22 and §23 as unverified earlier thinking, not as the design:** everything in them
> that names Batfish (the snapshot definition in 22.1, the `facts` row in 22.6, the Batfish-based W1/W2 artifacts
> and the Batfish steps in 23.2) must be redone from the pyATS steps when that work starts. The parts that do not
> depend on Batfish (Git pointer files, "the model never writes a baseline", the user choosing backup or live,
> diff normalisation, the staleness rule) may still carry over. Comparing two **Batfish** snapshots is a different,
> existing capability: `diff_results` (§27.0b) and Batfish's own differential questions.
>
> **Separation rule (2026-11-10).** pyATS and Batfish are two tools and the assistant must not mix them. "Snapshot" and
> "baseline" in the pyATS sense (Get Snapshot, Compare Snapshot, learn, stored reading in git) are answered from workflow
> runs, step results and the learn tools, never from a Batfish tool. `GENERAL_PROMPT` states this rule and the playbook
> `compare-with-baseline` (pyATS only, no Batfish tool) covers "compare X with its baseline". Batfish is used only when
> the user asks about the model. Cause of the fix: the prompt was Batfish-only, so "snapshot" led to `list_batfish_networks`.

### 22.1 Terms

- **Snapshot** *(premise superseded, see the correction above; this was the Batfish-based definition)*: what
  Batfish and the workflows store in Git for one device at one point in time: the **extracted facts** (YAML, from
  `batfish-extract-facts`) and, as a rule, **both configurations** (running and startup).
- **Baseline:** a snapshot that has been marked as the reference. Marking = a per-device
  *pointer file* (22.3). "Baseline" is not a concept in the code today (`grep` finds none); this section
  defines it. The workflow that captures and marks baselines is built later and not part of the tools.
- **Current state:** the device's state now, obtained either from the **last backup** in Git or **live
  via SSH** (22.5). The user chooses which.

### 22.2 Where things live

| What | Where | Existing support |
|---|---|---|
| Repository | a `GitRepository` row (category `batfish` for facts and baselines, `device_configs` for backups; one repository may serve both) | `GitRepositoryService.get_repository`, `services/git/sync.py::git_checkout` (lease, strict pull) |
| Snapshot files | `snapshots/<device>/<timestamp>.<kind>` (layout is the workflow's; the tool only follows pointers) | `store-artifact` with Git sink (`filename_template`) |
| Pointer file | `baselines/<device>.yaml` (one file per device: disjoint files, so fan-out and parallel runs cannot conflict) | written by the workflow, read by the tool |
| Backups | the existing config-backup layout in the `device_configs` repository | to be confirmed (22.9) |

Configuration (which repositories, base paths, backup path template) is an operator setting that
references `git_repository_id` (int), never a URL or a free string (project rule: one git configuration
system).

### 22.3 Pointer file

```yaml
version: 1
device: router1                 # canonical (lower-case) node name as Batfish uses it
captured_at: 2026-10-01T12:00:00Z
run_id: 123                     # the workflow run that captured it
commit: 3f2a9c1                 # optional: commit that contains the snapshot files (see §23.6, may be derived)
artifacts:
  facts:           {path: snapshots/router1/2026-10-01T12-00Z.facts.yaml,   sha256: "..."}
  running_config:  {path: snapshots/router1/2026-10-01T12-00Z.running.cfg,  sha256: "..."}
  startup_config:  {path: snapshots/router1/2026-10-01T12-00Z.startup.cfg,  sha256: "..."}
ignore: []                      # optional extra line patterns to ignore in diffs (22.7)
```

Rules: a pointer lists only artifacts that exist; the tool verifies `sha256` and reports a mismatch as
"baseline damaged", never silently. A missing pointer means "no baseline for this device". The model
never writes pointers or snapshots; only the captured, admin-released workflow does.

### 22.4 Tools

| Tool | Class | Purpose |
|---|---|---|
| `get_baseline_status(devices)` | read, metadata (B) | per device: baseline present, `captured_at`, age, which artifacts, hash check, commit. No content. At most N devices per call. |
| `get_backup_status(devices)` | read, metadata (B) | per device: latest backup (path, commit, time, age) from the backup repository. No content. |
| `get_baseline(device, artifact)` | read, content (C) | content of one baseline artifact through a handle (bounded preview); needs the content opt-in |
| `propose_baseline_compare(device, compare, scope)` | proposal | `compare` = `config` / `facts` / `both`, `scope` = `running` / `startup` / `both` (config only). Produces an execution proposal; the **user** picks the source of the current state in the confirmation (22.5). The confirmed run returns the diff. |

Names follow the rule in `AI_ASSISTANT.md` §3.5. Comparison itself is carried out by the confirmed
endpoint, not by a tool call of the model.

### 22.5 The user decides where the current state comes from

Sometimes SSH is impossible because of the very problem being analysed; sometimes it is possible and
gives the freshest data. So the choice is not made by the model:

1. The model calls `get_baseline_status` and `get_backup_status`, and tells the user what exists and how old
   each is.
2. The model calls `propose_baseline_compare`. The confirmation card shows:
   - the baseline (time, commit),
   - option **A, last backup** (time, age, commit): no device contact, no extra approval, may be stale,
   - option **B, live via SSH**: needs the device reachable, the operator switch (D3) and the rights; the
     click on B is the confirmation of the SSH access (D2); the card shows device and read-only commands,
   - a default preselected from the conversation (for example the user said SSH is not possible: A).
3. The server enforces the choice: B is refused if SSH tools are disabled or the user lacks the
   permission; A needs only Git read rights. The model's text cannot select B.
4. If B fails (unreachable, auth), the result says so and offers A; the model does not retry silently.

### 22.6 How the current state becomes comparable

| Compare | Baseline side | Current side (backup) | Current side (live) | Diff |
|---|---|---|---|---|
| `config` | baseline `running_config` / `startup_config` text | latest backup text | `NetmikoService.get_running_config` / `get_startup_config` | `GitDiffService.compare_text_content` after normalisation (22.7) |
| `facts` | baseline `facts` YAML | needs Batfish facts of the current config | same | `BatfishService.validate_facts` with the baseline facts as *expected*, or a structural diff of two facts dicts |

Notes:

- **Config compare needs no Batfish and no database**: two texts and a diff. It is the simplest first
  increment and works with both current-state sources.
- **Facts compare needs a Batfish snapshot of the current config.** Existing code builds snapshots in a
  workflow-specific network from the configs of a run (`batfish-init-snapshot`, `retain_snapshots`).
  For the tool this would need a *scratch network* with its own naming and clean-up (a state-changing
  action on the shared coordinator, so it only runs inside the confirmed endpoint). Whether
  `BatfishService.init_snapshot` can take raw config text directly was not checked.
- `validate_facts` reuse is attractive: the baseline YAML is already in the `expected_facts` format; the
  per-node mismatch map is the diff. Known pitfalls from `BATFISH_INTEGRATION.md` apply (the `version`
  key must be dropped; node keys are lower-case; only keys present in the expected file are compared, so
  a new fact on the device that the baseline lacks is not reported).
- A first increment can ship `config` only; `facts` follows once the scratch-network question is settled.

### 22.7 Diff quality and result shape

- **Normalisation before diffing** (configurable, reviewed in code): line endings, trailing whitespace,
  volatile lines (`! Last configuration change`, `! NVRAM config last updated`, `Building configuration...`,
  `ntp clock-period`, timestamps, uptime), per-baseline `ignore` patterns from the pointer file. Without it
  every diff is noise. `compare-data` has related options (`normalize_line_endings`,
  `ignore_trailing_whitespace`); reuse the logic through a service, do not import the step.
- **Result envelope** (bounded; large parts behind a handle, §6.1):

```json
{ "device": "router1", "compare": "config", "scope": "running",
  "baseline": {"captured_at": "...", "commit": "...", "sha256_ok": true},
  "current":  {"source": "backup|live", "captured_at": "...", "age_seconds": 0},
  "identical": false,
  "stats": {"added": 4, "removed": 2, "hunks": 3},
  "hunks_preview": [ ... first N hunks ... ], "truncated": true, "handle": "res_ab12" }
```

The model must state in its answer **what was compared with what and how old the current side is**.
A diff against a three-week-old backup says little about the device now; the age is always in the
result and the playbook text requires mentioning it.

### 22.8 Security and rules

- Reading Git content is class C (configs, facts): content opt-in, redaction on every result (configs
  contain hashes and keys), size caps.
- Paths: device names are sanitised (`sanitize_relative_path`) and every path is resolved inside the
  repository (`resolve_within_repo`); the model never supplies a path, only a device name and enums.
  Pointer `path` values are validated to stay inside the repository.
- No tool writes to the repository. Capturing or changing a baseline is a workflow (admin-released),
  because the baseline is a trust anchor: if the model could overwrite it, comparisons would prove nothing.
- Git access under the repository lease (`git_checkout`, strict pull); a stale read is flagged in the
  result like the existing warning event does. Permission to read baselines/backups: to be decided
  (22.9).
- Live SSH (option B) follows §13 in full: confirmation, command allow-list (`show running-config`,
  `show startup-config` and the vendor equivalents only), rights, rate limit, audit with ids.

### 22.9 Open questions

1. Which `GitRepository` (or two) holds baselines and facts, which holds backups, and where is that
   configured (operator setting referencing `git_repository_id`)?
2. The exact path layout of existing backups and facts (to implement `get_backup_status` and to let the
   workflow write pointers that match). How are device names spelled in paths (case, domain suffix)?
3. Which permission allows reading baselines and backups (they contain configs of every device)? Ties to
   Git repository access (`git.repositories`) or a new one?
4. Facts compare: scratch network and clean-up policy, and `init_snapshot` from config text (not
   checked).
5. Facts that exist on the device but not in the baseline: report or ignore?
6. Which volatile-line patterns are the default per platform?
7. Should the playbook "device behaves differently after a change" be the first user of these tools
   (section 21)?

### 22.10 Phasing

| Part | Needs | Phase |
|---|---|---|
| `get_baseline_status`, `get_backup_status`, `get_baseline` | Git read only | with phase 1 (no device, no SSH) |
| `propose_baseline_compare`, option A (backup), `config` | Git read, `GitDiffService`, handles | with phase 1 or directly after |
| Option B (live SSH) | device tools, confirmation, operator switch, allow-list (§13) | phase 3 |
| `facts` compare | Batfish scratch snapshot (22.6) | after the scratch-network decision |
| Capture/mark workflow (writes snapshots and pointers) | workflow, §16 release | separate work, before the tools can be useful in production |

## 23. Baseline tool: plan, open points, workflows

> **On hold, and its Batfish premise is wrong (2026-11-01).** See the correction at the top of §22: the baseline
> feature belongs to the pyATS side and will be designed from `get-pyats-snapshot` / `compare-pyats-snapshot`.
> The open points below (Q1 to Q10 and so on) are not to be answered in this form.

Status 2026-10-30: **plan only.** The exact implementation will be walked through step by step, with the
repositories at hand. This section records the agreed direction, the plan, the two workflows that feed
the tool, and the open points with who has to check them. Markers:

- **[OPEN-U]** the product owner has to look something up or decide (needs access to Git or the app).
- **[OPEN-C]** Claude checks in the code (no input needed).
- **[CHECKED]** an OPEN-C point that was checked by reading the code on 2026-10-30; details in §23.9.
- **[RISK]** a design risk to resolve before coding.
- **[DECIDED]** settled.

### 23.1 Agreed direction

- [DECIDED] Baselines and snapshots live in **Git**; no database table for this feature (§22).
- [DECIDED] A snapshot = extracted facts (YAML) and, as a rule, both configurations (running and startup).
- [DECIDED] The baseline is marked by a **pointer file per device** (`baselines/<device>.yaml`, §22.3).
- [DECIDED] **The user chooses** where the current state comes from: last backup or a fresh snapshot from the
  device via SSH. The model asks; SSH additionally needs the user's confirmation.
- [DECIDED] The baseline is only written by a workflow, never by the model.

### 23.2 Simplification: tools diff, workflows produce snapshots

The central idea of this plan: **the tool never talks to a device and never to Batfish.** Two workflows
produce the data, the tool only reads two stored snapshots and returns the diff.

| Workflow | Produces | Built by | Status |
|---|---|---|---|
| **W1: capture baseline** | snapshot files (facts YAML, running and startup config) in Git plus the pointer file `baselines/<device>.yaml` | product owner (name to be given) | [OPEN-U] name, steps, what it writes where |
| **W2: capture current snapshot** | a fresh snapshot of one device pulled over SSH (same artifacts as W1, but not marked as baseline) | product owner (to be implemented) | [OPEN-U] name, inputs, output location |
| Existing config backup | latest backup of the configuration in the `device_configs` repository | exists | [OPEN-U] layout |

Consequences:

- **Live SSH is a released workflow (§16), not new SSH code in the assistant.** The assistant uses
  `propose_workflow_run` for W2 (user confirms), then compares. No new command allow-list, no new SSH
  path, no scratch Batfish network in the tool: W2 can run the same Batfish extraction steps as W1, so a
  facts compare is a **diff of two YAML files**, not a Batfish call. This resolves the open scratch-network
  question of §22.6/§22.9 (4). §13 still applies to W2 as to every released workflow.
- The tool set shrinks to reads (see 23.3). The playbook (§21) decides the order.
- W1 and W2 should share the steps that produce the artifacts, so baseline and current snapshot are
  comparable by construction (same facts keys, same normalisation).

### 23.3 Revised tools (supersedes the tool table in §22.4)

| Tool | Class | Purpose |
|---|---|---|
| `get_baseline_status(devices)` | read, metadata | pointer present? time, age, artifacts, hash check (no content) |
| `get_backup_status(devices)` | read, metadata | latest backup per device: time, age, commit |
| `get_current_snapshot_status(devices)` | read, metadata | latest W2 result per device (if any): run id, time, age |
| `get_baseline_diff(device, compare, scope, current)` | read, content (C) | diff of baseline versus `current` = `backup` or `run:<id>` (the snapshot produced by a W2 run); returns the bounded diff envelope (§22.7) with handle |
| `get_baseline(device, artifact)` | read, content (C) | content of a baseline artifact through a handle |
| `propose_workflow_run` (§16) | proposal | starts W2 after the user's confirmation; no new tool needed |

Naming note: the diff is a read (immediate, no click) because it only reads Git; the one action with
effect on a device is W2 behind `propose_workflow_run`. `propose_baseline_compare` from §22.4 is
dropped.

How "the user decides" is realised:

1. The model reports what exists (baseline age, backup age, whether a recent W2 result exists).
2. The model **asks** the user: "Compare with the last backup (age X) or fetch a fresh snapshot from the
   device via SSH?" This is required by the playbook text; for a backup older than a threshold it must
   say so. (Soft rule, by prompt.)
3. Backup: the model calls `get_baseline_diff(..., current="backup")`. Live: `propose_workflow_run` for
   W2 (hard gate: confirmation card, rights, operator switch), then `get_baseline_diff(..., current="run:<id>")`.
4. If W2 fails (device unreachable), the result says so and the model offers the backup. No silent retry.

### 23.4 Implementation plan (steps)

Order is chosen so each step is testable without a model and without a device.

| Step | Work | Needs | Output |
|---|---|---|---|
| B0 | Collect facts (23.7), decide repositories, layout and permission | product owner | answers to the OPEN-U items |
| B1 | Settings: which `GitRepository` rows hold baselines, snapshots and backups (operator setting referencing `git_repository_id`); a reader service that resolves them via `GitRepositoryService` and `git_checkout` | B0 | `services/.../baseline_repository.py` (name to decide), unit tests with a temporary Git repository |
| B2 | Pointer model (Pydantic, `extra="forbid"`, version field), path safety (`sanitize_relative_path`, `resolve_within_repo`), hash check | B1 | pointer parser and validator, tests for traversal, bad hash, missing artifact |
| B3 | `get_baseline_status`, `get_backup_status`, `get_current_snapshot_status` | B1, B2 | three read tools, metadata only |
| B4 | Normalisation and diff service: config text (via `GitDiffService`) and facts YAML (structural diff); bounded result envelope | B0 (volatile lines, facts keys) | service plus golden tests from real sample files |
| B5 | `get_baseline_diff` and `get_baseline` with the handle store (phase 1 handles, D6) | B3, B4, phase 1 | read tools, opt-in, redaction tests |
| B6 | Playbook "device behaves differently after a change" (§21) using the tools | B5 | playbook file, tool-name test |
| B7 | Wire W2 as a released workflow (§16) and test the live path end to end | W2 built by owner, §16 implemented | live compare |
| B8 | W1 capture workflow integration: pointer writing, hash and commit handling (23.6) | W1 | baselines can be created in production |

Steps B1 to B6 need no SSH and no Batfish. B7 and B8 depend on the workflows and on phase 2 (§16).

### 23.5 What can already be reused (verified by reading)

| Need | Existing |
|---|---|
| Resolve a repository | `services/git/repository_service.py::GitRepositoryService.get_repository` (the step helper `load_git_repository` only wraps it) |
| Working tree under the repository lease, strict pull | `services/git/sync.py::git_checkout`, `services/git/tree_scope.py` |
| Safe paths | `services/git/paths.py` (`resolve_within_repo`, `validate_relative_glob`), `sanitize_relative_path` |
| Text diff and stats | `services/git/diff.py::GitDiffService` (`compare_text_content`, `unified_diff`, `calculate_diff_stats`) |
| Diff of two refs | `GitService.diff_refs` (no tag support exists) |
| Writing snapshots to Git in a workflow | `store-artifact` with a Git sink (`services/artifacts/sinks/git_sink.py`) |

### 23.6 Risks to resolve before coding

- [RISK] **Pointer and commit hash.** The pointer shall name the commit containing the snapshot files,
  but a commit hash is only known after the commit that stores them; writing both in one commit is
  impossible. Options: make `commit` optional and derive it with `git log -1 -- <path>` (preferred), or let W1
  commit snapshots first and the pointer in a second commit. Checked, see 23.9 (Q11): the commit hash is
  available after the first commit, so a second commit for the pointer works.
- [RISK] **Can W1 write the pointer with existing steps?** `store-artifact` writes content from fixed
  `content_source` values; whether a pointer YAML (with a SHA-256 of the files) can be produced by existing
  steps or needs a small new step: checked, see 23.9 (Q11): a small new step is needed.
- [RISK] **Parallel runs** writing different devices into the same repository: pointer files per device
  avoid file conflicts, but pushes can still collide; the repository lease serialises writers; checked, see 23.9 (Q12).
- [RISK] **Staleness:** a backup or baseline can be old. The result always carries both ages; the
  playbook must mention them.
- [RISK] **Secrets in configs and facts.** Redaction is best-effort; the opt-in and size caps apply.
- [RISK] **Facts diff blind spot:** a plain structural diff of two YAML files reports added, removed and
  changed keys. That is more complete than `validate_facts`, which only compares keys present in the
  expected file (§22.6).

### 23.7 Open points and who checks them

When the repositories are reachable, the product owner answers these; Claude asks for them one by one.

| ID | Marker | Question | Where to look |
|---|---|---|---|
| Q1 | [OPEN-U] | Which Git repositories hold (a) snapshot facts and baselines, (b) config backups? Names, `git_repositories.id`, category, branch | Settings, Git Repositories |
| Q2 | [OPEN-U] | Exact path layout of existing facts YAML and configs: folders, file names, extension, timestamp format, how device names are written (case, domain suffix) | the repositories |
| Q3 | [OPEN-U] | Does the existing backup contain both running and startup config? How is the latest backup identified (file name, newest commit, folder)? How often is it written? | backup workflow, repository |
| Q4 | [OPEN-U] | W1: name of the workflow that creates a baseline; its steps; what it writes where; does it write anything that marks a baseline today? | workflow editor |
| Q5 | [OPEN-U] | W2: name, inputs (device, credential), where the result is written (Git path or only run artifact), and what marks the run's output as the result | workflow editor (to be built) |
| Q6 | [OPEN-U] | Which facts are in the YAML (full `extract-facts` output or a subset)? One example file per platform (sanitised) | repository |
| Q7 | [OPEN-U] | Volatile lines in your configs that must be ignored in diffs (examples per platform) | a few real diffs of backups |
| Q8 | [OPEN-U] | Who may read baselines and backups: an existing permission (for example Git repository access) or a new one? | RBAC concept, `doc/claude/auth.md` |
| Q9 | [OPEN-U] | First version: config compare only, or facts compare too? | decision |
| Q10 | [OPEN-U] | Age threshold at which the assistant must warn that a backup is old (for example 24 h) and typical number of devices per compare | operations |
| Q11 | [CHECKED] | How `store-artifact` commits and pushes (one commit per run? message pattern?), what content sources it offers, and whether it can write the pointer file | code: `store_artifact`, `content_resolver.py`, `git_sink.py` |
| Q12 | [CHECKED] | How fan-out children push to a shared repository without conflicts (lease, retries) | code: `repo_lock.py`, `git_push_helpers.py` |
| Q13 | [CHECKED] | Where an operator setting referencing `git_repository_id` should live (general settings, AI settings) | code: `settings`, `general`, `ai_assistant/settings_service.py` |
| Q14 | [CHECKED] | Structure of the real facts output of `batfish-extract-facts` (nested keys, lists, ordering) to design the structural diff | code and `BATFISH_INTEGRATION.md`; result in 23.9. Still [OPEN-U] (Q6): one real example file per platform |

### 23.8 What happens next

1. The product owner sits down with the repositories and the workflow editor and answers Q1 to Q10; the
   Claude-side checks (Q11 to Q14) can be done any time.
2. Update §22 and §23 with the answers; fix the pointer format and the layout.
3. Build B1 to B6 stepwise (23.4), each with tests; then W2 and B7 once the owner has implemented W2 and
   §16 exists.
4. Neither workflow nor tools are implemented at this point.

### 23.9 Findings from the code checks (Q11 to Q14), 2026-10-30

Read by code, nothing was run.

**Q11: how `store-artifact` writes to Git, and whether it can write the pointer**

- Destinations: `filesystem` or `git`. Content sources are a fixed set: `running_config`,
  `startup_config`, `command_output`, `latest_command_output`, `rendered_template`, `merged_content`,
  `comparison_diff`, `filtered_output`, `pyats_snapshot`, `updated_content`. **There is no source for
  Batfish facts.** The facts YAML must reach `store-artifact` as a `rendered_template` (a Render Jinja
  Template step over `device.parsed.<key>.parsed` of `batfish-extract-facts`). I found no YAML-dump
  filter in the Jinja code that I searched; whether a template can emit valid YAML for nested facts is
  [OPEN-U] (Q6): the owner may already have such a template, since the existing expected-facts workflow
  renders YAML from Nautobot data.
- File names come from `filename_template` (default `{device.name}_{nautobot.location.name}_{run.timestamp}.cfg`)
  with `repository_subdirectory` as prefix. Timestamped names mean "the latest file" has to be derived
  from the name or from Git; the pointer file removes that ambiguity.
- Commits: `commit_after_write` and `push_after_write` default to **False**; `commit_message_template`
  defaults to `commit {timestamp}`. The sink stages only the files it wrote and creates **one commit per
  step execution** (a fan-out child group produces its own commit). It records
  `<node_id>.git_export` = `{committed, pushed, commit_sha, files_changed, message}` and
  `<node_id>.stored_artifacts` = records of `{destination, path, size_bytes, sha256}` in
  `context.metadata`. So after the step, paths, SHA-256 values and the commit hash exist as run data.
- Consequence for the pointer: the metadata is not visible to Jinja templates (no use of `metadata` in
  `device_template.py`), so a Render Jinja Template step cannot assemble the pointer from it. A step
  that consumes `*.stored_artifacts` already exists as a pattern (`git_push_helpers.collect_export_paths_for_commit`).
  **A small new step is needed** (working name `write-baseline-pointer`): it reads the stored-artifact
  records and `git_export` from the metadata of the upstream `store-artifact` step, writes
  `baselines/<device>.yaml` (or `current/<device>.yaml`) with paths, hashes and the commit hash, and
  commits it. The commit hash chicken-and-egg problem (23.6) disappears: snapshot files are committed
  first, the pointer in a second commit. Alternative: extend `store-artifact` with a "pointer" option; a
  separate step keeps `store-artifact` unchanged. The new step must follow `doc/WORKFLOW-STEPS.md`
  (read both step documents before building it) and the git rules in `doc/claude/backend.md`.

**Q12: pushing to a shared repository from fan-out children**

- `services/git/repo_lock.py`: a per-repository Redis advisory lock (`git-repo-lock:<id>`, TTL 120 s,
  renewed every 40 s, acquire timeout 90 s). `store-artifact` holds it across prepare, all writes and
  finalize, so fan-out children, sibling branches and separate runs against one repository are
  serialised. With `GIT_REPO_LOCK_REQUIRED` (default outside development) a missing Redis fails the step
  with a retryable `repo_locked` error; a lock held past the timeout always fails the caller.
- `GitService.push` is a plain push (no force). A rejected push returns "Push rejected. Try pulling
  first"; the sink does not pull, rebase or retry. Safe pattern for parallel capture: `pull_before_write=True`,
  `commit_after_write=True`, `push_after_write=True` under the lock. Writers inside the app cannot cause
  a non-fast-forward; **external pushes** to the same branch can, and then the step fails with that
  message.
- Per-device pointer files avoid file conflicts; the lock avoids races between writers.
- **For the read tools:** `git_checkout` holds the same lease while the caller reads. Tools must read
  quickly (copy what is needed, then release), read many devices in one checkout, and turn a
  `repo_locked` failure into a clear "repository is busy, try again" result rather than an error.
  Reading a ref directly (`git show <ref>:<path>`) without the working tree would avoid the lease, at the
  price of a possibly stale local clone; to be decided at B1.

**Q13: where the repository settings should live**

- Precedents: operator switches as environment variables in `core/config.py` (`AI_ALLOWED_DATA` and
  friends); a typed JSON row in the `settings` table via `SettingsRepository` with a service on top
  (`AiProxySettingsService`: one row `{enabled, url, credential_id, bypass_hosts}`, the credential
  referenced by id); `GeneralSettings` (small model: session timeout, export directory,
  `switch_to_runs_on_start`).
- Recommendation: **one `settings` row** for the baseline feature, e.g. `{baseline_repository_id,
  snapshot_repository_id, backup_repository_id, path templates, age_warning_hours, max_devices}`, edited
  by an admin-only endpoint like the proxy settings, validated on save (repository exists, active, right
  category: `batfish` for baselines and facts, `device_configs` for backups). This follows the project
  rule: the row holds **only `git_repository_id` integers**, never a URL or branch, so there is still one
  git configuration system (`GitRepository`). The operator switch for the feature itself stays an
  environment variable, in line with the other AI switches (D3).

**Q14: shape of the facts**

- `BatfishService.extract_facts` returns pybatfish's dict; the step and the preview take
  `facts["nodes"]` as `{node: {fact_key: value}}` (`batfish_extract_facts/executor.py`, `preview_service.py`).
  The `validate-facts` expected-file format is the same: a top-level `nodes` mapping keyed by the
  lower-case node name. pybatfish stamps a `version` (`batfish_v0`) at the top level; `validate-facts`
  drops any `version` key before use (known pitfall, `BATFISH_INTEGRATION.md`). The existing help text
  mentions about 40 fact keys (for example `Hostname`, `TACACS_Servers`, `NTP_Servers`); values are scalars,
  lists and nested mappings. I did not run Batfish, so the exact nesting per key and list ordering are not
  verified here; one real file per platform is needed (Q6).
- Design of the facts diff (B4): flatten both sides to `path -> value` (path = node, key, nested keys);
  compare scalars directly; for **lists of scalars** compare as multisets (order often not meaningful,
  e.g. NTP or TACACS servers), for **lists of mappings** match by a key field when one exists, otherwise by
  position; report added, removed and changed paths; ignore `version`; compare node names
  case-insensitively. Which lists are order-sensitive is a decision per fact key and needs the sample
  files.

### 23.10 Effect on the plan (§23.4)

- B1: add the settings row and its admin endpoint (Q13); decide worktree read versus `git show` (Q12).
- New step before B8: the small `write-baseline-pointer` step (Q11), also used by W2 for
  `current/<device>.yaml`. It is workflow-step work and follows the step documents.
- B4: the facts diff design above; tests need real sample files (Q6).
- The facts-as-YAML production path (`rendered_template` from `device.parsed`) is a point to confirm
  with the owner; if the existing capture already writes the YAML, nothing changes.

## 26. Naming in the UI: "Ask the Net"

The app has a menu on the left side (`components/layout/app-sidebar.tsx`). The entry for this feature is a
submenu, and its title is **"Ask the Net"**. Use that exact title for the sidebar submenu and for the page
heading of the feature's pages (Adding a New Frontend Page in `doc/claude/development.md`). The branch for
the implementation is `feature/ask-the-net`.

This is the user-facing name only. Code, routes, tool names and the other sections of this document keep
their technical wording ("AI assistant", "general surface").

## 27. Implementation status, 2026-11-01

Phase 1 (§20.3) on branch `feature/ask-the-net`. Built, each with tests that run without a model:

| Step | What | Where |
|---|---|---|
| 1 | `BatfishService.traceroute`, `query_traceroute`, `BatfishPreviewService.run_traceroute`, `run_interface_rows` | `services/batfish/` |
| 2 | Result envelope `{rows, total_rows, total_rows_exact, truncated, handle, note}`; shrinks to fit the output cap | `tools/envelope.py` |
| 3 | Handle store (Redis, 4 h, per user, 2 MB, class re-checked on read); `query_result`, `fetch_slice` | `results/store.py`, `tools/result_tools.py` |
| 4 | Six Batfish tools, shaping, `publish_table`, DB-backed reader | `tools/batfish_tools.py` (handlers), `tools/batfish_inputs.py` (input models), `tools/batfish_shaping.py`, `tools/result_publish.py`, `batfish_contract.py` (reader contract, offered fact names), `batfish_reader.py` |
| 5 | `general` surface: `GeneralContext`, prompt, `build_general_session`, router dispatch, result store factory | `surfaces.py`, `routers/ai_assistant/chat.py`, `results/factory.py` |

Decisions taken while building (2026-11-01, answered by the product owner): the model chooses network and
snapshot from the discovery tools (default newest); data classes per tool (inventory for discovery,
addresses for queries; `analyze_acl` / `check_reachability` will need content when added).

Review fixes: values are redacted before JSON encoding, text slices are sent
outside the JSON, output is shrunk by whole rows to stay valid JSON, `query_result` pages with `offset`,
equality is strict.

Second review round (2026-11-01): interface `Description` (free text) is returned
only with the content opt-in and then the stored table needs content and addresses (AT4-01); BGP counts carry
`status_counts_complete` and a note when the coordinator answer was cut at the preview cap (so `only_problems`
can never read as "healthy" from a prefix); the source lookup is no longer charged to the `batfish-query`
rate-limit bucket (one tool call spends one slot); network and snapshot names are stripped before the
existence guard and the call see them.

**Not done / not verified.**

- The frontend (§27.1) has been used in the browser by the product owner (the page, the chat, Markdown answers,
  tool progress lines); only unit tests cover the details.
- Live checks (product owner, 2026-11-01). Lab with one router: `get_interface_properties` returned the right
  interfaces. Lab with OSPF and no BGP (two routers, `lab` and `lab-2`): the model's answers (not raw rows)
  confirm `get_routes` (connected and OSPF route; a bare IP resolved to its covering /24, so longest-prefix match
  works) and `get_traceroute` (the `Traces` shape is recognised; disposition, path, example flow). BGP returned
  zero rows, so `get_bgp_session_status` is verified only for the empty case; its column names are
  **unverified** until a network with sessions is asked (the product owner will try the production BGP setup and
  open a new session for fixes). Redis handles (results above 20 rows) were not exercised with a table that large.
- Step 7 acceptance (§10a: "which route does 10.1.2.3 use on r1, and where does a packet to it go?"):
  run live 2026-11-01 (product owner, lab): **two tool calls** (`get_routes`, `get_traceroute`), so the "at most
  3 calls" criterion is met. Not yet repeated with the smallest supported model.
- Per-surface step budget (§6.4) is **done** (2026-11-01): `agent_loop.RunBudget` (steps, total tokens, wall
  clock; steps clamped to `HARD_MAX_TOOL_STEPS = 24`), carried by `AssistantSession.budget` and passed through
  `stream_chat`. Other surfaces keep the default (8 steps, no token/time limit); `general` uses
  `surfaces.GENERAL_BUDGET` (16 steps, 400k tokens, 300 s). The numbers are first guesses, to be tuned from use; the
  token figure can be replaced per user (§35a).

### 27.0-A Batfish tool inventory (end of 2026-11-01)

| Tool | Status | Live check (product owner, lab) |
|---|---|---|
| `list_batfish_networks`, `list_batfish_snapshots` | done | used in every question |
| `get_routes` | done | confirmed (connected, OSPF, longest-prefix match) |
| `get_traceroute` | done | confirmed (`Traces` shape recognised) |
| `get_interface_properties` | done | confirmed |
| `get_device_facts` | done | confirmed after the section-nesting fix (§27.0); on one `nodeProperties` question since 2026-11-02 (§39), faster live (product owner) |
| `check_reachability`, `analyze_acl` | done | confirmed (§27.0a) |
| `compare_filters`, `differential_reachability` | done | confirmed by the answers; the `Snapshot_*` / `Reference_*` side mapping was not checked against raw rows (§27.0c) |
| `get_device_name_matches` | done (§33) | not tried live |
| `list_snapshot_devices`, `get_ip_owners` | done (§37, §38) | not confirmed live; `ipOwners` columns **unverified** |
| Nautobot `list_interfaces` | done (§34) | not tried live |
| `get_snapshot_parse_issues` | done (§32) | not tried live; column names **unverified** |
| `get_bgp_session_status` | done | empty case only; columns **unverified** until the production BGP setup is asked |
| `query_result`, `fetch_slice` | done | handles above 20 rows not exercised with a large real table |
| `diff_results` | done | not tried live |

**Not built (candidates, none needed for the first playbook):** diagnostics (`get_undefined_references`; parse warnings and init issues are built, §32), `compare_routes`, BGP RIB / peer configuration / OSPF details,
`detect_loops`, `search_filters`, a bidirectional traceroute, `get_edges` (see §24; `get_ip_owners` is built, §37), and an
allow-listed question catalog (§15.5). Diagnostics are the first to add if wrong answers turn out to come from
configs Batfish did not parse.

### 27.0 `get_device_facts` (2026-11-01)

Added after the product owner asked "are any syslog servers configured?" and the assistant had no tool for
Batfish facts. It wrapped `BatfishPreviewService.run_extract_facts` (the call of the `batfish-extract-facts`
step; now `nodeProperties`, §39), data class addresses. The reader (`kind="facts"`) turns the per-node answer into one `{Node, Facts}` row
per node; `shape_facts` keeps only the requested keys. The keys are a closed list (`FactKey`): servers, hostname,
domain, format, VRFs, zones. Key material and large structures are excluded by design (see `AI_ASSISTANT.md`).
**Nesting (found live, 2026-11-01):** Batfish files the server facts under a section, not at the top level:
`Facts["Syslog"]["Logging_Servers"]`, likewise `NTP`, `DNS`, `SNMP`, `TACACS` (pybatfish `NODE_PROPERTIES_REORG`;
the Validate Facts help panel says the same). The first version looked for flat keys and so answered "not
reported" for every device. `batfish_shaping._node_facts` now folds the sections away, so the model asks for
`Logging_Servers`. `IPsec` is never folded or offered. Lesson: the key list in `batfish-fact-keys.ts` names the
facts, not where they sit. A real answer from the product owner's lab (three devices) confirmed the sections and that `Hostname`,
`Domain_Name`, `Configuration_Format`, `VRFs` and `Zones` are top-level; `Canonical_IP` does not occur in it and
was removed from the offered keys. `tests/unit/test_ai_batfish_tools.py` has a test built from those values.

### 27.0a `analyze_acl` and `check_reachability` (2026-11-01)

`analyze_acl` wraps `testFilters` (one flow, one named filter on one device), `check_reachability` wraps
`reachability` (with `ignore_filters`, so the model can compare with and without ACLs). Both reuse the preview
service; the reader gained the kinds `acl` and `reachability`. A filter that matches nothing is an input error with
a hint to use the names from `get_interface_properties`. The filter name cannot start with `/` (a regex specifier).

**Decision for the product owner:** §27 said both would need the content class. I made `analyze_acl` addresses
class for the verdict and filter name, with the matching line (`Line_Content`, config text) only under the
content opt-in (same pattern as interface descriptions: then the stored table needs content and addresses), and
`check_reachability` addresses class because it returns only dispositions and paths. If you want the stricter
rule, change `data_class` in `_analyze_acl` / `_check_reachability` and the gate in `_run`.
Tool names `analyze_*` and `check_*` are now allowed read prefixes (`test_ai_hardening`, `test_ai_general_surface`).
**Verified live (product owner, 2026-11-01, lab):** a reachability question (with and without filters) and an
"does this ACL permit this flow" question were both answered correctly. The `testFilters` columns (`Action`,
`Line_Content`, `Filter_Name`, `Node`, `Flow`) and the `Traces` shape of `reachability` are therefore confirmed in
effect (the answers were prose, not raw rows).

### 27.0b `diff_results` (2026-11-01)

Compares two stored tables by handle: `tools/result_diff.py` (pure: keyed or multiset diff), `tools/diff_tool.py`
(handles under the calling user, class of **both** checked on every read, redaction, result published as an
envelope with a handle of its own, classes = every class of both, see "Stored classes" below). The typical use is the same query on two
snapshots. Limits worth knowing: top-level `ignore_fields` only; the stored copies are already redacted (a changed
secret shows as the same token); a table stored as a size-limited prefix is compared as stored, and the handle's
note ("holds only the first N rows") is not carried into the diff. Not tried live yet.

*Fixed after review (2026-11-01):* `StoredResult.partial` is set when a table was cut at the Batfish preview cap or to
fit the store; `diff_results` then says the comparison covers only a prefix, reports `complete: false` and an
inexact total. A row that lacks a key column is refused (an absent column no longer equals a null value).

**Comparing two Batfish snapshots.** With the existing tools: run the same query twice with `snapshot=` set to each
snapshot (for example `get_routes` or `get_device_facts`), then `diff_results` on the two handles with key columns.
Batfish can also compare natively: most questions accept a `reference_snapshot` in `answer()` (pybatfish
`bf.q.routes().answer(snapshot=..., reference_snapshot=...)`), and two questions exist only in differential form:
`compareFilters` (same-named filters whose lines permit and deny a common flow differently) and
`differentialReachability` (example flows that succeed in one snapshot but not the other, columns `Flow`,
`Snapshot_Traces`, `Reference_Traces` and their counts; docs:
https://batfish.readthedocs.io/en/latest/notebooks/differentialQuestions.html). Those two answer questions that a
row diff cannot (a changed ACL or forwarding change expressed as flows), so they are the natural next tools
(`compare_filters`, `differential_reachability`), built in §27.0c. The page leaves unclear which
of `snapshot` / `reference_snapshot` is called "Snapshot" and which "Reference" in the output columns: check the
mapping against real output before relying on it.

**Stored classes (AT4-01, decision D1-b, 2026-11-30).** A stored result keeps the **set** of data classes it was
read under (`StoredResult.data_classes`), and every read requires all of them: `query_result`, `fetch_slice`,
`diff_results` (`load_stored_result`) and the `/ai/results/{handle}/rows` and `/text` downloads. The switches are not
nested (content does not imply addresses, and the B categories are independent), so one "stricter" class cannot
cover a table: `get_interface_properties`, `analyze_acl`, `compare_filters` and `get_snapshot_parse_issues` store
`{addresses, content}` when the config text is included, and `diff_results` stores the union of both tables'
classes. Turning addresses or inventory off therefore closes such a handle as well as turning content off. Entries
written in the old single-class format are treated as expired (handles live at most 4 hours). `/compare` keeps
its rule (§61: the model never sees its values, no data switch).

### 27.0c `compare_filters` and `differential_reachability` (2026-11-01)

Batfish's own snapshot comparison. `BatfishService._answer` takes an optional `reference_snapshot` and passes it to
pybatfish `answer(snapshot=..., reference_snapshot=...)`; ordinary questions still make the one-snapshot call. The
preview service validates the pair first: the reference is required, must exist in the network (a typo gets a
clear error) and must differ from the snapshot (default: the newest). Rule for the model: `snapshot` is the newer
state, `reference_snapshot` the older.

- `compare_filters` (addresses; line text only with the content opt-in, then the table needs content and addresses):
  columns `Node`, `Filter_Name`, `Line_Index`, `Line_Action`, `Reference_Line_Index`, `Reference_Line_Action`,
  plus `Line_Content` / `Reference_Line_Content`. Filter selection is a name, never a regex.
- `differential_reachability` (addresses): same constraints as `check_reachability` (node, end node, dst, protocol,
  port, `ignore_filters`), plus the reference; each row is condensed to the flow and the dispositions and paths of
  both sides.

*Fixed after review (2026-11-01):* Batfish's `compareFilters` has **no** `Reference_Line_Action` column (an earlier
version invented it, and its test fixtures too); the tool derives it as the opposite of `Line_Action` (only lines
with differing actions are returned) and explains `Reference_Line_Index` = `End of ACL`. An empty `compare_filters`
answer no longer says the ACLs match (a mistyped filter name also returns nothing). An empty
`differential_reachability` answer no longer says the flows work in both snapshots (it also covers "fails in both"),
names the destination that was examined, and `dst_ip` is optional. A `testFilters` answer with no rows raises
`FilterNotFoundError` (a `RuntimeError` subclass); any other `RuntimeError` is reported as "Batfish unavailable"
instead of "no such filter".

**Not verified live.** Column names come from the Batfish documentation page, not from a real answer. Open points to
check against a lab with two different snapshots: that `Snapshot_*` columns belong to `snapshot` and `Reference_*`
to `reference_snapshot` (the page is ambiguous), that the trace objects in the differential columns have the same
shape as in `traceroute` (an unrecognised shape is returned raw with a note), and the `compareFilters` columns.
Test with two snapshots of the lab that differ in one ACL line.

### 27.1 Frontend (2026-11-01)

- Route `/ask-the-net` (`app/(dashboard)/ask-the-net/page.tsx`, a stub) renders
  `components/features/ask-the-net/ask-the-net-page.tsx`.
- The page reuses `AssistantPanel` full-page with `context = {surface: "general"}`, the session key `general`
  and the conversation scope `{surface: "general", subjectKey: "ask-the-net"}` (Save / Saved work). It has no
  proposal targets: this surface proposes nothing.
  > **Correction (2026-12-05):** that is no longer so. Ask the Net offers proposals the user confirms on a card (device
  > commands, ping / traceroute, neighbour discovery, feature learn, reports, released workflow runs, config download);
  > see `REFERENCE.md` §5 and the catalogue.
- Sidebar entry **Ask the Net** (`app-sidebar.tsx`), shown with `ai_assistant:use` alone (changed 2026-11-13: it used to need
  `sources.batfish:query` as well, which the backend never required for the chat). The page opens for every user the AI status
  allows; what Ask the Net can read depends on the user's other permissions, which each tool group checks on every call
  (`sources.batfish:query`, `sources.nautobot:read`, `reports:read`, `workflow_runs:read`, ...). A user who holds none of them
  (`ASK_THE_NET_DATA_PERMISSIONS` in `constants/ask-the-net.ts`) sees a note that Ask the Net cannot look anything up in Batfish, Nautobot, runs or reports for them
  (it does not say "general knowledge only": the DNS tool has no permission, §50). The list names only permissions that attach tools **alone**, and
  `backend/tests/unit/test_ask_the_net_data_permissions.py` pins it to what `build_general_session` attaches and fails when the two drift; `workflows:execute`
  (released workflows also need the run reader) attaches nothing alone and is not listed; `git.files:read` (config backups) and `netmiko:execute` (device
  commands) are listed since 2026-12-01 (D5-a, D5-d: no longer tied to Batfish) and count only while the user shares content; and
  `sources.nautobot:read` counts only with a configured Nautobot source (`utils/data-access.ts`, the configured-sources query). Checked live (2026-11-13, isolated stack): a user with `ai_assistant:use`, `sources.nautobot:read` and `reports:*` but no Batfish permission sees the entry, gets the chat and generates a Nautobot report; a user with `ai_assistant:use` alone sees the entry and the note, is offered no report tools (no card), and `POST /ai/exec/report-generate` answers 403 (`reports:write` required). Saving a custom model server URL stays admin-only, so test users need their settings set by an administrator. The sidebar is a flat list, so "submenu" (§26) is implemented as a menu entry.
- Unlike the side panels, which stay hidden when the assistant is off, this page explains why it is
  unavailable (`assistant-unavailable.tsx`: operator switch, permission, user switch, no key, provider not allowed).
- Example questions fill the message box and are not sent; the data-sharing notice is shown above the chat;
  the page text says the answers come from a snapshot, not the live network.
- `types/ai-assistant.ts` gained `GeneralContext` and the `general` surface; `assistant-panel.tsx` has readable
  labels for the eight new tools.
- **Answers are rendered as Markdown** (tables, lists, code) for every assistant surface:
  `ai-assistant/components/assistant-message-text.tsx` wraps the shared `components/ui/markdown-view.tsx`
  (react-markdown + remark-gfm; no raw HTML, images blocked, `javascript:` links dropped, links open with
  `noopener`). Only assistant messages are parsed; what the user typed stays literal. The component is memoised on
  the text so a streaming reply does not re-parse earlier messages; wide tables scroll inside the bubble.

### 27.2 Playbooks and the knowledge loader (2026-11-01)

Built after the Batfish tools (§28 item 1). Decisions by the product owner: a local playbook defaults to
**class B** (A only when its front matter says so; built-in files are A); the local directory is fixed,
**no** `AI_PLAYBOOK_DIR`; `get_organisation_reference` is **not built** (the loader already supports another
overlay name). Defaults taken without asking: one playbook per symptom, English, the surface prompt tells the
model to call `list_playbooks` first for a troubleshooting request, audit ref `playbook:<name>`, local overrides
built-in with the same name, `disabled: true` hides a built-in one.

| Piece | Where | Notes |
|---|---|---|
| Knowledge loader | `services/ai_assistant/knowledge_loader.py` | `load_knowledge(name)` = built-in `knowledge/<name>.md` + `${DATA_DIRECTORY}/ai/knowledge/<name>.local.md` under "## Local additions". Name must match `[a-z][a-z0-9_]*` (code passes it, never the model). Cache by `(path, mtime, size)`. Review fixes: files are opened with `O_NOFOLLOW | O_NONBLOCK` and must be regular (a symlink is refused, a FIFO cannot block the worker); decoding is strict (a character split by the byte cap is dropped, bad bytes are an error however long the file is); the overlay comes **first** (max 8,000 characters) and the built-in tail is cut with a marker, combined cap 20,000 = the tool output cap (pinned by a test), so site rules are never the part the cap removes. Missing local file/dir = empty; unreadable/non-UTF-8 = empty + warning; a missing **built-in** file still raises, as before. The four read sites (`inventory_filter_tools`, `template_tools`, `workflow_tools` x2) use it; their `@cache` and path constants are gone, so edits to those files are now live without a restart |
| Playbook format and merge | `services/ai_assistant/playbooks.py` | Front matter: `name` (slug, equals the file name), `title` (120), `when` (400), `tools` (max 20, each a real general-surface tool), `scope: read-only`, optional `data_class` A/B, optional `disabled` (local only). Body needs `## Steps`; a `verb_name` word (backticked or not, with or without `()`; verbs: get, list, query, ..., run, propose, ...; a word followed by `=` is a parameter) must be a real tool **and** listed in `tools` (an author lint, not what keeps the model on its tools); no configuration command, recognised where it would be typed (backticks or line start; `conf t`, `reload`, `write memory/erase`, `copy ... running/startup-config`, `commit`, `clear ip bgp`, `request system reboot`, `no shutdown`, ...), also in `title` and `when`; prose that merely contains a word is allowed; file at most 16,000 characters; 100 files per directory; files starting with `_` ignored. An invalid local file is ignored, logged, and **never replaces** a working built-in one. A symlink or other non-regular file is invalid ("must be a regular file"), also when `stat` fails |
| Tools | `tools/playbook_tools.py` | `list_playbooks(offset)` (name, title, when, tools, `tools_unavailable`, source, `overrides_builtin`; `total`, and `next_offset` when the entries do not fit in about 14,000 characters, so the JSON is never cut mid-string) and `get_playbook(name)` (name must be a slug, so a bad name fails validation and is never quoted back; text without front matter, plus a note about unavailable tools; unknown **or hidden** name = the same error with the closest visible names). Class B needs the inventory opt-in: without it `list_playbooks` omits them (titles included) and adds the `not_shared` marker, `withheld_playbooks`, and counts only visible ones in `total`; `get_playbook` does not confirm the name and records no audit ref. Offered with any tool some playbook names (D5-c, 2026-12-01; was: only with the Batfish tools) |
| Surface | `surfaces.py`, `prompts.py` | `build_general_session` adds the tools and `extras["available_tools"]`; the prompt has one bullet sending troubleshooting requests to `list_playbooks` |
| Check script | `backend/scripts/check_playbooks.py [--dir PATH]` | Same validation without starting the app; exit 1 on an invalid file. Not in the CI guard job (that job installs only the dev requirements); `test_ai_playbooks.py::test_every_shipped_playbook_is_valid_for_the_general_surface` covers the built-in files in the test job |
| Container | `docker/start.sh` | `mkdir -p /app/data/ai/playbooks /app/data/ai/knowledge` (the existing recursive `chown` covers the files). `check-compose.sh` and `check-image.sh` passed |
| First playbook | `knowledge/playbooks/target-unreachable.md` | §21.5 adapted to today's tools: `get_traceroute`, `get_routes`, `get_bgp_session_status`, `get_interface_properties`, `analyze_acl`, `check_reachability`, `query_result`, `fetch_slice`, `list_batfish_*`. Differences from §21.5: no `propose_show_command` (step 7 tells the user which read-only commands they can run themselves and to share the result), no released-workflow hint (no such tool yet), the filter name comes from `get_interface_properties` |
| UI | `assistant-panel.tsx` | Activity labels for both tools |
| pyATS vs Batfish (2026-11-10) | `prompts.py`, `knowledge/playbooks/compare-with-baseline.md` | `GENERAL_PROMPT` separates the two tools: pyATS snapshots, baselines, learns and runs never go through a Batfish tool; the playbook `compare-with-baseline` lists run tools only. Prompt guidance, not enforcement; not tried with a real model (§22 note) |

**Review 2026-11-01.** All nine findings checked against the code. Fixed: 1 (confinement), 3 and 5 (command shapes, title/when, tool-name lint), 4 (paging), 6 (hidden name), 7 (strict decoding), 8 (overlay first, 20,000 cap), 9 (slug input). **Finding 2 is a decision, not changed:** a local playbook may set `data_class: A` (you chose "A when explicit"), which removes the gate for every user and tells the model to follow the file; an overlay has no data class by design (§25.10 (2)). What was added: `check_playbooks.py` prints a note for each local class A playbook. If you want the gate to be a boundary, the option is to ignore `data_class: A` in local files (always B) or to require the admin to enable it. Still no checker for knowledge overlays.

**Deviations from the design text.** (1) `list_playbooks` does not list invalid local files to the model; they
are visible in the log and in `check_playbooks.py` (the model must not be shown operator error text, and no
UI exists yet for "users who may manage the assistant"). (2) `get_organisation_reference` and an
`_template.md` / worked examples (§25.7) are not built. (3) The deny pattern is command-shaped, not the bare
words `write` / `copy`, which would reject ordinary prose.

**Not verified.** Nothing was run against a real model: whether the model calls `list_playbooks` first, picks
`target-unreachable`, and follows it with the smallest supported model is untested (§21.7 scripted scenarios are
not written). The playbook text was checked against the tool inputs by reading, not by a live run.

## 28. Handover for the next session (2026-11-01, end of day)

> **Update (2026-11-02):** later sections cover what was added after this list: snapshot parse diagnostics (§32), device
> names Batfish vs Nautobot (§33), interface summary / status filter and Nautobot `list_interfaces` (§34), review fixes
> (§35, §38), the 300 s budget and the timing log (§36), `list_snapshot_devices` / `get_ip_owners` (§37) and
> `get_device_facts` on `nodeProperties` (§39). Open there, all "not verified live": the `ipOwners` / `nodeProperties`
> columns, the Nautobot `name__ie` / `name__isw` / interface `name__ic` filters, the interface `Active` / `Admin_Up`
> columns, the parse diagnostics columns. Test count after §39: backend unit suite 8440 passed.

> **Update (2026-12-01):** items 5 and 7 are built (neighbour discovery §45, released workflows §16, device tools §29).

> **Update (end of session, 2026-11-01):** this list was written before §29 and §30. Since then: playbooks are
> built (item 1, §27.2, still not tried with a model), device commands from Ask the Net are built (§29, item 7
> phase 3), and device configs from the git backup are built and live-checked by the product owner (§30). The
> branch is about to be merged to `main`. Still open: BGP columns (item 2), the playbook live tries, the
> remaining items below, and the list "Open" in §30. Test counts: backend unit suite 8193 passed, frontend
> related suites green (`tsc`, `eslint`, `pyright` clean).
>
> **Update (later, 2026-11-01):** the Nautobot DCIM/IPAM tools and `get_next_free_ip` are built, reviewed and
> committed (§31); the shared library is `libs/nautobot_read/`. Backend suite then 8269 passed. A fresh checkout
> or venv needs `pip install -e ../libs/nautobot_read --config-settings editable_mode=compat` from `backend/`
> (`doc/claude/development.md`). Still open for it: a live run with a real model and the dev Nautobot (§31 "Open").

State: phase 1 (§20.3) and the Batfish read tools (§27.0-A) are built, reviewed and live-checked as far as the
inventory says. Branch `feature/ask-the-net`; the product owner commits (everything described here is meant to be
committed before the next session starts). Checks at the end of the session: backend
`python -m pytest tests/unit -k "ai_ or batfish" --no-cov` (1339 passed), frontend `npx vitest run` (2046 passed);
the guard scripts, `ruff`, `pyright`, `tsc` and `eslint` were clean.

**Open, in the order I would take them**

1. **Playbooks: built 2026-11-01 (§27.2), not tried with a model.** Next: try `target-unreachable` live in the lab (ask "10.1.2.3 is not reachable from r1" and read the tool chips), then the optional follow-ups: `get_organisation_reference`, `_template.md`, scripted scenarios (§21.7), a UI hint for invalid local files. Original text of this item: start with the knowledge loader (§25.10 (1): one loader with the built-in file plus the
   local overlay `${DATA_DIRECTORY}/ai/knowledge/<name>.local.md`, cache by `(path, mtime)`, size caps, never a
   path from the model; switch the four existing read sites to it), then `list_playbooks` / `get_playbook` with the
   overlay (§21.3, §21.4, §25.4, §25.5), data class per front matter (§25.10 (2): `A` ungated, `B` = the inventory
   opt-in), the container directories (§25.10 (3): `docker/start.sh` `mkdir -p`), and the first playbook "a
   destination is not reachable" (§21.5). It uses only tools that exist today. Open questions in §21.8 and §25.9
   need the product owner's decision before the format is fixed.
2. **BGP columns** (`get_bgp_session_status`): the product owner will ask BGP questions on the production setup and
   open a separate session if something is wrong. Fix the shaping from real rows with a failing test first.
3. **Conversation-scoped handles** (§6.1 says "same conversation"; today a handle belongs to the user for 4 hours).
   Needs a conversation id from the browser (request model with `extra="forbid"`, router, chat hook). Low value;
   do it only if a requirement appears.
4. **Optional Batfish tools** (see "Not built" in §27.0-A), diagnostics first.
5. **Neighbour discovery** (§24) needs the product owner's answers (N0 in §24.8).
6. **Baseline comparison** (§22, §23) is **on hold**: it is a pyATS feature, not a Batfish one (correction at the
   top of §22). Do not plan it around Batfish.
7. **Phase 2: released workflows** (§16, D7 to D9), then **phase 3: device tools with click confirmation**
   (§19 D2/D4). Rules 3 and 4 in `AI_ASSISTANT.md` are already amended.

**Facts worth knowing**

- Tools never touch workflows or devices: they read a Batfish snapshot through `BatfishPreviewService` as the
  calling user (`sources.batfish:query`, rate-limit bucket `batfish-query` shared with the Template Editor).
- Data classes: inventory for discovery, addresses for the query tools; the matching config line of an ACL
  (`analyze_acl`, `compare_filters`) and interface descriptions need the content opt-in, and then the stored
  table needs content and addresses. Results above 20 rows go to Redis (4 h, per user, 2 MB) **redacted at rest**; the copy is
  redacted with `Redactor.fork()` and has its own character budget.
- Values are redacted as data before JSON encoding (`redact_envelope`), text slices go outside the JSON.
- Content sharing **fails closed**: if the user's credential values cannot be loaded for exact-match redaction
  (`known_secrets.try_load_visible_secret_values` returns `None`), `_session_for` turns the content opt-in off for
  that request (ACL lines, descriptions and run content are then withheld).
- Every surface has a `RunBudget` (`agent_loop.py`); `general` gets 16 steps, 400k tokens and 300 s
  (`surfaces.GENERAL_BUDGET`; the user may set their own token figure, §35a), the others keep 8 steps. The time limit is checked before every model call and
  tool and cancels a tool that outlives it.
- Tool names: reads start with `get_`, `list_`, `query_`, `fetch_`, `analyze_`, `check_`, `diff_`, `compare_` or
  `differential_`; nothing starts with `run`, `trigger`, `execute`, `start` or `delete` on the `general`
  surface (pinned by `test_ai_hardening` and `test_ai_general_surface`; since 2026-12-01 one rule over every surface,
  `test_ai_tool_naming.py`, `AI_ASSISTANT.md` §3.5). Add a prefix there on purpose. (Correction
  2026-12-01: seven `propose_*` tools are offered there since §29, §45, §49, §51, §16 and §53; `AI_ASSISTANT.md` §23 lists them.)
- `surface` is a closed set: a new surface needs `models/ai_assistant.py`, `models/ai_conversations.py`, the
  router dispatch, `surfaces.py`, and the frontend `AssistantContext` / `AssistantSurface` types.
- Batfish nests several facts under a section (`Syslog`, `NTP`, `DNS`, `SNMP`, `TACACS`); the shaping folds them.
  Read a real answer before assuming a column or key name (flat fact keys were wrong the first time).
- Review reports are kept locally, not in the repository; all rounds so far were fixed.
- Working rules that paid off: failing test first; mutation-check new tests with a small Python script (macOS
  `sed -i` fails); `ruff format` only files you touched; verify every review finding in the code before fixing.

## 35. Review fixes, 2026-11-02

* **`get_device_name_matches`**: a Nautobot name that matches several devices is `status: "ambiguous"` (message lists
  the candidates with ids), no longer `not_found`.
* **`list_interfaces`**: `applied_filters.device` is the device actually queried (resolved name, looked up from the
  id when one was given), not the text asked. Interface descriptions (here and in the interfaces nested in
  `get_device`) are free text: withheld without the content opt-in, `withheld_fields.interface_descriptions` says so.
* **`get_snapshot_parse_issues`**: sections cut at the preview row cap are named (`ParseDiagnostics.truncated_sections`);
  the result carries `summary_complete` and `summary_cut_sections` and a note that counts and groups are lower bounds.
* **Name suggestions** (`node_names._suggestions`) are completions or near misses of the first label (prefix, or
  `difflib` ratio >= 0.8), no longer a substring search, and the error says they are only candidates to put to the
  user. The prompt says not to retry with one silently.
* **Spelling**: `NodeName` no longer lower-cases, so `nodes_resolved` keeps the user's spelling and a case-only rewrite
  (`LAB` -> `lab`) is reported. Without a node list (listing failed, or empty) names are lower-cased, as Batfish
  spells hostnames, but not rewritten to another device.
* **Playbooks** accept `get_device_name_matches` (`known_general_tool_names`).
* **Interface summary** adds `active_unknown` / `admin_up_unknown`, so `active + inactive + active_unknown == total`.

## 38. Review fixes for §37, 2026-11-02

* **Row cap.** `ipOwners` has no node parameter, so a node filter was applied after the 5000-row preview cap
  (`frame.head(limit + 1)` in `_answer`, then the response validator): a device whose rows sit late in the
  snapshot-wide answer showed `IP_Count: 0` or an empty table. The rows are aggregated or filtered, not shown, so
  `BatfishPreviewService._ip_owner_rows` now reads up to `MAX_IP_OWNER_ROWS` = 50,000 (the context variable is set
  for that question only and restored) and filters *before* the response cap. Past 50,000 the answer is flagged cut.
  Tested through the real `BatfishService._answer` with a 6000-row frame (`RealAnswerCapTests`).
* **One truncation flag.** In `list_snapshot_devices` any cut section (devices or ips) sets `truncated: true` and
  `total_rows_exact: false`, the flag the prompt tells the model to trust, next to `summary_complete: false` and the
  note. (Conservative: the device rows themselves may be exact.)
* **Empty tables.** `get_ip_owners` with `nodes` and no rows says to check the names with `list_snapshot_devices`; with
  a cut answer it says the device may own addresses that were not read. `list_snapshot_devices` with `nodes` that
  returns no device is a tool error, not an empty snapshot (the name check fails open when the node list cannot be
  read; this tool no longer reports that as success).
* **Counts.** `IP_Count` and `IP_Count_Inactive` count distinct addresses (one address on two interfaces counts once, a
  row without an IP not at all), so the "first 10" note only appears when addresses are really missing;
  `Interfaces_With_IP` counts only interfaces that carry an address; `summary.ips` sums the per-device distinct counts.
* **`duplicates_only` with `nodes`.** Keeps every owner of an address one of those nodes owns (both sides of the
  conflict), not just the filtered nodes' rows; the tool text says so.
