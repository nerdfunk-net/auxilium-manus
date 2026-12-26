# AI tool chain: Config backups and file comparison

Reading and searching the git config backups, and comparing a file with Nautobot.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 30. Device configs from the git backup (2026-11-01)

"Get the running/startup config of LAB" is answered from
the config backup in a `device_configs` git repository, with the backup's age, no SSH and no click. A live
`show` command (§29) stays the way to get the config now.

* **Data.** `git_repositories.config_path_running` / `config_path_startup` (nullable `String(500)`), a
  `read-config` style path template such as `{nautobot.location.name}/{device.name}.running.cfg`. Validated
  by `services/git/config_path_template.py` (relative, no `..`/`:`/backslash, known namespaces
  `device nautobot run` (`git`/`custom` are refused: the reader does not fill them), at least one `{device.*}` or `{nautobot.*}`); only for category
  `device_configs`; an empty string on update clears. Admin-only like all repository writes. UI: two fields
  in the git repository dialog, shown for `device_configs`.
* **Reader** `services/ai_assistant/config_backup.py` (`DbConfigBackupReader`): checks `git.files:read` per
  call, rate limit bucket `ai-config-backup` (20/min), resolves the device by name (`DbDeviceResolver`),
  fetches the Nautobot attribute bag (verbatim GraphQL, so `location.name` is `{nautobot.location.name}`),
  renders the template (strict; an empty placeholder is reported by name only), checks the repository out
  with `agit_checkout` (strict pull, lease held while reading), contains the path (`resolve` +
  `relative_to`, no `.git`), refuses symlinks and non-regular files (`read_cached`: O_NOFOLLOW, 2M chars,
  strict UTF-8) and reads the last commit time with GitPython. It does not import `workflow_steps`
  (`test_ai_device_guard`).
* **Tools** `tools/config_backup_tools.py`: `list_config_backups` (names, branch, kinds, last sync; content
  class like its siblings since 2026-12-01, D1-f: it was inventory, so a user without that switch stalled at the
  first step of every backup question) and `get_config_backup(device, kind, repository?)` (content class). The text is redacted with the
  user's exact secrets, stored as a `config_backup` handle, and the answer carries a 3,000 character preview,
  `committed_at`, `age` and the handle for `fetch_slice`. The model supplies no path, ref or repository
  location.
* **Gating.** Offered on the general surface when the user holds `git.files:read` and has the content opt-in (the
  `config_backups` entry of `general_capabilities.py`; no Batfish since 2026-12-01, D5-d). No operator switch.
* **Prompt/playbook.** `CONFIG_BACKUP_PROMPT`; built-in playbook `config-backup-or-live` (no paths or repo
  names; operator facts go in a local playbook, see `knowledge/README.md`).
* **Tests.** `test_git_config_path_template.py`, `test_ai_config_backup.py`, router gate test in
  `test_ai_assistant_router.py`. The gates were mutation-checked on 2026-11-30: the content opt-in, the switch of
  `list_config_backups` (content since 2026-12-01), the reader's `git.files:read` check and its budgets each fail a test when removed (`test_ai_config_backup.py`).
* **Review fixes** (review of 2026-11-01): `contain()` now refuses any symlink component with
  `lstat` (also one that points inside the checkout); the file is read by `read_backup_text` (no shared
  cache, cut on a line boundary at 2M characters and flagged `truncated`); the whole text is redacted first
  and the preview cut second; `git`/`custom` placeholders are no longer accepted; a category change clears both
  templates in the same update (merged-result check, `_apply_config_path_rules`); the device is resolved with
  `DbDeviceResolver.resolve_without_address`, so a device without a management IP still has a backup. Two panel
  bugs from the device-command work are fixed too: no follow-up after the chat was cleared, and several waiting
  follow-ups are queued and sent as one turn.
* **Large configs and download** (2026-11-09). `get_config_backup` also returns `size_chars`, `line_count` and `large`
  (above `LARGE_CONFIG_CHARS`, 15,000 characters); for a large config the note tells the model to show the preview, not
  to page the file with `fetch_slice`, and to ask the user whether they want a download. The stored handle carries
  `meta` (device, kind, repository, `committed_at`). `offer_config_download(handle)` is a proposal-style tool (no device
  access, nothing sent to the model, no token): it checks the content opt-in and that the handle is the caller's own
  `config_backup` handle, and sends a `config_download` proposal (handle, device, kind, size). The card
  (`config-download-card.tsx`) has a "Download config" button that calls `GET /ai/results/{handle}/text`
  (`ai_assistant:use`, rate limit `ai-result-rows`): only the caller's own `config_backup` handles resolve (anything
  else is the same 404), the content opt-in is checked on every call, and the text is the redacted copy. The file is
  built in the browser (`<device>-<kind>-config.cfg`). Handles live 4 hours; nothing is saved on the server. "Show" vs
  "download" is decided by the playbook `config-backup-or-live` and `CONFIG_BACKUP_PROMPT`. Tests:
  `test_ai_config_backup.py`, `test_ai_assistant_router.py` (config text), `config-download-card.test.tsx`,
  `use-assistant-chat.test.tsx`. Not tried with a real model or in a browser yet.
  **Review fixes** (review of 2026-11-09): the text is cut on a line boundary to fit the store
  (`fit_to_store`, JSON writes each newline as two bytes, so a file near the 2 MB reader cap used to get no handle;
  the card says "only its start" and `partial` is set); a large config's handle is marked `meta.no_paging` and
  `fetch_slice` refuses it (a note is not a limit; the preview can carry text that tells the model otherwise);
  the text route checks `git.files:read` again (403 `config_access_denied`), writes one audit line
  (`ai_assistant_config_download`: user, device, handle) and sends `Cache-Control: no-store` (the rows route too); the
  card says the button is gone after a reload (saved conversations keep only kind and summary). A turn token cap
  must be 0 or at least 20,000, and the settings text now says when the cap is checked.
* **Config sections** (2026-11-10). "Show me the routing part / the OSPF section of X" no longer hits the "too large to
  read in the chat" wall (that wall is `fetch_slice` refusing a `no_paging` handle, which stays). `get_config_section(device,
  kind, repository?, topic | starts_with | header_regex)` (content class, same gates and redaction as `get_config_backup`;
  the shared `_read_redacted` does read, redact, fit) cuts the **redacted** text into sections with
  `services/ai_assistant/config_sections.py` (pure functions): a section is a column-0 line plus the indented lines under
  it, so it holds for IOS, IOS-XE, NX-OS and IOS-XR; `!` and blank lines separate; a `banner ... ^C` block is one section.
  Selectors (at most one): `topic` (`routing`, `ospf`, `bgp`, `eigrp`, `isis`, `rip`, `static_routes`, `route_policy`,
  `vrf`, `interfaces`, `access_lists`, `vty_lines`, `authentication` (aaa, tacacs, radius, usernames, enable, ssh login
  settings; other sections that mention authentication, such as an interface's `dot1x`, are not part of it); fixed prefix
  lists in `TOPICS`, the model writes no pattern), `starts_with` (whole-word prefix of the first line,
  e.g. `router ospf 100`, which does not also match `router ospf 1000`; a plain prefix when nothing matches, so
  `interface Loopback` works) or `header_regex` (on first lines only, 200 characters, run in the killable regex child `core/regex_isolated.py`, op
  `match_any`, the same 0.25 s per header / 1.5 s budget as `search_config_backups`; a stopped pattern is an `is_error` answer
  that points to `starts_with` or a topic, never "no match". A worker thread would not do: `re` holds the GIL while it
  matches, so a backtracking pattern froze the whole web process, AT9b-01). No selector
  returns the outline (headers, line ranges). The answer carries up to 14,000 characters of section text; if the part is
  bigger, the rest is listed in `not_shown` and the whole part is stored behind a `config_backup` handle (`no_paging`,
  `meta.part`) for `offer_config_download`. The library `cisco_config_parser` (used by the `parse-cisco-config` step) was
  not used: it returns a structured dict, not the original text, and needs a platform hint. Tests:
  `test_ai_config_sections.py`. Not tried with a real model yet.
* **Open.** The optional "test with device" endpoint for the admin UI. `{nautobot.custom_fields.<name>}` does
  not work (the reader requests no attribute groups); add the group if a site needs it.

## 41. Searching the config backups: `search_config_backups` (2026-11-03)

"Which devices have `xyz` in their config?" / "all devices with syslog 1.2.3.4". One tool call searches every
backed-up config of a `device_configs` repository and lists the devices; the model does not loop `get_config_backup`.

* **Device from the path.** The repository's `config_path_running` / `config_path_startup` template (§30) is
  turned into an anchored regex (`config_backup.template_to_regex`): `{device.name}` is captured, every other
  placeholder matches one path segment, literals are escaped. The captured name is the device; there is no
  hostname parsing (unlike the `get-from-config` step) and no Nautobot call per device. A template without
  `{device.name}` cannot be searched (fixed error). Hidden directories (`.git`) are never entered.
* **Input.** `query` (1..200), `mode` `text` (substring, default) or `regex` (per line), `case_sensitive`
  (default off), `kind` (default running), `repository?`, `limit` (default 50, max 200 files). No path from the model.
* **Selected devices (2026-12-27).** `location`, `role`, `term` or `match='absent'` make the search start from the
  inventory and answer every selected device as `match`, `no_match` or `unknown`; it then also needs
  `sources.nautobot:read` and the inventory switch, and `limit` is the number of devices with quoted lines. Details:
  `GENERIC_QUERY.md` §66.20. The bullets on the device, the answer and the gating below describe the search without them.
* **Regex** runs only in the killable child (`core/regex_isolated.py`, new op `search_lines` in
  `core/regex_worker.py`: first matching lines per file, 0.25 s per file, 1.5 s per job), in jobs of at most 100
  files / 2 MB. Text mode runs in a thread, with the same chunks.
* **Limits, never silent.** Same caps as the step: 5,000 files, 1 MiB per file. A file that is a link, too large, not
  UTF-8 or whose regex was stopped is counted in `skipped`; any of these or the file cap sets `partial`, and the
  answer carries a note the prompt tells the model to repeat. More devices than `limit` set `truncated`.
* **Answer.** One entry per matching file (`device`, `path`, up to 3 matching lines as line number + text), so two sites
  with a device of the same name stay apart; plus `total_files`, `total_devices`, `files_scanned`, `source: git backup,
  not the live devices`. The lines are taken from the whole file after redaction with the user's exact secrets, and the
  JSON is shrunk to 15,000 characters before it is sent (`output_cut`). Audit ref `config-search:<repo>`.
* **Gating.** As `get_config_backup`: offered with the content opt-in and `git.files:read`, checked on every call. All five
  config-backup tools (`list_config_backups` too, since 2026-12-01) check the content switch and nothing else.
  Own rate limit bucket `ai-config-search` (6/min) because a search checks out and scans the whole repository.
* **Prompt/playbook.** `CONFIG_BACKUP_PROMPT` and step 5 of `config-backup-or-live`.
* **Tests.** `tests/unit/test_ai_config_search.py`; label test in `assistant-panel.test.tsx`.
* **Review fixes** (review of 2026-11-03): a hit is per file with its `path` (two sites may have the
  same device name; `total_files`, `total_devices`, `limit` counts files); the matching lines are taken from the
  WHOLE file after redaction (as `get_config_backup`), only for the files shown, then cut to 200 characters; the file
  cap counts only readable files (links and oversize files are passed over and reported, not counted) and the walk
  stops at the template depth; the scan has a 30 s budget (the lease can be waited for 90 s) and at most 2 searches
  run at once (`partial` when time ran out); text mode runs in a thread, chunks are bounded by 100 files / 2 MB; the
  answer is shrunk to 15,000 characters before it is serialised (`output_cut`); invalid regex gives fixed text; a
  blank query is refused. Still true: the search holds the repository lease for its scan (up to 30 s), and the rate
  limiter is fail-open like the other assistant buckets.
* **Open.** No live check against the lab repository yet (compare with `grep -rl` in the checkout). The search budget
  (its own bucket) and the permission were mutation-checked on 2026-11-30 (`test_ai_config_backup.py`). Only the current tree is searched (no history, unlike the step's `include_history`).

## 61. Compare a file with Nautobot: `compare_file_with_nautobot` and the playbook `compare-file-with-nautobot` (2026-11-19)

"Compare the attribute nautobot.serial with the file compare.csv in the gitea repo. Match the column serial. Which serial numbers do not appear
in Nautobot?" **Built 2026-11-19, unit-tested (backend, library, frontend). The product owner ran it the same day on their own Nautobot and Gitea repository and confirmed that both directions (in the file only, in Nautobot only) gave the correct result; no details are recorded (model, device count, file size, the filters used).** The answer is
(a) values in the file that no device has and (b) device values that are not in the file; a short result is shown in the chat, a long one is a CSV
download.

* **The model never sees a value.** The server reads, compares and stores the two lists behind a result handle; the model gets **counts only**
  and a note not to repeat or guess values. The lists go from the server to the user in a card (`compare-result-card.tsx`), the same idea as the
  reports of §53. Consequences: no data-sharing switch is needed (nothing reaches the AI provider), text in the file cannot instruct the model, and
  the only file content a tool can return is the list of column names in a "column not found" error, which needs the content switch.
  The handle carries `meta.model_hidden`: `results/access.py::load_stored_result` (so `query_result`, `fetch_slice`, `diff_results` and every reader that uses
  `load_stored_result`) answers it like an expired handle, whatever the user's switches say.
* **One CSV core for the step and the tool.** The assistant must not import `workflow_steps` (`test_ai_device_guard`), so the pure code lives in
  `backend/services/csv_lookup/` (no I/O, imports neither steps nor the assistant, pinned by a test): `parse.py` (`parse_csv_rows`, delimiter, BOM,
  caps 10 MiB / 200,000 rows, `KeyColumnNotFoundError` with the column names), `match.py` (`RowIndex`, the first-match lookup the
  `enrich-attributes` step uses, and `reconcile`). `reconcile` is two-sided: a file row is matched if **any** device matches it and a device if
  **any** row does (the step's "first row wins" does not apply); rows without a key and devices without a value are listed apart; it counts
  duplicate keys and device values, devices matching several keys and, with `contains`, keys of 1-2 characters. `contains` means the device value
  contains the file key; it is refused above 5,000,000 key/value comparisons. `primary_ip4` ignores a `/mask` on both sides. A key or value that is
  **empty after normalising** (a bare `/24`) is blank: counted with the rows without a key / the devices without a value, never compared (`""` is a
  substring of everything, so with `contains` it would have matched every device).
* **"In both" list (2026-11-20).** The first version stored only the differences, so "which serials are in the file AND in Nautobot" could not be
  answered (only the `matched_*` counts). `reconcile` now also returns `matches`: one `MatchedPair` per (file row, device) that match, in device
  order (with `contains`, every matching key, in file order), capped at `MAX_MATCH_PAIRS` (200,000; `match_pairs` stays exact and a warning says so).
  `build_rows` stores them as `side=in_both` with the key, the file columns and the device name, location and id; the card has a list "In the file
  and in Nautobot" and the CSV download includes them. Counts gain `matched_pairs`. The model still sees counts only.
* **Reading the file.** `services/git/safe_read.py` (generalised from `config_backup.py`, which now calls it and keeps its messages): `contain`
  refuses `..`, `.git` and every symlink component, `read_text_file` opens with `O_NOFOLLOW`, needs a regular file, strict UTF-8 and a size cap
  (`max_bytes` is a separate hard ceiling: a file above it is refused, never cut; the character cap alone would let a 4-byte-per-character file
  through at four times the byte size). **`read_text_under(root, relative)`** is what the comparison and the config backup use: it opens every path
  component with `O_NOFOLLOW` relative to its parent's descriptor, so a directory swapped for a symlink after the `lstat` check is refused as well,
  `find_files_named` looks for a bare name ("compare.csv") without following links (20,000 entries, depth 8). A file larger than the cap is refused,
  never compared partly. Only `.csv`, `.tsv` and `.txt`.
* **Reader** `services/ai_assistant/file_compare_reader.py` (`DbFileCompareReader`): `git.files:read` **and** `sources.nautobot:read` are checked on every call, also for the repository list (the Nautobot reader checks
  the second again), rate bucket `ai-file-compare` (6/min), repositories only of category **`csv_imports` and `csv_exports`** and active (an
  administrator sets it in Settings -> Git Repositories -> Category, "CSV files" = `csv_imports` and "CSV exports" = `csv_exports`, added to the dialog 2026-11-19; a config backup repository is not readable here), `agit_checkout` (lease, strict pull). Errors are fixed
  sentences (a failed checkout is a generic one). One audit line per comparison (`ai_assistant_file_compare`: user, repository, file, counts) and per
  fetch of the lists (`..._view`); never a value.
* **Nautobot side** `libs/nautobot_read/queries/dcim.py::list_device_values(field, filters...)` (backend-only, not an MCP tool): all matching devices
  with a lean selection (`id name location` + the field), fields `serial`, `name`, `primary_ip4`, `location`, `software_version` (needs Nautobot
  2.2; the error says so), these filters of `list_devices`: location including children, role, status, tag, device type, platform (the resolution
  is shared; tenant, contact, team and name are not offered). It stops at **5000 devices** (`TooManyRowsError`, rewritten to "add a filter"); the real Nautobot's device count is not known yet.
* **Tools** `tools/file_compare_tools.py`: `list_file_repositories` and `compare_file_with_nautobot(repository?, file, key_column, nautobot_field,
  match_mode, case_insensitive, delimiter?, location?, role?, status?, tag?, device_type?, platform?)`. A bare file name is searched in the checkout; several
  hits are an error listing the paths. The stored table (`kind=compare_result`, 4 hours, per user) has one row per item with `side`
  (`only_in_file`, `in_both`, `only_in_nautobot`, `without_value`), `value`, `device_name`, `device_location`, `device_id` and up to 20 `file_<column>` columns
  (cells cut at 200 characters); a result above the store's 2 MB is halved (every side) and flagged `partial`, the counts stay exact. The tool returns
  the counts, `warnings` (devices without a value, rows without a key, duplicates, short keys, several keys, a cut result) and sends a
  `compare_result` proposal that carries only the handle, the options and the counts.
* **Card and route.** `GET /ai/results/{handle}/compare` (`ai_assistant:use`, bucket `ai-result-rows`, `no-store`): only the caller's own
  `compare_result` handle (else the same 404), **both permissions checked again** (403 `compare_access_denied`), no data switch. The card shows the
  counts, both lists completely up to **50 rows per side** (`INLINE_ROWS_PER_SIDE`), above that the first 10 and a note, a collapsed list of devices
  without a value, and **Download CSV** (all stored rows, byte order mark, formula cells get a leading apostrophe as in §43). The table columns come from the whole list, not the sample. A
  transient failure to load the lists is retried once and then offers **Try again**; an expired handle or a withdrawn permission is final. It is gone after a reload
  (saved chats keep kind and summary; `StoredProposal.kind` has `compare_result`).
* **Gating.** Offered on the general surface when the router has `git.files:read` **and** `sources.nautobot:read` with a configured Nautobot source,
  and a result store exists. Independent of Batfish and of every data switch. `FILE_COMPARE_PROMPT` carries the essentials itself and says "if
  list_playbooks is available"; since 2026-12-01 the playbooks come with any tool a playbook names, so with this one too (D5-c).
* **Playbook** `compare-file-with-nautobot` (class A): inputs to collect (file, repository, key column, Nautobot field, match mode, case, delimiter,
  scope), one call, decision points (ambiguous file, column not found, too many devices, short keys with `contains`), a report that names what was
  not checked. The model cannot discuss individual values; a follow-up is a new comparison with a filter.
* **Tests.** `test_csv_lookup.py`, `test_git_safe_read.py`, `test_ai_file_compare_reader.py`, `test_ai_file_compare_tools.py` (surface wiring included),
  `test_ai_result_tools.py` (model-hidden handle), `test_ai_assistant_router.py` (route and gate), `libs/nautobot_read/tests/test_device_values.py`
  (100 % coverage), frontend `compare-result.test.ts`, `compare-result-card.test.tsx`, `use-assistant-chat.test.tsx`. Mutation-checked (14 guards:
  the hidden flag, both permission checks, the kind check, the rate limit, the category list, the content switch for column names, no value in the
  answer, the symlink refusal, the `contains` cap, the result store, the AND of the two permissions, the ambiguity check).
* **Verified live (2026-11-19, product owner).** A real model chose the tool and the card showed the right lists for `serial` with `match`, for both
  directions, from a real Gitea repository. **Not verified / open.** The Download CSV button and "Try again" in a browser; the new "CSV files" option in the
  repository dialog; the fields other than `serial` and the `contains` mode on real data; `software_version` and the REST/GraphQL filters on the real
  Nautobot; the 5000-device cap against the real device count;
  stacks and devices with several serials (Nautobot stores one serial per device; a stack's members are separate devices); the MCP server tests
  need their own virtualenv and were not run after the `list_devices` refactor (the library tests cover it). Later: a way to talk about single values
  (would need the data switches and a second tool), more fields, other sources than Nautobot.
