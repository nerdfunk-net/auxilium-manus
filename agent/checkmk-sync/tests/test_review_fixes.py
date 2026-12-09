"""Regression tests for doc/analysis/REVIEW.md (findings 1-9)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from checkmk_sync import service
from checkmk_sync.client import CheckMKClient
from checkmk_sync.exceptions import CheckMKAPIError
from checkmk_sync.mapping_config import configure
from checkmk_sync.normalization.ip_normalizer import IPNormalizer
from manus_agent.checkmk_config import ConfigFileError, parse_config
from tests.test_checkmk_config import BASE, ENV
from tests.test_service import DEVICE, FakeClient, names

MAPPING = Path(__file__).parent / "fixtures" / "mapping"

SEEN: list[dict[str, Any]] = []
BEHAVIOUR: dict[str, Any] = {}


class Recorder(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        SEEN.append({"method": self.command, "path": self.path, "body": body})
        if BEHAVIOUR.get("redirect") and self.path.endswith("/redirect"):
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:1/stolen")
            self.end_headers()
            return
        if BEHAVIOUR.get("weird_error") and self.path.endswith("/weird"):
            raw = json.dumps({"unexpected": {"snmp_community": "LEAKED-SECRET"}}).encode()
            self.send_response(400)
        else:
            raw = json.dumps({"extensions": {"folder": "/a", "attributes": {}}}).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("ETag", '"e"')
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PUT = _handle


@pytest.fixture()
def client():
    SEEN.clear()
    BEHAVIOUR.clear()
    server = HTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield CheckMKClient(
        host=f"127.0.0.1:{server.server_port}", username="u", password="pw", protocol="http"
    )
    server.shutdown()


@pytest.fixture(autouse=True)
def _mapping() -> None:
    configure(MAPPING)


# 1 -- update merges, never replaces
def test_update_sends_update_attributes_not_attributes(client) -> None:
    client.update_host("h1", {"alias": "x"})
    put = next(r for r in SEEN if r["method"] == "PUT")
    assert put["body"] == {"update_attributes": {"alias": "x"}}


def test_ignored_attributes_stay_out_of_the_update_body() -> None:
    normalized = service.normalize(DEVICE)
    normalized["attributes"]["tag_address_family"] = "ip-v4-only"  # ignored by the example mapping
    client = FakeClient(host={"extensions": {"folder": normalized["folder"], "attributes": {}}})
    service.sync(normalized, client, start_discovery=False, dry_run=False)
    sent = next(c for c in client.calls if c[0] == "update_host")[1][1]
    assert "tag_address_family" not in sent and "alias" in sent


# 2 -- redirects, proxy, address
def test_redirects_are_not_followed_and_are_an_error(client) -> None:
    BEHAVIOUR["redirect"] = True
    with pytest.raises(CheckMKAPIError, match="redirect") as info:
        client._handle_response(client._make_request("POST", "redirect", json_data={"a": 1}))
    assert info.value.status_code == 307
    assert [r["path"] for r in SEEN] == ["/cmk/check_mk/api/1.0/redirect"]


def test_the_session_ignores_proxy_environment(client, monkeypatch) -> None:
    assert client.session.trust_env is False


def test_a_company_ca_bundle_is_still_used(monkeypatch) -> None:
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/etc/ssl/certs/ca-certificates.crt")
    assert CheckMKClient(host="h").session.verify == "/etc/ssl/certs/ca-certificates.crt"
    assert CheckMKClient(host="h", verify_ssl=False).session.verify is False


@pytest.mark.parametrize(
    "host", ["169.254.169.254", "metadata.google.internal", "0.0.0.0", "224.0.0.1"]
)
def test_blocked_checkmk_addresses_get_no_request(host) -> None:
    dead = CheckMKClient(host=host, protocol="http", timeout=1)
    with pytest.raises(CheckMKAPIError, match="refused"):
        dead.get_host("h1")


def test_a_name_that_resolves_to_a_blocked_address_is_refused(monkeypatch) -> None:
    import socket

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("169.254.169.254", 80))]
    )
    with pytest.raises(CheckMKAPIError, match="resolves to a blocked address"):
        CheckMKClient(host="innocent.example", protocol="http").get_host("h1")


def test_an_unresolvable_name_is_a_short_error(monkeypatch) -> None:
    import socket

    def fail(*a, **k):
        raise socket.gaierror("x")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(CheckMKAPIError, match="does not resolve"):
        CheckMKClient(host="nope.example", protocol="http").get_host("h1")


# 3 -- folders (decision: any 400 on create means "already exists", as in cockpit)
def test_any_400_on_folder_create_is_taken_as_existing() -> None:
    for message in ("x - Folder already exists", "API request failed: 400 - illegal name"):
        client = FakeClient(fail={"create_folder": CheckMKAPIError(message, 400)})
        service.create_folder_path(client, "/a/b")
        assert names(client).count("create_folder") == 2  # went on to the next component


def test_other_folder_errors_stop_the_sync() -> None:
    client = FakeClient(fail={"create_folder": CheckMKAPIError("x", 403, {"title": "Forbidden"})})
    with pytest.raises(service.CheckmkSyncError, match="create the folder 'a'"):
        service.create_folder_path(client, "/a/b")
    assert names(client).count("create_folder") == 1


def test_existing_folders_are_not_created_again() -> None:
    client = FakeClient()
    client.folders = {"/a"}
    service.create_folder_path(client, "/a/b")
    created = [c[2]["name"] for c in client.calls if c[0] == "create_folder"]
    assert created == ["b"]


def test_a_failing_folder_lookup_does_not_stop_the_sync() -> None:
    client = FakeClient(fail={"get_folder": CheckMKAPIError("x", 403)})
    service.create_folder_path(client, "/a")
    assert names(client).count("create_folder") == 1


# 4 -- no / invalid primary address
def test_a_device_without_a_primary_ip_has_no_ipaddress_attribute() -> None:
    for primary in (None, {}, {"address": ""}):
        normalized = service.normalize({**DEVICE, "primary_ip4": primary})
        assert "ipaddress" not in normalized["attributes"]


def test_a_value_that_is_not_an_ip_address_is_refused() -> None:
    with pytest.raises(service.CheckmkSyncError, match="not a valid IP address"):
        service.normalize({**DEVICE, "primary_ip4": {"address": "evil.example.com/24"}})
    assert IPNormalizer().extract_device_ip({"primary_ip4": {"address": "nonsense"}}) == ""


# 8 -- blocked polling addresses
@pytest.mark.parametrize(
    "address", ["127.0.0.1/8", "169.254.169.254/32", "0.0.0.0/0", "224.0.0.5/32"]
)
def test_blocked_device_addresses_are_refused(address) -> None:
    with pytest.raises(service.CheckmkSyncError, match="not allowed"):
        service.normalize({**DEVICE, "primary_ip4": {"address": address}})


# 5 -- activation
def test_activation_uses_the_hosts_site_and_waits() -> None:
    client = FakeClient()
    assert service.activate_changes(client, "remote1") is True
    assert client.calls[0] == ("activate_changes", (), {"sites": ["remote1"]})
    assert names(client) == ["activate_changes", "wait_for_activation_completion"]


def test_nothing_to_activate_is_not_reported_as_activated() -> None:
    client = FakeClient(
        fail={"activate_changes": CheckMKAPIError("x - There are no changes to activate", 422)}
    )
    assert service.activate_changes(client, "cmk") is False


def test_an_unconfirmed_activation_is_an_error() -> None:
    client = FakeClient(fail={"wait_for_activation_completion": CheckMKAPIError("x", 500)})
    with pytest.raises(service.CheckmkSyncError, match="did not confirm"):
        service.activate_changes(client, "cmk")


def test_activation_without_an_id_is_an_error() -> None:
    class NoId(FakeClient):
        def activate_changes(self, sites=None):
            return {}

    with pytest.raises(service.CheckmkSyncError, match="no activation id"):
        service.activate_changes(NoId(), "cmk")


# 6 -- logs
def test_custom_field_values_are_not_logged_at_info(caplog) -> None:
    caplog.set_level(logging.INFO)
    logging.getLogger("checkmk_sync.normalization").setLevel(logging.INFO)
    device = {
        **DEVICE,
        "_custom_field_data": {
            **DEVICE["_custom_field_data"],
            "free_textfield": "TOP-SECRET-VALUE",
            "api_token": "TOKEN-VALUE",
        },
    }
    service.normalize(device)
    assert "TOP-SECRET-VALUE" not in caplog.text and "TOKEN-VALUE" not in caplog.text
    assert "snmp_credentials" in caplog.text  # the field *names* are


def test_custom_field_values_are_masked_even_at_debug(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger("checkmk_sync.normalization").setLevel(logging.DEBUG)
    device = {
        **DEVICE,
        "_custom_field_data": {**DEVICE["_custom_field_data"], "api_token": "TOKEN-VALUE"},
    }
    service.normalize(device)
    assert "TOKEN-VALUE" not in caplog.text


# 7 -- error bodies
def test_an_unexpected_error_body_is_not_in_the_exception_or_the_log(client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    BEHAVIOUR["weird_error"] = True
    with pytest.raises(CheckMKAPIError) as info:
        client._handle_response(client._make_request("GET", "weird"))
    assert "LEAKED-SECRET" not in str(info.value) and "LEAKED-SECRET" not in caplog.text
    assert str(info.value) == "API request failed: 400"


def test_validation_messages_are_logged_as_names_only_at_error(client, caplog) -> None:
    class Resp:
        status_code = 400
        content = b"x"

        def json(self):
            return {
                "title": "Bad",
                "fields": {
                    "attributes": {
                        "snmp_community": ["Invalid value for snmp_community: 'LEAKED-VALUE'"]
                    }
                },
            }

    caplog.set_level(logging.ERROR)
    with pytest.raises(CheckMKAPIError):
        client._handle_response(Resp())
    assert "snmp_community" in caplog.text and "LEAKED-VALUE" not in caplog.text


# 9 -- urls
@pytest.mark.parametrize("url", ["https://https://host/cmk/", "https://host//cmk", "https:///cmk"])
def test_malformed_urls_are_refused_at_start(url) -> None:
    raw = {**BASE, "checkmk": {**BASE["checkmk"], "url": url}}
    with pytest.raises(ConfigFileError):
        parse_config(raw, ENV)
