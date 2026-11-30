"""Every field a reader returns has a sharing rule (guard G13, AT11 Q3 / D1-e).

A field no rule names is dropped (and debug-logged) by ``data_sharing.project_fields``, so it never
reaches the model. That is safe, but it is also silent: a field the library or a model gains later
would vanish without anyone deciding about it. These tests make the decision visible. The ACI
counterpart is ``test_every_model_field_has_a_rule_or_is_deliberately_excluded`` in
``test_ai_aci_device_tools.py``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from nautobot_read.context import QueryContext
from nautobot_read.queries import dcim, ipam, organization, virtual_chassis
from nautobot_read.vocabularies import VocabularyCache
from pydantic import BaseModel

from models.catalyst_center_facts import (
    CatalystCenterCompliance,
    CatalystCenterComplianceItem,
    CatalystCenterDeviceDetails,
    CatalystCenterInterface,
    CatalystCenterIpTransitHandoff,
    CatalystCenterLayer2Handoff,
    CatalystCenterLayer2Network,
    CatalystCenterSdaTransitHandoff,
    CatalystCenterSiteHealth,
    CatalystCenterSoftware,
    CatalystCenterTransit,
    CatalystCenterVlan,
)
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.tools import catalyst_center_border_tools as border
from services.ai_assistant.tools import catalyst_center_health_tools as health
from services.ai_assistant.tools import catalyst_center_tools as cc
from services.ai_assistant.tools import catalyst_center_vn_tools as vn
from services.ai_assistant.tools import nautobot_tools as nb
from tests.unit.test_ai_catalyst_center_tools import _device
from tests.unit.test_ai_nautobot_tools import UUID_BER, UUID_DEV, UUID_VC, FakeNautobot

# -- Nautobot: what the shared library returns, per rule table -------------------------------


def _run(query: Any, **kwargs: Any) -> dict[str, Any]:
    nautobot = FakeNautobot()
    ctx = QueryContext(client=nautobot, vocabularies=VocabularyCache(nautobot))
    return asyncio.run(query(ctx, **kwargs))


def _rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    return result["items"] if "items" in result else [result]


NAUTOBOT_CASES = [
    ("list_locations", organization.list_locations, {}, nb._LOCATION_RULES),
    ("get_location", organization.get_location, {"location": UUID_BER}, nb._LOCATION_RULES),
    ("list_devices", dcim.list_devices, {}, nb._DEVICE_RULES),
    ("get_device", dcim.get_device, {"device": UUID_DEV}, nb._DEVICE_RULES),
    ("list_ip_addresses", ipam.list_ip_addresses, {}, nb._IP_RULES),
    ("list_prefixes", ipam.list_prefixes, {}, nb._PREFIX_RULES),
    ("list_virtual_chassis", virtual_chassis.list_virtual_chassis, {}, nb._STACK_RULES),
    (
        "get_virtual_chassis",
        virtual_chassis.get_virtual_chassis,
        {"virtual_chassis": UUID_VC},
        nb._STACK_RULES,
    ),
]


@pytest.mark.parametrize(
    ("query", "kwargs", "rules"),
    [case[1:] for case in NAUTOBOT_CASES],
    ids=[case[0] for case in NAUTOBOT_CASES],
)
def test_every_nautobot_field_has_a_rule(
    query: Any, kwargs: dict[str, Any], rules: Mapping[str, Any]
) -> None:
    rows = _rows(_run(query, **kwargs))

    assert rows
    for row in rows:
        assert set(row) <= set(rules), set(row) - set(rules)


def test_every_virtual_chassis_member_field_has_a_rule() -> None:
    stack = _run(virtual_chassis.get_virtual_chassis, virtual_chassis=UUID_VC)

    assert stack["members"]
    for member in stack["members"]:
        assert set(member) <= set(nb._STACK_MEMBER_RULES), set(member) - set(nb._STACK_MEMBER_RULES)


# -- Catalyst Center: every model field, per rule table --------------------------------------


def _model_fields(model: type[BaseModel]) -> set[str]:
    return set(model.model_fields)


CATALYST_CASES: list[tuple[str, set[str], Mapping[str, Any]]] = [
    # The match record is built by hand from the device model (``_match_record``).
    (
        "match",
        set(cc._match_record(SimpleNamespace(source_id="s"), _device("h", "1", "10.0.0.1", "SN"))),
        cc._MATCH_RULES,
    ),
    ("device", _model_fields(CatalystCenterDeviceDetails), cc._DEVICE_RULES),
    ("software", _model_fields(CatalystCenterSoftware), cc._SOFTWARE_RULES),
    ("interface", _model_fields(CatalystCenterInterface), cc._INTERFACE_RULES),
    ("vlan", _model_fields(CatalystCenterVlan), cc._VLAN_RULES),
    ("compliance", _model_fields(CatalystCenterCompliance), cc._COMPLIANCE_RULES),
    ("compliance_item", _model_fields(CatalystCenterComplianceItem), cc._COMPLIANCE_ITEM_RULES),
    # AT8-06: the handoff rows were a deny-list dump before they got a rule table.
    ("ip_transit_handoff", _model_fields(CatalystCenterIpTransitHandoff), border.HANDOFF_RULES),
    ("sda_transit_handoff", _model_fields(CatalystCenterSdaTransitHandoff), border.HANDOFF_RULES),
    ("layer2_handoff", _model_fields(CatalystCenterLayer2Handoff), border.HANDOFF_RULES),
    ("transit", _model_fields(CatalystCenterTransit), border.TRANSIT_RULES),
    ("layer2_network", _model_fields(CatalystCenterLayer2Network), vn.LAYER2_RULES),
    ("site_health", _model_fields(CatalystCenterSiteHealth), health.SITE_HEALTH_RULES),
]


@pytest.mark.parametrize(
    ("fields", "rules"),
    [case[1:] for case in CATALYST_CASES],
    ids=[case[0] for case in CATALYST_CASES],
)
def test_every_catalyst_center_field_has_a_rule(fields: set[str], rules: Mapping[str, Any]) -> None:
    assert fields
    assert fields <= set(rules), fields - set(rules)


# -- AT8-06: the former deny-list shapers send only what a rule names ------------------------


class _GrownTransit(CatalystCenterTransit):
    remote_secret: str = "leak"


class _GrownLayer2(CatalystCenterLayer2Network):
    remote_secret: str = "leak"


class _GrownSiteHealth(CatalystCenterSiteHealth):
    remote_secret: str = "leak"


class _GrownIpTransitHandoff(CatalystCenterIpTransitHandoff):
    remote_secret: str = "leak"


ALL_SWITCHES = SharingPolicy(inventory=True, addresses=True, content=True)


def test_a_field_a_catalyst_center_model_gains_later_is_not_sent() -> None:
    rows = [
        border._transit_row(_GrownTransit(id="t1", name="ip"), {}, ALL_SWITCHES),
        vn._vlan(_GrownLayer2(vlan_name="v10"), ALL_SWITCHES),
        health._site_row(_GrownSiteHealth(site_name="Berlin"), ALL_SWITCHES),
    ]

    withheld: dict = {}
    handoffs = border._rows(
        (_GrownIpTransitHandoff(transit_name="ip", vlan_id=10),), ALL_SWITCHES, withheld
    )
    rows.append(handoffs["items"][0])

    assert [row.get("remote_secret") for row in rows] == [None, None, None, None]
    assert rows[0]["name"] == "ip" and rows[1]["vlan_name"] == "v10"
    assert rows[2]["site_name"] == "Berlin"
    assert rows[3] == {"transit_name": "ip", "vlan_id": 10} and withheld == {}
