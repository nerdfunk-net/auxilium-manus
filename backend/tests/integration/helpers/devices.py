"""Read the running configuration of the lab devices directly (SSH), outside the app."""

from __future__ import annotations

import re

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
