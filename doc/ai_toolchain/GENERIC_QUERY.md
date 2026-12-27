# AI tool chain: Generic dataset query

Answering questions that nobody implemented as a tool.

**Status (2026-12-27):** phases 1 and 2, the dataset `runs` (§66.19), the config search over selected devices
(§66.20), further device attributes (§66.21), custom fields of device types and locations (§66.22), the review
fixes (§66.23), the datasets `prefixes` and `ip_addresses` (§66.24), the note about a failed backup run (§66.25) and
the dataset `device_data` (§66.26) are committed. The maintainer confirmed §66.19, §66.20, §66.22, §66.24 and §66.26
working; §66.25 was confirmed before its review fixes; a failed backup gets no marker (run 804).
§66.1-§66.12 are the original design, §66.14 onwards what was built (newest last; where they differ, the later
section counts). Open items: `doc/OPEN_AI_TODOS.md`.

## 66. Generic dataset query (design, 2026-12-26)

### 66.1 Problem

Ask the Net has one tool per kind of question. "When was LAB.local.zz last backed up?", "Which devices have
not been backed up for a week?" and "How many devices per location have no backup?" are three questions about
the same data. Writing a tool for each does not scale.

The example also shows a second problem. `get_config_backup` answers with `committed_at`, the newest commit
that **changed** the file. A backup that ran yesterday and found no change creates no commit. "Last changed"
and "last checked" are different facts, and the model can only tell them apart if the data says so.

### 66.2 Idea

Describe the data once, as **datasets**. The model picks a dataset and writes a declarative query. The server
checks it, runs it and returns a table. New questions about existing data then need no new code.

### 66.3 What stays with other tools

Anything with logic of its own keeps its tool: traceroute and reachability, comparisons (BGP learns, files
against Nautobot), live device commands, ACI flow checks, every proposal. The query layer only answers
"when, which, how many, how often" over data that already exists. It never writes and never reaches a device.

Ask the Net already has one declarative query, `preview_report_query` with `list_report_sources` and
`list_report_datasets`. The split is by data, and no data is offered by both:

- **Report preview:** Nautobot attributes and stored report data (behind `reports:read`).
- **Dataset query:** facts that no report source holds, starting with backups. `config_backups` carries
  `device_name`, `location` and `platform` only as context for its own rows.

The tool descriptions and the prompt must say this, or the two catalogues compete.

### 66.4 Dataset definition

A dataset is a definition in code, independent of the assistant (`services/datasets/`).

| Part | Content |
|---|---|
| name, label, description | What one row is ("one row per inventory device and configuration kind") |
| fields | name, type, **meaning**, permission, data class |
| permission | needed to see the dataset at all |
| loader | builds the rows as the calling user, with a row cap |

The **meaning** is written for the model, for example for `last_changed`: "newest commit that changed the
backup file; not the time of the last backup run". A field without a permission or a data class is refused
(fail closed).

### 66.5 Tools

Three reads. They follow the naming rules of `REFERENCE.md` §1.

```
list_query_datasets()                 names, labels, descriptions the user may query
describe_query_dataset(dataset)       fields with type, meaning and what each needs
query_dataset(dataset, filters, select, group_by, metrics, order_by, limit)
```

The names avoid the Reports page tools `list_datasets` and `describe_dataset`. No guard would catch that
collision (the same-name test compares only the two sets of report tools), so it is a rule to keep by hand.
The descriptions must also set the new query apart from `query_result`, which reads a stored handle; the
comment on the verb `query` in `test_ai_tool_naming.py` needs the same update.

Example:

```
query_dataset(
  dataset="config_backups",
  filters=[{"field": "device_name", "op": "eq", "value": "LAB.local.zz"}],
  select=["kind", "last_changed", "last_checked"])
```

The model sends no SQL and no code. Field names and operators come from the definition; the server builds
every read.

### 66.6 Reuse of the report engine

Reused internally: the `ReportQuery` model, `row_evaluator.py` (filter, select, group, count, sort over rows
in memory; its `gt` / `lt` work on numbers only) and the shape of `ReportSource` (describe, validate, run). Not reused: the Reports page, snapshots,
templates and the permission `reports:read`. A question creates no report.

Gaps found by reading the code:

| Gap | Consequence | Proposal |
|---|---|---|
| `FieldType` has no `datetime`; `gt` / `lt` need a number | "older than 7 days" cannot be a filter on a timestamp | add `datetime` with ISO 8601 comparison; until then offer `age_days` fields |
| `FieldInfo` has no meaning, permission or data class | gating and explanation are impossible | a dataset definition of its own that yields `DatasetInfo` for the evaluator |
| every row is keyed by `device_name` | datasets such as runs have no device | make the key a property of the dataset (needed in phase 2) |
| filters are combined with AND only; no joins | "A or B" needs `in` or two queries; joins are not possible | a dataset is already the joined view; add OR only if real questions need it |
| an empty `select` returns every field | gating must cover fields the model did not name | resolve the field list first, then check it |

### 66.7 Gates

**Base permissions** are what a dataset needs to build its rows at all. A dataset is listed, and the three
tools are offered (`general_capabilities.py`), when the user holds all base permissions of at least one
dataset. Further permissions belong to single fields.

Every query passes these, in this order. Nothing is cached from the start of the chat.

1. The base permissions of the dataset.
2. The permission and the data switch of **each field** used in `select`, `filters`, `group_by`, `metrics`
   or `order_by`. A filter or a count reveals a value as much as a column does.
3. A per-user read budget, its own bucket (proposal: `ai-dataset-query`, 30 per minute, operator setting).
4. The row cap of the loader. Too many rows is an error, never a silently cut list. The `limit` of a query
   is different: it cuts the answer and says `truncated`.

If a **named** field is refused, the whole query is refused with a fixed sentence that names the missing
permission or switch. An **empty** `select` names nothing: it returns the fields the user may read and lists
the omitted ones with what they need. Results above the preview size go behind a result handle that records
the data classes and permissions used, so `query_result` and `fetch_slice` check them again. Text values are
redacted before they reach the model.

**Audit refs** (`REFERENCE.md` §3, guard G20): added after the permission and budget checks, ids only.
`nautobot:<source_id>` for the inventory read, `config-search:<repository>` for a read over many devices,
`config:<device_id>` when the query is filtered to one device.

### 66.8 First dataset: `config_backups`

One row per **inventory device** and configuration kind, also for devices without a backup file. Without
those rows "which devices have no backup" cannot be answered.

Base permissions: `git.files:read` and `sources.nautobot:read` (the rows come from the inventory).

| Field | Source | Further permission | Data switch |
|---|---|---|---|
| `device_name`, `location`, `platform` | Nautobot | - | inventory |
| `kind`, `repository` | repository row | - | content |
| `has_backup` | files matching the path template | - | content |
| `last_changed`, `age_days` | git history of the file | - | content |
| `last_checked`, `checked_age_days` | `device_data_records.updated_at` under the marker key | `device_data:read` | content |

This is stricter than today's config-backup tools, which need `git.files:read` and the content switch only:
a dataset row is identified by an inventory device, so it also needs the Nautobot permission and the
inventory switch. The specialised backup tools stay as they are.

Rules:

- **What `last_checked` proves:** that the `Store in DB` step stored the marker for this device. It means
  "backup succeeded" only if the workflow places that step so that only successfully backed-up devices reach
  it. The field is described as "last checked", never as "last successful backup", unless the workflow has
  been verified.
- `last_checked` is empty when no marker exists. The answer then says that only the last change is known. It
  never presents `last_changed` as the time of the last backup.
- The marker key is chosen by the workflow author, so it has to be configured, not guessed. It may contain
  placeholders, as `marker_storage_key` of `get-age-of-backup` does. Where it is configured is open (§66.12).
- **Cost:** read the git history once per repository (one walk that collects the newest commit per path), not
  once per file as `last_commit_of` does. The checkout is taken the same way as by the config-backup reader
  (repository lease, strict pull) and held for the read only. Phase 1 has no cache; a second look at the same
  answer uses its result handle. The query spends its own budget, not `ai-config-backup` (20 per minute).
- A file that matches several devices, or a device name that is not unique, is reported as such, not merged.

### 66.9 When the assistant does not know

"I don't know" is one of four different answers, and the model says which one applies.

| Case | What the model does |
|---|---|
| A tool or dataset can answer | Specialised tool first when the question needs logic, otherwise query. Answer with the meaning of the field. |
| The data exists, the user may not see it | Name the missing permission or data switch. No guess, no partial row around a refused filter. |
| The data is in no source | Say what was checked and that the fact is not stored; offer the nearest fact and name the difference. |
| The question needs logic no dataset has | Say so and offer the specialised path if there is one (playbook, live command proposal, comparison). |

Prompt rule, in this order:

1. Use a specialised tool if one answers the question.
2. Otherwise list the datasets; if one covers the question, describe it and query it. An empty list means
   this user has no dataset: say so.
3. A refused field or dataset: name what is missing.
4. Rows are there but the asked fact is empty (`last_checked` without a marker): say that only the related
   fact is known.
5. Nothing covers it: say what was checked and what can be shown instead.
6. Never present a related value as the asked fact.

This does not make the assistant answer every question. After phase 1 the query layer covers backup facts
only; other new questions still end in one of the last two cases.

A later log of unanswered questions would show which dataset to build next. It is not part of phase 1,
because it stores user text and needs its own decision on retention and visibility.

### 66.10 Keeping reports possible

- Definitions and loaders live outside `services/ai_assistant`.
- They are **not** registered in `services/reports/sources/registry.py`, so nothing appears on the Reports page.
- A later adapter can expose a dataset as a `ReportSource`. It would additionally need: a rule for who may read
  a stored snapshot that contains permission-gated fields (snapshots outlive a permission check), field
  permissions in the report builder and in schedules, and `datetime` support in the report UI.

### 66.11 Phases

1. Query layer and the dataset `config_backups`, Ask the Net only. The four cases of §66.9 in the prompt. A
   playbook for dataset questions, and `config-backup-or-live` plus `CONFIG_BACKUP_PROMPT` updated so that
   "when" questions use the dataset and `committed_at` is described as the last change.
2. Datasets `device_data` and `runs`.
3. Only a check: would an existing reader be better as a dataset? Nothing moves by default. Any dataset stays
   declarative; there is no raw GraphQL.

**Limit:** there are no joins. After phase 2, "devices without a backup whose last run failed" still needs two
queries that the model combines itself, or a dataset built for it.

Every phase: tests first; a test for every gate that fails when the gate is removed; a check with a real model,
the smallest one the app must support (`LOG.md` §1a: filling filters, groups and metrics is harder than
calling `get_config_backup`); the generated catalogue (`backend/scripts/gen_ai_tool_catalogue.py`), the Ask
the Net help and `doc/claude/auth.md` updated.

### 66.12 Open points

| # | Question | Assumption if unanswered | Needed before |
|---|---|---|---|
| 1 | 5 to 20 real questions, including ones that fail today | the three in §66.1 | phase 1 code |
| 2 | "Last backup": last successful run, last change, or both? | both | phase 1 code |
| 3 | Which workflow makes the backups; does it have `Store in DB`, with which key? | no marker, `last_checked` empty | phase 1 code |
| 4 | Where is the marker key configured: on the git repository or as an operator setting? | a field on the repository | phase 1 code |
| 5 | Number of devices and backup repositories | below the report cap of 5000 rows | phase 1 code |
| 6 | Which data matters after backups? | stored device data, then runs | phase 2 |
| 7 | New permission, or the existing ones per source (§66.7)? | the existing ones | phase 1 code |
| 8 | Store unanswered questions; how long; visible to whom? | no log | the log |

### 66.13 Example questions (from the maintainer, 2026-12-26)

Checked against the tool descriptions and code; none was run against Ask the Net. "Effort" means the model has
to combine several calls.

| # | Question (German original) | English | Today | Needs |
|---|---|---|---|---|
| 1 | Wann war das letzte Backup von LAB.local.zz? | When was the last backup of LAB.local.zz? | partly: `get_config_backup` gives the last **change** | `config_backups` |
| 2 | Welche Geräte hatten seit 7 Tagen kein Backup? | Which devices had no backup for 7 days? | impractical: one call per device, last change only | `config_backups` |
| 3 | Warum hat das Gerät LAB.local.zz kein Backup? | Why does LAB.local.zz have no backup? | with effort: `list_runs`, `get_run`, `get_step_result`; runs cannot be filtered by device | runs per device |
| 4 | Auf welchen Geräten ist der User "noc" konfiguriert? | Which devices have the user "noc" configured? | yes: `search_config_backups` | nothing |
| 5 | Auf welchen Geräten ist der NTP-Server 192.168.178.1 konfiguriert? | Which devices use NTP server 192.168.178.1? | yes: `search_config_backups` | nothing |
| 6 | Welche BGP AS werden in der Lokation CityA derzeit genutzt? | Which BGP AS numbers are used in CityA? | with effort: `list_devices` plus `search_config_backups`; from the backup, not live | a playbook |
| 7 | Welche Geräte haben in "End of Support" ein Datum nach dem 01.01.2026? | Which devices have an "End of Support" date after 2026-01-01? | no: no custom fields | device dataset |
| 8 | Welche Geräte sind derzeit "End of Support"? | Which devices are past end of support today? | no: no custom fields | device dataset |
| 9 | Wie viele Netzwerkgeräte sind aktiv und gehören zu Tenant-1? | How many network devices are active and belong to Tenant-1? | yes: `list_devices` (status, tenant); "network device" may need a role | nothing |
| 10 | Welche Geräte gehören zum Netz "lab"? | Which devices belong to the network "lab"? | no: custom field `net` | device dataset and term mapping |
| 11 | Wie viele Geräte sind in CityA? | How many devices are in CityA? | yes: `list_devices` | nothing |

What the questions add to the design:

- **Custom fields are the largest gap** (7, 8, 10). Neither the Ask the Net Nautobot tools nor the Nautobot
  report source reads them. A device dataset takes its custom fields from the Nautobot definitions (key, label,
  type, description), under the existing custom-field data switch.
- **Words to fields** (10): "Netz" must lead to the custom field `net`. Label and description from Nautobot help;
  where they do not, a glossary entry is needed. The model must ask when two fields fit.
- **Dates** (7, 8): custom field values need the `datetime` type of §66.6, and a filter must be able to say
  "today" so that the server, not the model, supplies the date.
- **Runs per device** (3): the `runs` dataset needs one row per run and device with the failure reason, and it
  must also show that a device was not part of the backup run at all.
- **Configuration content** (4, 5, 6) stays with the config search. It is not a dataset.

### 66.14 Phase 1 as built (2026-12-26)

- **Code:** `services/datasets/` (definition, query gates, one-walk git history, `config_backups`),
  `services/ai_assistant/dataset_reader.py`, `tools/dataset_tools.py`, `prompts/datasets.py`, the capability
  `datasets`, the playbook `backup-status-of-devices`, a device listing in `libs/nautobot_read`.
- **Marker key (open point 4):** the column `git_repositories.backup_marker_key`, set in Settings -> Git
  Repositories. It may contain placeholders.
- **The maintainer's workflows** "Get Backups" and "Get Backup of single Device" store `backup_checked` after a
  successful `Git Push`, so for them `last_checked` is the last successful backup. Verified in run 804
  (2026-12-27): LAB.local.zz failed in `Get Configs` and its marker kept the time of an earlier run, while the
  markers of the two other devices were updated (with no configuration change, so nothing was committed).
- **Answers to open points 1, 2, 7:** the questions of §66.13; both dates; the existing permissions.
- **Difference from the design:** filters cannot say OR, so "no backup for N days" is two queries
  (`checked_age_days` greater than N, and `last_checked` is empty). There is no `datetime` type yet;
  `age_days` and `checked_age_days` stand in.
- **Live:** the maintainer tested it and reported that it works (2026-12-26). Which questions and which model
  were not recorded.
- **Open:** a check with the smallest supported model (other providers than Anthropic are tested later).

### 66.15 Review fixes (2026-12-26)

- Path templates see the address, serial and asset tag. A placeholder without a value makes `has_backup`
  unknown, with a note; this also applies to `get_config_backup`, which rendered `{device.primary_ip4}.cfg`
  of a device without an address as `cfg`.
- The marker key is rendered as `Store in DB` renders it (the renderer moved to `services/workflow_context/`)
  and is validated when saved.
- A query for named devices (`device_name` eq / in) loads only those, so the row cap does not stop it.
- Unknown `has_backup` rows are asked for apart (`is_null`); `git log` is always reaped; marker reads fetch
  only the times of the asked devices.

### 66.16 Phase 2 as built: the dataset `devices` (2026-12-26)

Phase 2 changed from §66.11: custom fields were the largest gap of §66.13, so Nautobot devices came before
`device_data` and `runs`, which move to phase 3.

- **One row per inventory device:** `device_name`, `location`, `role`, `status`, `platform`, `device_type`,
  `tenant`, `serial`, `primary_ip4`, and `cf_<key>` for every custom field Nautobot defines for devices. The
  fields are built from the definitions on each call, so a new custom field needs no code.
- **Gates:** `sources.nautobot:read` and the inventory switch for the dataset; the custom field switch for
  `cf_*` (also for their label, description and choices); the addresses switch for `serial` and `primary_ip4`.
  A query without `cf_*` reads neither definitions nor values.
- **Dates:** `FieldType` has `date`; `gt`, `gte`, `lt`, `lte`, `eq` compare ISO days. A filter may say
  `today`, which the server replaces (UTC). Custom field types `datetime` and others are text.
- **Words to fields** (question 10): the model matches label, description and choices from
  `describe_query_dataset`. There is no glossary entry kind for it yet.
- **Code:** `services/datasets/devices.py`, `queries/custom_fields.py` in `libs/nautobot_read`.
- **Open:** not run live. The custom field REST shapes (`type`, choices) follow Nautobot 2 and are unverified
  against a real instance.

### 66.17 Glossary words and location trees (2026-12-26)

- **Glossary:** `query_dataset` takes `term`, an inventory entry of the glossary. The server evaluates the
  stored filter like the inventory builder (negation and groups included) and restricts both datasets to those
  devices. The user's switches for the fields of the filter apply, and a definition that names a value Nautobot
  no longer has is refused. `get_glossary` says what a word selects. Step aliases are not used here, and there
  is no entry kind for field synonyms.
- **Locations:** `location` is a path. `eq`, `in` and `ne` match a location and everything below it, ignoring
  case, as the inventory builder includes child locations. Before this fix `location eq CityA` missed every
  device whose path was not exactly that name.
- Not run live.

### 66.18 Second review fixes (2026-12-26)

- `describe_query_dataset` needs the dataset's permissions and switches, spends the dataset budget and records
  the source. Without the custom field switch it reads and lists no custom field.
- `query_dataset` refuses named fields before anything is read, spends its budget before the first read, and
  reads custom field definitions only when the query can use them, once per chat request.
- Custom field definitions and choices are read page by page (at most 20 pages of 500).
- A location filter takes `>` or `→`; only `YYYY-MM-DD` or `today` are dates; numbers and booleans stored as
  text are read, and a value that does not fit its type is reported.
- `get_glossary` checks an entry against Nautobot like the query does.

### 66.19 Phase 3, first part: the dataset `runs` (2026-12-26)

- **One row per run and inventory device**, also for devices the run did not contain. `participation` is `ok`,
  `failed`, `not_in_run` or `unknown`.
- **Facts from the stored step results** (`workflow_runs.device_ids` is usually empty). The cause is the
  device's first error; a step that failed as a whole applies to the devices that entered it over the edges of
  the canvas. `not_in_run` is said only for a finished run whose entry steps succeeded.
- **Window:** at most 20 runs of the visible workflows that match the run filters (`workflow`, `workflow_id`,
  `run_id`, `backup_workflow`, `recency_rank`, the run status, `trigger`, `started`), the newest run of every
  workflow first, so a busy workflow cannot push the others out. `recency_rank` counts all runs of a workflow.
- **Row cap:** 5000 rows that pass the filters (runs x devices before filtering would refuse ordinary
  questions on an inventory above 250 devices).
- **Backup workflows** are recognised by a `store-in-db` ("Store in DB") step whose `storage_key` equals the
  `backup_marker_key` of an active `device_configs` repository (compared as written, placeholders included).
  `backup_workflow` is the field added to the design: without it the window would fill with other workflows.
  Without any marker key both marker fields are empty, and a filter on them is refused.
- **Gates:** `workflow_runs:read`, `sources.nautobot:read`, inventory switch; marker fields `git.files:read`;
  `failure_message` and `failure_code` the content switch (the code can come from an external agent, so it is
  treated like text, unlike the design).
- **Devices** are matched by id (for a Nautobot device, or when the names are equal: other sources use
  another id space), otherwise by a name unique on both sides. Devices of a run that are not in the
  inventory are only counted.
- **Limits:** canvas and step configuration are those of today, not of the time of the run (a run without a
  result of today's marker step has an empty `stored_backup_marker`); the step outputs are fetched one at a
  time but still transferred whole; runs older than the
  run retention are gone; only the persisted step results are read.
- **Code:** `services/datasets/runs.py`, `services/ai_assistant/dataset_loading/` (one loader per dataset,
  split out of `dataset_reader.py`), `RunRepository.list_ranked_runs`, the playbook
  `backup-status-of-devices`.

### 66.20 Config search over selected devices (2026-12-27)

Configuration text stays with `search_config_backups`; it is not a dataset. The search got four optional
parameters: `location` (and below), `role`, `term` (glossary) and `match` (`present` or `absent`).

- **Without them** nothing changes: the files of the repository are searched and Nautobot is not read.
- **With any of them** the inventory is the starting point: every selected device is answered exactly once
  as `match`, `no_match` (its file was read completely) or `unknown` (`no_backup`, `path_unbuildable`,
  `shared_backup_file`, `not_readable`, `time_limit`). An unknown device is never "does not have it".
- **One file, several devices:** decided by the file itself (device and inode) over the paths of the whole
  inventory, so two names that differ in case on a case-insensitive checkout are `shared_backup_file`.
- **Missing lines are said:** a match without a quoted line carries `lines_missing` (`limit`, `time_limit`,
  `not_quotable`), with counts and a note; `limit` here is the number of devices with quoted lines.
- **Gates:** as before, plus `sources.nautobot:read` and the inventory switch, before anything is read. The
  stored table records both permissions and both data classes.
- **Code:** `services/ai_assistant/config_device_scan.py` (subclass of the backup reader),
  `tools/config_device_search.py`; path contexts and the location rule are shared with the datasets.
- **Limits:** still line by line (no search inside a configuration block); it answers about the backup, not
  the live device. Confirmed working by the maintainer.

### 66.21 Further standard attributes of `devices` (2026-12-26)

- **New fields:** `rack`, `position` (rack unit, a number), `face`, `manufacturer`, `tags` (one comma separated
  text; filtering see §66.23), `asset_tag`, `primary_ip6`.
- **Switches:** inventory; `asset_tag` and `primary_ip6` need addresses.
- **Chosen by hand, not taken from the Nautobot schema:** every field needs a data class and a meaning, and a
  row is one device, so lists such as interfaces or cables stay with their tools.
- **Loading:** the listing asks for them only when a query uses one (the `details` flag of the device listing in `libs/nautobot_read`).
- Not run live; the GraphQL shapes of `position`, `face` and `tags` are unverified against a real instance.

### 66.22 Custom fields of device types and locations (2026-12-26)

- **Columns:** `cf_<key>` (device), `device_type_cf_<key>`, `location_cf_<key>` and
  `location_cf_<key>__from`. A Nautobot custom field has one key and may be assigned to several
  object types.
- **Nothing is merged** (maintainer decision): which value counts is how the data is maintained, so
  the answer shows every value with its object. The prompt asks for all of them unless the user
  names the object; a field's meaning names its other columns, and the result note says when a query
  left one out. The model's behaviour is a prompt rule, not checked with a real model.
- **Location values are inherited** from the nearest location above that has one; `__from` names it
  and is added to a selection by the server.
- **Lists:** filters cannot say OR, so "past end of support" is one query per column, shown apart.
- **Loading:** three definition lists (once per chat request); device type values and the location
  tree only when a query uses them. The custom field switch gates all of them.
- IP addresses and prefixes are not covered; they would be datasets of their own.
- **Live:** the maintainer reported that the feature works (2026-12-26). Which questions, objects
  and model were not recorded.

### 66.23 Review fixes (2026-12-26)

Where this differs from §66.21 and §66.22, this counts.

- **`comments` is gone.** Device comments are never shared with the model, as everywhere else in Ask the Net.
- **Lists match whole entries:** `tags` and multi-select custom fields take `eq` / `in` / `ne` on one
  entry, ignoring case; `contains` is refused (it found `laboratory` for `lab`).
- A number that cannot be read (`--5`) is empty with a note instead of failing the query; `12.0` is 12.
- The custom field listing accepts only the three content types; `__from` is the location path.

### 66.24 The datasets `prefixes` and `ip_addresses` (2026-12-26)

- **One row per object** of the Nautobot IPAM, with every custom field of `ipam.prefix` /
  `ipam.ipaddress` as `cf_<key>`. The key column and `namespace` are added to every selection.
- **Gates:** `sources.nautobot:read` and the addresses switch; `cf_*` the custom field switch,
  `description` content, `locations` of a prefix inventory.
- **Narrowing:** `eq` / `in` on `prefix`, `address` (IP addresses) and `namespace` are also sent to
  Nautobot; network values are checked first. Above 5000 rows the query is refused.
- **Matching:** an address matches with or without its mask. The column `prefix` of an address shows
  its direct parent; a filter on it (`eq` / `in` / `ne`) means "inside this prefix", child prefixes
  included, like `list_ip_addresses` (review fix: it first matched the direct parent only and dropped
  the addresses of child prefixes). Glossary terms and `count_devices` do not apply.
- The evaluator needed no change (§66.6 expected a row key): datasets always name their columns.
- **Dates:** only a custom field of type Date can be compared; times of day cannot.
- **Live:** the maintainer reported that both datasets work (2026-12-27). Which questions were covered, in
  particular a prefix with child prefixes, was not recorded.

### 66.25 A failed backup run is said (2026-12-27)

A list of backup dates showed LAB.local.zz as "yesterday" and did not say that the run of that day had failed.

- **Server note** on a `config_backups` query that reads a backup state field (`has_backup`, `last_changed`,
  `age_days`, `last_checked`, `checked_age_days`): the devices whose newest **finished** run of a backup
  workflow (§66.19) failed before the marker was stored, with run, workflow, day, step and failure kind; no
  error text or code. Only devices with a row the query's filters accept. A run that did not contain the
  device, or is not `success` / `failed`, is skipped; an open one (`pending`, `running`, `paused`) is mentioned.
- **Gates:** `workflow_runs:read`, and what `last_checked` needs: `device_data:read` and the content switch.
  The stored result records both permissions. The seeded `viewer` role therefore gets no note.
- **Window:** 20 runs (§66.19). When it is full, a failure is named only if no unread run can be newer; for the
  other devices the note says how many could not be told. Runs that cannot be read add a note and do not stop
  the answer.
- **Both kinds:** prompt and playbook rule, when the user names none, show running and startup.
- Checked read-only against the stored runs: it names LAB.local.zz with run 804 (`auth_failed`). Not run with a
  real model.
- **Review fixes (2026-12-27):** the gates, the filter scope, the full window and unfinished runs above; the
  history is evaluated once per run instead of once per run and device.

### 66.26 The dataset `device_data` (2026-12-27)

- **One row per inventory device and storage key** of `device_data_records`: `stored`, `value`, `number`,
  `value_type`, `updated`, `age_days`, `description`. A query must name the key.
- **The field is `storage_name`,** not `storage_key`: the output redaction treats every `*_key` entry as a secret.
- **Description** (maintainer): a new optional field of Store in DB, saved per record. `describe_query_dataset`
  lists the storage names with up to three distinct descriptions, record count and last day; the model chooses by
  them. It is author text that reaches the model: capped at 500 characters and a prompt rule says it is data.
- **Gates:** `device_data:read`, `sources.nautobot:read`, the inventory and content switches, before anything is read.
- **Never read** (no column, no filter): a record not marked `secret_free` (a secret, or stored before the check), a
  value or description the redaction would change (the user's known credentials included; with the addresses switch
  off also one with an address), a text over 200 characters or with several lines, lists and objects. `value_type`
  says which. A storage name that looks like a secret or would be withheld is neither listed nor queryable.
  `key` alone does not make a name secret (`backup_key` is ordinary, `tacacs_key` is not).
- **Same name:** counted over every inventory device with that name, also one a glossary term leaves out. The same
  now holds for `config_backups` (marker, failure note) and for the name matching of `runs`
  (`dataset_loading/common.py::shared_names`).
- A stored result with an address in any returned text records the addresses class too.
- **Limits:** no history; no search inside structures; device names that several devices share are unknown.
- **Code:** `services/datasets/device_data.py`, `dataset_loading/device_data.py`.
- **Found live (run 811):** asked for `is_in_checkmk`, the model described `devices` only and answered that there is
  no such custom field. Describing `devices` now also lists the storage names (`stored_values`, with the gates of
  `device_data`), and the prompt says to look at them before saying a value does not exist.
- **Live:** the maintainer tested `device_data` and reported that it works (2026-12-27). Which questions and which
  model were not recorded.

