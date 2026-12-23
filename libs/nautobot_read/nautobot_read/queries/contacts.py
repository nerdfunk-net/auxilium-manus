"""Contact and team associations of a device.

A Nautobot contact or team is linked to an object by a separate *contact association* (role and
status required). Shared by ``get-nautobot-attributes`` and ``assign-nautobot-contact``. Read over
REST (``depth=1`` carries the names), which the GraphQL client offers as ``rest_get``.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from nautobot_read.client import GraphQLClient, NautobotError
from nautobot_read.vocabulary import UUID_PATTERN

DEVICE_OBJECT_TYPE = "dcim.device"
# A device has a handful of associations; more than one page is treated as an error.
_LIMIT = 1000
_UNEXPECTED = "Nautobot sent an unexpected response."


def _uuid(value: Any) -> str:
    """The canonical form of an id. Ids go into REST paths, so anything else is refused."""
    if not isinstance(value, str) or not re.fullmatch(UUID_PATTERN, value):
        raise NautobotError(_UNEXPECTED)
    return str(uuid.UUID(value))


def _named(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise NautobotError(_UNEXPECTED)
    return {"id": _uuid(value.get("id")), "name": str(value.get("name") or "")}


def _association(row: Any, device_id: str) -> dict[str, Any]:
    # A caller deletes by this list: a row of another object means the filter did not apply.
    if (
        not isinstance(row, dict)
        or row.get("associated_object_type") != DEVICE_OBJECT_TYPE
        or _uuid(row.get("associated_object_id")) != device_id
    ):
        raise NautobotError(_UNEXPECTED)
    kind = "contact" if row.get("contact") else "team"
    target = row.get(kind)
    if not isinstance(target, dict):
        raise NautobotError(_UNEXPECTED)
    return {
        "association_id": _uuid(row.get("id")),
        "kind": kind,
        "id": _uuid(target.get("id")),
        "name": str(target.get("name") or ""),
        "email": str(target.get("email") or ""),
        "phone": str(target.get("phone") or ""),
        "role": _named(row.get("role")),
        "status": _named(row.get("status")),
    }


async def fetch_contact_associations(
    client: GraphQLClient, device_id: str
) -> list[dict[str, Any]]:
    """Every contact and team association of one device, contacts first, then by name.

    Never partial: a caller may delete what is not in this list's counterpart, so a second page
    an unreadable row or a row of another object raises ``NautobotError``.
    """
    if not re.fullmatch(UUID_PATTERN, device_id):
        raise ValueError("device_id must be a UUID")
    data = await client.rest_get(
        "extras/contact-associations/"
        f"?associated_object_type={DEVICE_OBJECT_TYPE}"
        f"&associated_object_id={device_id}&depth=1&limit={_LIMIT}"
    )
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or data.get("next"):
        raise NautobotError(_UNEXPECTED)
    canonical = str(uuid.UUID(device_id))
    rows = [_association(row, canonical) for row in data["results"]]
    return sorted(rows, key=lambda r: (r["kind"], r["name"], r["role"]["name"]))
