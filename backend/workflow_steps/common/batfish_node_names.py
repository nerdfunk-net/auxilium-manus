"""The name Batfish knows a device by, shared by the Batfish steps that address nodes."""

from __future__ import annotations

import re

_IPV4_RE = re.compile(r"\d{1,3}(\.\d{1,3}){3}")


def batfish_node_name(device_name: str, *, short_hostname: bool) -> str:
    """Name Batfish knows this device by: the lowercased device name.

    Batfish takes a node's name from the ``hostname`` line of its config, lowercased, and never
    appends ``ip domain name``. With ``short_hostname`` (the default of the Batfish steps) the name
    is cut at the first dot, for inventories that store the FQDN (``lab.local.zz``) while the
    config only says ``hostname LAB``.
    A bare IPv4 address is left alone: its dots are not a domain.
    """
    name = device_name.strip().lower()
    if short_hostname and not _IPV4_RE.fullmatch(name):
        return name.split(".", 1)[0] or name
    return name
