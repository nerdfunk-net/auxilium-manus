"""Integration-suite fixtures: env load, DB lifecycle, and seed data.

Ordering constraint (see doc/plans/INTEGRATIONS_TESTS.md §11): ``core/config.py``
calls ``load_dotenv(backend/.env)`` and builds ``settings`` at *import* time. So
this module must load ``.env.test`` and rebuild the settings singleton + the
``core.database`` engine BEFORE any ``core.*`` / ``services.*`` import. Keep the
block below first and import-free above it.
"""

from __future__ import annotations

import os
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import pytest
from dotenv import dotenv_values, load_dotenv

_BACKEND = Path(__file__).resolve().parents[2]
_ENV_TEST = _BACKEND / ".env.test"
load_dotenv(_ENV_TEST, override=True)
# The Hatchet engine is the one of backend/.env. A token exported in the shell must not win over
# it (a stale one is rejected by the engine as "invalid auth token").
for _key, _value in dotenv_values(_BACKEND / ".env").items():
    if _key.startswith("HATCHET_CLIENT_") and _value:
        os.environ[_key] = _value

# --- Rebuild the settings singleton now that .env.test is in os.environ. ------
from core import config as _config  # noqa: E402

_config.settings = _config.Settings()

# --- Re-point the module-level engine / SessionLocal at the test DB. ----------
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

import core.database as _db  # noqa: E402

_db.settings = _config.settings
_db.engine = create_engine(_config.settings.database_url, pool_pre_ping=True)
_db.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_db.engine)

SETTINGS = _config.settings
ENGINE = _db.engine

# Everything below may safely import core.* / services.*.
from tests.integration.helpers import env as env_helpers  # noqa: E402
from tests.integration.helpers.seed import (  # noqa: E402
    seed_git_repository,
    seed_mattermost_source,
    seed_nautobot_source,
    seed_ssh_credential,
)

# Domain tables that go through their own committing sessions (services,
# StepRunner). Truncated by ``clean_tables``; RBAC / users / seeded source rows
# are deliberately excluded.
_TRUNCATE_TABLES = (
    "workflow_step_results",
    "workflow_runs",
    "workflows",
    "inventories",
    "templates",
    "report_data_records",
    "report_datasets",
    "report_snapshots",
    "report_definitions",
    "client_ip_addresses",
    "client_mac_addresses",
    "client_hostnames",
    "client_data_collections",
    "device_data_records",
    "job_statistics",
    "change_requests",
)


# --------------------------------------------------------------------------- #
# CLI options / markers
# --------------------------------------------------------------------------- #
def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-mutations",
        action="store_true",
        default=False,
        help="Run Phase-2 mutation tests (marked @pytest.mark.mutations).",
    )
    parser.addoption(
        "--drop-test-db",
        action="store_true",
        default=False,
        help="DROP the integration test database before recreating its schema.",
    )


def pytest_configure(config: pytest.Config) -> None:
    _disabled_areas()  # fail on a typo in MANUS_ITEST_SKIP before any test runs
    config.addinivalue_line(
        "markers", "mutations: writes to the shared lab (opt-in, needs --run-mutations)"
    )
    config.addinivalue_line(
        "markers",
        "postgres: needs only a PostgreSQL server (selected by the integration-postgres CI job)",
    )
    config.addinivalue_line(
        "markers", "hatchet: needs the Hatchet engine and starts a test worker (fan-out runs)"
    )


def pytest_unconfigure(config: pytest.Config) -> None:
    from tests.integration.helpers.aio import close_loop

    close_loop()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-mutations"):
        return
    skip_mut = pytest.mark.skip(reason="needs --run-mutations")
    for item in items:
        if "mutations" in item.keywords:
            item.add_marker(skip_mut)


# --------------------------------------------------------------------------- #
# Service reachability
# --------------------------------------------------------------------------- #
# Lab areas ``MANUS_ITEST_SKIP`` may switch off, e.g. ``MANUS_ITEST_SKIP=vault,cisco``.
_LAB_AREAS = frozenset({"nautobot", "git", "cisco", "vault", "hatchet", "mattermost"})


def _disabled_areas() -> frozenset[str]:
    names = {n.strip().lower() for n in os.environ.get("MANUS_ITEST_SKIP", "").split(",")}
    names.discard("")
    unknown = names - _LAB_AREAS
    if unknown:
        raise pytest.UsageError(
            f"MANUS_ITEST_SKIP: unknown area(s) {sorted(unknown)}; valid: {sorted(_LAB_AREAS)}"
        )
    return frozenset(names)


def _skip_if_disabled(area: str) -> None:
    if area in _disabled_areas():
        pytest.skip(f"{area} disabled via MANUS_ITEST_SKIP")


def _tcp_open(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _http_alive(url: str, timeout: float = 4.0) -> bool:
    import httpx

    try:
        resp = httpx.get(url, timeout=timeout, verify=False, follow_redirects=True)
        return resp.status_code < 500
    except httpx.HTTPError:
        return False


def _skip_or_fail(reason: str) -> None:
    """Skip when Postgres is missing, unless CI says it must be there (a skipped suite is green)."""
    if os.environ.get("MANUS_REQUIRE_POSTGRES") == "1":
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def require_postgres() -> None:
    try:
        with ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        _skip_or_fail(f"Postgres unreachable at {SETTINGS.database_url}: {exc}")


@pytest.fixture(scope="session")
def require_nautobot() -> None:
    _skip_if_disabled("nautobot")
    url = env_helpers.nautobot().url
    if not _http_alive(f"{url.rstrip('/')}/api/"):
        pytest.skip(f"Nautobot unreachable at {url}")


@pytest.fixture(scope="session")
def require_gitea() -> None:
    _skip_if_disabled("git")
    url = env_helpers.git_repo().url
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not _tcp_open(host, port):
        pytest.skip(f"Gitea unreachable at {host}:{port}")


@pytest.fixture(scope="session")
def require_mattermost() -> None:
    _skip_if_disabled("mattermost")
    if not os.environ.get("MATTERMOST_URL", "").strip():
        pytest.skip("MATTERMOST_URL is not set in backend/.env.test")
    cfg = env_helpers.mattermost()
    if not _http_alive(f"{cfg.url}/api/v4/system/ping"):
        _skip_or_fail(f"Mattermost not reachable at {cfg.url}")


@pytest.fixture(scope="session")
def require_cisco_device() -> None:
    _skip_if_disabled("cisco")
    cisco = env_helpers.cisco()
    if not _tcp_open(cisco.host, 22):
        pytest.skip(f"Cisco device unreachable at {cisco.host}:22")


@pytest.fixture(scope="session")
def require_openbao() -> None:
    _skip_if_disabled("vault")
    if not env_helpers.openbao_configured():
        pytest.skip("VAULT_ADDR / VAULT_TOKEN not set in backend/.env.test")
    addr = env_helpers.openbao().addr.rstrip("/")
    if not _http_alive(f"{addr}/v1/sys/health"):
        pytest.skip(f"OpenBao unreachable at {addr}")


# --------------------------------------------------------------------------- #
# Database lifecycle
# --------------------------------------------------------------------------- #
def _advance_run_ids() -> None:
    """Move the run-id sequence past the current time (seconds), so ids never repeat.

    A run that an aborted session left on the engine would otherwise meet a new run with the
    same id, and the app treats one of the two as a duplicate delivery and skips it.
    """
    with ENGINE.begin() as conn:
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('workflow_runs', 'id'), "
                "GREATEST(nextval(pg_get_serial_sequence('workflow_runs', 'id')), :floor))"
            ),
            {"floor": int(time.time())},
        )


@pytest.fixture(scope="session")
def hatchet_worker(
    require_postgres: None, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """A Hatchet worker on the test database, for fan-out tests (helpers/hatchet_worker.py)."""
    from tests.integration.helpers import hatchet_worker as hw

    _skip_if_disabled("hatchet")
    host, _, port = os.environ.get("HATCHET_CLIENT_HOST_PORT", "").rpartition(":")
    if not host or not _tcp_open(host, int(port)):
        _skip_or_fail("Hatchet engine unreachable (HATCHET_CLIENT_HOST_PORT in backend/.env)")
    _advance_run_ids()
    foreign = hw.foreign_active_workers(before_start=True)
    if foreign:
        pytest.fail(
            f"another Hatchet worker is active: {foreign}. It would receive test runs and look for "
            "them in its own database (an 'itest-worker' is one left by a killed test session). "
            "Stop it, then run the tests again."
        )
    work_dir = tmp_path_factory.mktemp("hatchet-worker")
    # The worker writes run artifacts (a change request's diff, command output) under its data
    # directory and the in-process app reads them back; in production both share one volume.
    original = _config.settings.data_directory
    _config.settings.data_directory = work_dir / "data"
    try:
        with hw.running_worker(work_dir):
            yield
    finally:
        _config.settings.data_directory = original


@pytest.fixture(scope="session", autouse=True)
def _bootstrap_db(request: pytest.FixtureRequest) -> None:
    """Create + schema-sync + seed the test DB once per session.

    Mirrors ``scripts/init_test_db.py``. Guarded on the ``_test`` suffix.
    """
    if not SETTINGS.database_name.endswith("_test"):
        pytest.fail(
            f"DATABASE_NAME={SETTINGS.database_name!r} must end in '_test' for integration tests"
        )

    try:
        with ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        _skip_or_fail(f"Postgres unreachable — cannot bootstrap test DB: {exc}")

    drop = request.config.getoption("--drop-test-db") or os.environ.get("MANUS_TEST_DB_DROP") == "1"
    if drop:
        from scripts.init_test_db import _drop_database

        _drop_database(SETTINGS)
        # Re-point the engine at a fresh connection pool after the drop.
        _db.engine.dispose()

    from core.database import init_db
    from services.auth.auth_service import AuthService
    from services.auth.rbac_seed import seed_rbac
    from services.auth.rbac_service import RBACService

    init_db()
    with _db.SessionLocal() as db:
        admin = AuthService(db).ensure_initial_admin()
        seed_rbac(db)
        RBACService(db).assign_role_to_user_by_name(admin.id, "admin")
    # A session that was aborted half way leaves workflows behind; one of them would stop the
    # seed fixtures from replacing the credential it uses.
    _truncate_domain_tables()


@pytest.fixture
def db(_bootstrap_db: None) -> Session:
    """Transaction-scoped session — every change rolls back on teardown.

    Use for repository / model round-trips. Anything that commits through its
    own session (services, StepRunner) is invisible here; use ``clean_tables``
    for those.
    """
    connection = ENGINE.connect()
    trans = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if trans.is_active:
            trans.rollback()
        connection.close()


def _truncate_domain_tables() -> None:
    with ENGINE.begin() as conn:
        # No RESTART IDENTITY: run ids must not repeat, because a task left on the shared
        # Hatchet engine by an earlier (aborted) session names a run id (see hatchet_worker).
        conn.execute(text(f"TRUNCATE {', '.join(_TRUNCATE_TABLES)} CASCADE"))


@pytest.fixture
def clean_tables(_bootstrap_db: None):
    """Truncate the domain tables a test may have committed through a service.

    Runs before *and* after the test. Keeps users / RBAC and the
    session-seeded source rows.
    """

    _truncate_domain_tables()
    yield
    _truncate_domain_tables()


# --------------------------------------------------------------------------- #
# Seed fixtures (session-scoped: created once against the real test DB)
# --------------------------------------------------------------------------- #
@contextmanager
def _seed_transaction(session: Session) -> Iterator[Session]:
    """Always end the seed session's transaction, even when seeding raises.

    ``_seed_session`` lives for the whole run. A transaction left open on it (a failed seed,
    or a read after the last commit) keeps its table locks, and the next ``clean_tables``
    ``TRUNCATE`` then waits on it forever.
    """
    try:
        yield session
    finally:
        session.rollback()


@pytest.fixture(scope="session")
def _seed_session(_bootstrap_db: None) -> Session:
    session = _db.SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def admin_user(_seed_session: Session):
    from repositories.user_repository import UserRepository

    with _seed_transaction(_seed_session):
        user = UserRepository(_seed_session).get_by_username(SETTINGS.initial_username)
        assert user is not None, "initial admin was not seeded"
        # Detached, so reading ``user.id`` later cannot start a new transaction.
        _seed_session.expunge(user)
    return user


@pytest.fixture(scope="session")
def nautobot_source(_seed_session: Session, require_nautobot: None) -> str:
    cfg = env_helpers.nautobot()
    with _seed_transaction(_seed_session):
        return seed_nautobot_source(
            _seed_session,
            source_id="itest",
            url=cfg.url,
            token=cfg.token,
            verify_ssl=cfg.verify_ssl,
        )


@pytest.fixture
def session_db(hatchet_worker):
    """A database session for tests that also use the app and the Hatchet worker."""
    session = _db.SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def api_client(require_postgres: None) -> Iterator[object]:
    """The real FastAPI app, lifespan included, on the test database (no port, in-process)."""
    from starlette.testclient import TestClient

    from main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="session")
def mattermost_session(require_mattermost: None):
    """A logged-in session on the lab Mattermost (token valid for the test session)."""
    from tests.integration.helpers import mattermost as mm_helpers

    return mm_helpers.login()


@pytest.fixture(scope="session")
def mattermost_source(_seed_session: Session, mattermost_session) -> str:
    """``sources.mattermost.itest`` pointing at the lab server, with the session token."""
    with _seed_transaction(_seed_session):
        return seed_mattermost_source(
            _seed_session,
            source_id="itest-mm",
            url=mattermost_session.base_url,
            token=mattermost_session.token,
        )


@pytest.fixture(scope="session")
def git_repository(_seed_session: Session, require_gitea: None) -> dict:
    cfg = env_helpers.git_repo()
    with _seed_transaction(_seed_session):
        return seed_git_repository(
            _seed_session,
            name="itest",
            url=cfg.url,
            branch=cfg.branch,
            token=cfg.token,
            credential_name="itest-git",
            verify_ssl=cfg.verify_ssl,
        )


@pytest.fixture(scope="session")
def ssh_credential(_seed_session: Session, require_cisco_device: None) -> str:
    cisco = env_helpers.cisco()
    with _seed_transaction(_seed_session):
        return seed_ssh_credential(
            _seed_session,
            name="itest-ssh",
            username=cisco.username,
            password=cisco.password,
        )


@pytest.fixture(scope="session")
def nautobot_credentials():
    import service_factory

    cfg = env_helpers.nautobot()
    return service_factory.credentials_from_connection(
        cfg.url, cfg.token, verify_ssl=cfg.verify_ssl
    )


@pytest.fixture(scope="session")
def nautobot_app(require_nautobot: None):
    """A started ``NautobotService`` registered as the app-wide instance.

    The Nautobot-facing executors / source service read it via
    ``service_factory.get_nautobot_app_service()``.
    """
    import service_factory
    from services.nautobot.client import NautobotService
    from tests.integration.helpers.aio import run as _arun

    svc = NautobotService()
    _arun(svc.startup())
    service_factory.set_nautobot_app_service(svc)
    try:
        yield svc
    finally:
        _arun(svc.shutdown())
