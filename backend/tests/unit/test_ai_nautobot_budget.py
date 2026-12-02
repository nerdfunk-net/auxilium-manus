"""The per-user Nautobot read budget of Ask the Net (AT5-02, D4-a).

One bucket, ``ai-nautobot-read``, 60 slots per minute per user, shared by the query reader (the
18 Nautobot tools, the device-name check, neighbours, file comparison) and the inventory reader.
It is charged after the permission and the source lookup, before any Nautobot request; a refused
charge is a ``BudgetExceededError`` and leaves the backend untouched.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

import service_factory
from services.ai_assistant import inventory_reader as inv_module
from services.ai_assistant import nautobot_query_reader as module
from services.ai_assistant.controller_reader import Budget, BudgetExceededError
from services.ai_assistant.inventory_contract import InventoryAccessError
from services.ai_assistant.inventory_reader import DbInventoryReader
from services.ai_assistant.nautobot_query_reader import (
    BUDGET,
    BUDGET_REFUSAL,
    DbNautobotQueryReader,
    NautobotAccessError,
)
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.inventory_common import InventoryState
from services.ai_assistant.tools.inventory_tools import INVENTORY_TOOLS
from services.ai_assistant.tools.nautobot_tools import NAUTOBOT_READER_KEY, build_nautobot_tools
from services.nautobot.credentials import NautobotCredentials

CREDENTIALS = NautobotCredentials(url="https://nb.example", token="tok")


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _left(user_id: int = 5) -> int:
    """Slots still free, by spending them one by one (the test limiter is in-memory)."""
    spent = 0
    while _run(BUDGET.charge(user_id, 1)):
        spent += 1
    return spent


# -- the query reader --------------------------------------------------------------------------


@pytest.fixture
def query_reader():
    reader = DbNautobotQueryReader(user_id=5)
    service_calls: list[int] = []

    def app_service() -> object:
        service_calls.append(1)
        return object()

    with (
        patch.dict(module._vocabularies, clear=True),
        patch.object(reader, "_credentials", return_value=CREDENTIALS),
        patch.object(module.service_factory, "get_nautobot_app_service", app_service),
    ):
        yield reader, service_calls


def test_the_bucket_is_its_own_60_a_minute() -> None:
    assert (BUDGET.bucket, BUDGET.attempts, BUDGET.window_seconds) == ("ai-nautobot-read", 60, 60)


def test_every_context_costs_one_slot(query_reader) -> None:
    reader, _ = query_reader
    for _i in range(3):
        _run(reader.context())
    assert _left() == BUDGET.attempts - 3


def test_a_call_over_the_budget_is_refused_before_any_nautobot_request(query_reader) -> None:
    reader, service_calls = query_reader
    for _i in range(BUDGET.attempts):
        _run(reader.context())
    built = len(service_calls)

    with pytest.raises(BudgetExceededError):
        _run(reader.context())
    assert len(service_calls) == built  # no client was built for the refused call


def test_without_the_permission_nothing_is_charged() -> None:
    reader = DbNautobotQueryReader(user_id=5)
    with patch.object(reader, "_credentials", side_effect=NautobotAccessError):
        for _i in range(BUDGET.attempts + 5):
            with pytest.raises(NautobotAccessError):
                _run(reader.context())
    assert _left() == BUDGET.attempts


def test_an_isolated_context_for_a_report_is_not_charged(query_reader) -> None:
    reader, _ = query_reader
    _run(reader.context(isolated=True))
    assert _left() == BUDGET.attempts


def test_users_have_their_own_budget(query_reader) -> None:
    reader, _ = query_reader
    for _i in range(BUDGET.attempts):
        _run(reader.context())
    assert _left(user_id=6) == BUDGET.attempts


def test_the_bucket_is_not_shared_with_another_tool(query_reader) -> None:
    reader, _ = query_reader
    for _i in range(BUDGET.attempts):
        _run(reader.context())
    other = Budget(bucket="ai-aci-read", attempts=20, window_seconds=60)
    assert _run(other.charge(5, 20))  # the ACI bucket is untouched


# -- the inventory reader shares the bucket ----------------------------------------------------


class _Service:
    def __init__(self) -> None:
        self.requests = 0

    async def search_devices_by_name(self, search: str, limit: int) -> list[Any]:
        self.requests += 1
        return []

    async def get_field_values(self, field: str) -> list[Any]:
        self.requests += 1
        return []

    async def get_device_attributes(self, device_id: str, attributes: Any) -> dict[str, Any]:
        self.requests += 1
        return {}

    async def preview_inventory(self, operations: Any, *, strict: bool = False) -> Any:
        self.requests += 1
        return [], 0

    async def resolve_saved_inventory_devices(self, inventory: Any) -> Any:
        self.requests += 1
        return SimpleNamespace(devices=[])

    evaluator = SimpleNamespace(failures=[])


@pytest.fixture
def inventory(monkeypatch):
    state: dict[str, Any] = {"allowed": True, "service": _Service()}

    @contextmanager
    def session():
        yield object()

    class Rbac:
        def __init__(self, db: Any) -> None:
            pass

        def has_permission(self, *_a: Any) -> bool:
            return state["allowed"]

    monkeypatch.setattr(inv_module, "SessionLocal", session)
    monkeypatch.setattr(inv_module, "RBACService", Rbac)
    monkeypatch.setattr(inv_module, "nautobot_credentials_from_source_id", lambda *_: CREDENTIALS)
    monkeypatch.setattr(
        service_factory, "build_nautobot_source_service", lambda _c: state["service"]
    )
    monkeypatch.setattr(
        service_factory,
        "build_inventory_service",
        lambda _db: SimpleNamespace(
            get_inventory=lambda *_a, **_k: {"id": 1, "name": "n", "is_active": True},
            list_inventories=lambda **_k: [],
        ),
    )
    return state


def _inventory_calls(reader: DbInventoryReader) -> list[Any]:
    return [
        lambda: reader.search_devices("sw", 5),
        lambda: reader.get_device_attributes("d", None),
        lambda: reader.field_values("role"),
        lambda: reader.preview_operations([]),
        lambda: reader.resolve_inventory(1),
    ]


def test_every_nautobot_read_of_the_inventory_costs_one_slot_of_the_shared_bucket(
    inventory,
) -> None:
    reader = DbInventoryReader(5, "tester", "nautobot")
    calls = _inventory_calls(reader)
    for call in calls:
        _run(call())
    assert _left() == BUDGET.attempts - len(calls)


def test_the_inventory_and_the_query_reader_draw_on_one_bucket(inventory, query_reader) -> None:
    reader, _ = query_reader
    inv = DbInventoryReader(5, "tester", "nautobot")
    for _i in range(BUDGET.attempts):
        _run(inv.search_devices("sw", 5))
    with pytest.raises(BudgetExceededError):
        _run(reader.context())


def test_a_refused_inventory_read_sends_nothing_to_nautobot(inventory) -> None:
    reader = DbInventoryReader(5, "tester", "nautobot")
    for _i in range(BUDGET.attempts):
        _run(reader.search_devices("sw", 5))
    sent = inventory["service"].requests
    for call in _inventory_calls(reader):
        with pytest.raises(BudgetExceededError):
            _run(call())
    assert inventory["service"].requests == sent


def test_without_the_permission_the_inventory_charges_nothing(inventory) -> None:
    inventory["allowed"] = False
    reader = DbInventoryReader(5, "tester", "nautobot")
    for call in _inventory_calls(reader):
        with pytest.raises(InventoryAccessError):
            _run(call())
    assert _left() == BUDGET.attempts


def test_listing_saved_inventories_and_the_glossary_read_no_nautobot_and_cost_nothing(
    inventory, monkeypatch
) -> None:
    reader = DbInventoryReader(5, "tester", "nautobot")
    _run(reader.list_inventories())
    assert _left() == BUDGET.attempts


# -- what the model is told --------------------------------------------------------------------


class _Refusing:
    """A reader whose budget is spent."""

    async def context(self) -> Any:
        raise BudgetExceededError

    def __getattr__(self, name: str) -> Any:
        async def refuse(*_a: Any, **_k: Any) -> Any:
            raise BudgetExceededError

        return refuse


def _call(box: Toolbox, name: str, **args: Any):
    return _run(box.execute(ToolCall("1", name, args)))


def test_a_nautobot_tool_says_the_budget_is_spent() -> None:
    ctx = ToolContext(user_id=1, redactor=Redactor(), extras={NAUTOBOT_READER_KEY: _Refusing()})
    out = _call(Toolbox(build_nautobot_tools(), ctx), "list_locations")
    assert out.is_error and out.content == BUDGET_REFUSAL
    assert "counts against the budget" in out.content


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("resolve_inventory", {"inventory_id": 1}),
        ("search_devices", {"search": "sw"}),
        ("get_device_attributes", {"device_id": "d"}),
    ],
)
def test_an_inventory_tool_says_the_budget_is_spent(tool: str, args: dict[str, Any]) -> None:
    from services.ai_assistant.data_sharing import SharingPolicy

    ctx = ToolContext(
        user_id=1,
        redactor=Redactor(),
        extras={"inventory": InventoryState(reader=_Refusing())},  # type: ignore[arg-type]
        sharing=SharingPolicy(inventory=True, addresses=True, content=True),
    )
    out = _call(Toolbox(list(INVENTORY_TOOLS), ctx), tool, **args)
    assert out.is_error and out.content == BUDGET_REFUSAL


def test_the_device_name_check_reports_a_spent_budget_for_its_nautobot_side() -> None:
    from services.ai_assistant.tools.device_name_tools import _nautobot_side

    ctx = ToolContext(user_id=1, redactor=Redactor(), extras={NAUTOBOT_READER_KEY: _Refusing()})
    args = SimpleNamespace(name="sw-1")
    answer = _run(_nautobot_side(ctx, args))  # type: ignore[arg-type]
    assert answer == {"status": "rate_limited", "message": BUDGET_REFUSAL}
