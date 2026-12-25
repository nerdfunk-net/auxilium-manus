# AI tool chain: Platform: budgets, contracts, token and time limits

Per-user read budgets, reader contracts and import direction, the token budget and the time budget.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 35a. Token budget per user and token diagnostics (2026-11-09)

**The token budget is cumulative.** `RunBudget.max_total_tokens` (default `agent_loop.DEFAULT_TURN_TOKENS` = 400 000 on the
general surface) is the sum of input + output tokens over every model call of one question. The whole conversation is
re-sent each step, so a 16-step learn run reaches it with about 25k tokens per call. It is not a request size. With the
Anthropic adapter's prompt caching (2026-12-01, `AI_ASSISTANT.md` §3.1) cache reads and writes still count as input, so the
budget does not grow with caching; what falls is the bill (a cache read is billed at a fraction of the input price).

**Per-user cap.** `user_ai_settings.max_turn_tokens` (nullable int; `PATCH /ai/settings` `max_turn_tokens`, 0 = back to the
default, at most 10 000 000; the settings page has a "Token limit" card). `routers/ai_assistant/chat.py` replaces only
`max_total_tokens` of the surface budget with it, and only on a surface that has one (the editors keep none).

**Diagnostics** (counts and the error category only, never content):
- `services.ai_assistant.agent_loop.calls`, INFO, one line per model call: `step input output total limit messages
  tools_called`. `input` is what that one request sent; `total` is what the budget counts.
- The budget error shown to the user now names the numbers ("1,200 of 1,000 allowed") and where to change the limit.
- `providers/http_common.raise_for_status` logs `Provider answered HTTP <status>: <first 300 chars of the body>` (WARNING),
  so a local server's "context length exceeded" text reaches the log. The client message still never echoes the body.

## 36. Time budget and the timing log (2026-11-02)

**The message.** "The assistant took too long for one question; please narrow the request" is raised by our own tool
loop (`agent_loop.py`, `_TOO_LONG`), not written by the model. `RunBudget.max_seconds` is wall-clock time for the whole
question, checked before every model call and every tool; a tool still running when it runs out is cancelled. The other
two budget messages say "too many tool steps" and "too many tokens".

**Limit.** `surfaces.GENERAL_BUDGET.max_seconds` is now 300 (was 180) because a local model is much slower than a hosted
one and each step re-sends the conversation. Steps (16) and tokens (400k, per-user override in §35a) are unchanged.

**Every surface, and the model call itself (WP-14, D6-c).** `agent_loop.MAX_TURN_SECONDS = 300` is now also the `DEFAULT_BUDGET` of the editor
surfaces (they had no time limit), and the limit holds while a model call streams: `_within_budget` awaits each stream event under what
is left, so a provider that stalls ends the turn with the same "took too long" message instead of hanging until the HTTP timeout.
Providers: the Anthropic adapter words errors with `http_common.error_for_status` and retries like the httpx adapters (transient
5xx and dropped connections before any output, 1 s then 2 s; never 429, D10-b). Gemini still treats a stream without `usageMetadata`
as cut off only when it also has no `finishReason` (AT2-06 waits for a recorded real stream, D10-c).

**Timing log.** Every question logs, from `services.ai_assistant.agent_loop`:

* INFO `Ask the Net turn finished: elapsed=... model=...s tools=...s tokens=... steps=[model=12.3s tool:get_routes=4.1s ...]`
* WARNING `Ask the Net turn stopped, <reason>: <same summary>` for the time budget (also when a tool was cancelled at the
  deadline), the tool-step limit and the token budget.

`steps` has one entry per model call and per tool call in order, so the log shows whether the model or a tool ate the
time (and how many output tokens a slow model produced: `tokens`). Only tool *names* and durations are logged (a name
from the model is reduced to `[A-Za-z0-9_.-]`, 40 characters), never tool input or output, which may hold device data.
Not logged: provider errors and a client that disconnects mid-turn. Durations are not sent to the browser.

## 62. Per-user read budgets of the remaining readers (2026-12-01)

Each bucket is per user, on top of the chat budget (30 turns a minute), and is charged **after** the permission and the gates that answer
without reading anything, **before** the backend call. A refused call answers with one fixed sentence ("... each call counts against the
budget; ask the user to try again in a minute") and sends nothing. Catalyst Center (`ai-catalyst-read`) and ACI (`ai-aci-read`) are §42 and §47.

| Bucket | Default size | Covers | Charged |
|---|---|---|---|
| `ai-nautobot-read` | 60 / 60 s | the Nautobot tools (`DbNautobotQueryReader.context()`: also device-name check, neighbour comparison with Nautobot, file comparison) and the inventory surface (`DbInventoryReader`: resolve, search, attributes, field values, filter preview) | one slot per Nautobot request; not for the saved-inventory list or the glossary (no Nautobot), not for an `isolated` context (a report the user clicked, bucket `ai-report-generate`); not shared with the REST routes |
| `reports-query` | 60 / 60 s | `preview_report_query` of both report tool sets (`DbReportReader._run`) | one slot; **the REST bucket** of `POST /reports/sources/{id}/query`, as `batfish-query` is shared; the catalog and the checks of a proposal cost nothing |
| `ai-parse` | 12 / 60 s | `parse_command_output` | one slot, after the handle, content switch and Genie gates |
| `ai-learn-replay` | 4 / 600 s | `compare_bgp_learns(detail=true)` | one slot per replay (two per comparison), after the local checks; a spent budget degrades `model_diff` like a failed replay (the record comparison stays); a failed replay cancels the other (`TaskGroup`) |

`get_device_name_matches` spends one `batfish-query` slot: the network listing that finds the Batfish network is not charged
(`list_networks(charge=False)`, permission still checked), the node read is. Its Nautobot side is a Nautobot read like any other.
An inventory filter check reads one value list per field it names plus the preview, so it costs more than one `ai-nautobot-read` slot.
Not metered here: device resolution for device commands and config backups (`device_access.py`, `config_backup.py`; their own buckets are
`ai-device-command` and `ai-config-backup`).

**Sizes are operator settings.** Each size is an environment variable read once at start (`core/config.py`), a positive integer, the window
fixed: `AI_NAUTOBOT_READ_PER_MINUTE` (60), `REPORTS_QUERY_PER_MINUTE` (60; also the size of the REST report query endpoint, which shares the
bucket), `AI_PARSE_PER_MINUTE` (12), `AI_LEARN_REPLAY_PER_10_MINUTES` (4, at least 2: a detail comparison costs two slots),
`AI_CATALYST_READ_PER_MINUTE` (20) and `AI_ACI_READ_PER_MINUTE` (20). A wrong value stops the start with the variable's name. Keep the
Catalyst Center and ACI sizes above the cost of one call (a call can cost up to 3 slots per controller, and a name scan 2 more); a
budget smaller than one call refuses every such call. `batfish-query` is not one of them (it is the Template Editor's bucket, fixed).


## 63. Reader contracts and import direction (2026-12-01)

A reader owns its contract: the Protocol the tools call and the errors it raises live in the reader module (or, where an import cycle
forbids it, in a `*_contract.py` beside it), and the tool modules import them from there. No module under `services/ai_assistant`
outside `tools/` imports a `tools/` module, except the composition roots that build tool sets (`surfaces.py`, `general_capabilities.py`,
`chat_service.py` and `agent_loop.py` for `tools.base.Toolbox`) and `results/access.py` (answers a tool call with `tools.base`
types). `tests/unit/test_ai_import_direction.py` is the ratchet: a new importer fails, and so does an exception that no longer imports.

| Family | Contract and errors | Notes |
|---|---|---|
| Batfish | `batfish_contract.py` | WP-11 |
| Catalyst Center, ACI | `catalyst_center_reader.py`, `aci_reader.py`; `BudgetExceededError` in `controller_reader.py` | WP-6 |
| Inventory | `inventory_contract.py` (`InventoryReader`, `InventoryAccessError`, `InventoryQueryError`, `InventoryNotFoundError`) | a separate module because `glossary_kinds` needs the access error and `inventory_reader` imports the glossary service |
| Runs | `run_reader.py` (`RunReader`, `RunAccessError`) | |
| Reports | `report_reader.py` (`ReportReader`, `GeneralReportReader`, `ReportAccessError`, `ReportNotFoundError`) | `tools/report_shared.py::query_rows_output` reads the query and maps these errors |
| Templates | `template_reader.py` (`TemplateReader`, `TemplatePermissionError`) | |
| Workflow editor | `workflow_reader.py` (`ReferenceReader`, `WorkflowValidator`, `PluginCatalogue`, `ValidationOutcome`, `ReferencePermissionError`) | |

Other places a tool author looks: `results/access.py` (`RESULT_STORE_KEY`, `HANDLE_FIELD`, `load_stored_result`: every handle-reading
tool), `tools/inventory_common.py` (state, refusal answers, device-field helpers shared by the inventory, filter and glossary tools),
`tools/base.py::AVAILABLE_TOOLS_KEY`, and in `output_parser.py` `GenieParser` (parse), `GenieLearner` (learn, diff) and `GenieSession`
(both, what a surface hands to its tools and `DbGenieParser` implements). A reader method that reaches a budgeted backend may raise
`controller_reader.BudgetExceededError`; the contract's docstring says which (§62).

Small shared pieces of the inventory and glossary family (AT5-04): `inventory_filter.value_list_fields` / `load_value_lists` (which
fields of a filter have a Nautobot value list, and the one read per field; the empty-list policy stays with each caller),
`tools/inputs.Name`, `vocab.DEVICE_FILTER_FIELDS` (the device filters that `list_devices` and `compare_file_with_nautobot` share), and one glossary
reader shape, `lookup` / `suggest`, on `InventoryReader` and `DbGlossaryReader` alike.

**Proposal kinds and activity labels (WP-16, G11 / G12).** `proposal_kinds.py` names the twelve `kind` values a tool may put in
`ToolOutput.proposal`, in three families (signed-token, editor, display-only); `ToolOutput` refuses any other kind at construction,
and `tests/unit/test_ai_proposal_kinds.py` compares the set with the keys of `PARSERS` in the panel's `proposal-parsers.ts`. The field is
not renamed. The activity label of each tool is `tool_labels.TOOL_LABELS` (one table for every surface); the `tool` SSE event and the saved
chip carry `label`, a name no tool has gets the fixed `FALLBACK_LABEL`, and the frontend keeps no table of its own
(`tests/unit/test_ai_tool_labels.py`: every tool has a label, none is stale). A new tool needs its label there; a new proposal kind
needs the set, the parser table and the card switch.
