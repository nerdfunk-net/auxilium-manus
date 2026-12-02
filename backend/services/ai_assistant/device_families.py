"""The platform families and the VRF rule the device-command catalogues share (WP-8, AT7-05).

Neighbour discovery, feature learn and ping / traceroute each pick commands for a platform family
and put a checked VRF name into them. The family table, the default VRF and the sentence that
refuses a bad VRF name live here, next to the name pattern in ``vocab.py``; the catalogues keep
their own tables and their own error types.
"""

from __future__ import annotations

from services.ai_assistant.vocab import MAX_VRF_CHARS, VRF_NAME

#: The platform families a catalogue may have commands for.
FAMILIES: tuple[str, ...] = ("ios", "nxos", "xr", "eos", "junos")
DEFAULT_VRF = "default"

#: The sentence for a VRF name the catalogues refuse (safe to show the model).
VRF_RULE = (
    f"A VRF name is 1 to {MAX_VRF_CHARS} letters, digits, '.', '_' or '-', or '{DEFAULT_VRF}'."
)

_FAMILY_OF_NETMIKO_TYPE = {
    "cisco_ios": "ios",
    "cisco_xe": "ios",
    "cisco_nxos": "nxos",
    "cisco_xr": "xr",
    "arista_eos": "eos",
    "juniper_junos": "junos",
}


def family_of(netmiko_type: str | None) -> str | None:
    """The catalogue family of a Netmiko device type, or ``None`` for an unsupported platform."""
    return _FAMILY_OF_NETMIKO_TYPE.get(netmiko_type or "")


def is_vrf_name(vrf: str) -> bool:
    """Whether ``vrf`` may be put into a command (``default`` included)."""
    return VRF_NAME.fullmatch(vrf) is not None


def check_vrf(vrf: str, error: type[Exception]) -> str:
    """``vrf``, or raise ``error(VRF_RULE)``: each catalogue passes its own error type."""
    if not is_vrf_name(vrf):
        raise error(VRF_RULE)
    return vrf
