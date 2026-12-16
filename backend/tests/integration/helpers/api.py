"""Drive the real FastAPI app in-process (login, tokens, throwaway users).

``api_client`` (conftest) runs the app's lifespan against the test database, so a request goes
through the same routers, dependencies and services as in production, without a port.
Users are created per test with a known password and removed afterwards; the seeded ``admin``
(which must change its password) is never touched.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from starlette.testclient import TestClient

import core.database as db_mod
from services.auth.rbac_service import RBACService
from services.users.user_service import UserService

API = "/api"
PASSWORD_PREFIX = "Itest-Passw0rd-"


@dataclass(frozen=True)
class ApiUser:
    id: int
    username: str
    password: str


@contextmanager
def lab_user(role: str, *, must_change_password: bool = False) -> Iterator[ApiUser]:
    """A user with ``role`` and a random strong password; deleted when the block ends."""
    username = f"itest-{role}-{uuid.uuid4().hex[:8]}"
    password = f"{PASSWORD_PREFIX}{uuid.uuid4().hex[:12]}"
    with db_mod.SessionLocal() as db:
        user = UserService(db).create_user(username, password)
        if not must_change_password:
            user.must_change_password = False
            db.commit()
        RBACService(db).assign_role_to_user_by_name(user.id, role)
        user_id = user.id
    try:
        yield ApiUser(user_id, username, password)
    finally:
        with db_mod.SessionLocal() as db:
            UserService(db).delete_user(user_id, actor_user_id=None)


def login(client: TestClient, user: ApiUser, *, password: str | None = None):
    return client.post(
        f"{API}/auth/login",
        json={"username": user.username, "password": password or user.password},
    )


def token_of(client: TestClient, user: ApiUser) -> str:
    response = login(client, user)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


TERMINAL_RUN_STATUSES = frozenset({"success", "failed", "cancelled"})


def wait_for_run(
    client: TestClient, run_id: int, headers: dict[str, str], *, timeout: float = 180
) -> dict:
    """Poll ``GET /runs/{id}`` until the run has finished; raises ``TimeoutError`` otherwise."""
    deadline = time.monotonic() + timeout
    while True:
        run = client.get(f"{API}/runs/{run_id}", headers=headers).json()
        if run["status"] in TERMINAL_RUN_STATUSES:
            return run
        if time.monotonic() > deadline:
            raise TimeoutError(f"run {run_id} still {run['status']!r} after {timeout:.0f}s")
        time.sleep(1)
