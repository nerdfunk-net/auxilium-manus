"""Filtering the CheckMK host list for ``get_from_checkmk``.

The REST collection of configured hosts has no filter parameters, so the agent filters itself.
All given filters must match (AND):

* ``name``: glob, case-insensitive (``ber-*``)
* ``ip_address``: exact address (compared as an address, so ``2001:DB8::1`` equals
  ``2001:db8::1``), CIDR (``10.1.0.0/16``, host bits must be zero) or glob (``10.1.*``; ``*`` also
  crosses dots, so ``10.1*`` matches ``10.199.1.1``); a host without an ``ipaddress`` attribute
  never matches. A CIDR that is not a network is an error, not an empty answer
* ``folder``: a path prefix at a folder boundary (``/europe`` matches ``/europe/berlin``, not
  ``/europe2``); case-sensitive, like CheckMK's folder paths

The rows are what the Get from Agent step accepts: it fails the *whole* step on one name or address
it rejects, so a host is returned only with a name and an address that pass the host policy (an
unusable one is left out of the row, a host with neither is skipped; see :func:`row_for`).
"""

from __future__ import annotations

import fnmatch
import ipaddress
from dataclasses import dataclass, field
from typing import Any

from manus_agent.hostpolicy import address_blocked, usable_device_name

FILTER_NAMES = ("name", "ip_address", "folder")


@dataclass(frozen=True)
class HostFilter:
    name: str | None = None
    ip_address: str | None = None
    folder: str | None = None
    # Parsed once from ``ip_address`` (None for a glob); a bad CIDR raises here, before any request.
    _network: ipaddress.IPv4Network | ipaddress.IPv6Network | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _exact: ipaddress.IPv4Address | ipaddress.IPv6Address | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        pattern = self.ip_address
        if not pattern:
            return
        if "/" in pattern:
            try:
                network = ipaddress.ip_network(pattern, strict=True)
            except ValueError as exc:
                raise ValueError(
                    f"filter ip_address {pattern!r} is not a network (write the network address, "
                    "for example 10.1.0.0/24)"
                ) from exc
            object.__setattr__(self, "_network", network)
            return
        try:
            exact = ipaddress.ip_address(pattern)
        except ValueError:
            return  # a glob such as 10.1.*
        object.__setattr__(self, "_exact", exact)


def parse_filter(attributes: dict[str, Any]) -> HostFilter:
    """The filter from the attributes the step sent; unknown or empty values are errors."""
    if not isinstance(attributes, dict):
        raise ValueError("the attributes must be a mapping of filter names to text")
    unknown = sorted(set(attributes) - set(FILTER_NAMES))
    if unknown:
        raise ValueError(
            f"unknown filter attribute(s): {', '.join(unknown)} (use {', '.join(FILTER_NAMES)})"
        )
    values: dict[str, str] = {}
    for key, value in attributes.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"filter {key} must be a non-empty text")
        values[key] = value.strip()
    return HostFilter(**values)


def _folder_path(value: str) -> str:
    return "/" + value.strip("/")


def _name_matches(pattern: str, name: str) -> bool:
    return fnmatch.fnmatchcase(name.lower(), pattern.lower())


def _ip_matches(host_filter: HostFilter, address: str | None) -> bool:
    if not address:
        return False
    pattern = host_filter.ip_address or ""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        parsed = None
    if host_filter._network is not None:
        return parsed is not None and parsed in host_filter._network
    if host_filter._exact is not None:
        return parsed == host_filter._exact
    return fnmatch.fnmatchcase(address.lower(), pattern.lower())


def _folder_matches(prefix: str, folder: str) -> bool:
    wanted = _folder_path(prefix)
    actual = _folder_path(folder)
    return wanted == "/" or actual == wanted or actual.startswith(wanted + "/")


def _usable_address(address: Any) -> str | None:
    """The address as plain text when the app would accept it as a device address, else ``None``."""
    if not isinstance(address, str) or not address:
        return None
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:  # a DNS name, a prefix, leading zeros, an octet above 255
        return None
    return None if address_blocked(parsed, loopback=True) else address


def row_for(name: str, address: Any) -> dict[str, str] | None:
    """The Get from Agent row of one host, or ``None`` when neither its name nor its address passes.

    One odd host must not fail the whole inventory (the step rejects the entire answer for one
    bad row), so a name or address the host policy refuses (loopback, link-local, multicast,
    unspecified, not a plain IP address, a metadata or ``localhost`` name) is left out of the row
    and the other half is kept.
    """
    usable = _usable_address(address)
    keep_name = usable_device_name(name) and name.lower().rstrip(".") != "localhost"
    if keep_name:
        return {"name": name, **({"ip_address": usable} if usable else {})}
    return {"ip_address": usable} if usable else None


def rows_from_hosts(
    response: dict[str, Any], host_filter: HostFilter
) -> tuple[list[dict[str, str]], int]:
    """``(rows, skipped)``: Get from Agent rows sorted by name, and how many matching hosts had
    nothing the step accepts. Malformed elements of the CheckMK answer are ignored."""
    rows: list[dict[str, str]] = []
    skipped = 0
    for item in response.get("value") or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        name = item["id"]
        extensions = item.get("extensions")
        extensions = extensions if isinstance(extensions, dict) else {}
        attributes = extensions.get("attributes")
        attributes = attributes if isinstance(attributes, dict) else {}
        address = attributes.get("ipaddress")
        address = address if isinstance(address, str) and address else None
        folder = extensions.get("folder")
        folder = folder if isinstance(folder, str) else "/"
        if host_filter.name and not _name_matches(host_filter.name, name):
            continue
        if host_filter.ip_address and not _ip_matches(host_filter, address):
            continue
        if host_filter.folder and not _folder_matches(host_filter.folder, folder):
            continue
        row = row_for(name, address)
        if row is None:
            skipped += 1
            continue
        rows.append(row)
    return sorted(rows, key=lambda row: (row.get("name") or row["ip_address"]).lower()), skipped
