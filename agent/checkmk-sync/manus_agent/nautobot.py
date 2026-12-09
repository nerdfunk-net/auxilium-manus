"""Read one device from Nautobot's GraphQL API (read only).

The device id travels as a GraphQL *variable*, never inside the query text. Errors are fixed
texts: neither the token nor Nautobot's answer is echoed (a message ends up in the run view).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import aiohttp

from manus_agent.checkmk_config import NautobotSettings
from manus_agent.hostpolicy import SafeResolver

logger = logging.getLogger(__name__)


class NautobotError(RuntimeError):
    """Nautobot could not be read; the message is fixed text."""


class DeviceNotFoundError(NautobotError):
    """Nautobot has no device with that id."""


def validate_device_id(value: Any) -> str:
    """A canonical UUID string, or ValueError."""
    if not isinstance(value, str):
        raise ValueError("the device id must be a text")
    try:
        return str(uuid.UUID(value.strip()))
    except ValueError as exc:
        raise ValueError("the device id is not a valid UUID") from exc


async def fetch_device(settings: NautobotSettings, query: str, device_id: str) -> dict[str, Any]:
    """The device as the GraphQL *query* describes it; :class:`DeviceNotFoundError` if absent."""
    payload = {"query": query, "variables": {"deviceId": device_id}}
    timeout = aiohttp.ClientTimeout(total=settings.timeout_seconds)
    connector = aiohttp.TCPConnector(resolver=SafeResolver())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.post(
                f"{settings.url}/api/graphql/",
                json=payload,
                headers={"Authorization": f"Token {settings.token}", "Accept": "application/json"},
                ssl=None if settings.verify_ssl else False,
                allow_redirects=False,  # a redirect would forward the token to another host
            ) as response:
                if response.status != 200:
                    logger.warning("Nautobot GraphQL answered HTTP %s", response.status)
                    raise NautobotError(
                        f"Nautobot answered HTTP {response.status} to the device query"
                    )
                body: Any = await response.json(content_type=None)
    except TimeoutError as exc:
        raise NautobotError("Nautobot did not answer in time") from exc
    except (aiohttp.ClientError, ValueError) as exc:
        raise NautobotError("Nautobot could not be reached or answered with invalid data") from exc

    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise NautobotError("Nautobot's answer is not usable")
    if body.get("errors"):
        raise NautobotError("Nautobot's GraphQL API reported an error for the device query")
    device = body["data"].get("device")
    if device is None:
        raise DeviceNotFoundError("the device does not exist in Nautobot")
    if not isinstance(device, dict):
        raise NautobotError("Nautobot's answer has no device object")
    return device
