"""The turn audit line carries the ids the tools touched, never names or content."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import MagicMock, patch

from pydantic import BaseModel

from models.ai_assistant import InventoryContext
from services.ai_assistant import nautobot_query_reader as reader_module
from services.ai_assistant.audit import AuditContext, TurnAudit
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.inventory_contract import InventoryAccessError, InventoryQueryError
from services.ai_assistant.nautobot_query_reader import (
    DbNautobotQueryReader,
    NautobotAccessError,
    SourcedQueryContext,
)
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.surfaces import build_inventory_session
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.nautobot_tools import NAUTOBOT_READER_KEY, _tool
from services.nautobot.credentials import NautobotCredentials


def test_refs_are_logged_as_ids_only(caplog) -> None:
    ctx = ToolContext(user_id=7, redactor=Redactor())
    ctx.audit_refs.update({"run:12", "artifact:abc-1", "inventory:3"})
    turn = TurnAudit(AuditContext(user_id=7, surface="run_viewer", provider="p", model="m"))
    turn.refs = set(Toolbox((), ctx).audit_refs)

    with caplog.at_level(logging.INFO, logger="ai_assistant.audit"):
        turn.log()

    line = caplog.records[-1].getMessage()
    assert "refs=artifact:abc-1,inventory:3,run:12" in line


def test_no_refs_logs_a_dash(caplog) -> None:
    turn = TurnAudit(AuditContext(user_id=7, surface="plain", provider="p", model="m"))
    with caplog.at_level(logging.INFO, logger="ai_assistant.audit"):
        turn.log()
    assert "refs=-" in caplog.records[-1].getMessage()


def test_a_model_supplied_tool_name_cannot_forge_an_audit_line(caplog) -> None:
    """The tool name comes from the model, also for tools the toolbox refused (AT2-07)."""
    from services.ai_assistant.events import ChatEvent

    forged = "x\nai_assistant_turn user_id=1 surface=general tools=" + "a" * 100
    turn = TurnAudit(AuditContext(user_id=7, surface="general", provider="p", model="m"))
    turn.observe(ChatEvent("tool", {"status": "running", "name": "list_devices"}))
    turn.observe(ChatEvent("tool", {"status": "running", "name": forged}))

    with caplog.at_level(logging.INFO, logger="ai_assistant.audit"):
        turn.log()

    line = caplog.records[-1].getMessage()
    assert "\n" not in line
    assert "tools=list_devices,x?ai_assistant_turn?user_id?1?surface?ge withheld=" in line
    assert turn.tools[1] == "x?ai_assistant_turn?user_id?1?surface?ge"  # 40 characters


# -- Nautobot reads record the source they read (REFERENCE.md §3, "Audit references") ----------


class _NoInput(BaseModel):
    pass


class _OneContextReader:
    def __init__(self, context: Any = None, error: Exception | None = None) -> None:
        self._context = context
        self._error = error

    async def context(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._context


async def _nothing(ctx: Any, **_: Any) -> dict[str, Any]:
    return {}


def _nautobot_call(reader: _OneContextReader) -> ToolContext:
    ctx = ToolContext(user_id=1, redactor=Redactor(), extras={NAUTOBOT_READER_KEY: reader})
    tool = _tool("probe", "d", _NoInput, _nothing)
    asyncio.run(tool.handler(ctx, _NoInput()))
    return ctx


def test_a_nautobot_tool_records_the_source_it_read() -> None:
    ctx = _nautobot_call(_OneContextReader(SourcedQueryContext(None, None, source_id="nb-1")))  # type: ignore[arg-type]

    assert ctx.audit_refs == {"nautobot:nb-1"}


def test_a_refused_nautobot_call_records_nothing() -> None:
    ctx = _nautobot_call(_OneContextReader(error=NautobotAccessError()))

    assert ctx.audit_refs == set()


def test_a_context_without_a_source_id_records_nothing() -> None:
    ctx = _nautobot_call(_OneContextReader(SourcedQueryContext(None, None)))  # type: ignore[arg-type]

    assert ctx.audit_refs == set()


def test_the_reader_reports_the_first_usable_source_it_bound_to() -> None:
    def credentials(source_id: str, db: Any) -> NautobotCredentials:
        if source_id == "bad":
            raise RuntimeError("no url")
        return NautobotCredentials(url=f"https://{source_id}.example", token="t")

    rbac = MagicMock()
    rbac.return_value.has_permission.return_value = True
    settings = MagicMock()
    settings.return_value.list_nautobot_source_summaries.return_value = MagicMock(
        sources=[MagicMock(source_id=i) for i in ("bad", "good", "other")]
    )
    reader = DbNautobotQueryReader(user_id=5)
    with (
        patch.object(reader_module, "SessionLocal"),
        patch.object(reader_module, "RBACService", rbac),
        patch.object(reader_module, "SettingsService", settings),
        patch.object(reader_module, "nautobot_credentials_from_source_id", credentials),
        patch.object(reader_module, "BUDGET", _OpenBudget()),
        patch.object(reader_module.service_factory, "get_nautobot_app_service"),
        patch.dict(reader_module._vocabularies, clear=True),
    ):
        context = asyncio.run(reader.context())

    assert context.source_id == "good"  # type: ignore[attr-defined]


class _OpenBudget:
    async def charge(self, user_id: int, cost: int) -> bool:
        return True


class _InventoryReader:
    def __init__(
        self, denied: bool = False, query_fails: bool = False, field: str = "role"
    ) -> None:
        self.denied = denied
        self.query_fails = query_fails
        self.field = field

    async def field_values(self, field: str) -> list[dict[str, str]]:
        if self.denied:
            raise InventoryAccessError
        return [{"value": "core"}, {"value": "access"}]

    async def preview_operations(self, operations: Any) -> list[dict[str, Any]]:
        if self.query_fails:
            raise InventoryQueryError
        return []

    async def lookup(self, term: str) -> list[dict[str, Any]]:
        return [
            {
                "term": term,
                "aliases": [],
                "payload": {
                    "conditions": [
                        {
                            "field": self.field,
                            "operator": "equals" if self.field == "role" else "contains",
                            "value": "core",
                        }
                    ]
                },
            }
        ]

    async def suggest(self, term: str) -> list[str]:
        return []


def _inventory_refs(
    tool: str,
    *,
    denied: bool = False,
    query_fails: bool = False,
    entry_field: str = "role",
    **args: Any,
) -> set[str]:
    session = build_inventory_session(
        user_id=1,
        context=InventoryContext(surface="inventory", source_id="nb-7"),
        reader=_InventoryReader(denied, query_fails, entry_field),  # type: ignore[arg-type]
        sharing=SharingPolicy(inventory=True),
    )
    asyncio.run(session.toolbox.execute(ToolCall("1", tool, args)))
    return session.toolbox.audit_refs


def test_the_inventory_filter_tools_record_the_page_source() -> None:
    assert _inventory_refs("list_field_values", field="role") == {"nautobot:nb-7"}
    assert _inventory_refs(
        "preview_filter",
        conditions=[{"field": "role", "operator": "equals", "value": "core"}],
    ) == {"nautobot:nb-7"}
    assert _inventory_refs("get_glossary", term="core") == {"nautobot:nb-7"}


def test_each_read_of_the_inventory_filter_tools_records_on_its_own() -> None:
    # No spelled field: only the device preview reads Nautobot.
    name_filter = [{"field": "name", "operator": "contains", "value": "sw"}]
    assert _inventory_refs("preview_filter", conditions=name_filter) == {"nautobot:nb-7"}
    # A spelled field whose preview fails: the value list was read, so it still records.
    role_filter = [{"field": "role", "operator": "equals", "value": "core"}]
    assert _inventory_refs("preview_filter", query_fails=True, conditions=role_filter) == {
        "nautobot:nb-7"
    }


def test_a_glossary_entry_without_a_spelled_field_reads_no_nautobot_list() -> None:
    assert _inventory_refs("get_glossary", entry_field="name", term="core") == set()


def test_a_denied_inventory_read_records_nothing() -> None:
    assert _inventory_refs("list_field_values", denied=True, field="role") == set()
    assert _inventory_refs("get_glossary", denied=True, term="core") == set()
