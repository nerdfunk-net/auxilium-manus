"""Tests for services/nautobot/contacts.py."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock

from services.nautobot.contacts import NautobotContactsService


def _client() -> MagicMock:
    client = MagicMock()
    client.rest_request = AsyncMock(return_value={"results": [{"id": "1"}], "next": None})
    return client


class ContactsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_contacts_teams_and_association_roles(self) -> None:
        client = _client()
        service = NautobotContactsService(client)
        for method, prefix in (
            (service.list_contacts, "extras/contacts/?"),
            (service.list_teams, "extras/teams/?"),
            (service.list_roles, "extras/roles/?content_types=extras.contactassociation"),
        ):
            self.assertEqual(await method(), [{"id": "1"}])
            self.assertTrue(client.rest_request.call_args.kwargs["endpoint"].startswith(prefix))

    async def test_writes_associations(self) -> None:
        client = _client()
        service = NautobotContactsService(client)
        await service.create_association(
            device_id="d", kind="team", target_id="t", role_id="r", status_id="s"
        )
        self.assertEqual(
            client.rest_request.call_args.kwargs["data"],
            {"team": "t", "associated_object_type": "dcim.device",
             "associated_object_id": "d", "role": "r", "status": "s"},
        )
        await service.set_association_status("a", "s2")
        self.assertEqual(client.rest_request.call_args.kwargs["method"], "PATCH")
        await service.delete_association("a")
        self.assertEqual(
            client.rest_request.call_args.kwargs,
            {"endpoint": "extras/contact-associations/a/", "method": "DELETE"},
        )


if __name__ == "__main__":
    unittest.main()
