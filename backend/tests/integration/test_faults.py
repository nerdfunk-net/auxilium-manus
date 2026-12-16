"""The fault devices fail the way the failure tests rely on.

If the lab network changes (for example 192.0.2.1 starts to hang instead of answering
"no route"), this is the one test that says so, before the failure matrix goes confusing.
"""

from __future__ import annotations

import time

import pytest

from services.network.netmiko.connection import NetmikoConnectionError, NetmikoDeviceSession
from tests.integration.helpers import env as env_helpers
from tests.integration.helpers import faults

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("require_cisco_device")]

# Fail fast: a fault test that waits the default 30 s per device would make the suite slow.
CONNECT_TIMEOUT = 10
MAX_SECONDS = CONNECT_TIMEOUT + 5


def _connect(device: faults.ListDevice, *, username: str, password: str) -> NetmikoConnectionError:
    session = NetmikoDeviceSession(
        host=device.ip_address,
        device_type=device.network_driver,
        username=username,
        password=password,
        timeout=CONNECT_TIMEOUT,
    )
    with pytest.raises(NetmikoConnectionError) as caught:
        session.connect()
    return caught.value


@pytest.mark.parametrize(
    ("device", "kinds"),
    [
        (faults.unreachable_device(), faults.UNREACHABLE_KINDS),
        (faults.refused_device(), faults.REFUSED_KINDS),
    ],
    ids=["unreachable", "refused"],
)
def test_fault_device_fails_to_connect(device: faults.ListDevice, kinds: frozenset[str]) -> None:
    started = time.monotonic()

    error = _connect(device, username="itest", password="itest")

    assert time.monotonic() - started < MAX_SECONDS
    assert error.failure is not None
    assert error.failure.phase == "connect"
    assert error.failure.kind in kinds


def test_wrong_password_is_an_auth_failure_and_not_retryable() -> None:
    cisco = env_helpers.cisco()
    healthy = faults.ListDevice("itest-ok-1", cisco.host)

    error = _connect(healthy, username=cisco.username, password="itest-wrong-password")

    assert error.failure is not None
    assert error.failure.kind == "auth_failed"
    assert error.failure.retryable is False
    assert "itest-wrong-password" not in str(error)
