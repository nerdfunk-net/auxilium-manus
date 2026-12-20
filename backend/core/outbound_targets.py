"""Operator allow-list for destinations an author-chosen URL may reach (send-webhook).

``WEBHOOK_ALLOWED_TARGETS`` is a comma-separated list of CIDR blocks / single IP addresses and
host names (``api.corp.example``, or ``.corp.example`` for every name below that domain).

* Empty (the default): every destination the outbound URL policy allows, private ranges included.
* Set: a destination is allowed only when its host name matches a listed name, or every address it
  resolves to lies inside a listed block. Loopback, link-local and metadata addresses stay refused
  even when listed (``core.safe_urls``).

A listed *name* is trusted for whatever it resolves to: whoever controls that DNS record decides
the address. List CIDR blocks when the DNS is not yours.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_HOST_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


@dataclass(frozen=True)
class AllowedTargets:
    networks: tuple[IPNetwork, ...] = ()
    hosts: tuple[str, ...] = ()
    suffixes: tuple[str, ...] = ()

    @property
    def restricted(self) -> bool:
        return bool(self.networks or self.hosts or self.suffixes)


def _as_network(entry: str) -> IPNetwork | None:
    try:
        return ipaddress.ip_network(entry, strict=False)
    except ValueError:
        return None  # not an address: a host name entry


def parse_allowed_targets(entries: Iterable[str]) -> AllowedTargets:
    """Parse the setting; raises ``ValueError`` naming the first entry that is neither."""
    networks: list[IPNetwork] = []
    hosts: list[str] = []
    suffixes: list[str] = []
    for raw in entries:
        entry = raw.strip().lower()
        if not entry:
            continue
        network = _as_network(entry)
        if network is not None:
            networks.append(network)
            continue
        name = entry.removeprefix(".")
        labels = name.split(".")
        if not name or not all(_HOST_LABEL.match(label) for label in labels):
            raise ValueError(f"WEBHOOK_ALLOWED_TARGETS: '{raw}' is not a CIDR block or host name")
        (suffixes if entry.startswith(".") else hosts).append(name)
    return AllowedTargets(tuple(networks), tuple(hosts), tuple(suffixes))


def _host_listed(host: str, allowed: AllowedTargets) -> bool:
    name = host.rstrip(".").lower()
    return name in allowed.hosts or any(name.endswith("." + s) for s in allowed.suffixes)


def check_connect_target(
    host: str, addresses: Sequence[IPAddress], allowed: AllowedTargets
) -> None:
    """Raise ``UnsafeURLError`` unless connecting ``host`` at ``addresses`` is permitted.

    Called with the addresses the connection will actually use, so a name that resolved to a
    public address earlier cannot send the request somewhere else (DNS rebinding).
    """
    # Imported here: core.config parses the setting through this module at start, and
    # core.safe_urls imports core.config.
    from core.safe_urls import UnsafeURLError, assert_address_allowed

    if not addresses:
        raise UnsafeURLError(f"URL host could not be resolved: {host}")
    for address in addresses:
        assert_address_allowed(address)
    if not allowed.restricted or _host_listed(host, allowed):
        return
    for address in addresses:
        mapped = getattr(address, "ipv4_mapped", None)
        candidate = mapped if mapped is not None else address
        if not any(
            candidate in network
            for network in allowed.networks
            if candidate.version == network.version
        ):
            raise UnsafeURLError(
                f"destination {host} is not in WEBHOOK_ALLOWED_TARGETS; ask an administrator "
                "to list it"
            )
