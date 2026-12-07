"""Shared fakes for the AI assistant tests.

Cross-family helpers (decision D8-h). The controller readers (Catalyst Center, ACI) share one
contract since H5, so their fakes share ``FakeControllerReader``; the per-controller fake services
stay in their modules.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterable, Mapping, Sequence
from types import SimpleNamespace
from typing import Any

from services.ai_assistant.catalyst_center_reader import CatalystSource
from services.ai_assistant.controller_reader import Budget, pick_and_charge
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.device_access import (
    DeviceNoAddressError,
    DeviceNotFoundError,
    ResolvedDevice,
)
from services.ai_assistant.output_parser import ParsedCommand
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.tools.base import Tool, Toolbox, ToolContext, ToolOutput

# -- sharing presets -------------------------------------------------------------------------

#: Nothing shared: the production default (fail closed).
SHARE_NOTHING = SharingPolicy()
#: Device basics only (the inventory switch).
SHARE_BASIC = SharingPolicy(inventory=True)
#: Every switch the tool families read: inventory, addresses and content. Custom fields, config
#: context and report data belong to single surfaces and stay off; a test that needs them says so.
SHARE_ALL = SharingPolicy(inventory=True, addresses=True, content=True)


# -- controller readers ----------------------------------------------------------------------


class FakeControllerReader:
    """A Catalyst Center or ACI reader over canned sources.

    Only the permission check and the credentials are faked (``error`` stands for a reader
    error such as no permission); the source pick and the per-user budget are the real
    ``controller_reader.pick_and_charge`` and ``Budget``, so budget tests run the production code.
    ``calls`` counts ``sources()`` calls, ``charged`` the slots asked for. A subclass whose
    sources depend on attributes a test changes later overrides ``canned()``.
    """

    def __init__(
        self,
        sources: Sequence[Any] = (),
        *,
        budget: Budget,
        error: Exception | None = None,
        user_id: int = 1,
    ) -> None:
        self._sources, self.error, self.calls = tuple(sources), error, 0
        self._budget, self._user_id = budget, user_id
        self.charged: list[int] = []

    async def sources(self, *, only: str | None = None, cost: int = 1) -> tuple[Any, ...]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        picked = await pick_and_charge(
            self.canned(), only=only, cost=cost, budget=self._budget, user_id=self._user_id
        )
        self.charged.append(cost * len(picked))
        return picked

    def canned(self) -> tuple[Any, ...]:
        return self._sources

    async def charge(self, cost: int) -> bool:
        self.charged.append(cost)
        return await self._budget.charge(self._user_id, cost)


# -- tool context and calls ------------------------------------------------------------------


def catalyst_source(
    source_id: str,
    devices: Any = None,
    details: Any = None,
    *,
    fabric: Any = None,
    health: Any = None,
    site_health: Any = None,
    border: Any = None,
    clients: Any = None,
) -> CatalystSource:
    """A Catalyst Center source of fakes; services a test does not use stay ``None``."""
    return CatalystSource(source_id, devices, details, fabric, health, site_health, border, clients)


def tool_context(
    extras: Mapping[str, Any] | None = None,
    *,
    sharing: SharingPolicy = SHARE_NOTHING,
    user_id: int = 1,
    redactor: Redactor | None = None,
) -> ToolContext:
    """A ``ToolContext`` as the surfaces build it; shares nothing unless told to."""
    return ToolContext(
        user_id=user_id,
        redactor=redactor if redactor is not None else Redactor(),
        extras=dict(extras or {}),
        sharing=sharing,
    )


def toolbox(
    tools: Iterable[Tool], extras: Mapping[str, Any] | None = None, **context: Any
) -> Toolbox:
    """A ``Toolbox`` over ``tools`` with a ``tool_context(extras, **context)``."""
    return Toolbox(tools, tool_context(extras, **context))


def call_tool(box: Toolbox, name: str, /, **tool_input: Any) -> ToolOutput:
    """One tool call through the choke point (``Toolbox.execute``), as the agent loop makes it.

    Positional-only: a tool input may itself be called ``name``.
    """
    return asyncio.run(box.execute(ToolCall(id="1", name=name, input=tool_input)))


def call_handler(
    tools: Iterable[Tool], name: str, ctx: ToolContext, /, **tool_input: Any
) -> ToolOutput:
    """Call the handler of tool ``name`` directly, **without** the choke point (no redaction of
    ``content``, no cap): for tests of what the handler itself returns."""
    tool = next(t for t in tools if t.name == name)
    return asyncio.run(tool.handler(ctx, tool.input_model(**tool_input)))


def output_json(out: ToolOutput) -> Any:
    """The JSON body of a successful tool answer (fails the test on an error answer)."""
    assert not out.is_error, out.content
    return json.loads(out.content)


def call_json(box: Toolbox, name: str, /, **tool_input: Any) -> Any:
    """``call_tool`` and the JSON body of its successful answer."""
    return output_json(call_tool(box, name, **tool_input))


# -- result store ----------------------------------------------------------------------------


async def allow_all_permissions(required: object) -> bool:
    """A ``PERMISSION_CHECK_KEY`` answer for tests that do not exercise the permission re-check."""
    return True


class InMemoryResultBackend:
    """``ResultBackend`` for tests (moved out of production code, AT12 R1). Honours the TTL."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, str]] = {}

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._data[key] = (time.monotonic() + ttl_seconds, value)

    def get(self, key: str) -> str | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        if entry[0] <= time.monotonic():
            del self._data[key]
            return None
        return entry[1]


# -- device resolver -------------------------------------------------------------------------

LAB_DEVICE = ResolvedDevice("nb1", "id-1", "LAB", "10.0.0.1", "cisco_ios", "cisco_ios")


class FakeDeviceResolver:
    """Recording ``DeviceResolver`` with the whole interface the tools use.

    ``resolve`` answers ``device`` (or raises ``error``); ``resolve_by_ip`` answers ``device`` when
    the address is its host; ``resolve_without_address`` is ``resolve`` without the address rule, as
    in ``DbDeviceResolver``. With ``known``, a name is looked up there instead: ``None`` is a match
    (a device named after it, upper case), an exception is raised, any other name is not found.

    ``calls`` records ``(method, argument)`` in order; ``names`` the names asked by either name
    lookup, ``ips`` the addresses asked.
    """

    def __init__(
        self,
        device: ResolvedDevice | None = LAB_DEVICE,
        *,
        error: Exception | None = None,
        known: Mapping[str, Exception | None] | None = None,
    ) -> None:
        self.device, self.error, self.known = device, error, dict(known or {})
        self.calls: list[tuple[str, str]] = []

    @property
    def names(self) -> list[str]:
        return [arg for method, arg in self.calls if method != "resolve_by_ip"]

    @property
    def ips(self) -> list[str]:
        return [arg for method, arg in self.calls if method == "resolve_by_ip"]

    def _answer(self, name: str) -> ResolvedDevice:
        if self.known:
            if name not in self.known:
                raise DeviceNotFoundError
            found = self.known[name]
            if found is not None:
                raise found
            return ResolvedDevice("nb1", f"id-{name}", name.upper(), "10.0.0.1", None, None)
        if self.error is not None:
            raise self.error
        if self.device is None:
            raise DeviceNotFoundError
        return self.device

    async def resolve(self, name: str) -> ResolvedDevice:
        self.calls.append(("resolve", name))
        return self._answer(name)

    async def resolve_by_ip(self, ip: str) -> ResolvedDevice | None:
        self.calls.append(("resolve_by_ip", ip))
        if self.device is None or ip != self.device.host:
            return None
        return self.device

    async def resolve_without_address(self, name: str) -> ResolvedDevice:
        self.calls.append(("resolve_without_address", name))
        try:
            return self._answer(name)
        except DeviceNoAddressError:
            # The device exists; only its address is missing, which this lookup accepts.
            device = self.device or LAB_DEVICE
            return ResolvedDevice(
                device.source_id, device.device_id, name, "", device.platform, device.network_driver
            )


# -- Genie -----------------------------------------------------------------------------------


class FakeGenie:
    """Recording ``GenieParser.parse``.

    With ``answers``, a command in it parses to its value and any other command fails to parse
    (error ``"x"``); without, every command parses to ``{"os": os_name}``. ``error`` is raised
    instead of answering. ``calls`` records ``(os_name, commands)`` per call.
    """

    def __init__(
        self, answers: Mapping[str, Any] | None = None, *, error: Exception | None = None
    ) -> None:
        self.answers, self.error = answers, error
        self.calls: list[tuple[str, list[str]]] = []

    @property
    def commands(self) -> list[list[str]]:
        return [commands for _, commands in self.calls]

    @property
    def os_names(self) -> list[str]:
        return [os_name for os_name, _ in self.calls]

    async def parse(self, os_name: str, outputs: Sequence[tuple[str, str]]) -> list[ParsedCommand]:
        self.calls.append((os_name, [command for command, _ in outputs]))
        if self.error is not None:
            raise self.error
        if self.answers is None:
            return [ParsedCommand(c, {"os": os_name}, None) for c, _ in outputs]
        return [
            ParsedCommand(c, self.answers.get(c), None if c in self.answers else "x")
            for c, _ in outputs
        ]


# -- settings repository and timing ----------------------------------------------------------


class FakeRepo:
    """In-memory stand-in for UserAiSettingsRepository (keyed by user id)."""

    def __init__(self) -> None:
        self.rows: dict[int, SimpleNamespace] = {}

    def get_by_user_id(self, user_id: int):
        return self.rows.get(user_id)

    def upsert(self, user_id: int, values):
        row = self.rows.get(user_id) or SimpleNamespace(
            user_id=user_id,
            enabled=False,
            provider="anthropic",
            model="",
            base_url=None,
            api_key_encrypted=None,
            share_inventory_data=False,
            share_device_addresses=False,
            share_custom_fields=False,
            share_config_context=False,
            share_content_data=False,
            share_report_data=False,
            max_turn_tokens=None,
        )
        for key, value in values.items():
            setattr(row, key, value)
        self.rows[user_id] = row
        return row


def assert_within_budget(fn, seconds: float) -> None:
    """Run ``fn()`` and fail if it takes longer than ``seconds`` (time-budget tests)."""
    start = time.perf_counter()
    fn()
    elapsed = time.perf_counter() - start
    assert elapsed < seconds, f"took {elapsed:.2f}s, budget {seconds}s"


# -- the general surface ---------------------------------------------------------------------


def general_session(
    *,
    user_id: int,
    reader: Any,
    store: Any,
    sharing: SharingPolicy,
    known_secrets: Iterable[str] = (),
    **readers: Any,
) -> Any:
    """``build_general_session`` with the readers as keyword arguments, as the tests write them
    (``dns_resolver=...``, ``may_query_batfish=True``); production passes them as one mapping."""
    from services.ai_assistant.surfaces import build_general_session

    return build_general_session(
        user_id=user_id,
        reader=reader,
        store=store,
        sharing=sharing,
        known_secrets=known_secrets,
        readers=readers,
    )
