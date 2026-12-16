# Integration tests

Heavy tests against real network devices and/or live external services
(Nautobot, Gitea, Postgres, a Cisco IOS device).

**Not run by default.** Plain `pytest` from `backend/` only collects `tests/unit`
and never touches the 81% coverage ratchet.

## What it covers

| Area | Modules | Targets |
|------|---------|---------|
| 1 — Nautobot inventory | `test_nautobot_inventory.py` | `services/sources/nautobot/*`, `get-nautobot-*` |
| 2 — Git service | `test_git_service.py` | `services/git/*` |
| 3 — Database | `test_db_bootstrap.py`, `test_repositories_crud.py`, `test_run_persistence.py` | `core/database.py`, `migrations/auto_schema.py`, repositories, run persistence |
| 4 — Workflow steps | `test_workflow_steps_{netmiko,nautobot,git}.py` | executors that depend on external services |
| 5 — OpenBao / Vault | `test_vault_integration.py` | `services/vault/*`, `CredentialsService` vault dispatch |
| cross-cutting | `test_workflow_run_end_to_end.py` | `StepRunner.execute_all` |
| API (in-process app) | `test_api_auth.py`, `test_api_rbac.py`, `test_api_login_limits.py`, `test_api_smoke.py` | login, tokens, forced password change, logout, refresh, the role / override rules, the login rate limit, and one full run over HTTP (create, validate, run through Hatchet, read, delete) |
| failure and fan-out | `test_failure_routing.py`, `test_fan_out_failure.py`, `test_faults.py` | one device fails, only that device leaves through `failure` (in-process and through Hatchet) |
| gallery | `test_gallery_validation.py`, `test_gallery_runs.py`, `test_gallery_more.py`, `test_gallery_device_writes.py` | every shipped workflow validates; several run for real on the lab |
| change requests and schedules | `test_change_requests.py`, `test_schedules.py` | stage, review, approve, deploy and the commit pin; cron and one-time schedules, run now, fire-time checks (they start the background-tier worker) |
| Nautobot writes | `test_nautobot_writes.py` | create, look up, update a device through the steps; dry run; a bad value; one missing device among several (checked over REST, devices deleted afterwards) |
| git | `test_git_roundtrip.py`, `test_git_files_api.py`, `test_git_lock.py` | write, commit, push, read back from a fresh clone; the same content twice; a rejected push; the Git Files API (edit, stale base commit, permissions, path escape); four concurrent pushes through the repository lock |
| guards | `test_hatchet_worker_guard.py`, `test_seed_fixtures.py` | the "another worker is active" guard, the seed fixtures |
| opt-in writes | `test_mutations_optin.py` | scratch-branch `git-push` and the remaining write scaffolds |

The maintainer guide (layers, helpers, findings IT-01..IT-05, traps, open work) is
`doc/INTEGRATION_TESTS.md`.

## Setup

1. Copy / edit `backend/.env.test` (gitignored). Required keys:

   | Key | Purpose |
   |-----|---------|
   | `DATABASE_HOST` / `DATABASE_PORT` / `DATABASE_NAME` (`*_test`) / `DATABASE_USERNAME` / `DATABASE_PASSWORD` | test Postgres — canonical names `core/config.py` reads |
   | `DATABASE_MAINTENANCE_NAME` | DB used to `CREATE` / `DROP` the test DB (`postgres`) |
   | `ENV=development` | relaxes production secret guards for the lab |
   | `SECRET_KEY` | JWT signing (any value while `ENV=development`) |
   | `ALLOW_LOOPBACK_SOURCE_URLS=true` | **mandatory** — Nautobot `:8080` / Gitea `:3030` are loopback |
   | `ALLOW_NETMIKO_ARBITRARY_HOSTS=true` | allow SSH to the lab device |
   | `NAUTOBOT_HOST` / `NAUTOBOT_TOKEN` / `NAUTOBOT_VERIFY_SSL` | Nautobot lab instance holding the three devices of `tests/nautobot-baseline.yaml` |
   | `GIT_TEST_REPO_URL` / `GIT_TEST_REPO_TOKEN` / `GIT_TEST_REPO_BRANCH` / `GIT_TEST_REPO_VERIFY_SSL` | Gitea lab repo |
   | `CISCO_DEVICE` / `CISCO_DEVICE_USERNAME` / `CISCO_DEVICE_PASSWORD` | Cisco IOS lab device |
   | `MATTERMOST_URL` / `MATTERMOST_TEAM` / `MATTERMOST_CHANNEL` / `MATTERMOST_USERNAME` / `MATTERMOST_PASSWORD` (optional) | lab Mattermost for the notification tests. The session logs in and uses the session token; the tests **post to the channel** (about two messages per full run) and read it back. Skipped when unset or with `MANUS_ITEST_SKIP=mattermost` |
   | `LAB_DEVICE_HOSTS` (optional) | comma list of the working lab devices (all reachable with `CISCO_DEVICE_USERNAME` / `_PASSWORD`). The failure and fan-out tests need three; they skip with fewer. Default: `CISCO_DEVICE` only |
   | `MANUS_ITEST_SKIP` (optional) | comma-separated lab areas to skip, e.g. `vault,cisco`. Valid: `nautobot`, `git`, `cisco`, `vault`, `hatchet`, `mattermost`. A typo fails the run. Use it when a lab system is offline or its credentials are wrong |
   | `MANUS_REDIS_HOST` (optional) | enables the bulk-device-cache test |
   | `VAULT_ADDR` / `VAULT_TOKEN` (optional) | OpenBao for `test_vault_integration.py`. `VAULT_TOKEN` is a root/privileged token used only to bootstrap a scratch mount + policies + AppRoles. `VAULT_KV_MOUNT` overrides the mount name (default `manus-itest`). The `docker/openbao` dev container satisfies this. |

2. Create + schema-sync the test database once:

   ```bash
   cd backend
   source ../.venv/bin/activate
   python scripts/init_test_db.py            # load .env.test, run init_db(), seed admin + RBAC
   python scripts/init_test_db.py --drop     # drop manus_test first, then recreate
   ```

   The session `_bootstrap_db` fixture also does this automatically the first
   time you run the suite (add `--drop-test-db` or `MANUS_TEST_DB_DROP=1` to
   force a drop). The `_test` suffix guard refuses anything else.

## Run

```bash
cd backend
source ../.venv/bin/activate

# `testpaths = ["tests/unit"]` in pyproject.toml, so always name the path:
python -m pytest tests/integration --no-cov                          # whole suite
python -m pytest tests/integration/test_git_service.py --no-cov
python -m pytest tests/integration -m "not mutations" --no-cov       # default lab run
python -m pytest tests/integration -m mutations --no-cov --run-mutations
```

Always name `tests/integration` (marker filters alone won't collect it), always
`--no-cov` (integration runs must never move the unit ratchet), and
single-process — no `-n auto`: the suite shares one lab device and one
`manus_test` schema.

## The app in the tests

`api_client` (conftest) starts the real FastAPI app in-process on the test database (Starlette `TestClient`, lifespan included, no port). `helpers/api.py::lab_user(role)` makes a throwaway user with a known password. The rate-limit tests share the client address `testclient`: they clear its key before and after.

Fan-out and API smoke tests start their own Hatchet worker on the test database (`hatchet_worker`), reusing the engine of `backend/.env`. Run ids never repeat across sessions (the id sequence is moved past the current time), because a task a killed session left on the engine names a run id.

## Markers & flags

| Marker / flag | Meaning |
|---------------|---------|
| `@pytest.mark.integration` | every test / module here |
| `@pytest.mark.postgres` | needs only a PostgreSQL server (no lab); CI runs `-m postgres tests/integration`. Add it to a new module that fits. A test that uses a lab fixture (`nautobot_source`, `git_repository`, `ssh_credential`, anything calling `env_helpers.nautobot()` / `git_repo()` / `cisco()`) must not carry it: in a mixed module mark the Postgres-only tests one by one (see `test_seed_fixtures.py`), or CI errors on the missing lab values |
| `@pytest.mark.hatchet` | dispatches runs through the Hatchet engine of `backend/.env` and starts a test worker (fixture `hatchet_worker`). **Stop the development worker first**: the session fails while another worker is active, because it would receive test runs. `-m "not hatchet"` leaves these out |
| `@pytest.mark.mutations` | writes to the shared lab; skipped unless `--run-mutations` |
| `--run-mutations` | enable the `mutations` tests |
| `--drop-test-db` / `MANUS_TEST_DB_DROP=1` | drop `manus_test` before the schema sync |

## Conventions

- A system that is down → `pytest.skip` (the `require_*` fixtures), never a hard
  fail, so a partial lab still runs a subset.
- A test that needs fan-out, schedules or change requests is marked `hatchet`: it runs
  through the Hatchet engine with the test worker. In-process (`StepRunner`) tests stay
  linear, because there fan-out only returns a `FanOutSignal`.
- Assert on codes and placement, not message text; read a write back (fresh clone,
  Nautobot REST, the Mattermost channel) instead of trusting the step status.
- Every test that builds a `DeviceSessionPool` / `StepRunner` must
  `await pool.close()` / `runner.close_device_sessions()` in `finally`.
- `mutations` tests only ever create uniquely-named (`itest-<uuid>`) objects and
  scratch branches, and undo them in teardown. The Nautobot baseline and the
  Gitea `main` branch stay pristine.
- Credentials and lab IPs live only in `backend/.env.test` (gitignored) — never
  commit them.
