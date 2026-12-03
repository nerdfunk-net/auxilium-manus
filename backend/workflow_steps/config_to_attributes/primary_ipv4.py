"""Select which interface's address becomes a device's Nautobot primary IPv4.

A Cisco config never states "this is my primary IPv4" — that's an operational
convention, not a config line. This module implements the two policies the
config-to-attributes executor offers: pick one interface by a priority-ordered
list of strategies (one of them: the interface that holds the address the workflow
logged in with), or verify the device's already-known primary IPv4 is still
present in the parsed config (and re-affirm it) without picking a new one.
"""

from __future__ import annotations

import ipaddress
import re
from typing import TYPE_CHECKING, Any

from models.workflow_context import bare_hostname
from workflow_steps.common.regex_search import match_any

if TYPE_CHECKING:
    from models.workflow_context import DeviceContext

_MANAGEMENT_NAME_RE = re.compile(r"^(management|mgmt)", re.IGNORECASE)
_LOOPBACK_NUMBER_RE = re.compile(r"^loopback(\d+)$", re.IGNORECASE)

PRIORITY_STRATEGIES = frozenset(
    {
        "management_interface",
        "loopback_highest",
        "loopback_lowest",
        "login_ip_interface",
        "custom_interface",
    }
)


# The four strategies before ``login_ip_interface`` existed. A node whose order was saved
# then still holds exactly these; ``upgrade_priority`` appends the new one, so that order
# picks the same interface as before (the frontend panel does the same, so it shows what runs).
_PRIORITY_WITHOUT_LOGIN_IP = PRIORITY_STRATEGIES - {"login_ip_interface"}


def upgrade_priority(priority: list[str]) -> list[str]:
    """``priority`` with ``login_ip_interface`` appended when it is a saved four-strategy order."""
    if len(priority) != len(_PRIORITY_WITHOUT_LOGIN_IP):
        return priority
    if set(priority) != _PRIORITY_WITHOUT_LOGIN_IP:
        return priority
    return [*priority, "login_ip_interface"]


def bare_ip(address: str) -> str:
    """Strip a trailing ``/nn`` prefix length, if present."""
    return address.split("/")[0].strip()


def _interface_addresses(interface: dict[str, Any]) -> list[dict[str, Any]]:
    raw = interface.get("ip_addresses")
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def _same_ip(left: str, right: str) -> bool:
    """Whether two addresses (any prefix length) are the same, compared as addresses.

    Falls back to comparing the text when either side is not a parseable address.
    """
    left_bare, right_bare = bare_ip(left), bare_ip(right)
    try:
        return ipaddress.ip_address(left_bare) == ipaddress.ip_address(right_bare)
    except ValueError:
        return left_bare == right_bare


def login_ipv4(device: DeviceContext) -> str | None:
    """The IPv4 address the workflow logs in to ``device`` with, or ``None``.

    The same host every SSH step connects to (``bare_hostname(primary_ip4, hostname)``):
    ``primary_ip4`` when set (Get from User sets it to the address the user typed), else
    ``hostname``. ``None`` when that host is not an IPv4 address (a name, or IPv6).
    """
    host = bare_hostname(device.primary_ip4, device.hostname)
    try:
        return str(ipaddress.IPv4Address(bare_ip(host)))
    except ValueError:
        return None


def interface_primary_candidate(interface: dict[str, Any]) -> str | None:
    """This interface's own main (non-secondary) address, or ``None``."""
    for entry in _interface_addresses(interface):
        if entry.get("ip_role") == "secondary":
            continue
        address = entry.get("address")
        if isinstance(address, str) and address.strip():
            return address.strip()
    return None


def device_primary_ip_present(interfaces: list[dict[str, Any]], primary_ip4: str) -> bool:
    """Whether ``primary_ip4`` (any prefix length) appears on any interface's any address."""
    for interface in interfaces:
        for entry in _interface_addresses(interface):
            address = entry.get("address")
            if isinstance(address, str) and _same_ip(address, primary_ip4):
                return True
    return False


def find_interface_for_ip(
    interfaces: list[dict[str, Any]], primary_ip4: str
) -> tuple[str, str] | None:
    """Locate the ``(interface_name, address)`` pair whose address matches ``primary_ip4``.

    Addresses are compared as addresses, any prefix length. When several interfaces carry
    the address, the first one in the mapper's interface order wins.
    """
    for interface in interfaces:
        name = interface.get("name")
        if not isinstance(name, str):
            continue
        for entry in _interface_addresses(interface):
            address = entry.get("address")
            if isinstance(address, str) and _same_ip(address, primary_ip4):
                return name, address
    return None


def _select_management(interfaces: list[dict[str, Any]]) -> tuple[str, str] | None:
    for interface in interfaces:
        name = interface.get("name")
        if not isinstance(name, str) or not _MANAGEMENT_NAME_RE.match(name):
            continue
        address = interface_primary_candidate(interface)
        if address:
            return name, address
    return None


def _select_loopback(interfaces: list[dict[str, Any]], *, highest: bool) -> tuple[str, str] | None:
    candidates: list[tuple[int, str, str]] = []
    for interface in interfaces:
        name = interface.get("name")
        if not isinstance(name, str):
            continue
        match = _LOOPBACK_NUMBER_RE.match(name)
        if not match:
            continue
        address = interface_primary_candidate(interface)
        if address:
            candidates.append((int(match.group(1)), name, address))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=highest)
    _, name, address = candidates[0]
    return name, address


async def _select_custom(interfaces: list[dict[str, Any]], pattern: str) -> tuple[str, str] | None:
    """The first interface whose name matches the author's pattern and has a usable address.

    The pattern runs in the isolated regex worker; ``RegexStoppedError`` when it is too slow.
    """
    if not pattern:
        return None
    named = [i for i in interfaces if isinstance(i.get("name"), str)]
    matched = await match_any([i["name"] for i in named], [pattern], ignore_case=True)
    for interface, hit in zip(named, matched, strict=True):
        if not hit:
            continue
        name = interface["name"]
        address = interface_primary_candidate(interface)
        if address:
            return name, address
    return None


async def select_primary_ipv4(
    interfaces: list[dict[str, Any]],
    priority: list[str],
    custom_pattern: str,
    *,
    login_ip: str | None = None,
) -> tuple[str, str] | None:
    """Walk ``priority`` in order; return the first strategy's match, or ``None``.

    ``login_ip_interface`` matches any address of an interface, a secondary one included:
    it is the address the device was reached on. Without ``login_ip`` it never matches.
    """
    for strategy in priority:
        if strategy == "management_interface":
            result = _select_management(interfaces)
        elif strategy == "loopback_highest":
            result = _select_loopback(interfaces, highest=True)
        elif strategy == "loopback_lowest":
            result = _select_loopback(interfaces, highest=False)
        elif strategy == "login_ip_interface":
            result = find_interface_for_ip(interfaces, login_ip) if login_ip else None
        elif strategy == "custom_interface":
            result = await _select_custom(interfaces, custom_pattern)
        else:
            result = None
        if result:
            return result
    return None


def mark_primary(interfaces: list[dict[str, Any]], interface_name: str, address: str) -> None:
    """Set ``is_primary: True`` on the one matching entry; clear it from every other."""
    for interface in interfaces:
        for entry in _interface_addresses(interface):
            if interface.get("name") == interface_name and entry.get("address") == address:
                entry["is_primary"] = True
            else:
                entry.pop("is_primary", None)
