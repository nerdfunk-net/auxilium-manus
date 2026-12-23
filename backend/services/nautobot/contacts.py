"""Nautobot contacts and teams: the picker lists and the association writes.

Contacts, teams and roles are only listed, never created. The read of a device's associations is
``nautobot_read.queries.contacts``.
"""

from __future__ import annotations

from typing import Any, Literal

from nautobot_read.queries.contacts import DEVICE_OBJECT_TYPE

from services.nautobot.common.rest import rest_paginate, rest_query
from services.nautobot.credentials_bound_client import CredentialsBoundNautobotClient

ContactKind = Literal["contact", "team"]
ASSOCIATION_CONTENT_TYPE = "extras.contactassociation"
_ASSOCIATIONS = "extras/contact-associations/"


class NautobotContactsService:
    """Thin wrapper over Nautobot's contact, team and contact-association REST surface."""

    def __init__(self, client: CredentialsBoundNautobotClient) -> None:
        self._client = client

    async def _list(self, path: str, **params: Any) -> list[dict[str, Any]]:
        query = rest_query(**params, limit=1000, format="json")
        return await rest_paginate(self._client, f"{path}?{query}")

    async def list_contacts(self) -> list[dict[str, Any]]:
        return await self._list("extras/contacts/")

    async def list_teams(self) -> list[dict[str, Any]]:
        return await self._list("extras/teams/")

    async def list_roles(self) -> list[dict[str, Any]]:
        return await self._list("extras/roles/", content_types=ASSOCIATION_CONTENT_TYPE)

    async def create_association(
        self, *, device_id: str, kind: ContactKind, target_id: str, role_id: str, status_id: str
    ) -> None:
        await self._client.rest_request(
            endpoint=_ASSOCIATIONS,
            method="POST",
            data={
                kind: target_id,
                "associated_object_type": DEVICE_OBJECT_TYPE,
                "associated_object_id": device_id,
                "role": role_id,
                "status": status_id,
            },
        )

    async def set_association_status(self, association_id: str, status_id: str) -> None:
        await self._client.rest_request(
            endpoint=f"{_ASSOCIATIONS}{association_id}/",
            method="PATCH",
            data={"status": status_id},
        )

    async def delete_association(self, association_id: str) -> None:
        """Remove the link only; the contact or team itself stays."""
        await self._client.rest_request(
            endpoint=f"{_ASSOCIATIONS}{association_id}/", method="DELETE"
        )
