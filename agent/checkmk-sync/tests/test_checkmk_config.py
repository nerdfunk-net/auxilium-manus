from __future__ import annotations

from pathlib import Path

import pytest

from manus_agent.checkmk_config import ConfigFileError, load_config, parse_config

BASE = {
    "nautobot": {"url": "https://nb.test", "token_env": "NB"},
    "checkmk": {
        "url": "https://cmk.test",
        "site": "cmk",
        "username": "automation",
        "password_env": "CMK",
    },
}
ENV = {"NB": "tok", "CMK": "pw"}


def test_defaults_and_secrets_from_the_environment() -> None:
    cfg = parse_config(BASE, ENV)
    assert cfg.nautobot.token == "tok" and cfg.checkmk.password == "pw"
    assert cfg.sync_enabled is False and cfg.mapping_dir == Path("/app/config")
    assert "tok" not in repr(cfg) and "pw" not in repr(cfg)


def test_the_environment_wins_over_an_inline_secret() -> None:
    raw = {**BASE, "nautobot": {**BASE["nautobot"], "token": "inline"}}
    assert parse_config(raw, ENV).nautobot.token == "tok"
    assert parse_config(raw, {"CMK": "pw"}).nautobot.token == "inline"


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda r: r.pop("nautobot"), "nautobot: section is required"),
        (lambda r: r.update(extra=1), "unknown section"),
        (lambda r: r["nautobot"].update(url="ftp://x"), "http"),
        (lambda r: r["nautobot"].update(url="http://u:p@x"), "credentials"),
        (lambda r: r["checkmk"].update(url="http://169.254.169.254"), "not allowed"),
        (lambda r: r["checkmk"].update(password_env="bad name"), "environment variable name"),
        (lambda r: r["checkmk"].update(timeout_seconds=0), "between"),
        (lambda r: r["checkmk"].update(verify_ssl="yes"), "true or false"),
        (lambda r: r.update(sync={"enabled": "yes"}), "true or false"),
        (lambda r: r.update(mapping_dir=""), "mapping_dir"),
        (lambda r: r["checkmk"].pop("site"), "site"),
    ],
)
def test_bad_values_are_refused(mutate, message) -> None:
    import copy

    raw = copy.deepcopy(BASE)
    mutate(raw)
    with pytest.raises(ConfigFileError, match=message):
        parse_config(raw, ENV)


def test_missing_secret_names_the_variable_but_not_a_value() -> None:
    with pytest.raises(ConfigFileError, match="CMK is not set"):
        parse_config(BASE, {"NB": "tok"})


def test_not_a_mapping() -> None:
    with pytest.raises(ConfigFileError):
        parse_config([], ENV)


def test_load_config_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigFileError, match="cannot be read"):
        load_config({"MANUS_AGENT_CONFIG": str(tmp_path / "nope.yaml")})
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [", encoding="utf-8")
    with pytest.raises(ConfigFileError, match="not valid YAML"):
        load_config({"MANUS_AGENT_CONFIG": str(bad)})
    big = tmp_path / "big.yaml"
    big.write_text("#" * 300_000, encoding="utf-8")
    with pytest.raises(ConfigFileError, match="larger"):
        load_config({"MANUS_AGENT_CONFIG": str(big)})
    wrong = tmp_path / "wrong.yaml"
    wrong.write_text("nautobot: 1\n", encoding="utf-8")
    with pytest.raises(ConfigFileError, match="wrong.yaml"):
        load_config({"MANUS_AGENT_CONFIG": str(wrong)})


@pytest.mark.parametrize(
    "value, expected",
    [(None, "production"), ("Development", "development"), (" PRODUCTION ", "production")],
)
def test_environment(value, expected) -> None:
    raw = dict(BASE) if value is None else {**BASE, "environment": value}
    assert parse_config(raw, ENV).environment == expected


@pytest.mark.parametrize("bad", ["prod", "", 1, None])
def test_bad_environment(bad) -> None:
    with pytest.raises(ConfigFileError, match="environment"):
        parse_config({**BASE, "environment": bad}, ENV)
