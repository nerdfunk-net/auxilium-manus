"""The CheckMK REST client against a tiny real HTTP server (blocking client, server in a thread)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from checkmk_sync.base import parse_checkmk_url, slash_to_tilde
from checkmk_sync.client import CheckMKClient
from checkmk_sync.exceptions import CheckMKAPIError

REQUESTS: list[tuple[str, str, dict, dict]] = []
BAD_FIELDS = {"attributes": {"ip": ["Invalid value for ip"]}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - silence
        return

    def _send(self, status: int, body: dict | str | None = None) -> None:
        raw = body if isinstance(body, str) else json.dumps(body or {})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("ETag", '"e1"')
        self.end_headers()
        self.wfile.write(raw.encode())

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        REQUESTS.append((self.command, self.path, body, dict(self.headers)))
        if "/objects/host_config/missing" in self.path and self.command == "GET":
            return self._send(404, {"title": "Not Found"})
        if self.path.split("?")[0].endswith("/collections/all") and "bad" in str(body):
            return self._send(400, {"title": "Bad", "detail": "no", "fields": BAD_FIELDS})
        if "html" in self.path:
            return self._send(200, "<html>login</html>")
        return self._send(200, {"extensions": {"folder": "/a", "attributes": {}}})

    do_GET = do_POST = do_PUT = do_DELETE = _handle


@pytest.fixture()
def client():
    REQUESTS.clear()
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield CheckMKClient(
        host=f"127.0.0.1:{server.server_port}",
        site_name="cmk",
        username="u",
        password="pw-secret",
        protocol="http",
        timeout=5,
    )
    server.shutdown()


def test_get_host_sends_bearer_and_parses(client) -> None:
    assert client.get_host("h1")["extensions"]["folder"] == "/a"
    method, path, _, headers = REQUESTS[-1]
    assert (method, path.split("?")[0]) == ("GET", "/cmk/check_mk/api/1.0/objects/host_config/h1")
    assert headers["Authorization"] == "Bearer u pw-secret"


def test_404_is_an_api_error_with_status(client) -> None:
    with pytest.raises(CheckMKAPIError) as info:
        client.get_host("missing")
    assert info.value.status_code == 404


def test_error_never_carries_or_logs_the_request(client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(CheckMKAPIError) as info:
        client.create_host("h1", "~", {"snmp_community": "bad-topsecret"})
    assert info.value.status_code == 400
    assert "request" not in (info.value.response_data or {})
    assert info.value.response_data["validation_summary"]
    assert "topsecret" not in caplog.text and "pw-secret" not in caplog.text


def test_update_move_folders_discovery_activation(client) -> None:
    client.update_host("h1", {"alias": "x"})
    assert [r[0] for r in REQUESTS[-2:]] == ["GET", "PUT"]
    client.move_host("h1", "~b")
    client.create_folder(name="a", title="a", parent="~", attributes={})
    client.start_service_discovery("h1", mode="tabula_rasa")
    client.activate_changes()
    paths = [r[1] for r in REQUESTS]
    assert any("actions/move/invoke" in p for p in paths)
    assert any("service_discovery_run/actions/start" in p for p in paths)
    assert any("activate-changes" in p for p in paths)


def test_html_answer_is_an_invalid_json_error(client) -> None:
    with pytest.raises(CheckMKAPIError, match="Invalid JSON"):
        client._handle_response(client._make_request("GET", "html"))


def test_unreachable_server_is_a_short_error() -> None:
    dead = CheckMKClient(host="127.0.0.1:1", protocol="http", timeout=1)
    with pytest.raises(CheckMKAPIError, match=r"^Request failed: \w+$"):
        dead.get_host("h1")
    assert dead.test_connection() is False


def test_url_helpers() -> None:
    assert slash_to_tilde("/a//b") == "~a~b" and slash_to_tilde("") == "~"
    assert parse_checkmk_url("http://h:8080/cmk/check_mk/api/1.0") == ("http", "h:8080", "cmk")
    assert parse_checkmk_url("http://h:8080", "mysite") == ("http", "h:8080", "mysite")
    assert parse_checkmk_url("h/cmk") == ("https", "h", "cmk")
    assert parse_checkmk_url("h", "s") == ("https", "h", "s")
    assert parse_checkmk_url("", "s") == ("https", "", "s")
