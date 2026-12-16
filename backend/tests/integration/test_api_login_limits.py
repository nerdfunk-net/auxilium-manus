"""Login rate limiting through the real API (IP budget: 20 failures per 60 seconds).

The budget is counted per client address, and every test client shares one (``testclient``), so
a test that spends it would lock out the login of every later test for a minute. The key is
cleared before and after each test, and the counters live in Redis when it is configured
(``MANUS_REDIS_HOST``), else in the process: either way the same limiter code runs.
"""

from __future__ import annotations

import uuid

import pytest

import service_factory
from services.auth.login_rate_limiter import LOGIN_IP_RATE_LIMIT_ATTEMPTS
from tests.integration.helpers.api import API, lab_user, login

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("require_postgres")]

IP_KEY = "ip:testclient"


@pytest.fixture(autouse=True)
def _clean_budget():
    limiter = service_factory.build_login_ip_rate_limiter()
    limiter.clear(IP_KEY)
    yield
    limiter.clear(IP_KEY)


def _bad_login(client) -> int:
    return client.post(
        f"{API}/auth/login",
        json={"username": f"itest-nobody-{uuid.uuid4().hex[:8]}", "password": "x" * 14},
    ).status_code


def test_failed_logins_are_refused_after_the_budget_is_spent(api_client) -> None:
    answers = [_bad_login(api_client) for _ in range(LOGIN_IP_RATE_LIMIT_ATTEMPTS + 3)]

    assert answers[:LOGIN_IP_RATE_LIMIT_ATTEMPTS] == [401] * LOGIN_IP_RATE_LIMIT_ATTEMPTS
    assert answers[LOGIN_IP_RATE_LIMIT_ATTEMPTS:] == [429] * 3


def test_a_spent_budget_also_blocks_a_correct_password(api_client) -> None:
    with lab_user("viewer") as user:
        for _ in range(LOGIN_IP_RATE_LIMIT_ATTEMPTS):
            _bad_login(api_client)

        assert login(api_client, user).status_code == 429


def test_successful_logins_do_not_use_up_the_budget(api_client) -> None:
    attempts = LOGIN_IP_RATE_LIMIT_ATTEMPTS + 5
    with lab_user("viewer") as user:
        answers = [login(api_client, user).status_code for _ in range(attempts)]

    assert answers == [200] * attempts
