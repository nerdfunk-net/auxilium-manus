"""Whether a neighbour's name or management address is one inventory device. No other I/O."""

from __future__ import annotations

from services.ai_assistant.device_access import (
    DeviceAccessError,
    DeviceAddressAmbiguousError,
    DeviceAmbiguousError,
    DeviceNoAddressError,
    DeviceNotFoundError,
    DeviceResolver,
    DeviceUnsupportedPlatformError,
)
from services.neighbors.matching import Lookup


async def lookup_name(resolver: DeviceResolver, name: str) -> Lookup:
    """Whether ``name`` is one inventory device, none, several, or could not be checked.

    A device without a management address is still a device, so the lookup that does not need an
    address is used. The name rule is the strict one (``device_access.select_device``).
    """
    try:
        return Lookup("match", (await resolver.resolve_without_address(name)).name)
    except DeviceNotFoundError:
        return Lookup("none")
    except DeviceAmbiguousError:
        return Lookup("ambiguous")
    except DeviceNoAddressError, DeviceUnsupportedPlatformError:
        return Lookup("match", name)  # one device has the name; it only cannot be logged into
    except DeviceAccessError:
        return Lookup("unknown")


async def lookup_address(resolver: DeviceResolver, address: str) -> Lookup:
    """Whether ``address`` is the management address of one inventory device, none or several."""
    try:
        device = await resolver.resolve_by_ip(address)
    except DeviceAddressAmbiguousError:
        return Lookup("ambiguous")
    except DeviceAccessError:
        return Lookup("unknown")
    return Lookup("none") if device is None else Lookup("match", device.name)
