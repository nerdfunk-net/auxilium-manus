"""``list_device_custom_fields``: the definitions of the custom fields of devices."""

import pytest

from nautobot_read.client import NautobotError
from nautobot_read.queries.custom_fields import list_device_custom_fields

FIELD = {
    "id": "f1",
    "key": "net",
    "label": "Net",
    "description": "Network of the device",
    "type": {"value": "select", "label": "Selection"},
}
CHOICE = {"value": "lab", "custom_field": {"id": "f1"}}


def _answers(nautobot, fields, choices):
    async def rest_get(endpoint):
        nautobot.rest_calls.append(endpoint)
        return choices if "choices" in endpoint else fields

    nautobot.rest_get = rest_get


async def test_a_field_comes_with_its_type_and_choices(ctx, nautobot):
    _answers(nautobot, {"results": [FIELD], "next": None}, {"results": [CHOICE], "next": None})

    fields = await list_device_custom_fields(ctx)

    assert fields == [
        {
            "key": "net",
            "label": "Net",
            "description": "Network of the device",
            "type": "select",
            "choices": ["lab"],
        }
    ]
    assert "content_types=dcim.device" in nautobot.rest_calls[0]


async def test_choices_are_not_read_without_a_selection_field(ctx, nautobot):
    _answers(nautobot, {"results": [FIELD | {"type": "date"}], "next": None}, {})

    fields = await list_device_custom_fields(ctx)

    assert (fields[0]["type"], fields[0]["choices"]) == ("date", [])
    assert len(nautobot.rest_calls) == 1


@pytest.mark.parametrize("answer", [{"detail": "no"}, []])
async def test_a_partial_or_odd_answer_is_an_error(ctx, nautobot, answer):
    _answers(nautobot, answer, {})

    with pytest.raises(NautobotError):
        await list_device_custom_fields(ctx)


async def test_long_lists_are_read_page_by_page(ctx, nautobot):
    pages = {
        0: {"results": [FIELD], "next": "more"},
        500: {"results": [FIELD | {"id": "f2", "key": "zzz"}], "next": None},
    }

    async def rest_get(endpoint):
        nautobot.rest_calls.append(endpoint)
        if "choices" in endpoint:
            return {"results": [CHOICE], "next": None}
        return pages[int(endpoint.rsplit("offset=", 1)[1])]

    nautobot.rest_get = rest_get

    assert [f["key"] for f in await list_device_custom_fields(ctx)] == ["net", "zzz"]


async def test_a_list_that_never_ends_is_an_error(ctx, nautobot):
    _answers(nautobot, {"results": [FIELD], "next": "more"}, {})

    with pytest.raises(NautobotError):
        await list_device_custom_fields(ctx)
