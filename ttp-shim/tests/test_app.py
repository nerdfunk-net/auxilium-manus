"""HTTP surface: token, limits and the answer shape."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import get_settings
from tests.conftest import TOKEN

AUTH = {"Authorization": f"Bearer {TOKEN}"}
BODY = {"template": "interface {{ i }}\n", "outputs": ["interface Gi1\n"]}


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def test_health_needs_no_token(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "x"}])
def test_info_and_parse_need_the_token(client, headers) -> None:
    assert client.get("/v1/info", headers=headers).status_code == 401
    assert client.post("/v1/parse", json=BODY, headers=headers).status_code == 401


def test_info_names_the_library_version(client) -> None:
    assert client.get("/v1/info", headers=AUTH).json()["ttp_version"] == "0.10.1"


def test_parse_answers_one_result_per_output(client) -> None:
    response = client.post("/v1/parse", json=BODY, headers=AUTH)

    assert response.json() == {"results": [{"parsed": {"i": "Gi1"}, "error": None}]}


@pytest.mark.parametrize(
    "body",
    [
        {"template": "", "outputs": ["x"]},
        {"template": "x", "outputs": []},
        {"template": "x", "outputs": ["x"] * (main.MAX_OUTPUTS + 1)},
        {"template": "x" * (main.MAX_TEMPLATE_CHARS + 1), "outputs": ["x"]},
        {**BODY, "extra": 1},
    ],
)
def test_bad_requests_are_refused(client, body) -> None:
    assert client.post("/v1/parse", json=body, headers=AUTH).status_code == 422


def test_only_the_oversized_output_is_refused(client, monkeypatch) -> None:
    monkeypatch.setattr(main, "MAX_OUTPUT_CHARS", 20)
    body = {**BODY, "outputs": ["interface Gi1\n", "x" * 30, "interface Gi2\n"]}

    first, big, last = client.post("/v1/parse", json=body, headers=AUTH).json()["results"]

    assert first["parsed"] == {"i": "Gi1"} and last["parsed"] == {"i": "Gi2"}
    assert big == {"parsed": None, "error": main.TOO_LARGE}


def test_all_outputs_oversized_starts_no_process(client, monkeypatch) -> None:
    monkeypatch.setattr(main, "MAX_OUTPUT_CHARS", 1)
    monkeypatch.setattr(main, "run_parse", None)

    [result] = client.post("/v1/parse", json=BODY, headers=AUTH).json()["results"]

    assert result["error"] == main.TOO_LARGE


def test_an_oversized_body_is_refused(client, monkeypatch) -> None:
    monkeypatch.setattr(main, "MAX_BODY_BYTES", 10)
    assert client.post("/v1/parse", json=BODY, headers=AUTH).status_code == 413


def test_a_short_token_stops_the_start(monkeypatch) -> None:
    monkeypatch.setenv("TTP_SHIM_TOKEN", "short")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="at least 32"):
        get_settings()
