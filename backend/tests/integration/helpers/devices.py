"""Read the running configuration of the lab devices directly (SSH), outside the app."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager

from services.network.netmiko.connection import NetmikoDeviceSession
from tests.integration.helpers import env as env_helpers
from tests.integration.helpers import faults


def running_config_lines(pattern: str) -> dict[str, str]:
    """``show running-config | include <pattern>`` of every lab device, secrets hidden."""
    cisco = env_helpers.cisco()
    state = {}
    for host in faults.healthy_hosts():
        session = NetmikoDeviceSession(
            host=host,
            device_type="cisco_ios",
            username=cisco.username,
            password=cisco.password,
            timeout=15,
        )
        session.connect()
        try:
            output = session._connection.send_command(f"show running-config | include {pattern}")
        finally:
            session.disconnect()
        state[host] = re.sub(r"(secret|password)\s+\d\s+\S+", r"\1 <hidden>", output).strip()
    return state


@contextmanager
def _connected(host: str) -> Iterator:
    cisco = env_helpers.cisco()
    session = NetmikoDeviceSession(
        host=host,
        device_type="cisco_ios",
        username=cisco.username,
        password=cisco.password,
        timeout=15,
    )
    session.connect()
    try:
        yield session._connection
    finally:
        session.disconnect()


def restore_line(host: str, prefix: str, original: str) -> None:
    """Put one global config line back: ``original`` as it was, or ``no <prefix>`` if it had none.

    Running configuration only (nothing is saved to startup). ``original`` is the output of
    ``show running-config | include <prefix>`` taken before the test.
    """
    lines = [line.strip() for line in original.splitlines() if line.strip()]
    commands = lines or [f"no {prefix}"]
    with _connected(host) as connection:
        connection.send_config_set(commands)


def apply_line(host: str, line: str) -> None:
    """Add one global config line to the running configuration (not saved)."""
    with _connected(host) as connection:
        connection.send_config_set([line])


def delete_file(host: str, path: str) -> None:
    """Remove a file the test uploaded (``flash:name``); a missing file is not an error."""
    with _connected(host) as connection:
        connection.send_command(f"delete /force {path}", read_timeout=30)


def file_exists(host: str, path: str) -> bool:
    """Whether ``dir <path>`` lists the file; any other CLI error raises, never reads as present."""
    with _connected(host) as connection:
        output = connection.send_command(f"dir {path}", read_timeout=30)
    if "No such file" in output or "Error opening" in output:
        return False
    if "%" in output:
        raise RuntimeError(f"dir {path} on {host} was refused: {output.strip()[:120]}")
    return True


def snapshot(pattern: str) -> dict[str, str]:
    """Alias that reads better next to ``restore_line`` in a test."""
    return running_config_lines(pattern)


__all__ = [
    "apply_line",
    "delete_file",
    "file_exists",
    "restore_line",
    "running_config_lines",
    "snapshot",
]
