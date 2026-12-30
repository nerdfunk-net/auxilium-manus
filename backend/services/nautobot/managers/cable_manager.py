"""Cables of Nautobot devices over REST.

Uses the ``termination_a`` / ``termination_b`` fields, which Nautobot 3.2+ keeps next to its
multi-connector model. List, create and delete verified live on 3.3.2; not on 3.1 or 3.2.
"""

from __future__ import annotations

from typing import Any

from services.nautobot.api_protocol import NautobotApi
from services.nautobot.common.rest import rest_paginate, rest_query

_INTERFACE_TYPE = "dcim.interface"


class CableManager:
    def __init__(self, nautobot: NautobotApi) -> None:
        self.nautobot = nautobot

    async def list_interfaces(self, device_id: str) -> list[dict[str, Any]]:
        endpoint = f"dcim/interfaces/?{rest_query(device_id=device_id, limit=1000)}"
        return await rest_paginate(self.nautobot, endpoint)

    async def list_cables(self, device_id: str) -> list[dict[str, Any]]:
        endpoint = f"dcim/cables/?{rest_query(device_id=device_id, limit=1000)}"
        return await rest_paginate(self.nautobot, endpoint)

    async def create_cable(self, a_id: str, b_id: str, status_id: str) -> None:
        await self.nautobot.rest_request(
            endpoint="dcim/cables/",
            method="POST",
            data={
                "termination_a_type": _INTERFACE_TYPE,
                "termination_a_id": a_id,
                "termination_b_type": _INTERFACE_TYPE,
                "termination_b_id": b_id,
                "status": status_id,
            },
        )

    async def delete_cable(self, cable_id: str) -> None:
        await self.nautobot.rest_request(endpoint=f"dcim/cables/{cable_id}/", method="DELETE")
