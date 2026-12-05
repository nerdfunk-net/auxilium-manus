"""``propose_device_command``: ask the user to run read-only commands on a device (§29 step 4).

A proposal, never an execution. The tool checks the commands against the read-only policy, finds the
device by name in the inventory the user may read, and hands the client a card with the exact device
and commands plus a signed token. Only the user's click (``POST /ai/exec/device-command``) runs
anything, and that endpoint checks everything again. The model is told it was not run and never
receives the host or the token.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.command_policy import (
    MAX_COMMAND_CHARS,
    MAX_COMMANDS,
    CommandNotAllowedError,
    check_commands,
)
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.device_access import (
    DEVICE_DRIVERS,
    DEVICE_REF_DESCRIPTION,
    DeviceAccessError,
    DeviceResolver,
    ResolvedDevice,
    driver_known,
    resolve_device_ref,
)
from services.ai_assistant.device_token import issue_token
from services.ai_assistant.signed_token import TokenTooLargeError
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.inputs import DeviceName
from services.ai_assistant.tools.output import gate
from services.workflow.device_lines import parse_ipv4_literal

# Key of the ``DeviceResolver`` in ``ToolContext.extras``; the surface builder puts it there.
DEVICE_RESOLVER_KEY = "device_resolver"
# Key of the ``GenieParser`` in ``ToolContext.extras``; present only when exactly one pyATS source
# is configured and the user may read it (doc/AI_TOOL_CHAIN.md §43).
GENIE_PARSER_KEY = "genie_parser"


def device_ref_gate(ctx: ToolContext, ref: str) -> ToolOutput | None:
    """The "not shared" answer for a device reference the switches do not allow, else ``None``.

    Naming an inventory device, by name or by address, tells the model that the inventory holds it
    (and, for an address, which device that is), so it needs the inventory switch, and an IPv4
    reference the addresses switch too (D1-c). Checked before the device is looked up.
    """
    classes = [DataClass.INVENTORY]
    if parse_ipv4_literal(ref) is not None:
        classes.append(DataClass.ADDRESSES)
    return gate(ctx, *classes)


async def resolve_proposal_device(
    ctx: ToolContext, resolver: DeviceResolver, ref: str
) -> ResolvedDevice | ToolOutput:
    """The inventory device ``ref`` names, or the answer that says why it cannot be used."""
    if (blocked := device_ref_gate(ctx, ref)) is not None:
        return blocked
    try:
        return await resolve_device_ref(resolver, ref)
    except DeviceAccessError as exc:
        return ToolOutput(str(exc), is_error=True)


class ProposeDeviceCommandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device: DeviceName = Field(description=DEVICE_REF_DESCRIPTION)
    commands: list[Annotated[str, Field(min_length=1, max_length=MAX_COMMAND_CHARS * 2)]] = Field(
        min_length=1,
        max_length=MAX_COMMANDS,
        description="Read-only show commands: ['show running-config'] or ['show startup-config']",
    )
    parser: Literal["none", "textfsm", "genie"] = Field(
        default="none",
        description=(
            "How to turn the raw output into structured data after the run: 'textfsm' or 'genie'. "
            "Use it for questions about values (version, interfaces, neighbours); leave it 'none' "
            "for a config dump. The raw output is always kept."
        ),
    )


async def _propose_device_command(ctx: ToolContext, args: ProposeDeviceCommandInput) -> ToolOutput:
    try:
        commands = check_commands(args.commands)
    except CommandNotAllowedError as exc:
        return ToolOutput(
            f"Command refused: {exc}. Only full, read-only 'show' commands are allowed.",
            is_error=True,
        )
    if args.parser == "genie" and GENIE_PARSER_KEY not in ctx.extras:
        return ToolOutput(
            "Genie is not available (no single pyATS source the user may use). Propose again "
            "with parser 'textfsm' or 'none'.",
            is_error=True,
        )
    resolver: DeviceResolver = ctx.extras[DEVICE_RESOLVER_KEY]
    device = await resolve_proposal_device(ctx, resolver, args.device)
    if isinstance(device, ToolOutput):
        return device
    return make_device_proposal(ctx, device, commands, args.parser)


def _proposal_message(
    device: ResolvedDevice, purpose: str | None, parser: str, known_driver: bool
) -> str:
    """What the model is told after a device command was proposed."""
    message = (
        f"The command(s) were shown to the user for device {device.name} with Run/Reject. They are "
        "NOT run yet; do not say they were and do not guess the output. The user chooses the SSH "
        "credential and confirms. When they run it, the output is stored and you get its handle in "
        "their next message: read it with fetch_slice. Briefly say what you asked to run and why."
    )
    if purpose:
        message += f" {purpose}"
    if parser != "none":
        label = "TextFSM" if parser == "textfsm" else "Genie"
        message += (
            f" After the run the output is also parsed with {label}; you get the handle of the "
            "parsed data (and the raw handle) in the user's next message."
        )
    if not known_driver:
        message += (
            " The inventory does not say which device type this is, so the card also asks the user "
            "to choose the device type."
        )
    return message


def make_device_proposal(
    ctx: ToolContext,
    device: ResolvedDevice,
    commands: list[str],
    parser: str,
    *,
    purpose: str | None = None,
) -> ToolOutput:
    """The signed proposal card for ``commands`` (already checked) on a resolved ``device``.

    Shared by ``propose_device_command`` and the neighbour discovery tool: one token format, one
    card, one confirm endpoint. ``purpose`` is a sentence for the model about what the commands
    are for; the card itself is the same.
    """
    try:
        token, expires_at = issue_token(
            user_id=ctx.user_id,
            source_id=device.source_id,
            device_id=device.device_id,
            device_name=device.name,
            host=device.host,
            commands=commands,
            parser=parser,
        )
    except TokenTooLargeError:
        return ToolOutput(
            "The proposal is too large to confirm: propose fewer or shorter commands.",
            is_error=True,
        )
    ctx.audit_refs.add(f"device:{device.device_id}")
    known_driver = driver_known(device)
    proposal = {
        "kind": "device_command",
        "token": token,
        "expires_at": expires_at,
        "device": {
            "id": device.device_id,
            "name": device.name,
            "host": device.host,
            "platform": device.platform,
        },
        "commands": commands,
        "parser": parser,
        # When the inventory's platform names no Netmiko driver, the card asks the user for the
        # device type (from this closed list); the model has no say in it.
        "driver_known": known_driver,
        "driver_choices": list(DEVICE_DRIVERS),
    }
    message = _proposal_message(device, purpose, parser, known_driver)
    return ToolOutput(message, proposal=proposal)


_DESCRIPTION = (
    "Ask the user to run read-only 'show' commands on one device, for live data the Batfish model "
    "does not have (for example the running or startup config). This only proposes: nothing runs "
    "until the user confirms in the card. Use full commands such as 'show running-config' or "
    "'show startup-config'; configuration, reload, copy, ping and abbreviations are refused. "
    "Needs the content switch and the inventory switch; naming the device by IPv4 address also "
    "needs the addresses switch."
)


def build_device_tools() -> list[Tool]:
    return [
        Tool(
            "propose_device_command",
            _DESCRIPTION,
            ProposeDeviceCommandInput,
            _propose_device_command,
        )
    ]
