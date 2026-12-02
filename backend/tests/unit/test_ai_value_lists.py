"""``value_list_fields`` / ``load_value_lists`` (AT5-04): the one loop the filter tools share."""

from __future__ import annotations

import asyncio

import pytest

from services.ai_assistant.inventory_filter import (
    FilterInput,
    load_value_lists,
    value_list_fields,
)


def _filter(*fields: str, group: tuple[str, ...] = ()) -> FilterInput:
    def cond(field: str) -> dict:
        return {"field": field, "operator": "equals", "value": "x"}

    return FilterInput.model_validate(
        {
            "conditions": [cond(f) for f in fields],
            "groups": [{"conditions": [cond(f) for f in group]}] if group else [],
        }
    )


def test_the_value_list_fields_are_sorted_distinct_and_include_groups() -> None:
    filter_ = _filter("role", "name", "role", group=("location", "name"))

    assert value_list_fields(filter_) == ["location", "role"]


def test_a_filter_without_value_list_fields_has_none() -> None:
    assert value_list_fields(_filter("name")) == []


class _Loader:
    def __init__(self, rows: dict[str, list[dict[str, str]]] | None = None) -> None:
        self.calls: list[str] = []
        self.rows = rows or {}

    async def __call__(self, field: str) -> list[dict[str, str]]:
        self.calls.append(field)
        return self.rows.get(field, [])


def test_each_field_is_read_once_in_order() -> None:
    load = _Loader({"role": [{"value": "r", "label": "R"}]})

    known = asyncio.run(load_value_lists(load, ["role", "status"]))

    assert load.calls == ["role", "status"]
    assert known == {"role": [{"value": "r", "label": "R"}], "status": []}


def test_a_cache_keeps_what_it_has_and_is_filled_in_place() -> None:
    load = _Loader()
    cache = {"role": [{"value": "kept", "label": "Kept"}]}

    result = asyncio.run(load_value_lists(load, ["role", "tag"], cache))

    assert load.calls == ["tag"]
    assert result is cache
    assert cache["role"] == [{"value": "kept", "label": "Kept"}]
    assert "tag" in cache


def test_an_empty_list_is_cached_as_empty_and_not_read_again() -> None:
    load = _Loader()
    cache: dict[str, list[dict[str, str]]] = {}

    asyncio.run(load_value_lists(load, ["role"], cache))
    asyncio.run(load_value_lists(load, ["role"], cache))

    assert load.calls == ["role"]


def test_an_error_from_the_loader_reaches_the_caller() -> None:
    async def boom(field: str) -> list[dict[str, str]]:
        raise RuntimeError(field)

    with pytest.raises(RuntimeError, match="role"):
        asyncio.run(load_value_lists(boom, ["role"]))
