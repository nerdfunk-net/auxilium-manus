# Open TODOs: AI assistant and Ask the Net

Deferred and unverified items of the in-app AI assistant and Ask the Net (`doc/ai_integration/AI_ASSISTANT.md`,
`doc/AI_TOOL_CHAIN.md`, `doc/ai_toolchain/`). Same rules as `doc/OPEN_TODOS.md`: each entry says what the end state is and what blocks it.
Other open items: `doc/OPEN_TODOS.md` (platform, infrastructure, frontend) and `doc/OPEN_WORKFLOW_STEPS.md` (workflow steps).

---

## Generic dataset query (Ask the Net, `doc/ai_toolchain/GENERIC_QUERY.md` §66)

- **Live check, failed backup run** (§66.25). Confirmed by the maintainer (2026-12-27), then changed by review
  fixes and not tried again: "List the dates of the last backups" as a user with `device_data:read` and the
  content switch must still name a failed last run first. With many runs, check whether the "cannot be told"
  note (full 20-run window) appears more often than is useful.
- **Live check, `ip_addresses` by prefix** (§66.24). The maintainer confirmed both IPAM datasets working
  (2026-12-27). Not recorded: a prefix with child prefixes (their addresses must be in the answer).
- **Live checks, device attributes** (§66.21, §66.23): the GraphQL shapes of `position`, `face` and `tags`; a tag
  question after the change to whole-entry matching. With a real model: that it names every value of a custom
  field key that is on several objects (§66.22 is a prompt rule).
- **Live checks, `runs`** (§66.19). The maintainer confirmed it works (2026-12-26); which questions were covered was
  not recorded. Not reported: a fan-out run, and the read time with 20 runs of large outputs. If reading is slow,
  strip the outputs in SQL (PostgreSQL JSON functions).
- **Live checks, phase 2.** Phase 2 was confirmed working by the maintainer; which of these were covered was not
  recorded: custom field REST shapes (type, choices, paging), `_custom_field_data` values, the glossary word
  `not-lab`, a location with child locations.
- **Models.** Only Anthropic can be tested at present; the other providers are tested later. A check with the
  smallest supported model is not recorded.
- **Live check, config search over devices** (§66.20). The maintainer confirmed "which devices do not have the
  user noc" (2026-12-27). Not reported: a location filter, a glossary word, a device without a backup (must be
  `unknown`).
- **Case-insensitive checkouts, older readers.** The search over devices decides sharing by the file itself
  (§66.20). `get_config_backup` / `get_config_section` and the dataset `config_backups` still go by the path: on
  such a volume, a device `R1` without a backup of its own would get the file of `r1`.
- **Limits.** No OR between filters and no joins between datasets; `datetime` comparisons do not exist (dates
  only); `group_by location` does not roll child locations up; no glossary entry kind for field synonyms
  ("Netz" -> `net`).
- **Deferred.** A log of unanswered questions (needs a decision on retention and visibility); reports from
  datasets (§66.10: needs a `ReportSource` adapter and permission rules for stored snapshots).

## Contact / team filter (inventory, inventory assistant, Ask the Net)

- **Live checks.** Not clicked through in a browser (builder, glossary editor dropdown, help pages) and not tried
  with a real model. The lookup for more than 5000 contacts or teams is unit-tested only.
- **Nautobot MCP server.** Its `list_devices` has no `contact` / `team` filter.

## Neighbour discovery (Ask the Net, L2 / L3)

- **Live checks.** Built and unit-tested only (`doc/AI_TOOL_CHAIN.md` §45). Nothing ran against a device, a Batfish
  coordinator or a live Nautobot: sample output and column names per platform (only IOS and the NX-OS routing table were
  run, on hand-written output), the per-VRF command forms, Batfish `edges` (row shape, `edgeType`), Nautobot paging, and the
  model following the playbook `neighbors-of-a-device`.
- **VRF coverage (possible improvement).** A non-default VRF works for the routing table (IOS, NX-OS, XR, EOS), OSPF
  (NX-OS, XR) and BGP (NX-OS, EOS) only. Missing: IOS OSPF/BGP/EIGRP/IS-IS, XR BGP, EOS OSPF, Junos. Candidates are further
  per-VRF command forms with a template, or the Genie fallback. Also not built: `vrf=all`, checking the VRF name against the
  discovered names, a parsed VRF list, VRFs from the model or Nautobot, `get_modelled_neighbors` per VRF
  (`doc/AI_TOOL_CHAIN.md` §45 "VRF support").
- **Other platforms.** Comware, ASA and anything not in the catalogue are refused; the Junos RIB has no template.
- **Matching by address.** Built 2026-12-02 (`doc/AI_TOOL_CHAIN.md` §55 "Device identity"): a neighbour no name matches is looked up by
  the management address CDP / LLDP reported. Open: a run against a real Nautobot, and the same for `get_modelled_neighbors`.
- **Reconciliation with the model.** The Batfish model is a separate tool, not a source in the comparison; `single_source`
  is not worked out.

---

## Feature learn (Ask the Net OSPF / BGP, `doc/AI_TOOL_CHAIN.md` §49)

Built 2026-11-08. Checked live on the lab pair (two IOS routers, iBGP, AS 65000): the learn card, Genie parsing, the merged
neighbour table (`get_bgp_learn_result`) and `compare_bgp_learns` with and without `detail`. Not yet checked:

- **Neighbour detail on a router.** `propose_bgp_neighbor_detail`: whether `| include Total number of prefixes` works on
  `advertised-routes` / `received-routes` on a real IOS-XE (the total is read locally by `genie_parser.filtered_total`), and whether
  Genie parses the global `policy` output.
- **VRFs.** The three VRF learn commands and the VRF form of the neighbour detail were taken from the Genie IOS-XE parser
  registrations, not from a run (the lab has no VRF BGP). The VRF `policy` form has no Genie parser, so it stays raw.
- **The command list against `pyats learn bgp -v`.** The BGP list was read from the Genie source, not from a run.
- **A real model run** of both learn playbooks (a person has driven the tools, not a model on its own).
- **Size.** A router with many neighbours or address families (output size, the 600 s run cap).
- **Later:** other platforms (NX-OS, IOS-XR, EOS, Junos) and other features (`interface`, `routing`, `vrf`, `platform`, `arp`,
  `lldp`): each needs one `pyats learn <feature> -v` run first; do not copy IOS commands to another OS.
- **Known test failures outside this work:** ~~`test_check_flag_parsing_guard`~~ passes (checked 2026-12-05; `scripts/check_flag_parsing.py`
  is green). Three `pyats-shim/tests/test_parse.py` tests whose sample `show version` text lacks keys the installed Genie requires:
  not re-checked (Genie is not installed in the project venv, the tests skip there).

---

## AI assistant: keep the session while the user works — IMPLEMENTED

**Added:** 2026-10-10 · **Implemented:** 2026-10-10 (tested by the product owner)

- **Done:** the panel (open state, messages, draft) now survives navigation in an in-memory store keyed
  by surface and subject, and a conversation can be saved on the server with an explicit Save and
  resumed later (`ai_conversations`, list / resume / delete, 90-day retention). Design and limits:
  `doc/ai_integration/AI_ASSISTANT.md` §18; overview: `doc/ARCHITECTURAL_OVERVIEW.md` → "Sessions and
  saved conversations".
- **Remaining, deliberately not done:** an *unsaved* chat is lost on a full page reload (no browser
  storage for data that may contain device or run output). Only worth revisiting if it hurts: an opt-in
  autosave as a draft conversation, or a "Save before reload" prompt, rather than `sessionStorage`.
- **Not yet verified:** the retention purge on a real Hatchet worker.

---

## AI assistant: Nautobot GraphQL queries — DONE as structured tools (checked 2026-12-05)

Decided and built the "alternative to raw GraphQL" of the old entry: Ask the Net answers open questions ("which devices are in
City A?") through structured read tools on the shared library `libs/nautobot_read` (`services/ai_assistant/tools/nautobot_tools.py`,
`doc/ai_toolchain/nautobot.md` §31, §44, §46), each gated by the user's data switches, bounded, rate limited per user
(`ai-nautobot-read`) and read-only; there is no raw GraphQL tool and none is planned. Live checks of those tools are in the
index at the end of this file.

---

## AI assistant: glossary for inventory acronyms — IMPLEMENTED

**Added:** 2026-10-28 · **Implemented:** 2026-10-27 (committed on `main`, checked 2026-12-05)

- **Done:** admin-managed table `ai_glossary_terms` (term, aliases, structured filter, admin-only
  note), `GET/POST/PUT/DELETE /ai/glossary` (admin only), the `get_glossary` tool gated by
  `share_inventory_data`, and an administrator card in Settings -> AI Assistant with an "Open
  glossary" dialog. Design and limits: `doc/ai_integration/AI_ASSISTANT.md` "Inventory glossary".
- **Not verified:** the glossary with other terms and models, a glossary of hundreds of entries, and the save-time check against a
  real Nautobot with a value-list field (the 2026-12-17 check used `all_devices` and a location).
- **Checked live (2026-12-17):** a term `not-lab` (`all_devices` AND NOT `location equals CityB`, built in the editor with the
  new All Devices field) was found by `get_glossary` in the **inventory assistant** ("list devices that are not-lab") and gave
  the right devices. The editor now offers All Devices (`doc/OPEN_TODOS.md`, inventory entry).
- **Open question: the glossary is not offered on Ask the Net (general surface).** `get_glossary` for inventory terms exists on the
  inventory surface only, so "list devices that are not-lab" in Ask the Net is answered from guesswork (it read "lab" as a tag or
  a name). Decide whether Ask the Net should read the glossary too. It would need the tool on the general surface (a row in
  `general_capabilities.py`, the inventory switch as gate), a prompt line, and a way to apply a filter there (Ask the Net has
  no filter proposal, only the read tools). Until then an administrator's term works on the Inventory page only.
- **Deliberately not built:** per-user glossaries, free-text definitions, import / export of the
  table, groups nested deeper than one level.
- **Workflow step aliases (built 2026-10-28, committed on `main`):** same table with `kind = workflow_step`,
  phrase -> one registry step id, `get_glossary` on the workflow surface. Not verified with a real
  model or in a browser. **Deferred:** config presets in an alias, report and template kinds
  (`describe_dataset` / variable paths are the validators), "save as alias" proposals after a user
  correction, `list_steps(search=)` also returning alias hits. Drop the old glossary tables once
  (see AI_ASSISTANT.md, "Upgrade note").

---

## AI assistant: structured failure records — follow-ups

**Added:** 2026-10-11 · **Area:** `backend/models/failure.py`, `doc/ai_integration/AI_ASSISTANT.md` §19

The record (`FailureInfo`) is built for Netmiko, Catalyst Center, ISE, templates, git and Nautobot and
is covered by unit tests only. Open items:

- **Verify against real sources** (product owner, pending). Per source: a wrong credential, an
  unreachable host, and one source-specific failure, each with "Run and device content" off, asking the
  assistant what went wrong. Suggested cases: Netmiko (timeout, auth), Catalyst Center (self-signed
  certificate, wrong password), ISE (401 / 403), git (wrong token, non-fast-forward push), a template
  with an undefined variable, a Nautobot job that fails. Also check that:
  - the new `workflow_step_results.failure` column appears after the backend restarts,
  - a **fan-out** run carries the step-level record through `__step_errors__` to the aggregated step,
  - the classifier picks the right kind for the real error texts (git and Netmiko classify by
    inspecting text; add a case to the tests whenever a real failure comes out as `unknown`).
- **Show the record in the runs page.** The step result API already returns `failure` and `DeviceError`
  has it (`frontend/src/lib/workflow-context-types.ts`); the step result viewer
  (`step-result-viewer/device-error-list.tsx`) still shows only the message. Show kind, attempts and the
  hint next to it, and use it for filtering ("show all timeouts").
- **Live run events carry no record.** `workflow_run_events` keeps its `kind` (`connect_failed`,
  `auth_failed`, ...) and a text message. Decide whether events need a structured field or whether the
  step-level record is enough.
- **Not covered yet** (partly stale: `get-pyats-running-config`, `send-mail` and `store-artifact` record `failure=` now; the
  ratchets `test_device_error_failure_ratchet.py` and `test_failure_record_wrapper_ratchet.py` list what is left): the pyATS steps (`get-pyats-*`, `compare-pyats-snapshot`, `add-pyats-testbed`),
  Batfish steps, `store-artifact`, `send-mail`, `notify*`, `secret-*` / Secret Manager and any other
  step that fails with a bare `RuntimeError(message)`. They still record text only; the fix is the same
  as for the others (classifier next to the client, `.failure` on its exception, or `from exc` in the
  cause chain).
- **Catalyst Center raise sites without a `code`** (for example the site-membership checks in
  `site_service.py`) classify as `unknown`. Set a `code` there.
- **Nautobot GraphQL `errors` bodies (narrowed).** Strict queries (`graphql_query(strict=True)`, used by
  the workflow-step lookups and the live/bulk query services) now raise `NautobotAPIError(code="graphql_error")`,
  classified `invalid_response`. The older resolvers in `resolvers/base_resolver.py` and
  `network_resolver.py` still log and return nothing; move them to strict queries when their callers
  can tell "not found" from "failed".
- **Run history per device** (`get_device_history`: the last N runs of this workflow for this device,
  status and failure kind only) was deferred in the design discussion. It would let the assistant say
  whether a failure is new or recurring.
- **Revisit the strict host / port rule** after testing. The record deliberately has no host or port
  (device addresses stay class B). If the assistant needs them to be useful, add them behind the
  inventory opt-in rather than to the always-visible record.

- **One-time purge of plaintext run inputs (S3-03).** Runs created before the `secret` run-input
  type may hold a former `string` input (for example a TACACS key) in `workflow_runs.run_inputs`.
  Operators should clear them once (`UPDATE workflow_runs SET run_inputs = NULL` or delete the old
  runs) and change the declaration of such inputs to type `secret`.

- **Isolate the remaining Jinja/regex steps (S4-07): done 2026-11-26.** Every workflow step now runs author Jinja and
  author regexes in a killable child: `render-jinja-template`, `update-config-context`, `batfish-validate-facts`
  (`core/jinja_worker.py`) and `update-content` (`core/regex_worker.py` op `replace_many`), 10 s / 8 MiB / 16 MiB, see
  `doc/WORKFLOW-STEPS.md` "Author templates and replace rules". The follow-ups are done too (2026-11-26):
  the dead `TemplatesService.render` is deleted, `core/textfsm_isolated.py` and
  `services/ai_assistant/render_isolated.py` spawn through `core/isolated_process.py` like the rest, and `route-on-content`
  records a stopped pattern as `resource_limit`.

- **Container hardening trial (S6-09).** The compose files drop all capabilities but the few
  `start.sh`/supervisord need and set `no-new-privileges`, PID and memory limits, but `read_only: true`
  (with `tmpfs` for `/tmp`, `/run/supervisor`, `/var/log/supervisor`) is not enabled: it needs a trial of
  the real image (start, log in, run a workflow, upload a certificate, restart) to find every writable
  path. The runtime image still derives from the build stage; a slim runtime stage and
  `pip install --require-hashes` are open. The shipped proxy build ARGs remain in the `base` stage.
- **Image tags (S6-11).** `mattermost`, `litellm-proxy` and `batfish` require an explicit
  `*_IMAGE_TAG`; choose and review the tags, add digests for the images that hold secrets (OpenBao,
  LiteLLM, Postgres, Redis), and add the `docker` and `pip` (pyats-shim) ecosystems to Dependabot.
- **Deferred from the security review.** Single-use refresh tokens (`jti` denylist); `path_prefix` per
  Secret Manager connection; `/health/ready` for monitoring now that port 8000 is unpublished; `docker/infisical/`,
  `Dockerfile.basic`, `Dockerfile.worker` and the helper scripts are dead code candidates (the worker
  image lacks `git`).

---

## Reports from Ask the Net (`nautobot` report source, `propose_report`, CSV)

**The handoff file with the full list of not-built items and the live-check recipe is not part of the repository.**

**Added:** 2026-11-13 · **Area:** `backend/services/reports/sources/`, `backend/services/ai_assistant/tools/report_general_tools.py`,
`report_gating.py`, `report_run_*`, `frontend/.../ai-assistant/components/report-run-proposal-card.tsx`, `doc/AI_TOOL_CHAIN.md` §53, `doc/REPORTS.md`

- **Checked live (lab Nautobot 3.2.7, isolated browser stack with a scripted stand-in for the model):** six report sections, snapshot, PDF, CSV (single file and
  zip), a report in an organisation layout, the 403 without `sources.nautobot:read`, the Reports-page assistant following the source picker.
  The maintainer confirmed report writing with a real model in their own system.
- **Large Nautobot (maintainer tests on production).** More than 5000 rows of one table is an error, not a cut list. A software version used by very many
  devices may show a `device_count` that is a lower bound: the nested `devices { id }` list is not paged.
- **Nautobot older than 2.2.** The software fields (`software_version`, `software_versions`) do not exist there, so the whole Nautobot report source fails, not only
  those columns. A fallback that drops the software selection is small; do it if a target Nautobot is that old.
- **Filters are read first, filtered after.** Only `eq` / `in` on a device name and on a software version are sent to Nautobot (`_server_filters`). Location, tag,
  role, status and the software version of a device are applied after the read, so they do not avoid the 5000-row limit. Each needs a Nautobot filter of the same
  meaning, checked live.
- **Not built.** ~~Datasets for interfaces, IP addresses~~ (built: `nautobot_source.py` has `interfaces`, `ip_addresses` and `prefixes`, checked 2026-12-05) and a `locations` dataset (none found); an XLSX download; saved reports as a target of the assistant (`propose_report` only drafts a
  new one-off report); scheduled reports; a report from several Nautobot instances.
- **Ad-hoc snapshot cap per username.** `MAX_ADHOC_SNAPSHOTS_PER_USER` counts by `generated_by` (a username), so a renamed user starts again at zero.
  The snapshot has no user id; add one only if renames matter.
- **The confirm token is not single-use** (decided: generating a report only reads and stores a snapshot; bounded by the rate limit and the cap).

---

## `anthropic` SDK 2.x — DONE (verified live)

**Added:** 2026-11-14 · **Area:** `backend/requirements.txt`, `backend/services/ai_assistant/providers/anthropic_provider.py`

- **Done:** bumped `anthropic` 1.17.0 → 2.1.0 (Dependabot PR #42). The adapter and chat-service unit tests (17) and pyright pass against 2.1.0; the adapter
  uses none of the changed types (`MessageParam` is now a union alias, `Message.to_param()` returns `AssistantMessageParam`).
- **Verified live (2026-11-14, maintainer):** Ask the Net still works against `api.anthropic.com` with 2.1.0, although the SDK now sends the API key as
  `Authorization: Bearer …` (1.17.0 sent `X-Api-Key`).
- **Only if a gateway is ever added:** a LiteLLM-style gateway (`ANTHROPIC_BASE_URL`) or a TLS-intercepting proxy that reads `X-Api-Key` must be tested again.

---

## Ask the Net: hostname, network and interface-spelling lookups — production check

**Added:** 2026-11-16 · **Area:** `repositories/client_data_query_repository.py`, `services/ai_assistant/knowledge/playbooks/where-is-this-{host,network}.md`,
`services/network/interface_names.py`, `tools/nautobot_tools.py` (`list_interfaces`), `tools/config_backup_tools.py` (`get_config_section`), `tools/batfish_tools.py`
· `doc/AI_TOOL_CHAIN.md` §48 and the paragraphs before §49

Built and unit-tested on 2026-11-16, checked live in the lab only for the hostname fix (the seeded client was found). The rest was **not** run against a real
Nautobot, Batfish or model. The maintainer checks it on the production system and reports what has to change.

- **Hostname (`find_client`).** A name without a dot also matches the first label of the stored FQDN (`pc1` finds `pc1.example.net`, not `pc10.example.net`).
  Check with a real client name. If the stored name has another spelling than `<name>.<domain>`, the fix does not help: look at `client_hostnames` for that client.
  The lab example rows come from `scripts/seed_example_client.py` (`--remove` deletes them).
- **Playbook `where-is-this-network`.** Check that the local model reads it first (`Reading a playbook`), asks all four sources and builds the table. Seen in the lab:
  all four sources were asked, the ACI call failed (no ACI source there, expected). Not seen: the search text (`192.168.178.`), the backup age in the answer.
  Known limits: a prefix that is not on an octet boundary (/25-/31) returns the hits of the whole /24 and the model has to filter them; no text-search rule for IPv6.
  The config-backup tools are offered with the content switch and `git.files:read` (no Batfish since 2026-12-01); without them the playbook says "config backups: not available".
- **Order of the host playbook.** The playbook says client data first; in the lab the model asked Nautobot and Batfish first and client data last. The answer was still right.
  Not investigated: which playbook was selected and why the order differed. Strengthen the `when:` line or the prompt only if it causes a wrong answer.
- **Interface spellings (`Po51` = `Port-channel51` = `Port-Channel51` = "port-channel 51").** A whole name (`Po51`, `Gi1/0/1`) now lists only the same port under any
  spelling in `list_interfaces` and `get_config_section(starts_with='interface ...')`; a part of a name (`Gi1/0/`) stays a text match with an honest note.
  **Behaviour change:** `list_interfaces(name_contains='Gi1/0/1')` used to return `Gi1/0/1x` as well; use `Gi1/0/` for that. A whole-name lookup can make up to three
  Nautobot requests (one before). Check on production: a port channel asked as `Po51` and as `port-channel 51`, a port that is not documented (must give an empty
  list, never a longer name), and an IOS `Et1/5` port from the client data.
- **Batfish `interface` argument: not retried, decision open** (checked 2026-12-05: no `same_interface` use in the Batfish tools). `get_interface_properties(nodes, interface)` passes the string unchanged to `interfaceProperties`
  (`interfaces=`). The query helper itself says that parameter was never exercised against a live coordinator. Unknown: whether Batfish matches case-insensitively or
  as a regex, which name it gives a Cisco port channel (`Port-Channel51`?) and whether a miss is an empty table or the "does not exist" error (which
  `batfish_reader.py` turns into a sentence that sends the model towards "not configured"). **Check:** ask for one port channel in three spellings (`Po51`,
  `Port-channel51`, `Port-Channel51`) and note rows, empty or error. If only one works, implement the fix that needs no Batfish rules: with `nodes` set and a whole
  interface name, query the node without `interfaces=`, keep the rows whose `Interface` is `same_interface(...)` (as for Nautobot), compute the summary from all
  rows. Without `nodes` keep today's behaviour (a network-wide interface list is too large to filter client-side).
- **Other gaps.** `search_config_backups` is a free-text search: the model has to search `Port-channel51` itself (the prompt says so). `name_contains` is still a
  substring match (`Port-channel51` also matches `Port-channel510` in the partial-name path).

---

## Ask the Net: interface utilization (§56)

Built 2026-11-17, unit-tested only. Open: a live run on the lab device (IOS first, then NX-OS and IOS-XR: BW string, NX-OS rate unit); a real model following the playbook
`interface-utilization-of-a-device`; uplink vs downlink direction (Nautobot role of the neighbour); Port-channel members; LLDP fallback card checked on a platform without CDP.

---

## Ask the Net: Catalyst Center SD-Access, health, border handoffs and transits (§57-§60)

Built 2026-11-18, unit-tested; the DevNet sandbox (3.723) was checked read-only (site-health, device-detail, `sda` paths and paging, layer 3 virtual networks). It has **no
fabric**, so the operator checks on a production controller: `fabricSites` (`siteId`), `fabricDevices` (`networkDeviceId`, `deviceRoles`) and the assumption that `networkDeviceId`
equals the site-membership `instanceUuid` (else every overlay device is also listed as underlay); `layer2VirtualNetworks` rows; the handoff rows (`ipTransits`, `sdaTransits`,
`layer2Handoffs`) and `transitNetworks` settings; the `deployed` flag of a virtual network. Also open: a real model asking each question (overlay/underlay, sites, "devices in the DNAC",
health, handoffs, transits); floors and `/dna/data/api/v1/siteHealthSummaries` (not read); IP pools per virtual network; border settings (`borderDeviceSettings`). One unexplained one-off failure of
`test_catalyst_center_router.py` was seen once in a subset run (passed on every re-run; passed again on 2026-12-05, and in the full suite).

---

## Ask the Net: compare a file with Nautobot (§61)

Built 2026-11-19, unit-tested (backend, library, frontend). **Confirmed live by the product owner the same day:** a real model, a real Gitea repository and Nautobot gave the correct lists in both directions for `serial` / `match` (no details recorded). Open: the CSV download and "Try again" in a browser; fields other than `serial` and the `contains` mode on real data; a real Gitea repository of category "CSV files" (`csv_imports`, set in Settings -> Git Repositories; the dialog option is unit-tested, not browser-checked) with a real file (delimiter, header names, size); the 5000-device cap against the real Nautobot (raise `max_items` for this tool if it bites); `software_version` and the pushed-down device filters on the real Nautobot; how stacks and devices with several serials look (one serial per device in Nautobot, a stack's members are separate devices); the MCP server tests (`mcp/nautobot`, own virtualenv) after the `list_devices` filter refactor in `libs/nautobot_read`. Decided against for now: letting the model read values (needs the data switches and a second tool), other sources than Nautobot, XLSX files.

---

## Ask the Net: port panel (§67)

Built 2026-12-27, unit-tested only (XR, EOS and Junos against short samples run through the ntc templates).
- **Live check.** "Show me the ports of LAB.local.zz" with a real device, real model and browser: the card, the click
  details, dark and light mode, the drawing's size in the narrow panel.
- **Templates.** Only `C9300-24T` and `C9300-48T` exist; the 48T geometry is not checked against the hardware. Every
  other model is drawn as a generic switch.
- **Junos.** The ntc `show interfaces` template fails on an "Administratively down" port (from the code review of
  2026-12-27, not re-tested): such a device gets a parse error. A custom TextFSM template would fix it.
- **Not built.** Live updates (each reading is a new confirmed run). Reading a panel is not written to the audit log
  (the parsed-rows download is not either).

---

## Ask the Net tool-chain: leftovers of the refactoring (2026-12-05)

What the refactoring of `backend/services/ai_assistant/` left open. Every item below **needs a decision** (it changes what the
model sees, what a user may do, or an audit line); none is a pure move. Done on 2026-12-05 and no longer listed: the confirm routes
check the user's assistant switch, a stored result remembers and re-checks the permissions it was produced under, device
references need the inventory switch (and an IPv4 reference the addresses switch), the five reads without an audit id record one,
the SSE stream was checked through the production Next server with gzip (`docker/DOCKER.md`).

**Behaviour or access decisions**
- **A declared data class on every tool.** Today each tool checks its switch by hand; a `gates=` on `Tool` would let one guard
  prove that every tool is gated and that a tool's declared class matches its code. Decide the form, then write the two guards.
- **Per-user rate buckets** for the device resolver (a name-resolution loop is not metered) and for the callers of the Genie parser
  that are not the replay (`get_bgp_learn_result`, `compare_bgp_learns`, the neighbour tools, the device-command confirmation).
- **`propose_report` has no bound of its own** beyond the report model (20 texts of 5 000 characters, unbounded filter strings).

**Text the model sees (each needs a real-model look)**
- **One marker encoding.** The "not shared" answer is indented (`indent=1`) for the Nautobot, Catalyst Center, ACI, inventory, DNS and
  device-name tools and compact for the Batfish query tools, config backups, client data and `get_neighbor_sources`;
  `tests/unit/test_ai_gate_markers.py` pins which tool uses which. Unifying is a model-facing change.
- the one-comma difference between the two `_NO_ACCESS`
  report sentences; the "and the raw handle" sentence in `device_tools.py` (kept on purpose).
- **The fourth projection copy** `data_sharing.filter_nautobot_attributes` (`get_device_attributes`, `get_step_result(include=['attributes'])`)
  still reports setting labels and `"never"` where the other three use `{"not_shared": "<class>"}`.

**Operations**
- The SSE check above was made on the Next server only; behind a production ingress it is still unverified.
- `run-command` with `parser: genie` and one request per step: see the "IMPORTANT" section at the top of this file.

**Not reproduced.** A device run that outlives its budget keeps its SSH session in a worker thread; the session is closed when
that thread ends (the pool's disposable path disconnects in a `finally`), pinned by `tests/unit/test_ai_device_exec_timeout.py`.
The thread itself runs on until Netmiko's own read timeout: bounded, not killed.

---

## Ask the Net: open and unverified items, by section (index)

The tool-chain notes in `doc/ai_toolchain/*.md` keep their "open" and "not verified" remarks inside the section they
belong to, with the reasoning around them. This is the index of those remarks: one line each, so nothing has to be found by
reading nine files. Where a remark is done, the section is the place to update; this list is then updated with it.
Almost every item is a **live check** (a real device, controller, Nautobot or model run) that only the maintainer can do.

**Every section: a run with a real model.** Most sections list "a real model following the playbook / answering the
question" as not done (§29, §40, §42, §45, §47, §48, §50, §52, §54, §56, §57, §58 and the Nautobot and Batfish sections).
Record the result in the section, as §42 and §47 do.

| Section (file) | Open or not verified |
|---|---|
| §24 neighbours (`device-commands.md`) | per-VRF command forms are from general knowledge, not run on a device |
| §29 device commands (`device-commands.md`) | LAB's `primary_ip4` / network driver values; whether `show startup-config` survives the redaction cap on a very large config |
| §30 config from git (`config-and-files.md`) | the optional "test with device" admin endpoint; `{nautobot.custom_fields.<name>}` does not work (no attribute groups requested) |
| §31 Nautobot tools (`nautobot.md`) | `virtual_chassis` root with `name__ic` / `id`; REST filters equal GraphQL filters (compare counts per root); whether `available-ips` lists network and broadcast address; several Nautobot sources (no `source` argument); a live run against the dev Nautobot |
| §32-§37 Batfish (`batfish.md`) | parse-diagnostic and `ipOwners` columns from the question definitions, not a real answer; `name__ie` / `name__isw` filters; `nodeProperties` calls; `Active` / `Admin_Up` / `Switchport_Mode` columns; stable interface ordering across pages; devices with hundreds of interfaces; the speed gain of §37 (compare timing logs) |
| §40 run explanations (`runs-and-workflows.md`) | no real model has answered a run question; the panel was not checked in a browser |
| §41 config search (`config-and-files.md`) | no live check against the lab repository; only the current tree is searched (no history) |
| §42 Catalyst Center (`controllers.md`) | DevNet sandbox: hostname spelling, `serialNumber` / `managementIpAddress` filters |
| §43 parsing (`device-commands.md`) | TextFSM on a real `show version`, Genie through a real shim; `ntc_templates` entries for `cisco_xe` and `hp_comware` |
| §44 cabling (`nautobot.md`) | `has_cable` live; cabling through a patch panel; whether the prompt should steer towards `cabled_only` |
| §45 neighbour discovery (`device-commands.md`) | the per-VRF forms (see §24) and the review items listed under "Open (not verified)" there |
| §46 interface by MAC (`nautobot.md`) | a real model picks `list_interfaces_by_mac`; the MCP tool was tested against a fake client only |
| §47 ACI (`controllers.md`) | a single-subnet Nautobot check; fabric-wide faults |
| §48 client data (`client-data-and-dns.md`) | larger real networks; `likely_location` with port-channels, VPC, wireless, hypervisors; the playbooks `where-is-this-host` and `where-is-this-network` with a real model |
| §49 feature learn (`device-commands.md`) | the shim's stored `ops.to_dict()` containing `_exclude` (the test is skipped without genie); the rest is in the BGP section above |
| §50 DNS (`client-data-and-dns.md`) | a per-user rate bucket; a DNS-vs-Nautobot playbook; a check against the lab DNS |
| §51 ping / traceroute (`device-commands.md`) | lab check of each family's syntax (IOS `ttl`, EOS / XR); IPv6; a playbook; a rate bucket beyond the two open runs |
| §52 walk the network (`device-commands.md`) | a released walk workflow end to end; how large a record the model copes with; the 20-devices-per-outcome limit |
| §53 reports (`runs-and-workflows.md`; also "Reports from Ask the Net" above) | Nautobot older than 2.2; more than 5000 devices; a software version used by very many devices (`device_count` a lower bound) |
| §54 interface errors (`device-commands.md`) | TextFSM column names on NX-OS, EOS, XR; the "since when" of counters |
| §56 interface utilization (`device-commands.md`) | the BW string and rate units of the IOS-XR / NX-OS templates; direction from the neighbour's role; port-channel members |
| §57 SD-Access fabric (`controllers.md`) | field names, paging and `/sda/*` paths on 2.3.7.x and 3.x; fabric-site membership as the underlay set |
| §58 Catalyst Center health (`controllers.md`) | score scales; underlay subtraction assumes `fabricDevices.networkDeviceId` equals the membership `instanceUuid` |
| §59-§60 virtual networks, border handoffs, transits (`controllers.md`) | row fields not verified on a live fabric (the sandbox has none) |
| §64 live client lookup (`controllers.md`) | everything against a real controller: key filters (`macAddress`, `ipv4Address`, `hostname`), `Wireless` view fields, the 30 minute window, `connectionStatus` with both views, cursor beyond 500 clients; a real-model run of "where is the client X now" |
| §61 file comparison (`config-and-files.md`) | the Download CSV button and "Try again" in a browser; the "CSV files" repository option; fields other than `serial` and the `contains` mode on real data; `software_version`; the 5000-device cap |
| §67 port panel (`device-commands.md`) | no live device, browser or real-model run; see the section "port panel" above |
| §68 playbook flowcharts (`playbooks.md`) | a real model says the card is "below"; the two changed interface charts and the enlarge dialog in a browser; a Monaco diff after the DOMPurify 3.5.2 upgrade; no test can show that a chart matches its steps |

## Topology diagrams (`doc/AI_TOOL_CHAIN.md` §69)

- Not run live: CDP and LLDP runs on real devices, a real network walk, a real model choosing the tools.
- Look at a diagram of real data in a browser (light and dark, enlarged view, a large walk) and adjust the limits of
  100 devices / 200 links and whether ports stay on the labels.
- Only the catalogue's exact spelling of a neighbour command can be drawn (or read by `get_discovery_result`):
  `show cdp neighbor detail` and abbreviations are refused. Proposed: accept these spellings in
  `neighbors/catalogue.py` and pass the full command to TextFSM.
- Not built: comparison with the Nautobot cabling on the diagram, SVG download.
