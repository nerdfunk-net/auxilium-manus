"""The handlers end to end with Nautobot and CheckMK faked (the real core, real config loading)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from checkmk_sync import handlers_impl, masking
from checkmk_sync.exceptions import CheckMKAPIError
from checkmk_sync.mapping_config import configure
from manus_agent.checkmk_config import load_config
from manus_agent.nautobot import DeviceNotFoundError
from manus_agent.registry import HandlerRegistry
from tests.test_service import DEVICE, FakeClient

HANDLERS = Path(__file__).resolve().parent.parent / "handlers"
DEVICE_ID = DEVICE["id"]


@pytest.fixture()
def config():
    cfg = load_config(
        {"MANUS_AGENT_CONFIG": str(Path(__file__).parent / "fixtures" / "test-config.yaml")}
    )
    configure(Path(__file__).parent / "fixtures" / "mapping")
    return cfg


def inputs(value: Any = DEVICE_ID) -> dict[str, Any]:
    return {"attributes": {"nautobot.id": value}}


def fake_device(device: dict[str, Any] | None = DEVICE):
    async def fetch(settings, query, device_id):
        if device is None:
            raise DeviceNotFoundError("the device does not exist in Nautobot")
        return device

    return patch.object(handlers_impl, "fetch_device", fetch)


def fake_client(client: FakeClient):
    return patch.object(handlers_impl.service, "build_client", lambda connection: client)


def test_both_handlers_register() -> None:
    registry = HandlerRegistry()
    registry.load_directory(HANDLERS)
    assert registry.names() == [
        "compare_device",
        "get_from_checkmk",
        "is_in_checkmk",
        "sync_device",
    ]


async def test_compare_missing(config) -> None:
    with fake_device(), fake_client(FakeClient(host=None)):
        out = await handlers_impl.compare_device(config, {}, inputs())
    assert (
        out["status"] == "missing"
        and out["diff_count"] == 1
        and out["hostname"] == "sw-berlin-1"
        and out["truncated"] is False
    )


async def test_compare_unknown_device_fails(config) -> None:
    with fake_device(None), pytest.raises(DeviceNotFoundError):
        await handlers_impl.compare_device(config, {}, inputs())


@pytest.mark.parametrize("bad", ["not-a-uuid", 5, "' } { evil"])
async def test_a_bad_device_id_is_refused_before_any_request(config, bad) -> None:
    with pytest.raises(ValueError, match="UUID|text"):
        await handlers_impl.compare_device(config, {}, inputs(bad))


async def test_exactly_one_attribute_is_required(config) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        await handlers_impl.compare_device(config, {}, {"attributes": {}})


async def test_named_attribute(config) -> None:
    with fake_device(), fake_client(FakeClient(host=None)):
        out = await handlers_impl.compare_device(
            config,
            {"device_id_attribute": "device.id"},
            {"attributes": {"device.id": DEVICE_ID, "x": 1}},
        )
    assert out["status"] == "missing"
    with pytest.raises(ValueError, match="device_id_attribute"):
        await handlers_impl.compare_device(config, {"device_id_attribute": "nope"}, inputs())


async def test_sync_adds_and_activates_on_request(config) -> None:
    client = FakeClient(host=None)
    with fake_device(), fake_client(client):
        out = await handlers_impl.sync_device(config, {"activate_changes": True}, inputs())
    assert out["status"] == "added" and out["activated"] is True
    assert "activate_changes" in [c[0] for c in client.calls]


async def test_sync_does_not_activate_by_default(config) -> None:
    client = FakeClient(host=None)
    with fake_device(), fake_client(client):
        out = await handlers_impl.sync_device(config, {}, inputs())
    assert out["activated"] is False


async def test_sync_is_refused_when_disabled(config) -> None:
    from dataclasses import replace

    with pytest.raises(PermissionError, match="disabled"):
        await handlers_impl.sync_device(replace(config, sync_enabled=False), {}, inputs())


async def test_sync_param_types(config) -> None:
    with pytest.raises(ValueError, match="dry_run"):
        await handlers_impl.sync_device(config, {"dry_run": "yes"}, inputs())


async def test_sync_failure_carries_checkmk_reason(config) -> None:
    client = FakeClient(
        host=None, fail={"create_host": CheckMKAPIError("x", 400, {"title": "Bad Request"})}
    )
    with fake_device(), fake_client(client), pytest.raises(Exception, match="Bad Request"):
        await handlers_impl.sync_device(config, {}, inputs())


def test_fit_truncates() -> None:
    kept, cut = handlers_impl._fit(["x" * 30_000, "y" * 30_000])
    assert len(kept) == 1 and cut is True


async def test_debug_shows_what_is_sent_with_secrets_masked(config) -> None:
    with fake_device(), fake_client(FakeClient(host=None)):
        out = await handlers_impl.compare_device(config, {"debug": True}, inputs())
    debug = out["debug"]
    assert debug["folder"] == out["folder_nautobot"]
    assert "ipaddress" in debug["checkmk_attribute_names"]
    assert debug["checkmk_attributes"]["snmp_community"] == "<hidden>"
    assert debug["nautobot_device"]["location"]["name"] == "Berlin"
    assert debug["nautobot_device"]["_custom_field_data"]["net"] == "lab"
    assert "snmpcommunity" not in str(debug)


async def test_debug_is_off_by_default_and_in_sync(config) -> None:
    with fake_device(), fake_client(FakeClient(host=None)):
        assert "debug" not in await handlers_impl.compare_device(config, {}, inputs())
        out = await handlers_impl.sync_device(config, {"debug": True, "dry_run": True}, inputs())
    assert out["debug"]["folder"] and out["dry_run"] is True
    with pytest.raises(ValueError, match="debug"):
        await handlers_impl.compare_device(config, {"debug": "yes"}, inputs())


async def test_debug_drops_big_parts() -> None:
    big = {"name": "x" * 50_000}
    info = handlers_impl._debug({"debug": True}, big, {"internal": {}, "attributes": {"a": "b"}})
    assert "nautobot_device" not in info and info["checkmk_attributes"] == {"a": "b"}


async def test_attributes_are_logged_masked(config, caplog) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    with fake_device(), fake_client(FakeClient(host=None)):
        await handlers_impl.compare_device(config, {}, inputs())
        await handlers_impl.sync_device(config, {"dry_run": True}, inputs())
    text = caplog.text
    assert (
        "compare_device NAUTOBOT normalized host=sw-berlin-1" in text
        and "sync_device NAUTOBOT normalized host=sw-berlin-1" in text
    )
    assert '"ipaddress": "10.1.2.3"' in text and "folder=/network/lab/Berlin" in text
    assert "NAUTOBOT raw device=" in text
    assert "snmpcommunity" not in text and "<hidden>" in text


async def test_development_shows_secrets_in_debug_and_logs(config, caplog) -> None:
    import logging

    caplog.set_level(logging.INFO)
    masking.set_reveal_secrets(True)
    try:
        with fake_device(), fake_client(FakeClient(host=None)):
            out = await handlers_impl.compare_device(config, {"debug": True}, inputs())
    finally:
        masking.set_reveal_secrets(False)
    assert out["debug"]["checkmk_attributes"]["snmp_community"]["community"] == "snmpcommunity"
    assert "snmpcommunity" in caplog.text


async def test_the_checkmk_side_is_logged_masked(config, caplog) -> None:
    import logging

    caplog.set_level(logging.INFO)
    host = {
        "extensions": {
            "folder": "/network",
            "attributes": {
                "alias": "x",
                "snmp_community": {"community": "CMK-SECRET", "type": "t"},
            },
        }
    }
    with fake_device(), fake_client(FakeClient(host=host)):
        await handlers_impl.compare_device(config, {}, inputs())
    line = next(
        r.getMessage() for r in caplog.records if r.getMessage().startswith("compare CHECKMK")
    )
    assert "folder=/network" in line and '"type": "t"' in line and '"community": "<hidden>"' in line
    assert "CMK-SECRET" not in caplog.text


async def test_activation_uses_the_mapped_site_and_reports_the_confirmed_result(config) -> None:
    client = FakeClient(host=None)
    with fake_device(), fake_client(client):
        out = await handlers_impl.sync_device(config, {"activate_changes": True}, inputs())
    call = next(c for c in client.calls if c[0] == "activate_changes")
    assert call[2] == {"sites": ["cmk"]} and out["activated"] is True
    assert client.calls[-1][0] == "wait_for_activation_completion"


# ------------------------------------------------------------ get_from_checkmk / is_in_checkmk


def _listing(*hosts: tuple[str, str, str | None]) -> FakeClient:
    client = FakeClient()
    client.hosts_response = {
        "value": [
            {
                "id": name,
                "extensions": {
                    "folder": folder,
                    "attributes": {"ipaddress": ip} if ip else {},
                },
            }
            for name, folder, ip in hosts
        ]
    }
    return client


def _attrs(**kwargs: Any) -> dict[str, Any]:
    return {"attributes": kwargs}


async def test_get_from_checkmk_filters_and_answers_only_devices(config) -> None:
    client = _listing(
        ("sw-1", "/europe/berlin", "10.1.0.1"),
        ("fw-1", "/us", "10.2.0.1"),
        ("sw-2", "/europe", None),
    )
    with fake_client(client):
        out = await handlers_impl.get_from_checkmk(
            config, {}, _attrs(name="sw-*", folder="/europe")
        )
    assert out == {"devices": [{"name": "sw-1", "ip_address": "10.1.0.1"}, {"name": "sw-2"}]}
    assert client.calls[0][0] == "get_all_hosts"


async def test_get_from_checkmk_without_filter_returns_all(config) -> None:
    with fake_client(_listing(("a", "/", None), ("b", "/x", "10.0.0.1"))):
        out = await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})
    assert [d["name"] for d in out["devices"]] == ["a", "b"]


async def test_get_from_checkmk_no_match_is_an_empty_list(config) -> None:
    with fake_client(_listing(("a", "/", None))):
        out = await handlers_impl.get_from_checkmk(config, {}, _attrs(name="zzz*"))
    assert out == {"devices": []}


async def test_get_from_checkmk_too_many_hosts_asks_for_a_narrower_filter(config) -> None:
    client = _listing(*[(f"h{i}", "/", None) for i in range(handlers_impl.MAX_DEVICES + 1)])
    with fake_client(client), pytest.raises(ValueError, match="narrow"):
        await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})


async def test_get_from_checkmk_bad_filter_is_refused_before_any_request(config) -> None:
    client = _listing()
    with fake_client(client), pytest.raises(ValueError, match="unknown filter"):
        await handlers_impl.get_from_checkmk(config, {}, _attrs(color="red"))
    assert client.calls == []


async def test_get_from_checkmk_checkmk_error_is_a_short_failure(config) -> None:
    client = FakeClient(fail={"get_all_hosts": CheckMKAPIError("x", 500, {"title": "Boom"})})
    with fake_client(client), pytest.raises(Exception, match="could not be read"):
        await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})


async def test_is_in_checkmk_found(config) -> None:
    host = {
        "id": "sw-berlin-1",
        "extensions": {
            "folder": "/europe/berlin",
            "attributes": {
                "ipaddress": "10.1.2.3",
                "meta_data": {"created_at": "x"},
                "snmp_community": {"type": "v3", "auth_password": "s3cret"},
            },
        },
    }
    with fake_device(), fake_client(FakeClient(host=host)):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
    assert out["found"] is True and out["hostname"] == "sw-berlin-1"
    assert out["folder"] == "/europe/berlin" and out["ip_address"] == "10.1.2.3"
    assert "meta_data" not in out["attributes"]
    assert out["attributes"]["snmp_community"] == {"type": "v3", "auth_password": "<hidden>"}


async def test_is_in_checkmk_missing_is_not_an_error(config) -> None:
    with fake_device(), fake_client(FakeClient(host=None)):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
    assert out == {"found": False, "hostname": "sw-berlin-1"}


async def test_is_in_checkmk_checkmk_error_fails(config) -> None:
    client = FakeClient(host=None)

    def boom(hostname: str, effective_attributes: bool = False) -> dict:
        raise CheckMKAPIError("x", 500)

    client.get_host = boom  # type: ignore[method-assign]
    with fake_device(), fake_client(client), pytest.raises(Exception, match="could not be read"):
        await handlers_impl.is_in_checkmk(config, {}, inputs())


async def test_is_in_checkmk_unknown_device_fails(config) -> None:
    with fake_device(None), pytest.raises(DeviceNotFoundError):
        await handlers_impl.is_in_checkmk(config, {}, inputs())


# ------------------------------------------------------------ review findings (REVIEW.md)


async def test_get_from_checkmk_never_answers_a_row_the_step_would_reject(config) -> None:
    client = _listing(
        ("checkmk-server", "/", "127.0.0.1"),
        ("localhost", "/", None),
        ("sw-1", "/", "10.1.0.1"),
        ("sw-2", "/", "10.1.0.1/24"),
    )
    with fake_client(client):
        out = await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})
    assert out == {
        "devices": [
            {"name": "checkmk-server"},
            {"name": "sw-1", "ip_address": "10.1.0.1"},
            {"name": "sw-2"},
        ]
    }


async def test_get_from_checkmk_bad_cidr_fails_before_any_request(config) -> None:
    client = _listing()
    with fake_client(client), pytest.raises(ValueError, match="not a network"):
        await handlers_impl.get_from_checkmk(config, {}, _attrs(ip_address="10.1.0.0/33"))
    assert client.calls == []


async def test_get_from_checkmk_waits_at_least_the_list_timeout(config) -> None:
    seen = []

    def build(link):
        seen.append(link.timeout)
        return _listing()

    with patch.object(handlers_impl.service, "build_client", build):
        await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})
    assert seen == [max(config.checkmk.timeout_seconds, handlers_impl.LIST_TIMEOUT_SECONDS)]


async def test_a_timeout_names_its_kind(config) -> None:
    client = FakeClient(fail={"get_all_hosts": CheckMKAPIError("Request failed: ReadTimeout")})
    with fake_client(client), pytest.raises(Exception, match="ReadTimeout"):
        await handlers_impl.get_from_checkmk(config, {}, {"attributes": {}})


async def test_is_in_checkmk_answers_for_a_primary_ip_checkmk_must_not_poll(config) -> None:
    device = {**DEVICE, "primary_ip4": {"address": "169.254.169.254/32"}}
    with fake_device(device), fake_client(FakeClient(host=None)):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
        assert out["found"] is False
        with pytest.raises(Exception, match="not allowed"):  # compare still refuses it
            await handlers_impl.compare_device(config, {}, inputs())


async def test_is_in_checkmk_null_fields_are_empty_text(config) -> None:
    host = {"id": "sw-berlin-1", "extensions": {"folder": None, "attributes": {"ipaddress": None}}}
    with fake_device(), fake_client(FakeClient(host=host)):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
    assert out["folder"] == "" and out["ip_address"] == ""


async def test_is_in_checkmk_odd_extensions_do_not_crash(config) -> None:
    with fake_device(), fake_client(FakeClient(host={"extensions": "x"})):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
    assert out["found"] is True and out["attributes"] == {}


async def test_is_in_checkmk_hides_secrets_of_every_shape(config) -> None:
    host = {
        "id": "sw-berlin-1",
        "extensions": {
            "folder": "/",
            "attributes": {
                "password": ["s3cret"],
                "encryption": {"passphrase": "s3cret", "auth_password": "s3cret"},
                "api_credentials": {"user": "u", "x": ["a"]},
                "alias": "visible",
            },
        },
    }
    with fake_device(), fake_client(FakeClient(host=host)):
        out = await handlers_impl.is_in_checkmk(config, {}, inputs())
    assert "s3cret" not in str(out) and out["attributes"]["alias"] == "visible"
    assert out["attributes"]["password"] == ["<hidden>"]
