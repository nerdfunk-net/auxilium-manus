"""``collect-client-data`` and ``discover-network`` with a user template they cannot read."""

from __future__ import annotations

import json

import pytest

from services.network.netmiko.connection import CommandResult
from workflow_steps.collect_client_data import collector
from workflow_steps.collect_client_data.commands import (
    CMD_ARP,
    CMD_CDP,
    CMD_MAC_TABLE,
    CMD_VRF_LIST,
)
from workflow_steps.collect_client_data.options import parse_options
from workflow_steps.collect_client_data.parsing import classify_output
from workflow_steps.discover_network.parsing import CdpStatus, classify_cdp_output

ARP_TEXT = "Protocol Address Hardware Addr\nInternet 10.0.0.1 - aaaa.bbbb.cccc ARPA Vlan1"
ARP_ROW = {"ip_address": "10.0.0.1", "mac_address": "aaaa.bbbb.cccc", "interface": "Vlan1"}
MAC_ROW = {"destination_address": "aaaa.bbbb.cccc", "vlan_id": "1", "destination_port": ["Gi1"]}
CDP_ROW = {
    "neighbor_name": "sw2",
    "mgmt_address": "10.0.0.2",
    "platform": "WS-C2960",
    "local_interface": "Gi0/1",
    "capabilities": "Switch",
}


def _status(command: str, rows: list[dict], *, custom: bool = True) -> str:
    return classify_output(
        json.dumps(rows), platform="cisco_ios", command=command, custom=custom
    ).status


@pytest.mark.parametrize(
    ("command", "good", "bad"),
    [
        (CMD_ARP, ARP_ROW, {"address": "10.0.0.1"}),
        (CMD_ARP, ARP_ROW, {"ip_address": "10.0.0.1"}),  # a partial rename
        (CMD_ARP, ARP_ROW, {**ARP_ROW, "ip_address": ""}),  # right names, nothing captured
        (f"{CMD_ARP} vrf red", ARP_ROW, {"address": "10.0.0.1"}),
        (CMD_MAC_TABLE, MAC_ROW, {"mac": "aaaa.bbbb.cccc"}),
        (CMD_VRF_LIST, {"name": "red"}, {"vrf": "red"}),
        (CMD_CDP, CDP_ROW, {"device": "sw2"}),
    ],
)
def test_custom_rows_the_step_cannot_read_are_not_a_table(command, good, bad) -> None:
    assert _status(command, [good]) == "ok"
    assert _status(command, [bad]) == "no_template"
    # ntc rows are never second-guessed
    assert _status(command, [bad], custom=False) == "ok"


class _Netmiko:
    def __init__(self, result: CommandResult) -> None:
        self.result = result

    async def send_commands(self, **_) -> CommandResult:
        return self.result


async def _collect(result: CommandResult):
    return await collector.collect_from_device(
        netmiko=_Netmiko(result),
        target=collector.DeviceTarget(
            host="10.0.0.1",
            device_type="cisco_ios",
            network_driver="cisco_ios",
            platform=None,
            username="u",
            password="p",
            credential_reference="credential:1",
        ),
        options=parse_options(
            {"collect_vrfs": False, "collect_mac_address": False, "collect_neighbors": False}
        ),
        max_rows=100,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (
            CommandResult(
                success=True,
                command_outputs={CMD_ARP: json.dumps([{"address": "10.0.0.1"}])},
                structured_commands=[CMD_ARP],
                custom_commands=[CMD_ARP],
            ),
            "does not give the columns",
        ),
        (
            CommandResult(
                success=True,
                command_outputs={CMD_ARP: ARP_TEXT},
                parse_errors={CMD_ARP: "the template did not match"},
                custom_commands=[CMD_ARP],
            ),
            "the template did not match",
        ),
    ],
)
async def test_the_device_fails_with_the_reason_so_nothing_is_replaced(result, reason) -> None:
    with pytest.raises(collector.CollectionError) as caught:
        await _collect(result)

    assert caught.value.code == "unparsable_output" and reason in caught.value.message


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (json.dumps([CDP_ROW]), CdpStatus.OK),
        (json.dumps([{"device": "sw2"}]), CdpStatus.TEMPLATE_FAILED),
        (json.dumps([{"neighbor_name": "sw2"}]), CdpStatus.TEMPLATE_FAILED),
        (json.dumps([{**CDP_ROW, "neighbor_name": ""}]), CdpStatus.TEMPLATE_FAILED),
        ("Device ID: sw2\nsome real CDP text", CdpStatus.TEMPLATE_FAILED),
        ("Total cdp entries displayed : 0", CdpStatus.OK),
        ("", CdpStatus.UNPARSEABLE),  # a dropped session is not the template's fault
    ],
)
def test_discovery_never_reads_a_failed_custom_template_as_no_neighbours(raw, expected) -> None:
    assert classify_cdp_output(raw, custom=True).status is expected
