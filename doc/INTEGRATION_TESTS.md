# Integration Tests: Gap Analysis and Plan

Status: **plan agreed on Q1-Q6** (2026-12-16); see section 11. Nothing in this document is built yet.
Facts below come from reading `backend/tests/integration/` and `doc/WORKFLOW-STEPS.md`. Nothing was run.
The suite itself is described in `backend/tests/integration/README.md`. This file covers what is missing and in what order to add it.

## 1. Goal

The integration suite should answer one question: **does the app work against real systems?**
Unit tests (81 % ratchet) already prove the logic with fakes. Integration tests must prove three things:

1. **Smoke:** the stack is up and a real workflow runs from start to finish.
2. **Failure semantics:** when one device misbehaves, exactly that device is routed to `failure`, and the rest finish.
3. **Round trips:** data written to git, Nautobot or the database can be read back.

## 2. The lab

| Resource | Use |
|---|---|
| Nautobot with 3 devices | inventory source; `backend/tests/nautobot-baseline.yaml` lists them |
| The same 3 devices over SSH | Netmiko steps (default credentials) |
| PostgreSQL | `manus_test`, guarded by the `_test` suffix |
| Git (Gitea) | `GIT_TEST_REPO_*` |

The lab holds no important data, so tests may write to it. They should still use uniquely named objects (`itest-<uuid>`) and clean up, so a failed run leaves nothing behind.
The existing `mutations` marker and `--run-mutations` flag already express that. Part of the reason is that the suite shares one lab, and a leftover object breaks the next run.

## 3. What exists today

18 modules, about 3,800 lines.

| Area | Modules | Notes |
|---|---|---|
| Nautobot inventory | `test_nautobot_inventory.py` | read only |
| Git service | `test_git_service.py` | clone, pull |
| Database | `test_db_bootstrap`, `test_repositories_crud`, `test_run_persistence`, `*_pg.py` | Postgres only, run in CI |
| Steps, one at a time | `test_workflow_steps_{netmiko,nautobot,git}.py` | |
| Whole-run | `test_workflow_run_end_to_end.py` | `StepRunner.execute_all` |
| Mutations (opt-in) | `test_mutations_optin.py` | only `git-push` to a scratch branch is real; 3 tests are `pytest.skip` scaffolds |
| Vault | `test_vault_integration.py` | |

## 4. What is missing

### G1. Fan-out is never executed (largest gap)

The README says "keep integration workflows linear, fan-out returns a `FanOutSignal` instead of running".
Fan-out runs as Hatchet child workflows (`hatchet/workflows/workflow_run/fan_out_dispatch.py`, `device_group_execution.py`), and nothing in the suite touches Hatchet.
The gallery workflows that matter most (**Get Backups**, `parallel-execution`) use fan-out: `get-nautobot-devices` with `per_device`, `chunk_size: 1`, `max_concurrency: 10`, and a Fan In before `git-pull`.
So the production path of the main use case has no integration coverage:

- child dispatch and result aggregation (`_aggregate_and_persist`)
- `merge_fan_out_contexts`
- `WorkflowRunDeviceGroup` progress rows
- run status derivation after a fan-in

### G2. No "one device fails" test

The unit tests and the doc state the contract. No test shows it against a real unreachable device or a real login failure. See section 6.

### G3. No smoke test of the running app

No test shows that the app is *running*. The tests call services and `StepRunner` directly. Nothing starts the FastAPI app, logs in, calls `/api/...`, triggers a run, polls it and reads the result.
The proxy and the Next.js layer are also untested, although `HOWTO_TEST_THE_FRONTEND.md` covers the frontend separately.

### G4. Gallery workflows are not used as test input

`contributing-data/workflow-gallery/*.json` are real, reviewed workflows (`auxilium-workflow-v1` export format). The tests build tiny hand-made graphs instead.
Importing the gallery files gives two benefits:

- the export format and the step contracts are tested against realistic graphs
- a gallery file that breaks after a step change is caught

Some gallery files need systems the lab lacks (CheckMK, Batfish, pyATS, Catalyst Center). Those are skipped by area, as `MANUS_ITEST_SKIP` does today.

### G5. Git write round trip is only half covered

`test_git_service.py` and `test_workflow_steps_git.py` cover clone and read. Only `test_git_push_to_scratch_branch` pushes, and it uses the service directly, not the steps.
Missing: `store-artifact` then `git-push` through a workflow, read back from a fresh clone, plus the conflict cases (see section 7).

### G6. The skipped mutation tests

Config deploy and revert, file upload and delete, Nautobot add and remove device are scaffolds with the reason "needs a safe scratch area". The lab note above removes that blocker.

### G7. Scheduling, change requests and the CI/CD webhook

Schedules, change requests and the CI/CD webhook (`doc/CICD_PIPELINE.md`) have no integration test. Their behaviour depends on the database, git and Hatchet working together.

### G8. Coverage is invisible

There is no list of "which step has an integration test". See section 9.

## 5. Proposed layers

| Layer | Starts | Proves | Needs |
|---|---|---|---|
| L0 existing | nothing | services and steps against real systems | lab |
| **L1 workflow run** | `StepRunner` in-process | whole graphs, linear, with branches on `failure` | lab |
| **L2 fan-out run** | Hatchet engine + worker | children, chunking, fan-in, merge, failure routing | lab + Hatchet |
| **L3 API smoke** | FastAPI app (ASGI client or a real port) | login, import workflow, trigger, poll, read result | lab + Hatchet |

L1 can grow quickly with no new infrastructure. L2 needs Hatchet (decided in Q1: the lab Hatchet).

## 6. Failure semantics: "one device of a chunk does not respond"

### What the docs promise

From `doc/WORKFLOW-STEPS.md`, "Which exit to use":

| Situation | Promise |
|---|---|
| One device fails because of its own data or state | that device leaves through `failure` with a `DeviceError`; the others leave through `success`; the step is `partial` |
| Every device fails | step is `failed`; downstream steps that need device identity are `skipped` and the run is `failed` |
| A remote system is lost mid-loop (one source for all devices) | processed devices on `success`, unprocessed ones on `failure` |
| Config error or bug in the step | step raises, run walk stops |
| Fan-out child | a *reported* failure lets failure-handler branches run; a *raised* error skips the rest of that child |
| After Fan In | failed devices flow through the merge; post-join steps run on the survivors; step is `partial` |

So the expected answer is **only the failed device is routed to `failure`; it is not an error of the whole step.** What the docs leave open (see Q3) is chunked mode.
For steps that batch devices into one remote call (pyATS: `run_batched`, chunk of 5; Catalyst Center), a failed chunk fails **all devices of that chunk**. That is by design for a batch call, and the integration test should pin it so nobody changes it by accident.

### Making a device fail without touching the lab devices

The lab has exactly three working devices, so failure needs an extra, deliberately bad one. Options, cheapest first:

| Fault | How | Cost |
|---|---|---|
| Unreachable host | `get-from-list` with a fourth device on a `192.0.2.x` address (TEST-NET-1, never routed) | connect timeout and retries; set small `timeout` / retry values in the test |
| Wrong credential | not possible per device (one credential per step); use it for the all-devices case (F3) | quick (about 2 s) |
| Wrong driver | `network_driver` of another vendor on a real device | quick, tests the "setup rejected" path |
| Real outage | block the port on one lab device | not automatable, skip |

**Note:** `get-from-list` is the right inventory step for these tests, because it needs no Nautobot change and carries per-device IPs. Whether a mix of real and fake devices through `get-nautobot-devices` is needed too is covered by Q2.

### Test matrix

Each row runs once as **L1 (no fan-out)** and once as **L2 (fan-out)**. Devices: A, B, C healthy, X faulty.

| # | Setup | Expected |
|---|---|---|
| F1 | `run-command` on A, B, C, X (unreachable) | A, B, C on `success`; X alone on `failure`; step `partial`; X's `DeviceError` has a closed `FailureInfo` code and no exception text |
| F2 | *(dropped as a per-device case)* a step has **one** credential for all its devices, so a wrong password fails every device of the step. Covered as a whole-step case: wrong credential reference, every device `failed` with `auth_failed`, same as F3 | see F3 |
| F3 | every device faulty | step `failed`; downstream marked `skipped`; run `failed` |
| F4 | `failure` handle wired to `notify-on-error` or a marker step | the marker step receives X only |
| F5 | F1 plus a post-join `store-artifact` and `git-push` after Fan In | survivors' files committed; X absent; run `partial` or `success` (pin the real value) |
| F6 | chunked mode, `chunk_size: 2`, devices `[A, X]`, `[B, C]` | with a per-device step: A `success`, X `failure`; the second chunk untouched. **This is the question you asked.** |
| F7 | chunked mode with a batch step (pyATS, if available) | whole chunk `[A, X]` fails; `[B, C]` succeeds |
| F8 | step raises (bad config, e.g. a missing credential reference) | whole step `failed`; walk stops; all remaining steps `skipped`; not routed through `failure` per device |
| F9 | fan-out with `max_concurrency: 1` and a hanging device first | the others still run after the timeout |

F6 tells you whether a failed device takes the chunk down. If the answer differs from the table in section 6, that is a finding and should be filed, not hidden in the test.

## 7. Git round trip

All against a scratch branch (`itest/<uuid>`) that is deleted in teardown; `main` stays pristine.

| # | Test |
|---|---|
| R1 | `store-artifact` then `git-push` through a workflow; fresh clone contains the file with the exact content |
| R2 | `git-pull` then read the file via `read-from-file` and compare |
| R3 | commit message follows the template (`Backup of {timestamp}`); one commit per run for N devices (Get Backups promises exactly one) |
| R4 | second run with unchanged content: no empty commit and no error (pin the behaviour) |
| R5 | remote moved between pull and push (another clone pushed): push is rejected or rebased, and the step reports `failure` with a safe message |
| R6 | wrong token: `failure`, with no URL credentials in the stored message (`scrub_url_credentials`) |
| R7 | two runs at once on the same repository: the per-repository lock serializes them (`git_repo_lock`) |
| R8 | Git Files page API: read, edit (commit and push), history, compare on the same scratch branch |

R7 needs the Redis lock. Run it only where `MANUS_REDIS_HOST` is set, like the existing cache test.

## 8. More test ideas

Roughly ordered by value for effort.

1. **Gallery import and dry validation.** Import every gallery file through the real import path and run `WorkflowValidationService`. No devices needed. Catches contract drift immediately.
2. **Gallery run: Get Backups** (L2). Real run on the three devices; assert one commit with 6 files; assert the statistic rows and the notification row.
3. **Gallery run: Get Backup of Single Device, Simple Run Command on Device, Check VTY, Get Device and Update Attributes, Update Devices** (L1 or L2). `Update Devices` writes to the lab: run it only under `mutations`.
4. **Run lifecycle:** cancel a running run (owner-only rule), delete a run, retention purge, reaper finalizing a run whose worker was lost.
5. **Persistence of results:** `workflow_step_results` metadata and content are split; step output above `STEP_OUTPUT_VALUE_MAX_BYTES` becomes a marker; secrets never appear in stored results or events (grep the stored rows for the lab password).
6. **Live events:** `GET /runs/{id}/events` shows `connect_attempt`, `connect_failed`, `auth_failed` for F1/F2.
7. **Credentials:** a private credential cannot resolve in a background run (documented rule); a global one does.
8. **Nautobot writes under `mutations`:** create, update, delete of an `itest-<uuid>` device, VLAN, prefix; always removed in `finally`.
9. **Device writes under `mutations`:** set `snmp-server contact itest-<uuid>`, verify in the running config, remove it. Device-side cleanup must run even when the assertion fails.
10. **Schedules and change requests:** a one-time schedule fires and creates a run with `schedule_id`; a change request deploys its staged workflow on `manus/cr-{id}`.
11. **Startup:** `init_db` on an empty database and on one that already has the schema (idempotent); two concurrent boots (advisory lock).
12. **Auth:** login, refresh, logout bumps `token_version`, `must_change_password` 403, rate limit on login. Cheap and API-level, so it belongs to L3.
13. **RBAC gates:** a `viewer` token gets 403 on write routes and on run triggers.
14. **Proxy:** one request through Next.js `/api/proxy/*` to prove the cookie-to-header path. Only if a frontend instance is part of the lab.

## 9. Conventions to keep and to add

Keep (from the README): tests skip when a system is down, are single-process, use `--no-cov`, close every pool, and use `itest-<uuid>` names with teardown.

Add:

- **Coverage matrix.** Add `INTEGRATION_COVERAGE.md` (or a table at the end of this file) mapping each step id to the test that runs it for real. A small script can diff it against `registry.yaml` and list steps with no integration test. That list is the to-do list.
- **Failure-injection helper.** `helpers/faults.py` with `unreachable_device()`, `wrong_credential_device()`, so the matrix in section 6 stays readable.
- **Gallery loader helper.** `helpers/gallery.py`: load a gallery file, replace its credential references and repository ids with the lab fixtures, persist it. Use the existing `credential_references` section of the export format.
- **Markers by area**, not only by `postgres`: `lab_cisco`, `lab_nautobot`, `lab_git`, `hatchet`, so CI and you can run `-m "not hatchet"`.
- **Time budget.** Mark tests that wait for a timeout (`slow`); keep connect timeout and retries small through config so F1 takes seconds, not minutes.
- **Assert on codes, never on message text**, matching how the app stores failures (closed `FailureInfo` vocabulary).
- **Pin, do not guess.** If the behaviour differs from section 6 on the first real run, record the observed behaviour in the test, add a `strict_xfail` carrying a finding id (the project's existing convention), and add the item to `doc/OPEN_TODOS.md`.

## 10. Proposed phases

| Phase | Content | Needs Hatchet | Effort |
|---|---|---|---|
| P1 | Gallery import and validation; coverage matrix script; fault helpers | no | small |
| P2 | L1 failure matrix (F1, F2, F3, F4, F8) and git round trip (R1-R6) | no | medium |
| P3 | Test worker on the dev Hatchet (decision Q1), then L2 (F5, F6, F9, Get Backups) | yes | large, mostly the setup |
| P4 | L3 API smoke and auth and RBAC (items 8-13 in section 8) | partly | medium |
| P5 | Mutation tests (device config, Nautobot), schedules, change requests | yes | medium |

P1 and P2 give most of the value with no infrastructure change. P3 is the only phase with real risk.

## 11. Decisions

| # | Decision (2026-12-16) | Consequence |
|---|---|---|
| Q1 | Hatchet is part of the lab. **Local runs use the existing Hatchet** (option a); the test session starts its own worker. | P3 needs no new Docker setup locally. CI uses the same Hatchet (Q5, Q8). |
| Q2 | Failing devices come from **`get-from-list`**. | The F-matrix needs no Nautobot change. A dead Nautobot device is not needed. |
| Q3 | Confirmed: **only the failed devices are routed to `failure`; all successful devices go to `success`.** | F6 asserts this for chunked mode with a per-device step. If a real run shows a whole chunk failing, that is a bug to file. F7 (batch steps) still pins whole-chunk failure for pyATS and Catalyst Center. |
| Q4 | Connect timeout and retries are configurable. | Measured in P1: retries are a step setting (`retry_backoff_seconds`, default none); the connect timeout is **not** a step setting (fixed 30 s, `DEFAULT_TIMEOUT`). In the lab an unreachable address fails after about 4 s anyway, so no setting is needed. |
| Q5 | CI can reach the lab. | Lab tests run in CI, not only the `postgres` subset. The existing skip-when-down fixtures stay as a safety net. |
| Q6 | Every lab device may be edited. | Mutation tests are in scope (items 8, 9, F5, R-series). They keep the `itest-<uuid>` naming and teardown, because a failed run must not break the next one. |
| Q7 | Not answered: Ask the Net with a real model and browser checks stay **out of scope**. | |
| Q8 | The tests may share the dev Hatchet engine with your own work. | No separate queue or tenant. Tests must only wait for runs they created (filter by run id). |
| Q9 | The `mutations` marker and `--run-mutations` flag **stay**. | CI and the local lab command pass the flag; a machine without the lab changes nothing. |
| Q10 | The test worker **reuses** `scripts/run_worker_dev.py`. | No second worker setup to maintain. |

All questions are answered. Next step: P1 (section 10).

## 12. Status

### P1 (2026-12-16)

| Item | File | Result |
|---|---|---|
| Gallery validation | `tests/integration/test_gallery_validation.py` | 64 tests pass: export shape, node ids, edge handles against the registry, and `WorkflowValidationService` (tier 2 left out, because credential, inventory and source names depend on the database). Canvas decorations (`funnel`, `note`, `executable: false`) have no outcomes and are skipped for the handle check. |
| Coverage list | `scripts/check_integration_coverage.py` | 117 steps; **11 are run in an integration test, 106 are not**; 39 of those appear only in the gallery. `--markdown` prints a table. |
| Fault helper | `tests/integration/helpers/faults.py`, `test_faults.py` | 3 tests pass and were mutation-checked: unreachable `192.0.2.1` fails in about 4 s (`no_route`), `127.0.0.1` at once, a wrong password in about 2 s (`auth_failed`, not retryable, password not in the message). |

New optional setting: `LAB_DEVICE_HOSTS` in `backend/.env.test` (comma list; set on 2026-12-16 to the three lab devices). Default is `CISCO_DEVICE` only, so tests needing three healthy devices skip where it is not set. Nautobot lists the lab devices at `192.168.178.240`, `.241` and `.242`.

### P2, first part (2026-12-16)

Whole suite with `--run-mutations` and `LAB_DEVICE_HOSTS` set: **195 passed, 12 skipped**. All new tests were mutation-checked (the fault device made healthy, a valid config in F8, the push step removed, the right token in R6: each broke the test it should).

| Plan | Test | Result |
|---|---|---|
| F1 | `test_failure_routing.py::test_f1_...` | 3 healthy + 1 unreachable device: the three leave through `success`, the unreachable one alone through `failure`; step `partial`; its `DeviceError.failure` is `connect` / `no_route`. **Q3 confirmed against real devices.** |
| F3 | `test_f3_...` | every device fails: step `failed`, `success` empty, next step `skipped` |
| F4 | `test_f4_...` | a step on the `success` handle sees only the healthy devices, a step on the `failure` handle only the bad one |
| F8 | `test_f8_...` | a configuration error (unknown parser) fails the step and skips both handle branches; no device is routed to `failure` |
| R1, R3 | `test_git_roundtrip.py::test_r1_r3_...` | 3 devices: running configs written to a scratch branch, one `git-push`; a **fresh clone** holds the three files, none empty, and exactly **one new commit** with the templated message |
| R6 | `test_r6_...` | wrong token: `git-pull` step `failed`, the token appears nowhere in the stored output, error or failure record |

New helpers: `helpers/git_scratch.py` (`scratch_repository`: branch `itest/<uuid>` plus a repository row, both removed afterwards; `delete_remote_branch` moved here from `test_mutations_optin.py`).

The git tests carry the `mutations` marker (they push), so they need `--run-mutations`. The failure tests only read from devices and need `LAB_DEVICE_HOSTS`.

Not done yet: R2, R4, R5, R7, R8 (git), F5 (needs a post-join git step after Fan In), F6, F7, F9 (need Hatchet, P3).

### P3: fan-out through Hatchet (2026-12-16)

The tests start their own worker (`python -m hatchet.worker`, named `itest-worker`) on the **test database**, dispatch runs through `RunService.trigger_run` like the app does, and poll `workflow_runs` until the run ends. Whole suite with `--run-mutations` and `LAB_DEVICE_HOSTS`: **202 passed, 12 skipped** in about 3.5 minutes. Without `LAB_DEVICE_HOSTS` the failure and fan-out tests skip. The coverage script now lists 14 of 117 steps as run in an integration test.

| Plan | Test | Result |
|---|---|---|
| F1 | `test_fan_out_failure.py::test_f1_...` | `per_device`, 3 healthy + 1 unreachable: step `partial`; Fan In and the step after it see only the 3 survivors; one device-group row per device, only the bad one `failed`; **run `success`** (a partial step does not fail the run) |
| F6 | `test_f6_...` | `chunked`, `chunk_size: 2`, chunks `[ok1, bad]` and `[ok2, ok3]` with a per-device step: ok1, ok2, ok3 on `success`, only `bad` on `failure`; chunk 1 is `partial`, chunk 2 `success`. **Q3 confirmed: a failed device does not take its chunk down.** |
| F9 | `test_f9_...` | `max_concurrency: 1`, bad device first: the three after it still run |
| F3 | `test_f3_...` | every child fails: step `failed`, Fan In and the step after it `skipped`, **run `failed`**, all groups `failed` |
| F5 | `test_f5_...` (`mutations`) | backups with a dead device: 3 files, **1 commit** on the scratch branch, no file for the dead device; Store and Git Push ran once on the merged set |

Not covered: **F7** (a batch step fails a whole chunk). It needs a pyATS or Catalyst Center source, which the lab does not have.

How the pieces fit:

- `helpers/hatchet_worker.py`: starts and stops the worker (own cwd, data and log directories), and `foreign_active_workers()`.
- `helpers/worker_main.py`: launcher that applies the test KDF floor (see `tests/conftest.py`) so the worker can decrypt the credentials the tests seed.
- `helpers/hatchet_runs.py`: `run_and_wait(...)` returns a `FinishedRun` (run, step results, device groups; `devices(node, handle)`).
- `conftest.py`: session fixture `hatchet_worker`; marker `hatchet`; `MANUS_ITEST_SKIP=hatchet` skips it. The `HATCHET_CLIENT_*` values of `backend/.env` override the shell, because a stale token in the shell was rejected by the engine.
- `test_hatchet_worker_guard.py`: the session **fails** when another worker is active on the engine (it would receive test runs and look for them in its own database). Tested with a stand-in, not with a real second worker.

### Gallery run and Mattermost (2026-12-16)

| Plan | Test | Result |
|---|---|---|
| gallery item 2 | `test_gallery_runs.py::test_get_backups` (`mutations`) | **The shipped Get Backups workflow runs unchanged** through Hatchet on the three lab devices: every step `success`, one device group per device (all `success`), `configs/CityA/<device>.running.cfg` and `.startup.cfg` for each (6 files, none empty) in a fresh clone of the scratch branch, **one** commit `Backup of <timestamp>`, `backup_checked` rows for the three devices (Store in DB), and the closing post `Backup of 3 devices finished` read back from the Mattermost channel |
| F10 | `test_fan_out_failure.py::test_f10_...` | `notify-on-error` on the `failure` handle of `run-command` (fan-out, 3 healthy + 1 unreachable): exactly **one** post, `<marker> itest-unreachable failed at run-command`; nothing for the healthy devices |

`helpers/gallery.py` changes only references that exist on the author's system: credential name, Nautobot source id, git repository id, the saved inventory (replaced by the same filter inline: tag `lab`) and the Mattermost source, team and channel. No step is dropped.

Mattermost: `MATTERMOST_URL`, `_TEAM`, `_CHANNEL`, `_USERNAME`, `_PASSWORD` in `backend/.env.test`. The session logs in once (`helpers/mattermost.py`), uses the session token as the source's credential (seeded into the test database), and reads the channel back with `posts_since`, so a test proves a post arrived instead of trusting the step's status. **Every full run posts about two messages to the lab channel `manus/manus`** (the Get Backups closing message and the F10 error message). `MANUS_ITEST_SKIP=mattermost` skips these tests.

More gallery workflows (same file, same loader):

| Workflow | Result |
|---|---|
| `simple-run-command-on-device` | **Two deviations**, both stated in the test: the author left its only command step disabled in the file (switched on with `enable=`), and it parses with TTP, a container the lab lacks (`parser: textfsm`). Then: all steps and groups `success`, and `show version` parsed for all three devices. |
| `get-device-and-update-atributes` | As shipped: `get-device-location` finds the State of each device (CityA is under State A) and all three take the `State A` route. Its `update-attribute` step is **disabled in the file**, so it does not run; the test asserts that. |
| `check-backup-age` | After a Get Backups run on the same scratch repository: all three devices take `unmatched`, **no post**. With the marker backdated three days: all take `too_old`, one post each (`The backup of <device> is 3 days old!`). With no marker at all: all take `no_marker`, one post each (`... could not be checked ...`). Mutation-checked (marker one hour old). |

### Device writes (2026-12-16)

`test_gallery_device_writes.py` (`mutations`, `hatchet`). The desired state of both workflows is a **Nautobot config context** that the test creates for the three devices and deletes afterwards (`helpers/nautobot_context.py`, weight 5000; the lab's own contexts are not assigned to any device and are untouched). The loader also creates the workflows' templates in the test database and maps the credential names (`cisco - noc`, `shared-secret`).

| Test | What it does | Result |
|---|---|---|
| `set-snmp-config-cc`, dry run | The shipped graph (its deploy step has `dry_run: true`) | The dry run lists exactly what a real run would send: remove `snmp-server user noc nocgroup v3` (lab-2), `snmpuser` (LAB), the `snmpcommunity` community (lab-2, switch), then add the new user last. Nothing on the devices changes. One "Configured 1 devices {x}" post per device. |
| `set-credentials`, dry run with `remove_other_users: "true"` | Shipped dry run | Would add the user and **remove every other local user, `noc` included**. The decrypted password is stored as `***REDACTED***`, never in clear. |
| `set-credentials`, real, `remove_other_users: "false"` | `dry_run` switched off (stated in the test) | The new user exists on all three devices, the others are unchanged, the test removes the user in `finally`. Mutation-checked. |
| `set-credentials`, real, 38-character password | Strict `xfail` (**IT-01**) | IOS refuses it on two devices, the step reports `success` for all three. See `doc/OPEN_TODOS.md`. |

**What is not run for real, and why.** The SNMP template removes SNMPv3 users and SNMPv1 communities that are not in the desired list. The lab has `snmpuser` (.240), `noc` (.241) and the community `snmpcommunity` (.241, .242). The app does not know the SNMPv3 passwords, so a test could not put them back. The credentials workflow with `remove_other_users: "true"` would remove `noc`, the login the app uses. Both stay dry runs. After the tests the devices hold the same users, SNMP users and communities as before (checked).

Numbers: whole suite with `--run-mutations`: **210 passed, 12 skipped, 1 xfailed** in about 6 minutes. The coverage script counts 29 of 117 steps as run in an integration test (steps of a gallery workflow that a test runs are included).

Findings from P3:

1. **A shell-exported `HATCHET_CLIENT_TOKEN` was invalid** (224 characters against 500 in `backend/.env`) and made the worker fail with `UNAUTHENTICATED`. `core.config` does not let `.env` override the environment. The integration `conftest.py` now forces the `HATCHET_CLIENT_*` values of `backend/.env`. Worth knowing for the dev stack too: where the shell value comes from is not known.
2. **A run with a failed device ends `success`** when the step is `partial`. The run is `failed` only when a step has no successful device at all, or a step is skipped because every device was lost. This matches the documented rule, but it means a dashboard that looks only at run status does not show single-device failures.
3. The test worker shares the engine and Redis of the dev stack (decision Q8). `foreign_active_workers()` makes sure the dev worker is stopped.
4. A fan-out test takes about 15 to 30 s (worker start once per session, about 10 s; the unreachable device about 4 s).

Still open: R2, R4, R5, R7, R8 (git), P5 (schedules, change requests, Nautobot writes), the remaining gallery workflows that the lab can serve (`check-vty`, `get-backup-of-single-device`, `set-snmp-config-cf`; the others need Batfish, pyATS, CheckMK agents or Nautobot jobs), and everything from P4 and P5.

### P4: the API, auth and RBAC (2026-12-16)

The real FastAPI app runs **in-process** on the test database (`api_client` in `conftest.py`: Starlette `TestClient` with the lifespan, so startup, routers, dependencies and services are the production ones; no port). Every test makes its own user with a known password (`helpers/api.py::lab_user`, deleted afterwards), so the seeded `admin`, which must change its password, is never touched.

| File | Tests | What it pins |
|---|---|---|
| `test_api_auth.py` | 8 | login returns a working token; a wrong password and an unknown user give the **same** answer; missing and junk tokens get 401; an inactive user cannot log in; **forced password change** (403 `password_change_required` on everything but `/auth/me` and change-password, weak password refused, old token revoked, old password dead); **logout is global** (every token of the user ends); refresh gives a working session |
| `test_api_rbac.py` | 17 | a 13-row matrix anonymous / viewer / admin over reads, writes and admin routes (the viewer's 403 and the admin's 422 / 404 show the gate comes first); **P1** an admin cannot change their own roles; a viewer cannot make themselves admin; a **deny override beats the role grant** and removing it restores access, without a new token; a viewer cannot delete an admin |
| `test_api_login_limits.py` | 3 | after 20 failed logins the 21st gets 429, and a **correct** password is refused too; successful logins never use up the budget |
| `test_api_smoke.py` (`hatchet`) | 1 | **the app over HTTP**: health, create a workflow, validate it (no findings), a viewer's run is refused (403), the admin's run goes through Hatchet to the test worker (three lab devices and one dead one): run `success`, steps `list` / `cmd` (`partial`) / `join`, one device group per device with only the dead one `failed`, the live events (`connect_failed` for the dead device, `connected` for the others); a viewer may read the run of a **public** workflow and list its runs but not delete it; the admin deletes run and workflow, both then 404 |

Mutation checks (each broke the tests that should break): logout without revocation; every permission check passing (9 failures in the matrix and the smoke test); per-user overrides ignored; a rate limiter that never refuses. The rate-limit tests clear the IP key before and after (all clients share `testclient`, so a spent budget would lock every later login for a minute).

Findings from P4:

1. **A killed test session can poison the next one.** A run left on the shared Hatchet engine names a run id; the test tables restarted their ids at 1 after every test, so the next session's run 1 met the stale task and the app answered "The run was delivered to a worker twice; it was not executed again so that no device is configured twice". That is the app doing the right thing, but the test setup must not allow it. Fixed in the test setup: `clean_tables` no longer uses `RESTART IDENTITY`; the `hatchet_worker` fixture moves the run-id sequence past the current Unix time; the domain tables are emptied at session start (a half-finished session left a workflow that blocked re-seeding its credential). Reproduced and checked: a mutated run that leaves a started run behind, then a clean run right after, passes.
2. **A killed session leaves its `itest-worker` running** (SIGTERM did not stop it; it needed `kill -9`). The guard now also reports an active `itest-worker` before a session starts its own, so an orphan is found instead of competing silently.
3. The run of a **private** workflow is not readable by a viewer (403), as the visibility rule says; a public one is (tested).
4. Not covered: the Next.js proxy (`/api/proxy/*` cookie-to-header path). It needs the frontend, which is not part of the test setup.

Numbers: whole suite with `--run-mutations`: **240 passed, 12 skipped, 1 xfailed** in about 7 minutes (the 12 skips are the same as before P4).

### P5: change requests and schedules (2026-12-16)

**Change requests** (`test_change_requests.py`, `mutations`, `hatchet`; helper `helpers/change_requests.py`). A stage workflow (`get-from-list` for the three lab devices, `render-jinja-template`, `open-change-request`) runs through the API; the deploy workflow is `from-change-request` plus `notify-mattermost`, so **no device is configured**: the pipeline is tested, not a config push (a real push with `upload-config` + `merge-config` would be the next step; the lab devices accept it, but the contact line it would change has to be restored).

| Test | Result |
|---|---|
| staging | status `staged`; branch `manus/cr-<run id>` on top of the base branch with **one** commit and one `.cfg` per device; the recorded commit is the branch tip; `diff_stats` 3 files / 3 additions; the diff endpoint returns the rendered lines; the base branch is untouched |
| approve | `deploying`, then a deploy run (as the approver) that ends `success`; the change request ends `deployed` (`approved_via: ui`, approver recorded); the Mattermost post arrives |
| second approval | 409, and exactly one deploy run exists |
| reject | `rejected` with the reason, no deploy run, a later approve is 409 |
| viewer | may read the change request and its diff, gets 403 on approve and reject (mutation-checked) |
| **pinned commit** | a commit pushed to the branch after the review stops the deploy: run `failed`, the change request `failed` with `deploy_error`, no post. The unmoved case above is the control |

**Schedules** (`test_schedules.py`, `hatchet`). The tests use a workflow that needs no lab device, and start the **background-tier worker** (`hatchet.dynamic_worker`, named `itest-background-worker`) themselves, after the schedule exists, because it registers the published workflows at its start.

| Test | Result |
|---|---|
| create, edit, delete a cron schedule | stored enabled; the engine holds `workflow-<id>-schedule-<n>` while it exists and nothing after the delete |
| invalid schedules | bad cron expression, missing cron, past `run_at`: all 400 with a clear message, **nothing registered on the engine** |
| viewer | 403 on list, create, run now and delete (mutation-checked) |
| run now | 202; the run is `scheduled` with `workflow_runs.schedule_id` set, ends `success`; the schedule is left alone (`last_triggered_at` empty, still enabled) |
| one-time schedule | fires at `run_at` (20 s later), one run, `scheduled`, `schedule_id` set; the schedule is then **disabled** with `last_triggered_at` set |
| fire-time re-check | the creator is deactivated **directly in the database** (no service disables the schedule first): at its fire the schedule is disabled and **no run starts**. The one-time test with an active creator is the control |
| deactivating / deleting the creator | the schedule is disabled / removed (through the users API) |

Notes:

- `schedule_id` is not part of the run response; the tests read it from the database.
- A killed run can leave a cron entry on the engine. The tests delete the schedules they created in `finally`, and any `workflow-<id>-schedule-*` entry of their own workflow if the delete did not. The engine of `backend/.env` holds other entries that are not the tests' (they are not touched).
- Worker and app share one data directory in the tests (the worker's), so artifacts such as the change request diff can be read through the API. In production both share a volume.
- A workflow created through the API without the defaults the UI fills in can fail at run time (`open-change-request` without `content_source` said "content_source '' must be one of ..."), although `POST /workflows/{id}/validate` found nothing. Not a defect for the UI, but worth knowing for API users and AI-written workflows (**IT-03**, observation).

Still open from P5: a real config push through a change request (git tests R2, R4, R5, R7, R8 are done).

**Nautobot writes** (`test_nautobot_writes.py`, `mutations`; helper `helpers/nautobot_rest.py`). Linear workflows through `StepRunner` against the lab Nautobot; every device is `itest-<uuid>` and is deleted in `finally` (the helper refuses any other name); the three lab devices are never changed. What a step did is checked in Nautobot over REST.

| Test | Result |
|---|---|
| lifecycle | `exists-in-nautobot` sends the new device to `non_existing`; `add-to-nautobot` creates it with the lab's role, status, location, device type and platform; the second `exists-in-nautobot` sends it to `exists`; `update-nautobot-device` overwrites the serial; Nautobot holds exactly that; after the cleanup the device is gone |
| dry run | `add-to-nautobot` with `dry_run` reports `would_create_device` and creates **nothing** (mutation-checked: a real create fails the test) |
| unknown value | a location Nautobot does not know fails **that device** (`failed`, message names the location) and creates nothing |
| mixed update | two real devices and one that does not exist: the two are updated, only the missing one leaves through `failure` (`not_found`), the step is `partial`, and an update never creates a device. The Q3 contract again, for a write step |

Observation **IT-04**: the unknown location is recorded as `code: valueerror`, failure kind `internal_error` (phase `internal`). It is a data problem of one device, not an internal error; the closed failure vocabulary has no code for it. The test pins the placement and the message, not the code.

A probe that left its database session open hung the next fixture teardown (`TRUNCATE` waits for the open transaction). `conftest.py` documents this; any test that opens a session itself must close it.

Numbers: whole suite with `--run-mutations`: **259 passed, 12 skipped, 1 xfailed** in about 10 to 12 minutes (it was 7 before P5: each fan-out, change-request and schedule test waits for real runs, and the one-time schedules wait for their fire time). 34 of 117 steps run in an integration test.

### The rest of the git tests: R2, R4, R5, R7, R8 (2026-12-16)

All on scratch branches `itest/<uuid>` (deleted afterwards); "someone else" pushes through a separate clone (`helpers/git_scratch.py::push_files`).

| Plan | Test | Result |
|---|---|---|
| R2 | `test_git_roundtrip.py::test_r2_...` | a JSON file pushed by someone else is fetched by `git-pull` and read by `read-from-file` into the attribute `data`, with the exact content |
| R4 | `test_r4_...` | a second run that writes the **same** content succeeds and adds **no commit** (no empty commit, no error). Mutation-checked: different content in the second run adds a commit and fails the test |
| R5 | `test_r5_...` | a local commit that is not pushed yet, then someone else pushes to the same branch: `git-push` **fails that device** (`[rejected] (fetch first)`, failure kind `push_rejected`, hint `pull_first`, code `git_operation_failed`), the other person's commit is still on the remote and the local commit was not forced through. Mutation-checked: without the other push the same step succeeds |
| R7 | `test_git_lock.py` (`hatchet`) | **four runs started together**, each writing to its own subdirectory and pushing to the same repository: all four succeed, the remote gets exactly four commits in a straight line (no merge commits) and all four files. With the lock switched off (no usable Redis, lock not required) the runs fail in the store and push steps, so the test does depend on the lock |
| R8 | `test_git_files_api.py` (8 tests) | the Git Files API on a scratch branch: tree, listing with last commit, file content, history (`new`), glob search; **edit** commits and pushes with the repository's author and the suffix "Edited in Auxilium Manus by <user>", the history then shows `edit` then `new`; an edit on a **stale `base_commit` is 409** and does not overwrite; a new file needs no base commit; a **viewer reads but gets 403 on edit** (mutation-checked); paths outside the repository (`../x`, `/etc/passwd`, `a/../../x`) are refused for read and write |

Not tested: the repo lock held by someone else past its 90 second acquire timeout (the caller then fails with `repo_locked`): it would make the test wait 90 seconds.

**A lesson about mutation checks:** two of my first mutation runs here passed because the formatter had re-wrapped the code my search string expected, so no mutation was applied. A mutation check only counts when the mutated text is verified to be in the file; the two were redone with that check and both were then caught.

Observation **IT-04** again: `store-artifact` with a missing `source_step_node_id` does not raise a config error; it fails each device with `code: valueerror`, kind `internal_error`.

### More gallery workflows (2026-12-16)

`test_gallery_more.py` (`hatchet`, `mutations`), same loader and rules as before. The loader now also carries a workflow's `static_attributes` and `run_and_wait` takes `run_inputs`.

| Workflow | Result |
|---|---|
| `check-vty` | the configs are pushed to a scratch branch by "someone else": one secured (`access-class` naming an existing list), one without any `access-class`, one naming a list that does not exist. The workflow reads them from git and posts **only** for the two unsecured devices (`VTY of device <name> is not secured.`); the secured one is not reported (mutation-checked) |
| `get-backup-of-single-device` | the device comes from a run input (`name,ip,driver` lines). Input: one real device and one Nautobot does not know. Result: run `success`; `get-nautobot-attributes` is `partial` (the unknown device fails there, the real one not); only the real device's two files are in git, **one** commit, one `backup_checked` marker, "Backup of 1 devices finished" and a failure post. Mutation-checked: without the unknown device the `partial` assertion fails |
| `set-snmp-config-cf` | the desired SNMP user comes from a YAML file in git (key = the device's `snmp_credentials` custom field). Dry run (as shipped). **With the entry:** the same reconcile as the custom-context variant, new user last, the old users and communities removed where they exist. **Without an entry for the key:** no SNMPv3 line at all (existing users stay), only the SNMPv1 community is removed, and a device with nothing to change is not deployed. The devices are unchanged afterwards. Mutation-checked (a different password in the file) |

**IT-05 (found, strict `xfail`):** the failure post of `get-backups` and `get-backup-of-single-device` is `Failed to get configs from {device_name}`. `notify-mattermost` knows `{devices}`, `{device_count}` and `{device.name}`, not `{device_name}`, so the post reads `Failed to get configs from ` with **no name**. The set-snmp-config workflows have the same in `Failed to get the device of {device_name}`. The fix is a one-word edit of the gallery files (`{devices}`); `test_the_failure_post_names_the_device_that_failed` expects `Failed to get configs from itest-ghost` and turns red when it is fixed (remove the marker then). Not changed here: the gallery files are yours.

Numbers: whole suite with `--run-mutations`: **274 passed, 12 skipped, 2 xfailed** in about 13 minutes. 39 of 117 steps run in an integration test; the 14 that are only in the gallery need Batfish, pyATS, CheckMK agents, Nautobot jobs or the Catalyst Center.

### Findings

1. **10 existing integration tests failed** (baseline run: 10 failed, 104 passed, 9 skipped). They compared against a 120-device baseline that the lab does not hold (the `devices:` list in `tests/nautobot-baseline.yaml` was empty).
   **Fixed (decision 2026-12-16):** the baseline file now lists the three lab devices, and the Nautobot tests were rewritten against them. They use only those three devices plus one device that does not exist (a made-up id, never created in Nautobot). Whole non-mutation suite after the change: **188 passed, 9 skipped**.
   Behaviour pinned for the non-existing device: a bulk read (`resolve_devices_by_ids`, name search) drops it; a detail read (`get_device_details`, `get_device_attributes`) raises `ValueError("... not found in Nautobot")`; `get-nautobot-attributes` with two lab devices and one missing routes **only the missing one** to `failure` (code `not_found`, status `FAILED`) and the lab devices to `success`. With only missing devices, `success` is empty. This is the Q3 contract, now shown against a real Nautobot.
2. **No retry or connect-timeout setting is needed** for the failure tests, see Q4.
3. **F2 changed**, see section 6.
4. **`StepRunner.execute_all` leaves `WorkflowRun.status` at `pending`** (checked in P2). The in-process tests can therefore assert step statuses and per-handle devices, but not the run status; the run status needs the Hatchet path (P3). The existing end-to-end test accepts any status for the same reason.
5. **`tests/nautobot-baseline.yaml` is in `.gitignore`** and stays there (decision 2026-12-16: it describes the private lab and must not go to the public repository). It exists only on the lab machine. In a clone without it, the Nautobot inventory tests skip with the message "nautobot-baseline.yaml missing". A CI runner that should run them needs the file placed there from outside the repository.
6. Not done: the gallery test was not mutation-checked (the `test_faults.py` tests were).
