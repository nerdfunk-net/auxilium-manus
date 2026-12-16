"""Devices that fail on purpose, for the failure-routing tests.

The lab has three healthy devices (``LAB_DEVICE_HOSTS``, default: ``CISCO_DEVICE`` only).
A test adds *faulty* entries to a ``get-from-list`` step next to them and then checks that
only the faulty ones leave through ``failure``. Nothing here touches a lab device.

Measured against the lab on 2026-12-16 (default 30 s connect timeout, no retry):

=============  ====================  =========  =========================================
fault          address               took       FailureInfo kind
=============  ====================  =========  =========================================
unreachable    192.0.2.1 (TEST-NET)  ~4 s       ``no_route`` (``timeout`` on another LAN)
refused        127.0.0.1             instant    ``timeout``
=============  ====================  =========  =========================================

A wrong *password* is not a device fault: a step has one credential for all its devices, so
an auth failure hits every device of the step. Use a wrong credential reference for that
(whole-step case), not an entry here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import pytest

from tests.integration.helpers import env as env_helpers

# RFC 5737 TEST-NET-1: documentation range, never routed.
UNREACHABLE_HOST = "192.0.2.1"
# Nothing listens on SSH here; the OS refuses at once. Needs ALLOW_NETMIKO_ARBITRARY_HOSTS.
REFUSED_HOST = "127.0.0.1"
DEFAULT_DRIVER = "cisco_ios"

# Failure kinds a connect to the fault address may report (depends on the local network).
UNREACHABLE_KINDS = frozenset({"no_route", "timeout"})
REFUSED_KINDS = frozenset({"timeout", "connection_refused"})


@dataclass(frozen=True)
class ListDevice:
    """One ``get-from-list`` entry."""

    name: str
    ip_address: str
    network_driver: str = DEFAULT_DRIVER

    def entry(self) -> dict[str, str]:
        return {
            "name": self.name,
            "ip_address": self.ip_address,
            "network_driver": self.network_driver,
        }


def healthy_hosts() -> tuple[str, ...]:
    """Hosts of the working lab devices: ``LAB_DEVICE_HOSTS`` (comma list) or ``CISCO_DEVICE``."""
    raw = os.environ.get("LAB_DEVICE_HOSTS", "").strip()
    hosts = tuple(h.strip() for h in raw.split(",") if h.strip())
    return hosts or (env_helpers.cisco().host,)


def healthy_devices(count: int) -> tuple[ListDevice, ...]:
    """The first ``count`` healthy devices; skips the test when the lab has fewer."""
    hosts = healthy_hosts()
    if len(hosts) < count:
        pytest.skip(f"needs {count} healthy lab devices, LAB_DEVICE_HOSTS lists {len(hosts)}")
    return tuple(ListDevice(f"itest-ok-{i + 1}", host) for i, host in enumerate(hosts[:count]))


def unreachable_device(name: str = "itest-unreachable") -> ListDevice:
    return ListDevice(name, UNREACHABLE_HOST)


def refused_device(name: str = "itest-refused") -> ListDevice:
    return ListDevice(name, REFUSED_HOST)


def list_config(*devices: ListDevice, **extra: Any) -> dict[str, Any]:
    """``pluginConfig`` of a ``get-from-list`` step for these devices (extra: ``fan_out`` ...)."""
    return {"devices": [d.entry() for d in devices], **extra}
