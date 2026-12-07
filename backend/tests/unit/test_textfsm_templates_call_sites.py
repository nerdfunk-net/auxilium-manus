"""Every place that parses with TextFSM uses the user's templates when a repository exists."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.domain_exceptions import ValidationFailedError
from models.netmiko import NetmikoRunCommandsRequest
from services.ai_assistant import parse_service
from services.ai_assistant.output_parser import NO_TEXTFSM_TEMPLATE, parse_textfsm
from services.artifacts import InMemoryArtifactService
from services.network.netmiko.connection import CommandResult
from services.network.netmiko.preview_service import NetmikoPreviewService
from services.network.netmiko.service import NetmikoService
from services.parsing import textfsm_templates as tt
from tests.unit._step_helpers import (
    call_step,
    make_context,
    make_device,
    make_run,
    patch_object_session,
    patch_ssh_credential,
)
from tests.unit._textfsm_helpers import FILES, SHOW_VERSION
from workflow_steps.collect_client_data import executor as collect_executor
from workflow_steps.discover_network import executor as discover_executor
from workflow_steps.run_catalyst_center_command.textfsm_parse import parse_with_textfsm
from workflow_steps.run_command import executor as run_command_executor

TEMPLATES = tt.CustomTemplates(repository="mine", files=FILES)
ARP = "Internet  10.0.0.1   -   aaaa.bbbb.cccc  ARPA   Vlan1"
RAW = {
    "show version": SHOW_VERSION,
    "show ip arp": ARP,
    "show widget": "nothing here",
    "show nonsense": "x",
}


class _Pool:
    """Runs the operation on a session that records how it was asked."""

    def __init__(self) -> None:
        self.use_textfsm: list[bool] = []

    async def run_on_device(self, *, op, **_):
        def send_commands(commands, *, use_textfsm, **_):
            self.use_textfsm.append(use_textfsm)
            return CommandResult(success=True, command_outputs={c: RAW[c] for c in commands})

        return op(SimpleNamespace(send_commands=send_commands))


async def _send(pool, templates, commands, **kwargs) -> CommandResult:
    service = NetmikoService(pool=pool, custom_templates=templates)
    return await service.send_commands(
        host="10.0.0.1",
        network_driver="cisco_ios",
        platform=None,
        device_type="cisco_ios",
        username="u",
        password="p",
        commands=commands,
        credential_reference="credential:1",
        **kwargs,
    )


@pytest.mark.asyncio
async def test_netmiko_service_keeps_its_contract_with_custom_templates() -> None:
    pool = _Pool()

    result = await _send(pool, TEMPLATES, list(RAW), use_textfsm=True)

    assert pool.use_textfsm == [False]  # the device is read raw
    assert result.structured_commands == ["show version", "show ip arp"]
    assert json.loads(result.command_outputs["show version"]) == [{"custom_host": "router1"}]
    assert json.loads(result.command_outputs["show ip arp"])[0]["ip_address"] == "10.0.0.1"
    # unparsed outputs stay raw; only a custom template's failure is explained
    assert result.command_outputs["show widget"] == "nothing here"
    assert list(result.parse_errors) == ["show widget"]
    assert result.output.endswith("nothing here\nx")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("templates", "kwargs", "asked"),
    [
        (None, {"use_textfsm": True}, True),
        (TEMPLATES, {"use_textfsm": False}, False),
    ],
)
async def test_netmiko_service_is_unchanged_otherwise(templates, kwargs, asked) -> None:
    pool = _Pool()

    result = await _send(pool, templates, ["show version"], **kwargs)

    assert pool.use_textfsm == [asked]
    assert result.command_outputs["show version"] == SHOW_VERSION


@pytest.mark.asyncio
async def test_netmiko_service_refuses_auto_confirm_with_textfsm() -> None:
    with pytest.raises(ValueError, match="mutually exclusive"):
        await _send(
            _Pool(), TEMPLATES, ["show version"], use_textfsm=True, auto_confirm_prompts=True
        )


def _loader(module: str, value):
    return patch(f"{module}.aload_custom_templates", AsyncMock(return_value=value))


@pytest.mark.asyncio
async def test_run_command_hands_the_templates_on_and_stores_the_parse_error() -> None:
    module = run_command_executor.__name__
    with (
        _loader(module, TEMPLATES),
        patch_object_session(),
        patch_ssh_credential(module),
        patch(f"{module}.NetmikoService") as cls,
    ):
        cls.return_value.send_commands = AsyncMock(
            return_value=CommandResult(
                success=True,
                command_outputs={"show widget": "raw"},
                parse_errors={"show widget": "custom failed"},
            )
        )
        outcomes = await call_step(
            run_command_executor.execute,
            {
                "credential_reference": "x",
                "commands": ["show widget"],
                "parser": "textfsm",
                "parsed_output_key": "out",
            },
            make_context([make_device(network_driver="cisco_ios", primary_ip4="10.0.0.1/24")]),
            run=make_run(),
            artifact_service=InMemoryArtifactService(),
        )

    assert cls.call_args.kwargs["custom_templates"] is TEMPLATES
    device = outcomes[0].context.devices["d1"]
    assert device.parsed["out"]["show widget"] == {"parsed": None, "error": "custom failed"}


@pytest.mark.asyncio
async def test_run_command_without_textfsm_never_looks_for_templates() -> None:
    module = run_command_executor.__name__
    with (
        _loader(module, TEMPLATES) as load,
        patch_object_session(),
        patch_ssh_credential(module),
        patch(f"{module}.NetmikoService") as cls,
    ):
        cls.return_value.send_commands = AsyncMock(return_value=CommandResult(success=True))
        await call_step(
            run_command_executor.execute,
            {"credential_reference": "x", "commands": ["show version"], "parser": "none"},
            make_context([make_device(network_driver="cisco_ios", primary_ip4="10.0.0.1/24")]),
            run=make_run(),
            artifact_service=InMemoryArtifactService(),
        )

    load.assert_not_awaited()


class _Built(Exception):
    """Stops a step right after it built its Netmiko service."""


@pytest.mark.asyncio
@pytest.mark.parametrize("module", [collect_executor, discover_executor])
async def test_fixed_schema_steps_hand_the_templates_on(module) -> None:
    with (
        _loader(module.__name__, TEMPLATES),
        patch_object_session(),
        patch_ssh_credential(module.__name__),
        patch(f"{module.__name__}.NetmikoService", side_effect=_Built) as cls,
    ):
        with pytest.raises(_Built):
            await call_step(
                module.execute,
                {"credential_reference": "x"},
                make_context([make_device(network_driver="cisco_ios", primary_ip4="10.0.0.1/24")]),
                run=make_run(),
            )

    assert cls.call_args.kwargs["custom_templates"] is TEMPLATES


@pytest.mark.asyncio
async def test_catalyst_parse_uses_the_templates() -> None:
    entry = await parse_with_textfsm(
        SHOW_VERSION, command="show version", platform="cisco_ios", templates=TEMPLATES
    )

    assert entry == {"parsed": [{"custom_host": "router1"}], "error": None}


@pytest.mark.asyncio
async def test_assistant_parse_mixes_custom_and_ntc() -> None:
    outputs = [("show nonsense", "x"), ("show version", SHOW_VERSION), ("show ip arp", ARP)]

    nonsense, version, arp = await parse_textfsm("cisco_ios", outputs, TEMPLATES)

    assert nonsense.error == NO_TEXTFSM_TEMPLATE
    assert version.parsed == [{"custom_host": "router1"}]
    assert arp.command == "show ip arp" and arp.parsed[0]["ip_address"] == "10.0.0.1"


async def _stored_parse(parser: str = "textfsm"):
    return await parse_service.parse_stored_text(
        user_id=1,
        store=None,
        parser=parser,
        text=SHOW_VERSION,
        commands=["show version"],
        spans=[(0, len(SHOW_VERSION))],
        network_driver="cisco_ios",
        platform=None,
        genie=None,
        source_handle=None,
    )


@pytest.mark.asyncio
async def test_assistant_parse_service_loads_the_templates() -> None:
    with _loader(parse_service.__name__, TEMPLATES):
        outcome = await _stored_parse()

    assert outcome.entries[0].parsed == [{"custom_host": "router1"}]


@pytest.mark.asyncio
async def test_assistant_gets_a_fixed_text_for_an_unusable_repository() -> None:
    failing = AsyncMock(side_effect=tt.CustomTemplatesError("file 'secret-name' missing"))
    with patch.object(parse_service, "aload_custom_templates", failing):
        outcome = await _stored_parse()

    assert outcome.entries[0].error == parse_service.TEMPLATES_UNUSABLE


@pytest.mark.asyncio
async def test_template_preview_reports_an_unusable_repository() -> None:
    credentials = MagicMock()
    credentials.get_credential_by_id.return_value = {"type": "ssh", "username": "admin"}
    credentials.get_decrypted_password.return_value = "pw"
    request = NetmikoRunCommandsRequest(
        host="10.1.2.3",
        platform="cisco_ios",
        network_driver="cisco_ios",
        credential_id=5,
        commands=["show version"],
        use_textfsm=True,
    )
    module = "services.network.netmiko.preview_service"
    failing = AsyncMock(side_effect=tt.CustomTemplatesError("no 'index' file"))
    with patch(f"{module}.aload_custom_templates", failing):
        with pytest.raises(ValidationFailedError, match="index"):
            await NetmikoPreviewService(credentials).run_commands(
                request, acting_user_id=1, host_from_inventory=True
            )
