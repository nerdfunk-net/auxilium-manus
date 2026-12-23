from typing import Any

import pytest

from nautobot_read.client import GraphQLClient, NautobotError
from nautobot_read.queries.contacts import fetch_contact_associations

DEVICE = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

def _id(digit: str) -> str:
    return f"{digit * 8}-{digit * 4}-{digit * 4}-{digit * 4}-{digit * 12}"


A1, A2, C1, T1, R1, R2, S1 = (_id(d) for d in "1234567")
ON_DEVICE = {"associated_object_type": "dcim.device", "associated_object_id": DEVICE}
CONTACT_ROW = {
    **ON_DEVICE, "id": A1,
    "contact": {"id": C1, "name": "Ann", "email": "a@x.test", "phone": "1"}, "team": None,
    "role": {"id": R1, "name": "Billing"}, "status": {"id": S1, "name": "Active"},
}
TEAM_ROW = {
    **ON_DEVICE, "id": A2.upper(), "contact": None, "team": {"id": T1, "name": "Ops"},
    "role": {"id": R2, "name": "Admin"}, "status": {"id": S1, "name": "Active"},
}


class _Client(GraphQLClient):
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.endpoints: list[str] = []

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        raise AssertionError("contacts are read over REST")

    async def rest_get(self, endpoint: str) -> Any:
        self.endpoints.append(endpoint)
        return self.answer


async def test_reads_contacts_and_teams_of_one_device() -> None:
    client = _Client({"results": [TEAM_ROW, CONTACT_ROW], "next": None})
    result = await fetch_contact_associations(client, DEVICE)
    active = {"id": S1, "name": "Active"}
    assert result == [
        {"association_id": A1, "kind": "contact", "id": C1, "name": "Ann", "email": "a@x.test",
         "phone": "1", "role": {"id": R1, "name": "Billing"}, "status": active},
        {"association_id": A2, "kind": "team", "id": T1, "name": "Ops", "email": "",
         "phone": "", "role": {"id": R2, "name": "Admin"}, "status": active},
    ]
    assert client.endpoints == [
        "extras/contact-associations/?associated_object_type=dcim.device"
        f"&associated_object_id={DEVICE}&depth=1&limit=1000"
    ]


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"results": [CONTACT_ROW], "next": "http://x/api/?offset=1000"},
        {"results": ["not-an-object"]},
        {"results": [{**CONTACT_ROW, "contact": None}]},
        {"results": [{**CONTACT_ROW, "id": ""}]},
        {"results": [{**CONTACT_ROW, "id": "../../dcim/devices/x"}]},
        {"results": [{**CONTACT_ROW, "contact": {"id": "c1"}}]},
        {"results": [{**CONTACT_ROW, "role": None}]},
        {"results": [{**CONTACT_ROW, "status": {"id": "x"}}]},
        {"results": [{**CONTACT_ROW, "associated_object_id": A1}]},
        {"results": [{**CONTACT_ROW, "associated_object_type": "dcim.location"}]},
    ],
)
async def test_refuses_an_incomplete_or_unexpected_answer(answer: Any) -> None:
    with pytest.raises(NautobotError):
        await fetch_contact_associations(_Client(answer), DEVICE)


async def test_refuses_a_device_id_that_is_not_a_uuid() -> None:
    client = _Client({"results": []})
    with pytest.raises(ValueError):
        await fetch_contact_associations(client, "x&y=1")
    assert client.endpoints == []
