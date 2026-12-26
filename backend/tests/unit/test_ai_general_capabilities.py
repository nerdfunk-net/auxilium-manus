"""The Ask the Net capability table (``general_capabilities``, WP-9): grants, readers, names."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock

import pytest

from core.config import settings
from services.ai_assistant import general_capabilities as caps
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.tools.playbook_tools import known_general_tool_names

EVERY_PERMISSION = frozenset(p for entry in caps.CAPABILITIES for p in entry.permissions)
CONTENT = SharingPolicy(inventory=True, addresses=True, content=True)
NO_CONTENT = SharingPolicy(inventory=True, addresses=True)


def _grants(
    monkeypatch: pytest.MonkeyPatch,
    held: frozenset[tuple[str, str]] = EVERY_PERMISSION,
    *,
    switches: bool = True,
    nautobot_configured: bool = True,
) -> tuple[frozenset[str], list[str]]:
    monkeypatch.setattr(settings, "ai_device_commands_enabled", switches)
    monkeypatch.setattr(settings, "ai_dns_lookup_enabled", switches)
    checked: list[str] = []

    def configured(_db: Any, _user_id: int) -> bool:
        checked.append("nautobot")
        return nautobot_configured

    monkeypatch.setattr(caps, "_nautobot_configured", configured)
    # Entries keep the function they were built with; rebuild the two that use the check.
    patched = tuple(
        replace(entry, check=configured) if entry.check is not None else entry
        for entry in caps.CAPABILITIES
    )
    monkeypatch.setattr(caps, "CAPABILITIES", patched)
    granted = caps.resolve_general_grants(
        MagicMock(), 7, lambda _uid, resource, action: (resource, action) in held
    )
    return granted, checked


def test_every_permission_and_switch_grants_every_grantable_capability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    granted, _ = _grants(monkeypatch)

    assert granted == {entry.name for entry in caps.CAPABILITIES if entry.grantable}


def test_an_operator_switch_off_withholds_its_capabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    granted, _ = _grants(monkeypatch, switches=False)

    assert {"device_commands", "genie", "dns"}.isdisjoint(granted)
    assert "batfish" in granted


def test_every_permission_of_an_entry_is_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    granted, _ = _grants(monkeypatch, EVERY_PERMISSION - {("sources.nautobot", "read")})

    # file comparison needs git.files:read and sources.nautobot:read (WP-2's surviving mutation)
    assert {"nautobot", "file_compare"}.isdisjoint(granted)
    assert "config_backups" in granted


def test_the_source_check_runs_only_after_the_permissions_and_can_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    granted, checked = _grants(monkeypatch, frozenset({("git.files", "read")}))
    assert checked == []
    assert granted == {"config_backups", "dns"}  # DNS needs only its operator switch

    granted, checked = _grants(monkeypatch, nautobot_configured=False)
    assert checked == ["nautobot", "nautobot", "nautobot"]
    assert {"nautobot", "file_compare"}.isdisjoint(granted)


def test_without_the_content_opt_in_no_content_reader_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []
    monkeypatch.setattr(
        caps,
        "CAPABILITIES",
        tuple(
            replace(entry, factory=lambda _uid, name=entry.name: built.append(name) or name)
            if entry.factory is not None
            else entry
            for entry in caps.CAPABILITIES
        ),
    )
    everything = frozenset(entry.name for entry in caps.CAPABILITIES if entry.grantable)

    without = caps.build_general_readers(7, everything, NO_CONTENT)
    assert {"device_resolver", "genie_parser", "config_reader"}.isdisjoint(without)
    assert {"device_commands", "genie", "config_backups"}.isdisjoint(built)

    with_content = caps.build_general_readers(7, everything, CONTENT)
    assert {"device_resolver", "genie_parser", "config_reader"} <= set(with_content)


def test_a_factory_that_answers_none_offers_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(caps, "has_pyats_source", lambda _uid: False)

    readers = caps.build_general_readers(7, frozenset({"genie"}), CONTENT)

    assert readers == {}


def test_a_grant_the_user_does_not_hold_builds_no_reader() -> None:
    assert caps.build_general_readers(7, frozenset(), CONTENT) == {}


def test_the_known_tool_names_are_every_tool_of_every_entry() -> None:
    names = known_general_tool_names()

    for family_member in (
        "get_routes",
        "query_result",
        "list_playbooks",
        "get_modelled_neighbors",
        "propose_device_command",
        "get_discovery_result",
        "compare_bgp_learns",
        "get_config_backup",
        "list_devices",
        "compare_file_with_nautobot",
        "list_catalyst_center_transits",
        "check_aci_connectivity",
        "find_client",
        "get_dns_lookup",
        "list_runs",
        "propose_workflow_run",
        "propose_report",
        "get_device_name_matches",
    ):
        assert family_member in names


def test_the_table_is_consistent() -> None:
    names = {entry.name for entry in caps.CAPABILITIES}
    order = [entry.name for entry in caps.CAPABILITIES]

    assert len(names) == len(order)
    for index, entry in enumerate(caps.CAPABILITIES):
        # A dependency is walked before the entry that needs it.
        assert set(entry.requires) | set(entry.requires_any) <= set(order[:index]), entry.name
        assert (entry.argument is None) == (entry.factory is None), entry.name
        assert not entry.permissions or entry.grantable, entry.name


def test_playbooks_come_with_a_tool_some_playbook_names() -> None:
    """D5-c: where-is-this-host names the DNS tool and the live Catalyst Center client tool."""
    catalyst_only = caps.assemble({"catalyst_reader": object()}, has_store=True, sharing=CONTENT)
    with_dns = caps.assemble({"dns_resolver": object()}, has_store=True, sharing=CONTENT)

    assert catalyst_only.has("playbooks")  # find_catalyst_center_client is in a playbook
    assert with_dns.has("playbooks")
    assert {"list_playbooks", "get_playbook"} <= {tool.name for tool in with_dns.tools}


def test_the_result_tools_come_with_a_store_and_a_handle_producer() -> None:
    """D5-b: query_result / fetch_slice whenever a store exists and a producer is offered."""
    batfish = {"may_query_batfish": True}

    assert caps.assemble(batfish, has_store=True, sharing=CONTENT).has("results")
    assert not caps.assemble(batfish, has_store=False, sharing=CONTENT).has("results")
    no_producer = caps.assemble({"nautobot_reader": object()}, has_store=True, sharing=CONTENT)
    assert not no_producer.has("results")
    assert {c.name for c in caps.CAPABILITIES if c.produces_handles} == {
        "batfish",
        "device_commands",
        "config_backups",
        "datasets",
    }
