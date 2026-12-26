"""``list_location_custom_values``: every location by id, for inherited custom field values."""

from nautobot_read.queries.locations import list_location_custom_values
from tests.conftest import UUID_BER, UUID_DE


async def test_every_location_comes_by_its_id(ctx, nautobot):
    found = await list_location_custom_values(ctx)

    assert found[UUID_BER]["parent"]["id"] == UUID_DE
    assert found[UUID_DE]["name"] == "Germany"
