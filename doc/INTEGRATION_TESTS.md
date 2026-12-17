# Integration Tests: Maintainer Guide

The integration suite answers one question: **does the app work against real systems?** Unit tests (81 % ratchet) prove the logic with fakes. This suite proves three things against a lab:

1. **Smoke:** the stack is up and real workflows run from start to finish (in-process, through Hatchet, and over HTTP).
2. **Failure semantics:** when one device misbehaves, exactly that device is routed to `failure` and the rest finish. This holds for per-device steps, chunked fan-out and write steps (the "Q3 contract" in `doc/WORKFLOW-STEPS.md`, "Which exit to use").
3. **Round trips:** what is written to git, Nautobot or the database can be read back.

Last full run (2026-12-16): **275 passed, 12 skipped, 1 xfailed**, about 13 minutes. Since then: the push test (2 cases) was added and the `xfail` of IT-01 and IT-06 removed, each run on its own; the full run has not been repeated. Details of the setup and markers: `backend/tests/integration/README.md`.

**Not covered:** the Next.js proxy (`/api/proxy/*`, needs the frontend); the repo lock held by someone else past its 90 s timeout; F7 (a batch step fails a whole chunk; needs a pyATS or Catalyst Center source); 14 gallery-only steps that need Batfish, pyATS, CheckMK agents, Nautobot jobs or Catalyst Center; a configuration *replace* through a change request (the push by merge is tested).

## 1. Run it

From `backend/`, venv active. **Stop the development Hatchet worker first**: the suite shares the engine and fails when another worker is active.

```bash
python -m pytest tests/integration --no-cov -q -rfx --run-mutations   # whole suite
python -m pytest tests/integration -m "not hatchet" --no-cov -q        # without Hatchet
python scripts/check_integration_coverage.py                           # steps with no integration test
```

- Always name `tests/integration` (`testpaths` is `tests/unit`), always `--no-cov`, never `-n auto` (one lab, one `manus_test` schema).
- Markers: `integration` (all), `postgres` (needs only a Postgres server), `hatchet` (starts a test worker), `mutations` (writes to the lab, needs `--run-mutations`).
- `MANUS_ITEST_SKIP=<areas>` skips lab areas: `nautobot`, `git`, `cisco`, `vault`, `hatchet`, `mattermost`. A typo fails the run. Without `LAB_DEVICE_HOSTS` (three devices) the failure and fan-out tests skip.
- **CI runs only `-m postgres tests/integration`** (`backend-ci.yml`, job `integration-postgres`). The lab tests run on the maintainer's machine.
- A full run posts a few messages to the lab Mattermost channel. `MANUS_ITEST_SKIP=mattermost` avoids that.

## 2. The lab

Three Nautobot devices that are also the SSH targets, Postgres `manus_test` (guarded by the `_test` suffix), Gitea, Hatchet and Redis (shared with the dev stack), a Mattermost server. **All values live only in `backend/.env.test` (gitignored); never copy them into docs, tests or memory.** `backend/tests/nautobot-baseline.yaml` lists the three devices and stays gitignored on purpose (it describes the private lab); without it the Nautobot inventory tests skip.

The lab may be changed, but every object a test creates is named `itest-<uuid>` (scratch git branches `itest/<uuid>`) and is removed in `finally`, because a leftover breaks the next run. The three lab devices themselves are never changed except by a test that restores them.

## 3. Layers

All under `backend/tests/integration/`.

| Layer | Modules | What they prove |
|---|---|---|
| L0 services and steps | `test_nautobot_inventory`, `test_git_service`, `test_workflow_steps_{netmiko,nautobot,git}`, `test_vault_integration`, `test_run_persistence`, `test_repositories_crud`, `test_db_bootstrap` and the `*_pg` modules | one service or step against the real system |
| L1 in-process runs (`StepRunner`) | `test_failure_routing`, `test_nautobot_writes`, `test_git_roundtrip`, `test_workflow_run_end_to_end` | whole graphs; failure placement (F1, F3, F4, F8); Nautobot create / update / dry run; git R1-R6 |
| L2 through Hatchet (`hatchet`) | `test_fan_out_failure`, `test_git_lock`, `test_schedules`, `test_change_requests`, `test_change_request_push`, `test_gallery_*` | per-device and chunked fan-out (F1, F3, F5, F6, F9, F10); four concurrent pushes through the repository lock; cron and one-time schedules; change request stage, approve, reject and commit pin; a **real push** (`from-change-request` + `upload-config` + `merge-config`) that changes `snmp-server contact` on the three devices and puts it back; `test_double_delivery`: a second engine run for a run that is still executing must leave it alone (one healthy device plus the unreachable address held by a retry back-off, about 40 s) |
| L3 the app over HTTP (in-process `TestClient`) | `test_api_auth`, `test_api_rbac`, `test_api_login_limits`, `test_api_smoke`, `test_git_files_api` | login, forced password change, global logout, role and override rules, login rate limit, one full run over HTTP, the Git Files API |
| Gallery | `test_gallery_validation` (every shipped workflow validates), `test_gallery_runs`, `test_gallery_more`, `test_gallery_device_writes` | shipped workflows run on the lab as the author wrote them; every deviation is stated in the test |
| Guards | `test_faults`, `test_hatchet_worker_guard`, `test_seed_fixtures` | the fault helper, the "another worker is active" guard, the seed fixtures |
| Opt-in writes | `test_mutations_optin` | scratch-branch `git-push` and the remaining write scaffolds |
| Opt-in worker loss | `test_worker_loss` (`MANUS_ITEST_WORKER_LOSS=1`) | SIGKILLs the whole test-worker process tree during a fan-out run of two unreachable devices (no lab device is touched), waits for the engine (about 30 s), starts a worker again and checks: the run ends `failed` ("worker stopped"), the device groups end `failed`, the engine ran each task once (`max_reassignments_allowed=0`: the children fail with "maximum reassignment count"). About 40 s; it kills a process, so it never runs by default |

Helpers (`helpers/`): `env` (typed `.env.test` values), `aio` (one persistent event loop for sync tests), `seed`, `workflows`, `api` (`lab_user`, throwaway users), `faults` (`unreachable_device`, wrong credential), `devices` (read a device's running config over SSH, restore a config line, delete or look up a file), `gallery` (load a shipped workflow and replace only the references that exist on the author's system), `git_scratch` (scratch branch plus repository row, `push_files` for "someone else pushes"), `hatchet_worker` / `worker_main` (start and stop the test worker), `hatchet_runs` (`run_and_wait`), `change_requests`, `nautobot_context`, `nautobot_rest`, `mattermost` (log in, read the channel back).

Coverage: `scripts/check_integration_coverage.py` lists steps no integration test runs (117 steps: 39 run, 78 not, 14 of those only in the gallery).

## 4. Conventions

- A system that is down means `pytest.skip` (the `require_*` fixtures), never a hard failure.
- **Assert on codes and placement, not message text** (the app stores a closed `FailureInfo` vocabulary).
- **Pin, do not guess.** When the behaviour differs from the documented rule, record the real behaviour, add a `strict` `xfail` that carries the finding id, and add the item to `doc/OPEN_TODOS.md`.
- Every test that builds a `DeviceSessionPool` / `StepRunner` closes it in `finally`; every test that opens a DB session closes it.
- Prove a post or a write by reading it back (the Mattermost channel, a fresh git clone, Nautobot over REST), not by trusting the step status.
- **Device writes only when the test can restore them.** The SNMP and credentials workflows run as dry runs on purpose: a real run removes SNMP users the app cannot recreate and the login the app uses.
- Do not edit `contributing-data/workflow-gallery/*.json` from a test or without being asked; report the problem and pin it.
- Credentials and lab IPs never go into the repository.

## 5. Findings

| Id | What | State |
|---|---|---|
| IT-01 | a device that refuses a config line (`% Invalid Password length ...`) was reported as `success` | **fixed**: `output_check.py` has an `invalid_value` marker for `% Invalid ...` lines (after the specific `invalid_input` ones); unit tests plus `test_set_credentials_does_not_report_success_for_a_refusing_device` (the L2 switch accepts the long password and stays on `success`, the other two now leave through `failure`) |
| IT-02 | SNMP passwords from a config context were stored in clear text in a dry run's step output | **fixed**: `redact_secrets_in_data` also scrubs the value of every secret-named key in the data from the other strings of that data; unit tests, and the SNMP dry-run tests assert that neither the passwords nor the community string are stored |
| IT-03 | a workflow created over the API without the UI's defaults can fail at run time although `/validate` finds nothing (`open-change-request` without `content_source`) | observation |
| IT-04 | a data error of one device (unknown location, missing `source_step_node_id`) is recorded as `code: valueerror`, kind `internal_error` | observation; tests pin placement and message, not the code |
| IT-05 | the failure posts of the gallery workflows used `{device_name}`, which renders as nothing | **fixed** by the maintainer in all four files (now `{devices}`) |

| IT-06 | `upload-config` with `verify_content` assumed the device appends one newline to an uploaded file (true on classic IOS); the lab's IOS-XE on Linux images store the bytes as sent, so a correct upload ended `verify_failed` | **fixed**: for `cisco_ios` / `cisco_xe` either digest (with or without the newline) matches; unit test plus both cases of `test_change_request_push.py` |

Not exercised: the SNMP workflows' failure message ("Failed to get the device of ...") needs a device that fails at `get-device-configs`.

## 6. Behaviour the suite pinned

- A run whose step is `partial` ends **`success`**; a run fails only when a step has no successful device or a step is skipped because every device was lost. A dashboard that looks only at run status does not show single-device failures.
- A failed device does not take its chunk down (chunked mode, per-device step). A batch step (pyATS, Catalyst Center) would fail the whole chunk (F7, not testable in this lab).
- `StepRunner.execute_all` leaves `WorkflowRun.status` at `pending`; only the Hatchet path derives the run status.
- The connect timeout is not a step setting (fixed 30 s); an unreachable `192.0.2.x` address fails after about 4 s in the lab.
- A change request deploys the commit that was reviewed: a commit pushed to its branch afterwards stops the deploy.
- A schedule re-checks its creator at every fire; a deactivated creator disables it and no run starts.

## 7. Open work

None of the findings is open. Optionally a test of the SNMP workflows' failure message with a dead device in the list; the full suite has not been re-run since IT-01, IT-02 and IT-06 were fixed (about 13 minutes).

## 8. Traps

- A test that opens its own DB session must close it, or the next fixture's `TRUNCATE` waits forever.
- A mutation check counts only if the mutated text is really in the file (a formatter re-wrap made checks pass without a mutation); check the diff. `ruff --fix` also deletes imports a test adds later.
- Run ids must not repeat across sessions: a killed session leaves tasks on the shared engine and the app then treats one of the two as a duplicate delivery and skips it. `clean_tables` does not restart identities (do not add `RESTART IDENTITY` back) and the `hatchet_worker` fixture moves the run-id sequence past the current Unix time.
- A killed pytest can leave an `itest-worker` running (it may need `kill -9`; stop it by PID). The guard reports an active one.
- A shell-exported `HATCHET_CLIENT_TOKEN` can be stale; the integration `conftest.py` forces the `HATCHET_CLIENT_*` values of `backend/.env`.
- The workers need the test KDF floor: they start through `helpers/worker_main.py`.
- The rate-limit tests share the client address `testclient`; they clear its key before and after, or every later login is locked for a minute.
- The lab devices have **no `flash:`** (the file system is `unix:`) and **SCP is off**; `upload-config` needs `ip scp server enable`. The push test enables it and restores it. `file_exists` raises on a refused `dir` instead of reading it as "present" (a wrong file system first made it look like the file was still there after the delete).
- Do not start a second pytest run on the shared lab while one is running.
- Schedules: start the background-tier worker (`itest-background-worker`) after the schedule exists, because it registers published workflows at its start. A killed run can leave a `workflow-<id>-schedule-*` entry on the engine; the tests delete their own.
