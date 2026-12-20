# AI-Human Workflow Collaboration — Process

## Status as of 2026-09-23 — read this first if resuming in a new session

The full loop described below is **implemented and verified working live** (not just
unit-tested) on a deliberately read-only use case: enable AI updates on a real
workflow → an AI-driven `backend/scripts/ai_workflow_apply.py` invocation adds a
Nautobot-inventory step, then a dependent attribute-lookup step → the open canvas
tab's polling banner appears on its own → clicking Reload redraws the canvas in place
and the banner clears. Two real bugs were found only by testing this live in a
browser and are fixed — see "Bugs found and fixed during live testing" below, they
are worth reading before assuming anything else works by inspection alone.

**Two safeguards against a lost update.** The polling banner tells an open editor that an AI session saved a
newer version. Since the correctness fixes the editor's save is also conditional: it sends the `updated_at` it
loaded as `expected_updated_at`, and `PUT /workflows/{id}` answers **409** when the row has changed since. The
conflict dialog offers Reload (discard my edits), Save as new workflow and an explicit Overwrite (a save without
`expected_updated_at`). Callers that omit the field — `ai_workflow_apply.py`, restore, API clients — behave as before.

**On `main` since 2026-09-23/25** (see the 2026-09-26 status update near the end). The file
inventory in "What's actually been built" below matches what is on `main`.

**A follow-up code review found four more real bugs** (not caught by live testing —
disable-leaves-a-session-active, a plain restore falsely triggering the banner, and
a non-owner being able to grant AI consent on a public workflow — plus one security
issue, validation decrypting credential secrets it should only check for existence).
All four are fixed and verified — see items 7–10 in "Bugs found and fixed" below.

**Update 2026-09-23 (later session):** the minimal in-canvas "Validate" UI (one of
the two motivations for building validation at all — see `VALIDATION_PLAN.md`'s
"Frontend surfacing") is now built: a topbar "Validate" button, a findings dialog
grouped by node, and red/yellow per-node badges on the canvas. See "What's actually
been built" for the file list. **Verified live in a browser by the user**: an
intentionally-introduced config error was correctly caught and surfaced by the
Validate button.

**Update 2026-09-23 (same session, continued):** Tier 3 (capability-flow) validation
is now built — `WorkflowValidationService._tier3_capability_flow` does a static DAG
walk reusing the real runtime rules from `services/workflow_context/guards.py`
(`effective_produces`, `StepCapabilitySpec.consumes`) and the same graph-resolution
pipeline `StepRunner` walks at execution time
(`services/execution/step_runner/graph_resolution.py`: funnel splicing,
author-disabled steps, stop-here truncation, canvas-decoration filtering) — so the
walked graph matches exactly what would actually execute. Joins (multiple parent
edges) use **intersection**: a capability guaranteed on only one incoming branch is
not counted, since a device could have arrived via the other one — this is a
deliberate, documented departure from a literal port of the frontend's
`capability-graph.ts` (which the same reasoning already uses) and from
`pre_step_guard`'s runtime "vacuous when no devices selected yet" shortcut, which
is intentionally NOT replicated: a step requiring a capability with nothing upstream
to produce it is exactly the AI-authored wiring bug this tier exists to catch, and a
hand-built canvas can never reach that state (`WorkflowCanvas`'s `isValidConnection`
already blocks the edge) — only a script-authored patch can. `POST
/workflows/{id}/validate` and `WorkflowValidationService.validate()` now also take
`canvas_edges` (previously nodes-only, which made Tier 3 impossible); the frontend's
Validate button now sends both. 12 new unit tests in
`test_workflow_validation_service.py` cover joins, failure-outcome branches, consumes,
`effective_produces`' config-awareness (get-device-configs), `requires_parsed`, and
disabled/cyclic/decoration graph handling. **Not yet manually verified live in a
browser** — do that before trusting it fully; consider deliberately misconfiguring a
workflow with unreachable capability requirements (e.g. wire a step needing
`attributes` directly off an inventory step's `success` outcome with nothing in
between) and confirming Validate reports it.

**Update 2026-09-23 (same session, continued further):** Tier 4 (advisory
attribute-path wiring) is now built — `WorkflowValidationService._tier4_attribute_path_wiring`
flags a `parsed.<node-id>...` config reference (bare dot-path fields like
route-on-attribute's `attribute_path`, or inside a `{{ }}` Jinja placeholder) whose
`<node-id>` is a real canvas node id belonging to one of 11 step kinds confirmed (by
grep, not the registry) to nest their own result under their own node id
(`services/workflow_context/node_result.py`), but which is NOT actually upstream of
the referencing step — the exact class of bug the `device.parsed` flat-key nesting
fix (see memory) was about. Findings are `severity="warning"` (never an error, per
`VALIDATION_PLAN.md`), and the existing Validate dialog/node badges already surface
warnings generically — no frontend changes were needed for this tier. **Deliberately
narrower than `VALIDATION_PLAN.md`'s original Tier 4 sketch** — see that doc's Tier 4
section for exactly what shipped vs. what was cut and why (the `device.attribute_bags`
shape from the original sketch isn't structurally checkable the same way; the "key
name matches" sub-check was dropped as too per-step-specific to generalize). 7 new
unit tests. **Not yet manually verified live in a browser** — do that before trusting
it; consider wiring, e.g., a List Contains node whose result is referenced by an
unrelated sibling branch's Route on Attribute step and confirming Validate flags it.

All four validation tiers from `VALIDATION_PLAN.md` are now built. What's left of the
original validation work is the pre-run gate (blocking Run on unresolved Tier 1–3
errors) — see "Open items" below.

**Update 2026-09-23 (real live usage, two real bugs found and fixed):** the first
real use of the Validate button against real workflows found two Tier 1 false
positives, reported by the user: `get-nautobot-attributes`'s `list_of_attributes`
flagged as missing when left empty (empty is correct — Nautobot's core fields are
fetched regardless, the field only adds optional groups) and `parse-cisco-config`'s
`output_key` flagged as missing despite the step having a real, applied fallback
default (`config.py`'s `"cisco_config"`). Root causes were different — the first was
simply wrong registry data (`required: true` on a field that's legitimately always
optional); the second exposed a real gap in Tier 1's design, that a "required" field
can still have a genuine fallback default, which isn't the same as being missing.
Fixed generally: `WorkflowValidationService._tier1_schema` now checks both
`PluginIOField.default` and the step's `config.py::get_config()` default before
flagging a blank required field — a registry-wide scan found **37** required fields
across the registry with exactly this shape (config.py default, no matching
registry `default:`), all now resolved by this one change. `list_of_attributes` was
additionally corrected to `required: false` with a clearer description (registry
data can't be fixed by a defaulting mechanism — it was never actually required).
The frontend's Select Attribute Groups dialog, config panel, and Help tab for
`get-nautobot-attributes` were also rewritten to make "empty is valid, core fields
are always fetched" explicit, and to remove a stale Help tab claim that an empty
list causes a failure outcome (it never did). See `VALIDATION_PLAN.md`'s Tier 1
section for the full reasoning and `PluginRegistryService`-injection detail
(`WorkflowValidationService`'s constructor now takes the service, not the raw
registry, so Tier 1 can call `get_plugin_config`).

**Update 2026-09-24:** the `AI_DEFAULTS.md` resolver/drift-check is now built —
`backend/scripts/ai_defaults.yaml` is a structured, machine-checkable counterpart to
this doc's tables (source of truth for values; the doc keeps the "why"), and
`backend/scripts/ai_defaults.py::resolve_and_check` live-resolves every entry
(credentials via `CredentialsService`, git repos via `GitRepositoryService`,
sources via `SettingsRepository`, inventory via `InventoryRepository`) against the
current DB, raising `AiDefaultsDriftError` naming the exact stale entry instead of
ever falling back to a guess — run `python scripts/ai_defaults.py` before drafting a
patch to get current ids. Separately, `ai_workflow_apply.py` had a real gap closed:
it computed Tier 1-4 validation findings but always persisted the patch regardless,
so a dangling `credential_reference`/`git_repository_id`/`*_source_id` would apply
silently and only show up as a reported (non-blocking) finding. It now passes
`canvas_edges` into `validate()` too (previously omitted, which meant Tier 3 never
actually ran from this script) and **refuses to write** if any Tier 2
reference-existence finding comes back (`REFERENCE_DRIFT_CODES` in
`scripts/ai_defaults.py`) — this is the enforcement half of AI_DEFAULTS.md's
"resolve live or fail loudly" rule; `scripts/ai_defaults.py` is the other half, for
resolving names *before* a patch exists. Every other finding (Tier 1/3/4) is still
only reported, not blocking — that's the separate, still-open "pre-run validation
gate" item below, deliberately not conflated with this one. **Verified live against
the real dev DB**: `python scripts/ai_defaults.py` resolved all 20 real
AI_DEFAULTS.md entries to their current ids; a deliberately-corrupted entry (renamed
credential) correctly failed loudly with a clear per-entry message and exit code 1.
8 new unit tests in `backend/tests/unit/test_ai_defaults.py` (including one that
loads the real `ai_defaults.yaml`, not a fixture, to catch a malformed real file).
The apply-script's new refuse-to-write gate is verified by code inspection plus the
existing Tier 2 test coverage in `test_workflow_validation_service.py` (which
already exercises every code in `REFERENCE_DRIFT_CODES`), not yet exercised as a
full live `ai_workflow_apply.py` run — that would need a live AI session enabled on
a real workflow, deliberately not done without asking first (see "Turn-taking
discipline").

**Update 2026-09-24 (pre-run validation gate — the last open item is now built):**
`RunService._assert_no_blocking_validation_errors` refuses to dispatch a run
(`ValidationFailedError`, 400, no run row created) when `WorkflowValidationService`
reports any Tier 1–3 error on the workflow's current saved canvas. Unconditional —
no override, matching the existing no-bypass convention `scheduled_trigger.py`
already uses for its run-input validation. Turned out to need more than the one
call site the open item named:

- Investigation found **three** independent run-dispatch code paths, not one.
  `RunService.trigger_run` (manual) and `ChangeRequestService._dispatch_deploy`
  (webhook/change-request approval) both go through the shared
  `RunService._create_and_dispatch_run`, so gating there covers both at once — the
  check runs before `run_repo.create_run`, so a blocked run leaves no row behind.
  `_create_and_dispatch_run`'s own docstring previously claimed scheduled triggers
  shared it too; that was **stale/wrong** — `hatchet/workflows/scheduled_trigger.py`
  has always had its own independent run-creation code (it runs in a separate
  Hatchet worker process, calling `SessionLocal()` directly, not through
  `RunService` at all). Fixed the docstring and gave that file its own mirrored
  check instead, matching its existing convention exactly: create the run row
  first (so a blocked cron fire is still visible in run history — there's no
  interactive caller to raise an exception at), then mark it `failed` with
  `error_category="configuration"`, same shape as its existing
  `resolve_run_inputs`/`validate_reference_inputs` failure branch right next to it.
- `RunService.__init__` gained an optional `plugin_registry_service` param
  (`WorkflowValidationService` needs one). The router's `trigger_run` endpoint gets
  the app-wide cached instance via `Depends(get_plugin_service)` — but only through
  a *new*, trigger-only dependency function (`_service_for_trigger`), deliberately
  not folded into the `_service` dependency every other endpoint on this router
  uses, so a plugin-registry hiccup can't take down read-only run-history endpoints
  too. `ChangeRequestService` never threads one through (unchanged), so its call
  falls back to `RunService`'s own lazy construction (a fresh
  `PluginRegistryService(PluginRepository(plugins_file=settings.plugins_file))`,
  same one-off pattern `ai_workflow_apply.py`/`ai_defaults.py` already use).
  `scheduled_trigger.py` builds its own fresh one too, for the same reason (no
  FastAPI `app.state` inside a Hatchet worker).
- **Deliberately no frontend change** — see `VALIDATION_PLAN.md`'s "Frontend
  surfacing" update. A blocked run surfaces via the existing
  `useTriggerRunMutation` error toast; disabling/confirming the Run button
  pre-flight is a follow-up if that toast proves confusing in practice.
- 6 new unit tests (`tests/unit/test_run_service_pre_run_validation.py`):
  blocking-error refusal creates no run row, clean validation still dispatches,
  Tier 4 warnings never block, the triggering user's id is what gets passed as
  `acting_user_id`, and both branches of the registry-service fallback. Full
  existing `RunService`/`ChangeRequestService`/`WorkflowValidationService` suites
  (155 tests) re-run clean — no regressions. **Verified live against the real dev
  DB**: workflow 23 (this doc's live test artifact) re-validated clean
  (`has_errors: False`) through the exact same `WorkflowValidationService` call the
  gate now makes, confirming it won't false-block a legitimately clean workflow.
  **Not verified live**: actually calling `trigger_run`/the scheduled-trigger task
  end-to-end against a real broken workflow — that would dispatch a real
  background run, so it was deliberately not done without asking first (same
  "Turn-taking discipline" reasoning as the AI_DEFAULTS.md gate). `scheduled_trigger.py`
  has no dedicated unit test at all, before or after this change — `hatchet_sdk`'s
  `Task.fn` (the only way to call the wrapped function directly) is marked
  internal/deprecated, and this file had zero prior test coverage for the exact
  same reason; not a gap introduced by this change.

All four `VALIDATION_PLAN.md` tiers, plus the pre-run gate, are now built — the
`AI_DEFAULTS.md` drift-check and the auto-layout helper too (see their own updates
above). What's left is verification, not construction — see "Open items" below.

**Update 2026-09-24 (`AI_VOCABULARY.md` added):** a third required-reading doc
alongside `PROCESS.md`/`AI_DEFAULTS.md`, addressing a gap those two don't cover —
neither says which registry steps and wiring a recurring natural-language request
actually means (`AI_DEFAULTS.md` is about *values*, not step selection). Scoped
deliberately small: a glossary of **confirmed** phrase → step mappings, grown from
actual corrections/confirmations rather than a speculative grammar — see the file
itself for the seed entry (a two-step Nautobot devices+attributes request) and its
"how entries get added" rule. Doesn't change `PROCESS.md`'s propose-before-apply
step; it just makes the first proposal more likely to match intent.

**Correction (same session, right after writing the above):** the first pass at
the seed entry claimed there was no backend way to resolve a saved "filter"-type
inventory by name at all — **wrong**, caught by the user questioning it directly.
`device_filter` (the canvas snapshot format `"fixed"` mode needs) and
`Inventory.conditions` (what a saved inventory actually stores — confirmed live
for `LAB`: `[{"version": 2, "tree": {"type": "root", "internalLogic": "OR",
"items": [...]}}]`) genuinely are different tree formats, and the only converter
between *those two specific shapes*
(`frontend/.../inventory/utils/tree-format-converters.ts`) is frontend-only — that
part was right. But `backend/utils/inventory_converter.py::
convert_saved_inventory_to_operations` is a full, real, **backend-native** Python
function that evaluates the same saved `conditions` directly into Nautobot query
operations, already used at run time whenever `get-nautobot-devices` is configured
with `inventory_source: "run_param"`
(`NautobotSourceService.resolve_saved_inventory_devices_by_id`). So resolving a
named inventory's devices from the backend, with zero frontend involvement, was
never actually blocked — only the one narrow case of *freezing a `"fixed"`-mode
canvas snapshot* is. `AI_VOCABULARY.md`'s recipe now targets a named inventory via
`run_param` (a `reference`/`inventory` static_attribute defaulting to the resolved
id) instead of a stop-and-ask — arguably the more faithful reading of "use the
inventory named X" anyway, since it stays live rather than freezing a
point-in-time copy. The narrower `"fixed"`-mode snapshot case is still a real,
undone gap (would need the frontend converter ported to Python) but is no longer
the default path, so it rarely comes up.

**Update 2026-09-24 (first real end-to-end workflow, three more real bugs found
and fixed by actually running it):** built and ran a 6-step "get backups"
workflow (Get from Nautobot → Get Nautobot Attributes → Get Configs → Git Pull →
Store Artifact → Git Push) on workflow 23 end to end — the first AI-authored
workflow in this feature's history to actually **run** to completion, not just
validate cleanly. Two bugs surfaced immediately on apply, before it ever ran:

1. `ai_workflow_apply.py` passed the raw `PluginRegistry` (from
   `plugin_service.load_registry()`) into `WorkflowValidationService`, which
   expects the `PluginRegistryService` wrapper — a stale call site from before
   that constructor's signature changed (see the 2026-09-23 Tier 1 update
   above), never caught because this script had never actually been run
   end-to-end since. Crashed on every invocation. Fixed: pass `plugin_service`
   directly.
2. `WorkflowService._validate_static_attributes` (and its frontend twin,
   `workflow-validation.ts`) had no branch for `type == "reference"` at all —
   any non-null default on a reference-type static attribute was
   unconditionally rejected, making the `run_param` + defaulted-reference
   pattern this very doc recommends impossible to actually save. Fixed on both
   sides, matching `StaticAttributeDef`'s own documented contract
   (`ref_kind: "inventory"` → int default, `ref_kind: "credential"` → string
   default). 7 new backend tests, 5 new frontend tests. The frontend fix also
   added a "used by \"<node title>\"" hint to the error message, at the user's
   request, by scanning node configs for the known `*_param` reference fields
   (`inventory_param`, `credential_param`).

**Then a design correction, not a bug**: the user pointed out that for a
workflow meant to run *live* (the common case), `"fixed"` mode with the
inventory's real name is what they actually want — `"run_param"` should be the
exception for a workflow that will be scheduled, not the default for everything.
This reopened the `"fixed"`-mode snapshot gap the correction above had marked as
"undone, out of scope unless requested" — now requested. Re-reading the frontend
converter in full (not just skimming it, as the first pass had) found the
actually-relevant logic is ~25 lines (`conditionTreeToFilterTree` +
`convertConditionItems`/`convertConditionGroup`), not the ~180-line whole file —
most of that file is the unneeded opposite direction. Ported it faithfully to
`backend/scripts/ai_inventory_filter.py::saved_conditions_to_device_filter`,
covering flat conditions, arbitrary nesting, and the single-top-level-NOT-group
unwrap special case. **Verified live**: cross-checked that converting `LAB`'s
real `conditions` through this new function, then through the real
`get-nautobot-devices` "fixed"-mode executor logic
(`_filter_tree_to_operations`), produces **byte-identical** `LogicalOperation`
output to the existing runtime converter
(`convert_saved_inventory_to_operations`) for the same inventory — not just a
structural match. 9 new tests, including one that re-runs this exact live
cross-check against the real dev DB (skips gracefully if unreachable).
`AI_VOCABULARY.md`'s recipe now defaults to `"fixed"` mode; `"run_param"` is used
specifically when the request says or implies scheduling.

**Update 2026-09-24 (fan-out threshold + Fan In wiring rule):** two more
`AI_VOCABULARY.md` additions from the same live-testing conversation. First,
`get-nautobot-devices`'s `fan_out` now has a real, checked default instead of a
static number: `scripts/ai_inventory_filter.py::count_inventory_devices` gets
the target inventory's *live* device count (via
`NautobotSourceService.analyze_inventory` — a filter-type inventory's true count
can only be known by evaluating it against Nautobot, not by reading the DB) and
stops to ask whether to enable fan-out when it's above 10 — never silently
picks either way. Verified live: `LAB` is 3 devices (`count_inventory_devices`
returned 3 against the real dev Nautobot), correctly below the threshold. Doing
this required starting `NautobotService` by hand
(`NautobotService().startup()` + `service_factory.set_nautobot_app_service`) —
normally done once in `main.py`'s app lifespan, which a standalone script never
runs through; a real gap, same shape as the `NautobotService is not
initialized` `RuntimeError` this surfaced on first attempt. 3 new unit tests
(mocked Nautobot boundary). The `fan_out.max_concurrency: 5` policy default
this replaces was never actually applied by any rule — corrected to the user's
stated real default (`enabled: true, mode: per_device, chunk_size: 1,
max_concurrency: 10`), used only when fan-out is actually turned on.

Second, the user caught that enabling fan-out isn't just a config block on the
inventory step — it changes what "safe" wiring means for everything downstream,
specifically the backup workflow's own git-pull/store-artifact/git-push chain.
This was already fully documented (`fan-in`'s own registry description: *"Place
git / store-artifact steps after Fan In for safe, single-commit exports"*;
`doc/WORKFLOW-STEPS.md`'s "Writing concurrency-safe steps" table lists exactly
which step kinds need it — `store-artifact`→git, `git-clone`, `git-pull`,
`git-push`, `open-change-request`, all because they share one on-disk working
tree per git repository and each fanned-out caller opens its own commit
otherwise) — it just hadn't been carried into `AI_VOCABULARY.md` as an
authoring rule. Now it has: whenever fan-out is enabled, insert a `fan-in`
node before the first git-touching step, with per-device compute before it and
git/store steps after. No code changed here, only documentation — the
underlying mechanism (the per-repo advisory lock, the fan-in join semantics)
was already built and correct.

**Live test artifact**: workflow id `23`, name "AI Assistent", now holds the real
6-step backup workflow described above (applied via `ai_workflow_apply.py`,
**verified to actually run successfully** by the user). No longer the old
two-step read-only test — update this note again before assuming its contents
if picking this back up later.

**Update 2026-09-25 (AI can now author templates too, not just workflows):** the
AI collaborator can now create and edit rows in the `templates` table via a new
`backend/scripts/ai_template_apply.py`, mirroring `ai_workflow_apply.py`'s
patch-file-driven design. This is deliberately a smaller mechanism than the
workflow feature: `Template` has no ownership/folder/visibility columns to scope
a per-item consent session to, so the gate is just `ai-assistant.is_active` (the
same global kill-switch, no new `template_ai_sessions` table). `AI_ASSISTANT_PERMISSIONS`
gained `templates:read`/`templates:write` (not `delete`). See "The template apply
mechanism" below for the full design. **Verified live against the real dev DB**:
the running dev server's `--reload` picked up the new `AI_ASSISTANT_PERMISSIONS`
grant automatically (no manual restart needed); created a template
(`created_by: "ai-assistant"` confirmed), edited its `content` in place
(`created_by` unchanged, `updated_at` advanced), and confirmed the `is_active`
gate refuses with exit code 1 when `ai-assistant` is deactivated.

**Update 2026-09-25 (AI can now write a workflow's wiki notes too):**
`ai_workflow_apply.py` accepts an optional `notes` field alongside the existing
canvas fields — a genuinely separate save path
(`WorkflowService.update_notes_for_ai_session`, new, mirrors
`update_workflow_for_ai_session`'s ownership-bypass shape), since `notes` was
never part of `WorkflowUpdate`/the canvas model to begin with. A notes-only
patch skips Tier 1-4 validation and the canvas update entirely rather than
making a spurious no-op write — see "Writing wiki notes" and "The apply
mechanism" below for the full design. This closes the loop `doc/HOWTO_BUILD_WORKFLOWS.md`'s
"Documenting the workflow: wiki notes" section opened: the AI is now expected
to compose Purpose/Assumptions/Gotchas/Example notes when it creates a
workflow, not just read existing ones from the gallery. **Verified live**
against workflow 23 (`AI Assistent`): notes written and confirmed persisted,
canvas (6 nodes) and `workflow_changes` count (18) both unchanged by the
notes-only patch.

**Update 2026-09-27 (second live test artifact — `onboarding`, three real
infrastructure bugs found and fixed while building it):** workflow 29
("Onboarding") — onboard a device from nothing but an IP address, typed at run
start, into Nautobot — is now a second real, live-verified artifact alongside
workflow 23, and the first built through a longer, iterative human+AI session
(diagnose a live run failure, propose a fix, human builds part of it by hand,
AI implements the rest) rather than a single apply pass. Now in
`contributing-data/workflow-gallery/onboarding.json` with full wiki notes —
see `AI_VOCABULARY.md`'s new "General wiring conventions" #2/#3 and its new
"onboard `<device>`" phrase mapping for the reusable patterns it confirmed.

Three real bugs in shared infrastructure were found and fixed along the way —
none of them specific to this one workflow, all likely to affect any future
AI-authored (or human-authored) workflow with a similar shape:
1. `services/workflow_context/attribute_path_discovery.py::merge_ancestor_devices`
   (backs the canvas's attribute-path picker) did a raw per-device overwrite
   while walking ancestor step results, so at a join fed by two independent
   parallel branches (e.g. Run Command and Parse Cisco Config both enriching
   the same device before Update Attribute), whichever branch's step result
   happened to persist last completely discarded the other's contribution
   from the picker's tree — the picker showed only one branch's parsed data,
   never both. Fixed to merge via `merge_device_contexts` (the same real
   merge logic `StepRunner` already uses at an actual runtime join), falling
   back to last-writer-wins only on a genuine conflict. This was a
   picker/discovery-time bug only — the real run's own `StepRunner` already
   merged the join correctly; only what the picker displayed was wrong.
2. The same file's `_looks_like_raw_config` heuristic (hides Genie's raw
   `show running-config` dict from the picker, detected by whitespace in its
   keys) false-positived on `run-command`'s own per-command output dict,
   since a real command string like `"show version"` also has a space in it
   — collapsing Run Command's entire parsed output to an opaque
   "(raw config — not browsable)" placeholder for any multi-word command,
   which is nearly always. Fixed by recognizing the normalized `{"parsed",
   "error"}` command-result shape first (`_looks_like_command_output_bag`)
   and excluding it from the raw-config check.
3. `services/workflow_context/attribute_path.py`'s dot-path grammar had no
   way to index a list by literal position — only `field[key=value]` (an
   exact-match filter). TextFSM's output is always a list even for a
   single-row command, and several ntc-templates fields (`serial`,
   `hardware`, `mac_address`) are lists even within one row, with no
   per-device field available to filter on. Added a second segment form,
   `field[N]`, alongside the existing filter — unambiguous with it (digits
   only, no `=`, so the two can never collide). Also added
   `unwrap_singleton_list` (a length-1 list of a genuine scalar resolves as
   that scalar) so the common "TextFSM always wraps a single result in a
   list" case doesn't need `[0]` explicitly written into every 1-item read —
   though the fields above still needed the explicit index too, since the
   *outer* list (TextFSM's rows) and the field's own list are two separate
   list layers.

All three are covered by new unit tests (`test_attribute_path_discovery.py`,
`test_attribute_path.py`) and documented in `registry.yaml`'s
`route-on-attribute` description and the `Update Attribute` step's frontend
Help tab, in addition to this log entry.

**Update 2026-09-27 (continued — `canvas_groups` had no backend consistency
check at all):** found while reviewing the `onboarding` workflow's newly
added `Set Nautobot Attributes` canvas group for a wiki-notes update. The
canvas UI's own node-deletion path (`use-canvas-node-changes.ts`'s
`removeRealNodes`) already keeps a group's `nodeIds` in sync when a human
deletes a member node through it, and the frontend additionally repairs any
orphaned reference on load (`canvas-group-projection.ts`'s
`repairOrphanGroups`) — but neither of those ran anywhere on the backend.
`ai_workflow_apply.py` (or any other caller writing `canvas_nodes`/
`canvas_groups` directly) could silently persist a group referencing a node
that no longer exists, since `WorkflowService._apply_update`/`create_workflow`
validated cycles, `stop-here`-in-fan-out, and static attributes, but never
touched `canvas_groups` at all. Fixed:
`WorkflowService._repair_orphan_groups` (new) ports the same repair the
frontend already does — drop dangling member ids, dissolve any group left
with fewer than 2 members — and now runs in both `create_workflow` and
`_apply_update` (so it covers `update_workflow`/`update_workflow_for_ai_session`,
and therefore every `ai_workflow_apply.py` canvas patch) whenever
`canvas_nodes` or `canvas_groups` is part of the write. `entryNodeId`/
`exitNodeId` are deliberately left unrepaired, matching `CanvasGroup`'s own
documented contract (a best-effort cache, re-checked strictly at save/run
time, not synchronously on every member change) — same scope as the
frontend's own repair. 11 new unit tests
(`test_workflow_service_canvas_groups.py`): the pure repair function
(valid group untouched, dangling member dropped, group dissolved at 1 or 0
members, entry/exit left alone) plus wiring tests confirming
`update_workflow`/`create_workflow` actually call it and that an unrelated
patch (e.g. a bare name change) never touches `canvas_groups` at all.

Practical effect for this doc's "The workflow gallery"/"Building a patch by
hand" guidance: an AI-authored canvas patch that removes or renames a group
member no longer needs to also hand-edit `canvas_groups` to stay
consistent — the backend now repairs it automatically, same as the canvas UI
already did. It's still good practice to update `canvas_groups` explicitly
in the same patch when you know a group is affected, rather than relying on
this as a silent safety net.

**Update 2026-09-30 (groups redesigned — supersedes parts of the entry above):**
canvas groups are now arbitrary subgraphs with boundary ports *derived* from
edges, so `CanvasGroup` no longer has `entryNodeId`/`exitNodeId`; an AI-authored
group only needs `id`, `title`, `nodeIds`, `position` and `parentGroupId: null`.
A new optional `isContainer: true` marks a palette "Step Group": it may be empty
and `_repair_orphan_groups` no longer dissolves it (selection groups still
dissolve below two members). Groups remain execution-neutral. See
`doc/FEATURE-GROUPING.md`.

**Update 2026-10-01 (groups can attach to a background; config-context path
syntax):**
- A `CanvasGroup` may carry an optional `parentId` — the id of a `backgroundNode`
  it sits on, the same single-level containment steps use. When set, the group's
  `position` is **relative to that background** (otherwise absolute), so the group
  moves with it. An authored patch should normally omit it; if you set it, the
  background must exist in the same patch's `canvas_nodes` (a dangling `parentId`
  is dropped on load) and `position` must be relative to it.
- `update-config-context`'s `path` now accepts `key[field=value]` to pick a list
  item (`tacacs[address=1.2.3.4].key`), and `{attribute.path}` placeholders filled
  per device (`tacacs[server={custom.tacacs_server}].key`). `path` is relative to
  the device's *local* config context, never the workflow attribute path (no
  `nautobot.config_context.` prefix). The new boolean `create_local_if_missing`
  (default `false`) copies the path's top-level key from the global config context
  into the local one when the local context lacks it — the only way to change a
  value that lives in an assigned (global) context, which this step cannot edit.
- `update-config-context` in `mode: "update"` takes **`updates`**, a list of
  `{path, value_source}` pairs (at least one), instead of the top-level `path` /
  `value_source` (which are now `write`/`append` only and ignored for `update`). All
  pairs are applied in order to one fetched copy of the local context and written in
  a single PATCH; if any pair fails the device fails and nothing is written. Use it
  to change e.g. a TACACS key and level together rather than chaining two steps.
  `create_local_if_missing` applies to every pair.

---

## Goal

You open a blank canvas, describe a use case, and an AI collaborator builds the
workflow directly into that same workflow — not an exported file you import, not a
suggestion in chat you retype by hand. You give feedback, it revises in place, you
validate, you run.

## What this requires that doesn't exist today

Two gaps, both need to be closed before the loop above works at all:

1. **No mechanism for something outside the browser to write into a workflow.**
   `canvas_nodes`/`canvas_edges` only change via the canvas UI calling
   `WorkflowService.update_workflow` through the authenticated browser session. An AI
   collaborator running in a terminal has no browser session and no JWT.
2. **No live sync from DB to an open canvas tab.** The editor loads the workflow once
   into local state; nothing pushes a change made elsewhere into an already-open tab.
   A websocket/SSE push is real work and explicitly **out of scope for v1** — see
   "Near-live view via polling" below.

Everything in this doc is about closing gap 1 cleanly (through the real service
layer, with a real identity and real audit trail) and living with gap 2 via polling
plus an explicit reload action, rather than building live push now.

---

## AI actor identity

The AI collaborator acts as its own restricted user, `ai-assistant`, not as you and
not as an anonymous script. This matters for three reasons: RBAC's delegation-bound
model (`CLAUDE.md` → P1–P8) means an actor can only grant/act within permissions it
holds; every `WorkflowChange` record and git-mirror commit
(`WorkflowGitService.sync_workflow_to_git`) carries `actor_username`, so "AI wrote
this" vs. "you wrote this" needs to be a real, visible distinction in history and in
change-request review; and it means **you never log in as it** — you stay yourself
the whole time (see "Enabling AI updates" below for why that matters).

**Seeded, not manually created.** `ai-assistant` is created the same way `admin` is —
an idempotent seed step alongside `services/auth/rbac_seed.py::seed_rbac()`, run on
every boot like the existing `SYSTEM_ROLES`/`DEFAULT_PERMISSIONS` seed.

1. A system role, `ai-assistant` (`is_system=True`), granted exactly (constant
   `AI_ASSISTANT_PERMISSIONS` in `rbac_seed.py`):
   - `workflows:read`, `workflows:write`
   - `templates:read`, `templates:write` (added 2026-09-25, see "The template apply
     mechanism" below)
   - `credentials:read` (metadata existence only — **never** `credentials:reveal`)
   - `git.repositories:read`
   - `sources.nautobot:read`, `sources.mattermost:read`, `sources.batfish:read`,
     `sources.pyats:read`
   - No `workflows:execute`, `workflows:publish`, `workflows:delete`,
     `change_requests:approve`, `templates:delete` — the AI actor never triggers a
     run, publishes to the background tier, deletes a workflow or template, or
     approves a change request.
   - Nothing touching `rbac.*`, `users`, `system.*`, `secret_manager.*` (P3 already
     forces these to require `admin` regardless of role).
2. A seeded user `ai-assistant` (`ensure_ai_assistant_user` in `rbac_seed.py`),
   created with **`is_active=False`** and a random, never-surfaced password (it never
   logs in interactively). It does not exist as a usable login until an admin
   explicitly flips it on (**Settings → Users → edit the `ai-assistant` row → Active
   switch**). A fresh install ships with the feature fully wired but inert.

This is a real, enforced two-layer gate, not just a UI convenience: `is_active` is
checked explicitly by `ai_workflow_apply.py` before anything else runs (there is no
JWT/`get_current_user` path involved for a direct-DB-session script, so this check
has to be explicit or the flag would do nothing).

## Enabling AI updates — a consent flag, not a login

Earlier drafts of this doc considered having you log into the browser *as*
`ai-assistant` to watch it work. Rejected: every save made from that session —
including your own hand-edits while reviewing — would be attributed to `ai-assistant`
in the audit trail and the git-mirror commit author, indistinguishable from what the
AI actually wrote.

Instead: **you stay logged in as yourself.** Enabling AI updates is a per-workflow,
time-boxed consent flag on your own session, not an identity swap. Mechanically it's
a row-existence flag, the same pattern `workflow_background_tier` already uses
("existence of the row *is* the published flag"):

- Table `workflow_ai_sessions {id, uuid, workflow_id, enabled_by_id, expires_at,
  created_at, updated_at}` — not unique on `workflow_id`, so past sessions are kept
  as a history; "active" is the latest row with `expires_at > now()`.
- Any user holding `workflows:write` on that workflow can create one from the canvas
  properties panel ("AI Collaboration" section, next to "Background Tier"), default
  60-minute expiry, never a standing switch.
- The apply script checks for an active, non-expired row **before** it's allowed to
  write, attributing the write to `ai-assistant` regardless of who enabled the
  session. This is a real, server-enforced gate (checked in the script/service layer,
  not the frontend).
- Your own edits are never gated by this flag and never attributed to `ai-assistant`
  — the two identities stay cleanly separable in history no matter how the toggle is
  set.

## The apply mechanism

`backend/scripts/ai_workflow_apply.py` is the **only** way the AI collaborator
touches the database. It:
1. Parses `--workflow-id` (int) and `--patch-file` (path to a JSON object with any of
   `canvas_nodes`/`canvas_edges`/`canvas_groups`/`static_attributes`/`notes` — each a
   full replacement of that field, not a diff).
2. Resolves the `ai-assistant` user; refuses if `is_active` is not `True`.
3. Resolves the active `workflow_ai_sessions` row for `--workflow-id`; refuses if
   none/expired. A **canvas** patch is additionally refused while the workflow has an
   unattended trigger (an enabled `WorkflowSchedule`, publication to the background tier, or being
   the deploy workflow of an open change request: each would run the AI's canvas unattended); a
   notes-only patch is exempt. The owner sees the same list (`unattended_triggers`) when enabling a
   session. The seeded `ai-assistant` role grants are inert on this path (the RBAC grant is not
   evaluated and the account has no usable password); leave the account inactive unless you use AI
   collaboration. What the patch adds or changes is held to the **step permissions of the human who enabled
   the session** (`workflow_ai_sessions.enabled_by_id`, `WorkflowService._assert_may_save_steps`): a step that
   human could not run is refused, so the AI cannot write a device, secret, webhook or repository step on
   behalf of a person who lacks its permission; the account itself holds none and is not checked, and the
   validation report lists permission findings for that human, not for the account
   (`doc/claude/auth.md` "Step permissions"). Steps 2–3 are enforced **inside `WorkflowService`**
   (`services/workflow/ai_write_gate.py::AiWriteGate`, called by
   `update_workflow_for_ai_session` and `update_notes_for_ai_session`), so no caller can
   reach the ownership bypass without them; the script asks the gate early only to return
   a clean JSON error.
4. Fetches the workflow fresh via `WorkflowRepository.get_by_id` — **never** trust a
   previous invocation's cached state.
5. Runs `WorkflowValidationService` (all four tiers — `validate()` always runs
   Tiers 1–4 together) against the proposed merged state and includes findings in
   the output regardless of outcome; refuses to write on a Tier 2 reference-drift
   finding specifically (see the `AI_DEFAULTS.md` update below).
6. Calls `WorkflowService(db).update_workflow_for_ai_session(workflow_id, data,
   ai_user_id, actor_username="ai-assistant")` — a variant of the normal
   `update_workflow` added specifically for this (see "A real gap found during
   implementation" below for why the normal method doesn't work here) that shares all
   the same validation/git-mirror/change-tracking logic via a private
   `_apply_update` helper, skipping only the ownership check.
7. Prints a JSON report to stdout: `{workflow_id, updated_at, validation:
   {has_errors, findings}}`, plus a `notes: {notes, updated_at}` key when the patch
   included one.

This is deliberately not a raw SQL write and not a second persistence code path — it
is the existing service layer, called from a script instead of a router, exactly like
`scripts/init_test_db.py` already does for seeding.

**`notes` is a separate save path, added 2026-09-25.** The Wiki tab's Markdown
`notes` field is not part of `WorkflowUpdate`/the canvas model at all — it's its own
column, saved via a completely different method
(`WorkflowService.update_notes`/`PATCH /{id}/notes`), with its own **new**
AI-session variant, `update_notes_for_ai_session` (same shared-logic-minus-
ownership-check shape as `update_workflow_for_ai_session`, factored through a small
`_apply_notes_update` helper both now call). Because of that split:
- A patch containing only `notes` (no canvas fields) skips Tier 1-4 validation and
  the canvas update call **entirely** — there's nothing to validate and nothing
  canvas-side would change, so this deliberately avoids a spurious git-mirror
  commit/`WorkflowChange` row for a wiki-only edit. **Verified live**: applying a
  notes-only patch to workflow 23 left its canvas (6 nodes) and `workflow_changes`
  row count (18) unchanged, while `notes` and `updated_at` both updated correctly.
- A patch can contain both canvas fields and `notes` in one call — the canvas
  branch runs its full existing validation/drift-gate/update sequence, then the
  notes branch runs independently.
- Notes have **no attribution tracking at all**, for AI or human — `update_notes`
  never wrote a `WorkflowChange` row and notes are explicitly never synced to git
  (per the model's own comment), so this is an existing characteristic being
  carried over, not something the AI-session variant is missing.
- An empty patch (`{}`, or a JSON object with none of the five allowed fields)
  now fails fast with a clear error before touching the database, instead of the
  previous behavior of silently making a no-op `WorkflowUpdate` call that still
  produced a spurious git-mirror commit and `WorkflowChange` row.

**Critical rule for whoever calls this script: always re-fetch the current
`canvas_nodes`/`canvas_edges` immediately before constructing a patch, never trust
memory of what was written last turn.** If the human hand-edited and saved between
turns, the patch must apply on top of their saved state, not silently overwrite it.
This is procedural discipline (fetch-then-patch), not a locking mechanism — true
concurrent editing is out of scope for v1.

**Building a patch by hand — the real node/edge shape.** `canvas_nodes`/
`canvas_edges` are loosely-typed JSON on the backend (`list[dict[str, Any]]`), but the
frontend expects a specific shape. A real, working example is in
`contributing-data/workflow-gallery/get-backups.json`. The fields that matter and are
easy to get wrong by hand:
- Every node needs `measured: {width: 320, height: 128}` (the fixed node size per
  `doc/WORKFLOW-STEPS-STYLE_GUIDE.md`), plus `dragging: false, selected: false`. See
  "Bugs found and fixed" below for what happens if you omit `measured`.
- `data.kind` is the registry step id (e.g. `get-nautobot-devices`); `data.pluginConfig`
  holds that step's config, matching `registry.yaml`'s `configuration_input` for that
  plugin exactly (required fields, types).
- `data.requires`/`produces`/`consumes`/`outcomes`/`artifactType`/`overview`/
  `description` should be denormalized copies of the plugin's registry entry — the
  frontend's `migrateCanvasState` will "fix up" a node missing these (setting
  `migrated: true` → `markDirty()`), so include them to avoid a spurious dirty flag
  on load, matching what `applyPluginDefaults` in
  `frontend/.../utils/migrate-canvas.ts` checks for.
- Edges: `{id, type: "waypoint", data: {edgeStyle: "bezier"}, source, sourceHandle,
  target, targetHandle: "input", selected: false}`. `sourceHandle` is the upstream
  step's outcome name (`"success"`/`"failure"`).

**Building a patch by hand — grouping nodes (`canvas_groups`).** Optional; a
workflow with no groups just has `canvas_groups: []`. A real, working example
(the `Set Nautobot Attributes` group) is in
`contributing-data/workflow-gallery/onboarding.json`. One entry per group:
```json
{
  "id": "group-<uuid>",
  "title": "Set Nautobot Attributes",
  "nodeIds": ["set-default-attributes-15", "update-attribute-9", "update-attribute-13"],
  "entryNodeId": "set-default-attributes-15",
  "exitNodeId": "update-attribute-13",
  "position": {"x": 0, "y": 0},
  "parentGroupId": null,
  "selected": false
}
```
- `nodeIds` is every member's real node id (from that same patch's `canvas_nodes`),
  **in no particular order** — `entryNodeId`/`exitNodeId` are what carry the "which
  one connects to the outside world" information, not list order.
- `entryNodeId`/`exitNodeId` must be members of `nodeIds` — the member whose
  incoming/outgoing edges (respectively) cross the group boundary. Wire the real
  edges in `canvas_edges` exactly as if the group didn't exist (node-to-node, not
  node-to-group) — the collapsed group box and its edge rerouting are purely a
  frontend projection (`canvas-group-projection.ts`), never persisted.
- `position` is the collapsed group box's canvas position — same coordinate space
  as an ordinary node's `position`, unrelated to any member's own position.
- `incomeHandleSide`/`outcomeHandleSide` (optional, default `"left"`/`"right"`) set
  which side of the collapsed box the connecting handles attach to, same as a
  step node's own fields of the same name — omit unless you need a specific layout.
- `parentGroupId` is reserved for nested groups (always `null` today) and
  `selected` is UI-only — always `false` in an authored patch. `parentId` is an
  optional background to attach the group to (see the 2026-10-01 update above);
  omit it unless you want that.
- A group needs **at least 2 members** — `WorkflowService._repair_orphan_groups`
  (backend) silently dissolves any group left with fewer than 2 (or referencing a
  node that doesn't exist in the same patch's `canvas_nodes`) before persisting,
  mirroring the frontend's own `repairOrphanGroups`. That's a safety net for a
  patch that also *deletes* a member node, not license to skip getting `nodeIds`
  right. `entryNodeId`/`exitNodeId` are **not** repaired the same way and are
  never read by validation or execution at all (checked: neither
  `WorkflowValidationService` nor `StepRunner` reference `canvas_groups` in any
  form — a group is purely a canvas/frontend presentation concept). A stale
  entry/exit id has no effect on what actually runs; it only degrades the
  frontend's own presentation of the collapsed group node — the entry/exit
  highlight and the denormalized `requires`/`produces` badges it copies from
  that member (`synthesizeGroupNode` in `canvas-group-projection.ts`) just
  silently don't show, rather than erroring. Still worth getting right so the
  canvas *looks* correct, just not something to lose sleep over.

**A real gap found during implementation, now fixed:** `WorkflowService.update_workflow`
has a strict ownership check (`workflow.creator_id != user_id → AccessDeniedError`).
Since `ai-assistant` is never the creator of a workflow you made, this would have
permanently blocked the entire feature. Fixed by adding
`WorkflowService.update_workflow_for_ai_session` (in
`backend/services/workflow/workflow_service.py`), which shares all the real logic
with `update_workflow` via a new private `_apply_update` helper and skips only the
ownership check — its only precondition is the caller having already verified an
active `workflow_ai_sessions` row (the `ai_workflow_apply.py` gate above).

## Writing wiki notes

(The in-app builder assistant writes wiki notes too, but through its own path: a proposal the user saves with a click via
`PATCH /workflows/{id}/notes`, not this script. See `doc/ai_integration/AI_ASSISTANT.md` §24. Its template file,
`backend/services/ai_assistant/knowledge/wiki_notes_template.md`, mirrors the structure below; keep the two in line.)

When creating a new workflow (or substantially extending an existing one),
include a `notes` field in the same patch — write the wiki, don't leave it for
the human to backfill. Use the structure and discipline from
[`doc/HOWTO_BUILD_WORKFLOWS.md`](../HOWTO_BUILD_WORKFLOWS.md) → "Documenting
the workflow: wiki notes" (`Purpose`/`Assumptions-prerequisites`/`Gotchas`/
`Example`; omit empty sections; consistency across workflows matters more than
depth in any one).

What's realistically knowable at creation time varies by section:
- **Purpose** — always knowable; it's what you were asked to build.
- **Assumptions / prerequisites** — knowable from the exact `AI_DEFAULTS.md`
  names resolved while drafting the plan (credential, inventory, git repo,
  source) — cite the resolved name, not a paraphrase.
- **Gotchas** — knowable when fan-out/fan-in, a destructive step, or a
  non-obvious wiring choice is genuinely part of the design. Don't invent one
  where there isn't a real gotcha — an empty section is worse than none (see
  HOWTO_BUILD_WORKFLOWS.md).
- **Example** — often knowable even before the workflow has run: a resolved
  artifact path/filename can be stated from the config alone (the
  `get-backups.json` worked example did this), but don't guess a device-
  specific value you haven't actually checked against real config (the
  `output_subdirectory`-vs-`repository_subdirectory` mistake caught in this
  session is exactly the failure mode to avoid — verify against the executor
  or a real run, don't assume).

Since `notes` is always a full replacement, not a diff, adding to existing
notes later means re-fetching the current text first and sending the full
combined content — same fetch-then-patch discipline as everything else in this
doc.

## The template apply mechanism

`backend/scripts/ai_template_apply.py` (added 2026-09-25) is the equivalent
mechanism for the `templates` table — the AI collaborator can both **create new
templates and edit existing ones**. It:
1. Parses `--patch-file` (required) and `--template-id` (optional int). Omitting
   `--template-id` creates a new template (the patch is validated as
   `TemplateCreate`); passing it updates that template (validated as
   `TemplateUpdate` — a partial update, only fields present in the patch change).
   Allowed patch fields: `name`, `description`, `notes`, `template_type`,
   `category`, `content`, `variables`, `pre_run_commands`, `pre_run_use_textfsm`,
   `nautobot_attributes`, `credential_id`, `batfish_config`.
2. Resolves the `ai-assistant` user; refuses if `is_active` is not `True` — **the
   same account gate** (enforced in `services/templates/ai_template_service.py::AiTemplateService`;
   the policy is: a created or renamed template must be named `[AI Draft] …`, and an
   update may only target a template whose `created_by` is `ai-assistant`; a human
   promotes a draft by renaming it). Unlike `ai_workflow_apply.py`, there is deliberately no
   second, per-item consent/session row here: a `Template` row has no
   `creator_id`, `folder`, or `visibility` column at all (unlike `Workflow`), so
   there is no single "open canvas" or ownership scope to time-box a session
   against. Templates are a shared library resource, not a live-edited document
   with staleness/dirty-state concerns — the global `ai-assistant.is_active`
   switch is the right-sized gate for that shape, per an explicit design
   decision (favor the smaller mechanism over mirroring the workflow session
   table for a resource that doesn't need it).
3. Calls `TemplatesService(db).create_template(...)`/`.update_template(...)`
   directly — no `_for_ai_session` bypass-ownership variant was needed (none
   exists to bypass; `TemplatesService` has no ownership check at all).
   `created_by` is script-supplied as `"ai-assistant"` on create, never trusted
   from the patch; an existing template's `created_by` never changes on update.
4. Prints a JSON report to stdout: the resulting template row plus an
   `"operation"` field (`"created"`/`"updated"`).

**Independent of any workflow's AI session.** Enabling AI Collaboration on a
specific workflow (the `workflow_ai_sessions` consent flag above) has no bearing
on this gate — template writes work purely off `ai-assistant.is_active`,
regardless of which workflow (if any) you have open or whether it has an active
session. Don't read "I enabled AI updates on workflow X" as also being required
for a template edit; it isn't.

**Critical rule, same as the workflow script: always re-fetch a template's
current state immediately before constructing an update patch, never trust
memory of what a previous invocation wrote.** `content` (and every other field)
is a full replacement, not an append/diff — there is no "add a line" operation,
only "here is the complete new content." If you're appending, you must know the
current full content first; if a human edited it in the Templates UI between
your turns, building the patch from stale memory would silently discard their
edit.

**No `[AI Draft] ` prefix or `/ai-drafts` folder equivalent** — see
`AI_DEFAULTS.md`'s "Policy defaults" table: `Template` has no `folder`/
`visibility` columns, so only the name-prefix half of that convention applies,
and it's on the calling AI collaborator to include it in the patch's `name`
field, same as `ai_template_apply.py`'s own "deliberately dumb infrastructure"
stance for workflows.

**Verified live against the real dev DB** (2026-09-25): create, edit, and the
`is_active` gate refusal all confirmed — see the "Update 2026-09-25" note above
for specifics.

## Near-live view via polling, not websockets

No websocket/SSE infrastructure exists anywhere in this app. Instead, reuse the
polling convention already used for jobs/runs (`refetchInterval` via TanStack Query,
mirroring `useWorkflowRunQuery`'s variable-interval pattern): a self-referential
`refetchInterval` on `useWorkflowAiSessionQuery` that only polls (every 5s) while its
own last-known result says the session is `active` — so enabling the toggle starts
polling and disabling/expiry stops it, with no caller-supplied flag needed. On a
change (the poll's `workflow_updated_at` newer than what the canvas currently has), a
banner appears — "The AI updated this workflow — Reload" — rather than silently
swapping canvas state out from under an in-progress edit.

**Its own query key.** The poll uses `queryKeys.workflows.aiSession(id)`, deliberately
*not* `queryKeys.workflows.detail(id)` — the canvas's one-shot rehydration query
shares that second key at `staleTime: Infinity`, and any refetch under it would flow
straight into the open canvas and clobber in-progress edits.

## Turn-taking discipline

- While the AI is mid-turn (resolving defaults, drafting, applying), don't hand-edit
  the canvas — if you do, save it first so it's not lost on the next fetch-then-patch.
- After a change is applied, wait for the "Reload" banner (or reload manually) before
  giving feedback — feedback on stale state produces confusing patches.
- The AI should describe what it's about to build in chat *before* writing it (steps,
  in order, with the defaults it's resolving from `AI_DEFAULTS.md` and any phrase
  interpretations from `AI_VOCABULARY.md`), so you can redirect before there's
  anything to undo.

## The workflow gallery

`contributing-data/workflow-gallery/*.json` are real, exported workflows — already
the canonical reference for canvas/node shape ("Building a patch by hand" above
points at `get-backups.json` specifically) and the known-good corpus
`WorkflowValidationService` was checked against (see "Verified end-to-end"). Each
export carries `name`, `description`, and a free-form Markdown `notes` field — the
same Wiki field `WorkflowService.update_notes` maintains on a live workflow, never
synced to git — increasingly annotated with purpose, worked examples, and gotchas
(e.g. `set-credentials.json`'s notes explain that it removes the other local users only
when the config context sets `remove_other_users`, and which values its template refuses).

**Skim it at the start of a session, before proposing a plan.** Read every gallery
file's `name`/`description`/`notes` (cheap, scales fine as the gallery grows) to
catch an existing workflow that already does something like the request, or a
documented gotcha that should shape the plan. **Only read a specific file's full
`canvas_nodes`/`canvas_edges`** when it's actually similar to what's being built or
asked to be extended — reading every file's full canvas JSON every session doesn't
scale the same way once the gallery grows past a handful of workflows.

This is a growing, live reference — the user adds workflows and notes to it over
time, so re-skim it fresh each session rather than relying on what a past session
found there.

---

## The loop

1. **You create a blank workflow** in the UI and Save it (an empty canvas can now be
   saved — see "Bugs found and fixed" below — this gives it a real id).
2. **You enable AI updates** for that workflow (canvas properties panel toggle).
3. **You describe the use case** in chat.
4. **The AI proposes a step plan in chat first** — which registry steps, in what
   order (checking `AI_VOCABULARY.md` for a confirmed phrase mapping first and
   skimming "The workflow gallery" for a similar existing workflow or a relevant
   gotcha), which `AI_DEFAULTS.md` entries it's resolving, anything it couldn't
   resolve (stop and ask, never guess a name).
5. **The AI applies the draft** via `ai_workflow_apply.py`, which runs validation as
   part of the same pass and reports findings.
6. **You get a "Reload" banner**, click it, give feedback.
7. **The AI re-fetches current state, applies the delta, re-validates.** Repeat 6–7
   until satisfied.
8. **Explicit Validate pass** before any run — currently only available via the apply
   script's JSON output (no in-canvas "Validate" button yet — see "Open items").
9. **Change-request routing is opt-in, not default** (corrected 2026-09-24 — an
   earlier version of this doc had it backwards): a config-mutating step
   (`configure-replace-config`, `deploy-rendered-template`, any `store-artifact`/
   `git-push` writing to a tracked repo) still routes through `open-change-request`
   when the user explicitly asks for that in the same turn, but the default for an
   unqualified request is a direct run — see `AI_DEFAULTS.md`'s policy defaults.
10. **You click Run** (or approve the change request) — the AI actor's RBAC grant
    makes this structurally impossible for it to do itself, not just a self-imposed
    rule.

---

## What's actually been built (file inventory)

Everything below is uncommitted on branch `feature/ai-assistent`.

**Backend — new files:**
- `backend/core/models/workflow_ai_session.py` — `WorkflowAiSession` model
- `backend/models/workflow_ai_session.py` — Pydantic request/response
- `backend/models/workflow_validation.py` — `ValidationFinding`/`WorkflowValidationResult`
- `backend/repositories/workflow_ai_session_repository.py`
- `backend/services/workflow/workflow_ai_session_service.py`
- `backend/services/workflow/workflow_validation_service.py` — Tiers 1–2
- `backend/routers/workflow_ai_session.py` — GET/PUT/DELETE `/workflows/{id}/ai-session`
- `backend/scripts/ai_workflow_apply.py` — the apply mechanism
- `backend/scripts/ai_template_apply.py` — the template apply mechanism (added
  2026-09-25, see "The template apply mechanism" above): create/update a
  `templates` row, gated only on `ai-assistant.is_active` (no session table)
- `backend/scripts/ai_defaults.yaml` — structured, machine-checkable counterpart to
  `AI_DEFAULTS.md`'s tables (source of truth for values)
- `backend/scripts/ai_defaults.py` — `resolve_and_check`: live-resolves every
  `ai_defaults.yaml` entry against the DB, raising `AiDefaultsDriftError` on drift;
  `REFERENCE_DRIFT_CODES`, shared with `ai_workflow_apply.py`'s refuse-to-write gate
- `backend/scripts/ai_layout.py` — `compute_layer_layout`/`apply_layout`: the
  auto-layout helper, see "Auto-layout helper" in Open items below
- `backend/scripts/ai_inventory_filter.py` — `saved_conditions_to_device_filter`:
  Python port of the frontend's saved-conditions → canvas `device_filter`
  converter, for defaulting `get-nautobot-devices` to `"fixed"` mode with a real
  inventory name — see the 2026-09-24 update above. Also
  `count_inventory_devices`/`FAN_OUT_DEVICE_THRESHOLD`/`DEFAULT_FAN_OUT_CONFIG`:
  the live device-count check behind the fan-out threshold rule (see the
  second 2026-09-24 update below).
- `backend/tests/unit/test_rbac_seed_ai_assistant.py`
- `backend/tests/unit/test_ai_template_apply.py` — `_load_patch` only (added
  2026-09-25), same "no `main()` test" precedent as `ai_workflow_apply.py`
- `backend/tests/unit/test_workflow_service_notes.py` — `update_notes`/
  `update_notes_for_ai_session` ownership-bypass and clear-with-`None` cases
  (added 2026-09-25)
- `backend/tests/unit/test_workflow_ai_session_service.py`
- `backend/tests/unit/test_workflow_validation_service.py`
- `backend/tests/unit/test_ai_defaults.py`
- `backend/tests/unit/test_ai_layout.py`
- `backend/tests/unit/test_ai_inventory_filter.py`
- `backend/tests/unit/test_ai_inventory_filter_device_count.py`
- `backend/tests/unit/test_workflow_service_static_attributes.py`

**Backend — modified files:**
- `backend/core/models/__init__.py` — export `WorkflowAiSession`
- `backend/main.py` — seed `ai-assistant` in lifespan; register the new router
- `backend/models/workflow_validation.py` — `WorkflowValidateRequest` (optional
  unsaved-draft body for the validate endpoint)
- `backend/routers/workflows.py` — `POST /workflows/{id}/validate` endpoint; now
  accepts an optional body (`canvas_nodes` + `canvas_edges`) so it can validate
  unsaved canvas edits, not just the last-saved state
- `backend/services/auth/rbac_seed.py` — `AI_ASSISTANT_PERMISSIONS`, `ensure_ai_assistant_user`;
  `AI_ASSISTANT_PERMISSIONS` gained `templates:read`/`templates:write` (added
  2026-09-25, not `templates:delete`); `test_rbac_seed_ai_assistant.py`'s
  forbidden-permissions assertion updated to match
- `backend/services/workflow/workflow_service.py` — `update_workflow_for_ai_session` +
  `_apply_update` refactor; `update_notes_for_ai_session` + `_apply_notes_update`
  refactor (added 2026-09-25 — same ownership-bypass shape, for the separate
  notes/Wiki save path)
- `backend/services/workflow/workflow_validation_service.py` — Tier 3
  (`_tier3_capability_flow`): static DAG walk, `_CapabilityState`,
  `_intersect_capability_states`, `_is_executable_node`; `validate()` now also
  takes `canvas_edges`. Tier 4 (`_tier4_attribute_path_wiring`):
  `_PARSED_PATH_CANDIDATE_RE`, `_NODE_SCOPED_PARSED_STEP_KINDS`,
  `_iter_config_strings`. Constructor now takes `PluginRegistryService` (was
  the raw `PluginRegistry`) so Tier 1 can call `get_plugin_config` for
  default-aware required-field checking (`_config_default`,
  `_config_defaults_cache`) — see the "default keys" fix in `VALIDATION_PLAN.md`.
- `backend/scripts/ai_workflow_apply.py` — now passes `canvas_edges` into
  `validate()` (previously omitted, so Tier 3 never actually ran from this
  script); refuses to write (returns an error, does not call
  `update_workflow_for_ai_session`) when any Tier 2 reference-existence finding
  is in `REFERENCE_DRIFT_CODES` — the AI_DEFAULTS.md drift enforcement gate.
  Added 2026-09-25: accepts an optional `notes` patch field, applied via
  `update_notes_for_ai_session` on its own path (skips canvas validation
  entirely for a notes-only patch — see "Writing wiki notes" above); an empty
  patch (no allowed fields present) now fails fast instead of making a spurious
  no-op canvas update. **Verified live** against workflow 23: a notes-only
  patch updated `notes`/`updated_at` while leaving the canvas (6 nodes) and
  `workflow_changes` row count (18) unchanged.
- `backend/workflow_steps/registry.yaml` — `get-nautobot-attributes.list_of_attributes`
  corrected to `required: false` (was always a valid empty selection, never
  actually required) with a clearer description and a correct example (the old
  example listed `location`/`role`, which aren't even valid group keys — they're
  core fields, always fetched); `parse-cisco-config`'s `output_key`/`config_source`
  gained an explicit `default:` (belt-and-suspenders; not load-bearing for the
  fix, which is in the service, not the registry)
- `backend/services/execution/run_service.py` — the pre-run validation gate:
  `RunService.__init__` gained an optional `plugin_registry_service` param and a
  `_validator()`/`_assert_no_blocking_validation_errors` pair;
  `_create_and_dispatch_run` now calls the latter before creating a run row, and
  its docstring's stale "shared by scheduled triggers too" claim is corrected.
- `backend/routers/workflow_runs.py` — new `_service_for_trigger` dependency
  (only `trigger_run` uses it) injects the cached `PluginRegistryService` via
  `Depends(get_plugin_service)`; every other endpoint keeps the plain `_service`.
- `backend/hatchet/workflows/scheduled_trigger.py` — mirrors the same pre-run
  validation check inline (own fresh `PluginRegistryService`, no `RunService`
  involved — see the 2026-09-24 update above for why), same
  create-run-then-mark-failed shape as its existing run-input validation.
- `backend/scripts/ai_workflow_apply.py` — fixed a real bug (see the 2026-09-24
  "first real end-to-end workflow" update above): was passing the raw
  `PluginRegistry` into `WorkflowValidationService` instead of the
  `PluginRegistryService` wrapper it actually expects, crashing on every
  invocation.
- `backend/services/workflow/workflow_service.py` —
  `_validate_static_attributes` fixed to actually check `type == "reference"`
  defaults (was unconditionally rejecting them; see the 2026-09-24 update
  above).

**Backend — new tests:**
- `backend/tests/unit/test_workflows_router_validate.py` — draft-vs-saved
  `canvas_nodes`/`canvas_edges` selection on the validate endpoint, plus an
  end-to-end Tier 3 case through the router
- 23 new cases in `backend/tests/unit/test_workflow_validation_service.py`:
  `Tier3CapabilityFlowTests` (12 — joins/intersection, failure-outcome branches,
  consumes, config-aware `effective_produces`, `requires_parsed`, disabled
  steps, cycles, canvas decorations), `Tier4AttributePathWiringTests` (7 —
  upstream/stale/self references, non-node-scoped and ordinary-namespace
  candidates never guessed, nested-config and Jinja-placeholder scanning), 4
  default-aware Tier 1 cases (registry default, config.py default, a blank
  config.py default still errors, memoization), and
  `RealRegistryDefaultRegressionTests` (4 — loads the real registry.yaml +
  config.py, not an in-memory fixture, and regression-locks the two exact
  reported bugs)
- `backend/tests/unit/test_run_service_pre_run_validation.py` — 6 cases: blocking
  error refuses before any run row exists, clean validation still dispatches,
  Tier 4 warnings never block, `acting_user_id` is the triggering user, and both
  branches of the injected-vs-fresh `PluginRegistryService` fallback

**Frontend — new files:**
- `frontend/src/components/features/workflows/types/workflow-ai-session.ts`
- `frontend/src/hooks/queries/use-workflow-ai-session-query.ts`
- `frontend/src/hooks/queries/use-workflow-ai-session-mutations.ts`
- `frontend/src/components/features/workflows/components/workflow-ai-session-panel.tsx`
- `frontend/src/components/features/workflows/components/ai-session-update-banner.tsx`
- `frontend/src/components/features/workflows/types/workflow-validation.ts` —
  `ValidationFinding`/`WorkflowValidationResult` mirroring the backend models
- `frontend/src/hooks/queries/use-workflow-validate-mutation.ts` — now sends
  `canvas_edges` alongside `canvas_nodes` (needed for Tier 3)
- `frontend/src/components/features/workflows/hooks/use-workflow-validation.ts` —
  drives the Validate button: mutation, dialog open state, per-node
  error/warning counts (workflowId-keyed so a workflow switch can't show stale
  findings); now also takes `allEdges`
- `frontend/src/components/features/workflows/dialogs/workflow-validation-dialog.tsx`
  — findings grouped by node; clicking a group selects that node and opens its
  config modal
- `frontend/src/components/features/workflows/utils/workflow-validation.test.ts`
  — the client-side `type: "reference"` fix and its "used by" hint (see the
  2026-09-24 update above)

**Frontend — modified files:**
- `frontend/src/lib/query-keys.ts` — `workflows.aiSession(id)` key
- `frontend/src/components/features/workflows/components/workflow-properties-panel.tsx`
  — slots in `WorkflowAiSessionPanel`
- `frontend/src/components/features/workflows/workflow-builder-page.tsx` — renders
  `AiSessionUpdateBanner`, wires `onReload`; wires `useWorkflowValidation` +
  `WorkflowValidationDialog` + the topbar Validate button
- `frontend/src/components/features/workflows/hooks/use-workflow-persistence.ts` —
  `baselineUpdatedAt` tracking (see bugs below)
- `frontend/src/components/features/workflows/hooks/use-canvas-node-changes.ts` —
  dirty-flag fix (see bugs below)
- `frontend/src/components/features/workflows/hooks/use-workflow-save.ts` — `requireSteps: false`
- `frontend/src/components/features/workflows/utils/workflow-validation.ts` —
  `requireSteps` option (client-side save-block checks; unrelated to the new
  server-side `WorkflowValidationService` beyond the shared name). Fixed
  2026-09-24: `validateStaticAttributes` had no branch for `type: "reference"`
  at all (mirrors the backend bug fixed in `workflow_service.py` the same day);
  now also names the referencing node(s) in the error via
  `describeReferencingNodes` (scans `inventory_param`/`credential_param`
  config fields).
- `frontend/src/components/features/workflows/types/workflow-canvas.ts` — `validation?`
  field on `WorkflowNodeData`, a view-only annotation (never persisted) merged in
  from the last Validate run, same pattern as `isGroupEntryPoint`
- `frontend/src/components/features/workflows/components/workflow-canvas.tsx` —
  `validationByNodeId` prop, merged into each `workflowNode`'s data before handing
  nodes to React Flow
- `frontend/src/components/features/workflows/components/nodes/workflow-node.tsx` —
  red/yellow error-count badge, only for `data.validation`, no per-step branch
- `frontend/src/components/features/workflows/components/workflow-topbar.tsx` —
  "Validate" button, disabled until the workflow has an id (same rule as Version
  Control)
- `frontend/src/components/features/workflow-steps/get-nautobot-attributes/index.tsx`,
  `attributes-dialog.tsx`, `help-panel.tsx` — "Select Optional Attribute Groups"
  wording throughout (was "Select Attribute Groups"), explaining that core
  Nautobot fields are always fetched and an empty selection is valid; removed a
  stale Help tab claim that an empty selection causes a failure outcome

**Related docs**: `AI_DEFAULTS.md` (defaults/policy), `AI_VOCABULARY.md` (phrase →
step/wiring glossary, added 2026-09-24), `VALIDATION_PLAN.md` (the four-tier
validator design — all four tiers are now built).

## Bugs found and fixed during live testing

These were only found by actually running the feature in a browser — worth reading
before assuming anything works from inspection alone.

1. **Client-side "Workflow has no steps" save block.** `validateCanvasWorkflow`
   blocked saving *any* empty canvas, making it impossible to create a blank shell
   for the AI to build into. Fixed with an opt-out param (`requireSteps`, default
   `true` so Run still correctly refuses an empty workflow) passed as `false` from
   the four Save call sites in `use-workflow-save.ts` only.
2. **Banner baseline never set for a workflow created within the same session.** The
   banner's `baselineUpdatedAt` was only derived from the canvas's one-shot
   rehydration query, which is skipped (keyed on `mountWorkflowId`, frozen `null` at
   mount) for a workflow that didn't exist yet when the page loaded. Fixed by also
   sourcing the baseline from `createWorkflow`/`updateWorkflow` mutation results in
   `use-workflow-persistence.ts`.
3. **"Reload" used `window.location.reload()`.** This app has no per-workflow URL
   route — a hard browser refresh always lands on a blank new workflow, confirmed as
   pre-existing/expected app behavior, not something to fix. So the banner's Reload
   button was wiping the canvas instead of restoring it. Fixed by wiring it to
   `handleLoadWorkflow` (the same in-place fetch-and-apply the Open dialog uses)
   instead.
4. **Banner never cleared after clicking Reload.** `handleLoadWorkflow` (used for
   fix #3) fetches and applies canvas content through its own path, which didn't
   feed into `baselineUpdatedAt` at all — so the canvas updated correctly but the
   banner stayed up forever. Fixed by having `handleLoadWorkflow` also record its
   fetch's `updated_at`, and taking the max across all four paths that can sync
   canvas content (initial fetch, create, save, load) rather than trusting one.
5. **Spurious "unsaved changes" on every reopen of an AI-authored node.**
   `handleNodesChange`'s dirty check only excluded `"select"`-type React Flow
   changes. A node loaded without a pre-baked `measured` size gets auto-measured by
   React Flow on first render, firing a `"dimensions"` change — counted as a real
   edit with zero actual user action. Verified directly against `@xyflow/react`'s
   source: the auto-measure path never sets `resizing`, while an actual user-driven
   resize (label/note/background nodes) always sets `resizing: true`/`false`. Fixed by
   excluding `"dimensions"` changes with `resizing === undefined` in
   `use-canvas-node-changes.ts`, which correctly still tracks real resizes.
6. **R9 architecture boundary violation** (caught by
   `tests/unit/test_production_hardening.py::TestR9StepBoundary`, not live testing):
   `WorkflowValidationService`'s git-repository existence check initially imported
   `workflow_steps.common.git_repository_loader`, which `services/*` may never do.
   Fixed by calling `services.git.repository_service.GitRepositoryService` directly
   (the same service that loader itself delegates to) and replicating its three
   existence checks inline.
7. **`disable` only expired the newest session row** (`workflow_ai_session_repository.py`,
   found by external code review, not live testing). `enable` always inserts a new
   row rather than reusing one, so two overlapping active rows are a real
   possibility (a retried PUT, two users). `expire_active_for_workflow` fetched only
   the single newest active row and expired that one, leaving an older row still
   valid — so `ai_workflow_apply.py`'s own active-session check could still succeed
   after "disable". Fixed to expire every currently-active row for the workflow, not
   just the latest; verified live against Postgres (two overlapping rows both
   correctly expired by one `disable` call) plus a new
   `tests/unit/test_workflow_ai_session_repository.py`.
8. **Tier 2 validation decrypted credential secrets.** `_check_credential_reference`
   called `CredentialManager.ssh()`/`.generic()`/`.shared_secret()`, which decrypt
   the secret as a side effect of resolving it — triggered by
   `POST /workflows/{id}/validate`, gated only on `workflows:read`, not
   `credentials:read`/`credentials:reveal`. Also leaked resolver/vault exception text
   into the finding message. Contradicted `VALIDATION_PLAN.md`'s explicit "existence
   check only" design. Fixed by switching to `CredentialsService.list_credentials`
   (metadata only, no decryption), mirroring
   `services/execution/reference_resolver.py`'s `_CredentialReferenceResolver`
   pattern (private-over-global precedence, type/status checks) generalized from
   "ssh only" to the three credential types a step kind can require. Verified live
   against real credentials (`cisco - noc` correctly resolves, a fake name correctly
   reports `credential_reference_not_found`, no decryption occurs) plus updated
   `test_workflow_validation_service.py`.
9. **Git version restore didn't advance the banner baseline.** `handleRestored`
   (`use-workflow-persistence.ts`) redraws the canvas via
   `WorkflowService.update_workflow` server-side (so `updated_at` genuinely
   advances) but never recorded that into `baselineUpdatedAt` — same root cause as
   bug 4, just a second call site that needed the same fix. While an AI session is
   active, the poll would see the newer server timestamp and the banner would
   falsely claim "the AI updated this workflow" right after a plain restore. Fixed
   by calling `setLoadedUpdatedAt(full.updated_at)` in `handleRestored` too.
10. **A non-owner could grant AI write consent on a public workflow.**
    `WorkflowAiSessionService._assert_workflow_access` copied
    `BackgroundTierService`'s pattern verbatim: deny only when the workflow is
    *private* and the caller isn't the creator. On a *public* workflow, any user
    holding the global `workflows:write` permission — not just the owner — could
    enable an AI session, and `update_workflow_for_ai_session` then skips the normal
    ownership check entirely, trusting that session as authorization. Fixed to
    require strict ownership (`creator_id != user_id`) regardless of visibility —
    granting write access to `ai-assistant` is a stronger action than the
    visibility-gated check that pattern was written for. Verified with a new test
    (`test_assert_access_public_other_user_still_denied`).

## Verified end-to-end (this session, against the real dev DB)

- Both original apply-script gates (`is_active=False`, no active session) refuse
  correctly with clear error messages. The third gate added 2026-09-24
  (reference-drift refusal) is verified via `scripts/ai_defaults.py` run live
  against the dev DB and via `test_workflow_validation_service.py`'s existing Tier 2
  coverage — see the 2026-09-24 update above for exactly what was and wasn't
  exercised live.
- A successful apply is attributed to `ai-assistant` in `workflow_changes`, cleanly
  separate from the human's own edits (verified: workflow 23's history alternates
  `admin`/`ai-assistant` rows correctly across multiple real saves from both sides).
- `WorkflowValidationService` Tiers 1–2 ran against all 7 real gallery workflows:
  2 pass clean, 5 correctly flag real, previously-invisible gaps. **Correction
  (2026-09-23, later session):** this bullet originally cited `parse-cisco-config`'s
  `output_key` finding here as a confirmed genuine gap, "not a checker bug" — that
  was wrong, it was in fact the exact false positive fixed in the "real live usage"
  update above. **Re-verified against the real gallery + real registry.yaml after
  that fix landed**: all 7 now pass Tier 1 cleanly (zero findings) — the false
  positive wasn't isolated to this one reported case, it affected other gallery
  workflows' Tier 1 results too. The only findings left on any of the 7 are Tier 2
  `credential_reference_not_found` (5 of 7 reference a credential name — "cisco -
  noc", "noc", "shared-secret" — that doesn't exist under that name in this dev DB;
  a correct finding for this environment, not a bug in either tier).
- Full loop, three sequential AI-authored steps added to workflow 23
  (`get-nautobot-devices` → `get-nautobot-attributes` → `get-device-configs`, later
  reset and retried clean), with the live banner→reload→clear cycle confirmed
  working on the final attempt after bugs 2–5 above were fixed.

## Status update (2026-09-26) — everything below is committed and merged

Everything this doc describes has landed on `main` (branch `feature/ai-assistent`
merged via `3cf11ac`; the AI-can-write-notes follow-up, `29351b7`, and later fixes
landed directly on `main` after the merge). The rest of this section is kept as a
historical record of what "Open items" looked like while the feature was still on
its branch — the "not built this session"/"uncommitted" framing below predates the
merge and should be read as superseded on that point specifically. What follows is
what's genuinely still open, now that everything is on `main`:

- **Automated regression tests for bugs 2–5** (the live-testing bugs in
  "Bugs found and fixed during live testing" above, in
  `use-canvas-node-changes.ts`/`use-workflow-persistence.ts`) — still not codified
  as frontend tests. Still open.
- **Pre-run validation gate frontend polish** — the backend gate itself is built and
  merged, but the Run button still isn't disabled/confirmed pre-flight; a blocked
  run only surfaces via the existing generic error toast. `scheduled_trigger.py`'s
  check still has no dedicated unit test (pre-existing, unrelated lack of coverage
  for that file, not a new gap). Still open.
- **Deliberate live-browser exercise of Tier 3/Tier 4 findings** — both tiers run
  automatically as part of every `validate()` call (there's no way to invoke only a
  subset), so they've executed without incident against all 7 real gallery
  workflows, the real end-to-end 6-step "get backups" workflow (which uses fan-out),
  and every live Validate-button click since — but no one has deliberately
  misconfigured a workflow specifically to confirm a Tier 3 or Tier 4 finding
  surfaces correctly in the browser UI (as opposed to Tier 1/2, which have a
  confirmed live catch — see the "real live usage" update above). Worth doing once,
  low priority since the unit test coverage for both tiers is solid.
- **`AI_DEFAULTS.md` drift-refusal gate, live end-to-end** — the refusal logic
  itself is built and covered by `scripts/ai_defaults.py` plus Tier 2 unit tests,
  but a real `ai_workflow_apply.py` invocation that actually trips the refusal
  (a patch referencing a since-renamed credential/repo, run against a live AI
  session) hasn't been done. Low priority for the same reason as above.
- **Broader template-mechanism phrasing** — only one worked example exists
  (`at-collab-test`, template id 7; see `AI_VOCABULARY.md`'s "Confirmed phrase →
  template mappings"). Naming attached credentials, Nautobot-attribute pre-run
  commands, or `batfish_config` in a request is unconfirmed — add entries as they
  come up, same discipline as the rest of `AI_VOCABULARY.md`.
- **Nothing config-mutating has been tried yet.** Every live test so far has been
  either read-only (Nautobot lookups) or a non-destructive write (git-backed
  backups). The change-request safety routing in step 9 of "The loop" is designed
  but still unexercised — no config-deploying step has been run through the AI loop.
- **New validation tier: fan-out + unguarded shared-sink step.** Not built —
  discussed 2026-09-24, deliberately deferred. `AI_VOCABULARY.md`'s "fan-out
  requires re-checking downstream wiring" rule (see the update above) is
  currently enforced only by *me* remembering to apply it when authoring a
  patch — nothing catches it if a human (or a future, less careful AI patch)
  wires it wrong by hand. There's already direct precedent for exactly this
  class of check: `WorkflowService._validate_stop_here_not_in_fan_out`
  rejects a `stop-here` node positioned inside a fan-out branch at save time.
  The new check would be the same shape: walk the graph from a
  `fan_out.enabled: true` inventory step; if a node of kind `store-artifact`
  (with `destination: "git"`), `git-clone`, `git-pull`, `git-push`, or
  `open-change-request` is reachable **before** the nearest `fan-in` node (or
  no `fan-in` exists on that path at all), flag it — real, structural, not
  advisory (this produces N commits instead of one, not a crash, so it's easy
  to ship unnoticed). Open design questions to resolve when this gets picked
  up: (1) enforce at save time like `_validate_stop_here_not_in_fan_out`
  (`WorkflowService`), as a new `WorkflowValidationService` tier/finding, or
  both; (2) whether `store-artifact` with `destination: "filesystem"` needs
  any check too (currently safe only *if* `filename_template` is
  device-unique — see `doc/WORKFLOW-STEPS.md`'s concurrency table — a
  fixed/colliding template there is a real but different bug); (3) reuse
  Tier 3's existing fan-out-aware graph walk
  (`WorkflowValidationService._tier3_capability_flow`) rather than writing a
  second one.
