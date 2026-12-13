"""normalize / compare / sync with a fake CheckMK client and the shipped example mapping files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from checkmk_sync import masking, service
from checkmk_sync.exceptions import CheckMKAPIError
from checkmk_sync.mapping_config import configure

MAPPING = Path(__file__).parent / "fixtures" / "mapping"

DEVICE = {
    "id": "7c2e0c1e-3b0e-4b0f-9d5e-1c1b0c1d2e3f",
    "name": "sw-berlin-1",
    "primary_ip4": {"address": "10.1.2.3/24"},
    "location": {"name": "Berlin", "location_type": {"name": "City"}, "parent": None},
    "role": {"name": "network"},
    "device_type": {"model": "C9300", "manufacturer": {"name": "Cisco"}},
    "platform": {"name": "ios"},
    "status": {"name": "Active"},
    "_custom_field_data": {"net": "lab", "snmp_credentials": "snmp-id-3"},
    "tags": [],
}


@pytest.fixture(autouse=True)
def _mapping() -> None:
    configure(MAPPING)


class FakeClient:
    def __init__(
        self, host: dict[str, Any] | None = None, fail: dict[str, CheckMKAPIError] | None = None
    ):
        self.host = host
        self.folders: set[str] = set()
        self.fail = fail or {}
        self.calls: list[tuple[str, tuple, dict]] = []
        self.hosts_response: dict[str, Any] = {"value": []}

    def get_all_hosts(self, **kwargs: Any) -> dict:
        self.calls.append(("get_all_hosts", (), kwargs))
        if "get_all_hosts" in self.fail:
            raise self.fail["get_all_hosts"]
        return self.hosts_response

    def _do(self, _op: str, *args: Any, **kwargs: Any) -> dict:
        self.calls.append((_op, args, kwargs))
        if _op in self.fail:
            raise self.fail[_op]
        return {}

    def get_host(self, hostname: str, effective_attributes: bool = False) -> dict:
        self.calls.append(("get_host", (hostname,), {}))
        if self.host is None:
            raise CheckMKAPIError("nope", status_code=404)
        return self.host

    def create_host(self, **kwargs: Any) -> dict:
        return self._do("create_host", **kwargs)

    def update_host(self, hostname: str, attributes: dict) -> dict:
        return self._do("update_host", hostname, attributes)

    def move_host(self, hostname: str, folder: str) -> dict:
        return self._do("move_host", hostname, folder)

    def get_folder(self, path: str, show_hosts: bool = False) -> dict:
        self.calls.append(("get_folder", (path,), {}))
        if "get_folder" in self.fail:
            raise self.fail["get_folder"]
        if path in self.folders:
            return {}
        raise CheckMKAPIError("nope", status_code=404)

    def create_folder(self, **kwargs: Any) -> dict:
        return self._do("create_folder", **kwargs)

    def start_service_discovery(self, hostname: str, mode: str = "new") -> dict:
        return self._do("start_service_discovery", hostname, mode=mode)

    def activate_changes(self, sites: list[str] | None = None) -> dict:
        self._do("activate_changes", sites=sites)
        return {"id": "run-1"}

    def wait_for_activation_completion(self, activation_id: str) -> dict:
        return self._do("wait_for_activation_completion", activation_id)


def names(client: FakeClient) -> list[str]:
    return [c[0] for c in client.calls]


def test_normalize_builds_host_name_folder_and_snmp() -> None:
    normalized = service.normalize(DEVICE)
    assert normalized["internal"]["hostname"] == "sw-berlin-1"
    assert normalized["folder"].startswith("/")
    assert normalized["attributes"]["ipaddress"] == "10.1.2.3"
    assert normalized["attributes"]["snmp_community"]["community"] == "snmpcommunity"


def test_normalize_rejects_an_unusable_host_name() -> None:
    with pytest.raises(service.CheckmkSyncError, match="host name"):
        service.normalize({**DEVICE, "name": "../evil name"})


def test_compare_missing_host_is_a_status_not_an_error() -> None:
    result = service.compare(service.normalize(DEVICE), FakeClient(host=None))
    assert result["status"] == "missing"


def test_compare_equal_and_diff_and_masks_secrets() -> None:
    normalized = service.normalize(DEVICE)
    host = {
        "extensions": {
            "folder": normalized["folder"],
            "attributes": {**normalized["attributes"], "meta_data": {"created_at": "x"}},
        }
    }
    assert service.compare(normalized, FakeClient(host=host))["status"] == "equal"

    host["extensions"]["attributes"]["snmp_community"] = "topsecret"
    result = service.compare(normalized, FakeClient(host=host))
    assert result["status"] == "diff"
    text = " ".join(result["diff"])
    assert "snmp_community" in text
    assert "topsecret" not in text and "snmpcommunity" not in text


def test_compare_other_checkmk_errors_raise_a_safe_error() -> None:
    class Boom(FakeClient):
        def get_host(self, hostname: str, effective_attributes: bool = False) -> dict:
            raise CheckMKAPIError("secret detail", status_code=500)

    with pytest.raises(service.CheckmkSyncError) as info:
        service.compare(service.normalize(DEVICE), Boom())
    assert "secret detail" not in str(info.value)
    assert info.value.status_code == 500


def test_sync_adds_a_missing_host_with_folders_and_discovery() -> None:
    client = FakeClient(host=None)
    result = service.sync(service.normalize(DEVICE), client, start_discovery=True, dry_run=False)
    assert result["status"] == "added" and result["discovery_started"] is True
    assert "create_folder" in names(client) and "create_host" in names(client)
    assert names(client).index("create_folder") < names(client).index("create_host")


def test_sync_updates_and_moves_an_existing_host() -> None:
    normalized = service.normalize(DEVICE)
    client = FakeClient(host={"extensions": {"folder": "/old", "attributes": {}}})
    result = service.sync(normalized, client, start_discovery=False, dry_run=False)
    assert result["status"] == "synced" and result["folder_changed"] is True
    assert {"move_host", "update_host"} <= set(names(client))
    assert "start_service_discovery" not in names(client)


def test_sync_is_a_dry_run_when_asked() -> None:
    client = FakeClient(host=None)
    result = service.sync(service.normalize(DEVICE), client, start_discovery=True, dry_run=True)
    assert result["dry_run"] is True and result["status"] == "added"
    assert not {"create_host", "update_host", "create_folder"} & set(names(client))


def test_checkmk_refusal_is_reported_without_the_request() -> None:
    error = CheckMKAPIError(
        "API request failed: 400 - Bad",
        400,
        {
            "title": "Bad Request",
            "detail": "These fields have problems",
            "fields": {"attributes": {"ipaddress": ["bad"]}},
            "request": {"attributes": {"snmp_community": "topsecret"}},
        },
    )
    client = FakeClient(host=None, fail={"create_host": error})
    with pytest.raises(service.CheckmkSyncError) as info:
        service.sync(service.normalize(DEVICE), client, start_discovery=False, dry_run=False)
    message = str(info.value)
    assert "Bad Request" in message and "ipaddress" in message and "topsecret" not in message


def test_a_failing_discovery_does_not_fail_the_sync() -> None:
    client = FakeClient(host=None, fail={"start_service_discovery": CheckMKAPIError("x", 500)})
    result = service.sync(service.normalize(DEVICE), client, start_discovery=True, dry_run=False)
    assert result["status"] == "added" and result["discovery_started"] is False


def test_activate_changes_error_is_safe() -> None:
    with pytest.raises(service.CheckmkSyncError):
        service.activate_changes(
            FakeClient(fail={"activate_changes": CheckMKAPIError("x", 500)}), "cmk"
        )


def test_snmp_secrets_are_not_compared() -> None:
    """CheckMK does not return them: community and both passwords are dropped first."""
    nb = {"attributes": {"snmp_community": {"type": "v1_v2_community", "community": "SECRET"}}}
    cmk = {"attributes": {"snmp_community": {"type": "v1_v2_community"}}}
    assert service.compare_configs(nb, cmk) == []
    v3_nb = {
        "attributes": {
            "snmp_community": {
                "type": "v3_auth_privacy",
                "security_name": "noc",
                "auth_protocol": "SHA-2-256",
                "auth_password": "A1",
                "privacy_protocol": "AES-256",
                "privacy_password": "P1",
            }
        }
    }
    v3_cmk = {
        "attributes": {
            "snmp_community": {
                "type": "v3_auth_privacy",
                "security_name": "noc",
                "auth_protocol": "SHA-2-256",
                "privacy_protocol": "AES-256",
            }
        }
    }
    assert service.compare_configs(v3_nb, v3_cmk) == []
    # a different value on both sides is not compared either
    both = {"attributes": {"snmp_community": {"type": "t", "auth_password": "OTHER"}}}
    same_type = {"attributes": {"snmp_community": {"type": "t", "auth_password": "A1"}}}
    assert service.compare_configs(both, same_type) == []


def test_the_rest_of_the_snmp_dict_is_still_compared() -> None:
    nb = {
        "attributes": {
            "snmp_community": {
                "type": "v3_auth_privacy",
                "security_name": "noc",
                "auth_password": "AUTH-SECRET",
            }
        }
    }
    cmk = {
        "attributes": {
            "snmp_community": {
                "type": "v3_auth_no_privacy",
                "security_name": "other-user",
                "auth_password": "OTHER-SECRET",
            }
        }
    }
    lines = service.compare_configs(nb, cmk)
    assert lines == [
        "attributes.'snmp_community'.'type': "
        "Nautobot='v3_auth_privacy' vs CheckMK='v3_auth_no_privacy'",
        "attributes.'snmp_community'.'security_name': Nautobot='noc' vs CheckMK='other-user'",
    ]
    assert "SECRET" not in " ".join(lines)


def test_comparing_does_not_change_the_inputs() -> None:
    nb = {"attributes": {"snmp_community": {"type": "t", "community": "SECRET"}}}
    cmk = {"attributes": {"snmp_community": {"type": "t"}}}
    service.compare_configs(nb, cmk)
    assert nb["attributes"]["snmp_community"]["community"] == "SECRET"


def test_a_missing_snmp_attribute_is_still_a_difference() -> None:
    nb = {"attributes": {"snmp_community": {"type": "t", "community": "SECRET"}}}
    lines = service.compare_configs(nb, {"attributes": {}})
    assert len(lines) == 1 and "Present in Nautobot" in lines[0] and "SECRET" not in lines[0]


@pytest.fixture()
def development():
    masking.set_reveal_secrets(True)
    yield
    masking.set_reveal_secrets(False)


def test_development_shows_the_secret_values(development) -> None:
    nb = {"attributes": {"api_token": "TOKEN-A", "other": {"deploy_key": "KEY-A"}}}
    cmk = {"attributes": {"api_token": "TOKEN-B", "other": {"deploy_key": "KEY-B"}}}
    assert service.compare_configs(nb, cmk) == [
        "attributes.'api_token': Nautobot='TOKEN-A' vs CheckMK='TOKEN-B'",
        "attributes.'other'.'deploy_key': Nautobot='KEY-A' vs CheckMK='KEY-B'",
    ]


def test_production_is_the_default_and_hides(development) -> None:
    masking.set_reveal_secrets(False)
    nb = {"attributes": {"api_token": "AUTH-SECRET"}}
    assert "SECRET" not in " ".join(service.compare_configs(nb, {"attributes": {}}))
