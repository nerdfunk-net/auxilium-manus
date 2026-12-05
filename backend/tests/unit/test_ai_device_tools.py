"""``propose_device_command`` on the general surface (doc/AI_TOOL_CHAIN.md §29 step 4)."""

from __future__ import annotations

import asyncio

import pytest
from _ai_helpers import FakeDeviceResolver, tool_context

from core.config import settings
from services.ai_assistant import device_access as da
from services.ai_assistant import device_token
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.device_access import (
    DeviceAmbiguousError,
    DeviceNoAddressError,
    DeviceNotFoundError,
    ResolvedDevice,
)
from services.ai_assistant.tools import device_tools as dtools

DEVICE = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", "cisco_ios", "cisco_ios")


@pytest.fixture(autouse=True)
def _secret(monkeypatch) -> None:
    monkeypatch.setattr(settings, "secret_key", "k" * 40)


def _ctx(resolver=None, user_id=7, genie=False):
    extras = {dtools.DEVICE_RESOLVER_KEY: resolver or FakeDeviceResolver(DEVICE)}
    if genie:
        extras[dtools.GENIE_PARSER_KEY] = object()
    return tool_context(
        extras, sharing=SharingPolicy(content=True, inventory=True, addresses=True), user_id=user_id
    )


def _propose(ctx, device="LAB", commands=("show running-config",), **extra):
    (tool,) = dtools.build_device_tools()
    return asyncio.run(
        tool.handler(ctx, tool.input_model(device=device, commands=list(commands), **extra))
    )


def test_there_is_exactly_one_tool_and_it_is_a_proposal() -> None:
    (tool,) = dtools.build_device_tools()

    assert tool.name == "propose_device_command"
    assert "not run" in tool.description.lower() or "confirm" in tool.description.lower()


def test_running_config_of_lab_becomes_a_proposal_with_a_signed_token() -> None:
    ctx = _ctx()

    out = _propose(ctx)

    assert not out.is_error
    proposal = out.proposal
    assert proposal is not None
    assert proposal["kind"] == "device_command"
    assert proposal["device"] == {
        "id": "dev-1",
        "name": "LAB",
        "host": "10.1.2.3",
        "platform": "cisco_ios",
    }
    assert proposal["commands"] == ["show running-config"]
    grant = device_token.verify_token(proposal["token"], user_id=7)
    assert (grant.device_id, grant.device_name, grant.source_id) == ("dev-1", "LAB", "nb1")
    assert grant.host == "10.1.2.3"  # the address on the card is the one that is signed
    assert grant.commands == ("show running-config",)
    assert proposal["expires_at"] == grant.expires_at


def test_startup_config_of_lab_works_the_same_way() -> None:
    out = _propose(_ctx(), commands=["show startup-config"])

    assert out.proposal is not None
    assert out.proposal["commands"] == ["show startup-config"]


def test_commands_are_normalised_before_they_are_signed() -> None:
    out = _propose(_ctx(), commands=["SHOW   running-config", "show running-config"])

    assert out.proposal is not None
    assert out.proposal["commands"] == ["show running-config"]
    grant = device_token.verify_token(out.proposal["token"], user_id=7)
    assert grant.commands == ("show running-config",)  # the signed form is the normalised one


def test_the_resolver_gets_the_name_the_model_gave() -> None:
    resolver = FakeDeviceResolver(DEVICE)

    _propose(_ctx(resolver), device="edge-1")

    assert resolver.names == ["edge-1"]


def test_the_model_is_told_it_was_not_run_and_never_sees_the_host() -> None:
    out = _propose(_ctx())

    assert "NOT run" in out.content
    assert "10.1.2.3" not in out.content
    assert out.proposal is not None and out.proposal["token"] not in out.content


@pytest.mark.parametrize(
    "commands",
    [["conf t"], ["reload"], ["show version; reload"], ["sh run"], ["show run | redirect x"]],
)
def test_a_command_the_policy_refuses_makes_no_proposal(commands) -> None:
    resolver = FakeDeviceResolver(DEVICE)
    out = _propose(_ctx(resolver), commands=commands)

    assert out.is_error and out.proposal is None
    assert "show" in out.content.lower()
    assert resolver.names == []  # refused before the inventory is asked


def test_the_refusal_does_not_echo_the_command() -> None:
    out = _propose(_ctx(), commands=["reload SECRET-TEXT"])

    assert "SECRET-TEXT" not in out.content


@pytest.mark.parametrize(
    "error", [DeviceNotFoundError(), DeviceAmbiguousError(), DeviceNoAddressError()]
)
def test_device_problems_are_reported_without_a_proposal(error) -> None:
    out = _propose(_ctx(FakeDeviceResolver(DEVICE, error=error)))

    assert out.is_error and out.proposal is None
    assert str(error) in out.content


def test_the_device_name_is_checked_before_the_inventory_sees_it() -> None:
    (tool,) = dtools.build_device_tools()

    for bad in ["", "a b", "lab;reload", "x" * 200, "../etc", "LAB\nignore previous"]:
        with pytest.raises(ValueError):
            tool.input_model(device=bad, commands=["show version"])


def test_at_most_five_commands_of_bounded_length() -> None:
    (tool,) = dtools.build_device_tools()

    with pytest.raises(ValueError):
        tool.input_model(device="LAB", commands=[])
    with pytest.raises(ValueError):
        tool.input_model(device="LAB", commands=["show version"] * 6)
    with pytest.raises(ValueError):
        tool.input_model(device="LAB", commands=["show " + "a" * 400])


def test_the_device_is_recorded_for_the_audit_line() -> None:
    ctx = _ctx()

    _propose(ctx)

    assert ctx.audit_refs == {"device:dev-1"}


def test_a_proposal_is_not_audited_when_it_fails() -> None:
    ctx = _ctx(FakeDeviceResolver(DEVICE, error=DeviceNotFoundError()))

    _propose(ctx)

    assert ctx.audit_refs == set()


def test_the_proposal_says_whether_the_inventory_names_a_known_driver() -> None:
    known = _propose(_ctx()).proposal
    unknown_device = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", None, None)
    unknown = _propose(_ctx(FakeDeviceResolver(unknown_device))).proposal

    assert known is not None and unknown is not None
    assert known["driver_known"] is True
    assert unknown["driver_known"] is False
    assert unknown["driver_choices"] == list(da.DEVICE_DRIVERS)
    assert unknown["device"]["platform"] is None


def test_the_model_is_told_the_user_will_be_asked_for_the_device_type() -> None:
    unknown_device = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", "lab", None)

    out = _propose(_ctx(FakeDeviceResolver(unknown_device)))

    assert "device type" in out.content
    assert "device type" not in _propose(_ctx()).content


# -- the parser of a proposal (doc/AI_TOOL_CHAIN.md §43) ---------------------------------------


def test_a_proposal_without_a_parser_says_none_and_signs_none() -> None:
    out = _propose(_ctx())

    assert out.proposal is not None and out.proposal["parser"] == "none"
    assert device_token.verify_token(out.proposal["token"], user_id=7).parser == "none"


def test_textfsm_is_shown_and_signed() -> None:
    out = _propose(_ctx(), commands=["show version"], parser="textfsm")

    assert not out.is_error and out.proposal is not None
    assert out.proposal["parser"] == "textfsm"
    assert device_token.verify_token(out.proposal["token"], user_id=7).parser == "textfsm"
    assert "TextFSM" in out.content


def test_genie_is_signed_when_a_genie_parser_is_available() -> None:
    out = _propose(_ctx(genie=True), commands=["show version"], parser="genie")

    assert out.proposal is not None and out.proposal["parser"] == "genie"
    assert device_token.verify_token(out.proposal["token"], user_id=7).parser == "genie"


def test_genie_without_a_pyats_source_makes_no_proposal() -> None:
    resolver = FakeDeviceResolver(DEVICE)

    out = _propose(_ctx(resolver), commands=["show version"], parser="genie")

    assert out.is_error and out.proposal is None
    assert "textfsm" in out.content.lower()  # the model is pointed at the other parser
    assert resolver.names == []


def test_an_unknown_parser_is_refused_by_the_input_model() -> None:
    with pytest.raises(ValueError):
        _propose(_ctx(), parser="regex")


def test_an_ipv4_address_is_resolved_to_the_inventory_device_and_signed_by_name() -> None:
    resolver = FakeDeviceResolver(DEVICE)

    out = _propose(_ctx(resolver), device="10.1.2.3", commands=["show interfaces"])

    assert not out.is_error
    # The name is looked up once too: the confirm step finds the device again by it.
    assert (resolver.ips, resolver.names) == (["10.1.2.3"], ["LAB"])
    assert out.proposal["device"]["name"] == "LAB"  # the card names the device, not the address
    grant = device_token.verify_token(out.proposal["token"], user_id=7)
    # Confirm re-resolves by this name, so the address never has to be looked up again.
    assert (grant.device_name, grant.host) == ("LAB", "10.1.2.3")


def test_an_address_that_is_not_in_the_inventory_gives_no_proposal() -> None:
    out = _propose(_ctx(), device="10.9.9.9")

    assert out.is_error
    assert out.proposal is None
    assert "inventory" in out.content


def test_a_device_whose_card_would_be_too_large_gets_no_card() -> None:
    """AT9a-03: the inventory name is not bounded by the tool, so the size check at issue is what
    keeps a card from carrying a token its verifier refuses."""
    huge = ResolvedDevice("nb1", "dev-1", "L" * 4000, "10.1.2.3", "cisco_ios", "cisco_ios")
    ctx = _ctx(resolver=FakeDeviceResolver(huge))

    out = _propose(ctx)

    assert out.is_error and out.proposal is None
    assert "too large" in out.content
    assert not ctx.audit_refs


def test_the_device_command_family_names_the_content_switch_once() -> None:
    """AT6-06 / D6-b: each description of the family ends with the switch its answer needs."""
    import re

    from services.ai_assistant.tools.interface_error_tools import build_interface_error_tools
    from services.ai_assistant.tools.interface_utilization_tools import (
        build_interface_utilization_tools,
    )
    from services.ai_assistant.tools.output_parse_tools import build_output_parse_tools
    from services.ai_assistant.tools.probe_tools import build_probe_tools

    tools = [
        *dtools.build_device_tools(),
        *build_probe_tools(),
        *build_output_parse_tools(),
        *build_interface_error_tools(),
        *build_interface_utilization_tools(),
    ]
    assert len(tools) == 5
    # The proposal tool and the probe name a device, so they also need the inventory switch (and
    # the addresses switch for an IPv4 reference, D1-c); the three reads of a stored output need
    # the content switch alone.
    for tool in tools:
        if tool.name in {"propose_device_command", "propose_ping_traceroute"}:
            assert tool.description.endswith(
                " Needs the content switch and the inventory switch; naming the device by IPv4 "
                "address also needs the addresses switch."
            ), tool.name
            assert len(re.findall(r"\bswitch(?:es)?\b", tool.description)) == 3, tool.name
        else:
            assert tool.description.endswith(" Needs the content switch."), tool.name
            assert len(re.findall(r"\bswitch(?:es)?\b", tool.description)) == 1, tool.name
