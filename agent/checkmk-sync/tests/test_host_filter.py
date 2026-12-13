"""The host filter of get_from_checkmk: name glob, IP (exact / CIDR / glob), folder prefix."""

from __future__ import annotations

import pytest

from checkmk_sync.host_filter import HostFilter, parse_filter, rows_from_hosts


def host(name: str, folder: str = "/", ip: str | None = None) -> dict:
    attributes = {"ipaddress": ip} if ip else {}
    return {"id": name, "extensions": {"folder": folder, "attributes": attributes}}


RESPONSE = {
    "value": [
        host("sw-b", "/europe/berlin", "10.1.0.12"),
        host("SW-A", "/europe/berlin", "10.1.0.11"),
        host("fw-1", "/europe2", "10.2.0.1"),
        host("noip", "/europe"),
        host("root", "/"),
    ]
}


def names(filter_: HostFilter) -> list[str]:
    return [row["name"] for row in rows_from_hosts(RESPONSE, filter_)[0]]


def test_no_filter_returns_everything_sorted_and_only_known_keys() -> None:
    rows, skipped = rows_from_hosts(RESPONSE, HostFilter())
    assert skipped == 0
    assert [r["name"] for r in rows] == ["fw-1", "noip", "root", "SW-A", "sw-b"]
    assert rows[0] == {"name": "fw-1", "ip_address": "10.2.0.1"}
    assert rows[1] == {"name": "noip"}  # no ipaddress attribute: no ip_address key


def test_name_glob_is_case_insensitive() -> None:
    assert names(HostFilter(name="sw-*")) == ["SW-A", "sw-b"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("10.1.0.11", ["SW-A"]),
        ("10.1.0.0/24", ["SW-A", "sw-b"]),
        ("10.1.*", ["SW-A", "sw-b"]),
        ("10.9.0.0/16", []),
    ],
)
def test_ip_exact_cidr_and_glob(value: str, expected: list[str]) -> None:
    assert names(HostFilter(ip_address=value)) == expected


def test_folder_is_a_prefix_at_a_path_boundary() -> None:
    assert names(HostFilter(folder="/europe")) == ["noip", "SW-A", "sw-b"]  # not /europe2
    assert names(HostFilter(folder="europe/berlin/")) == ["SW-A", "sw-b"]  # normalized
    assert names(HostFilter(folder="/")) == ["fw-1", "noip", "root", "SW-A", "sw-b"]


def test_filters_are_anded() -> None:
    assert names(HostFilter(name="sw-*", ip_address="10.1.0.12")) == ["sw-b"]
    assert names(HostFilter(name="fw-*", folder="/europe/berlin")) == []


def test_host_without_ip_never_matches_an_ip_filter() -> None:
    assert "noip" not in names(HostFilter(ip_address="*"))


def test_parse_filter() -> None:
    assert parse_filter({}) == HostFilter()
    assert parse_filter({"name": " sw-* ", "folder": "/a"}) == HostFilter(name="sw-*", folder="/a")


@pytest.mark.parametrize(
    "attributes",
    [{"nope": "x"}, {"name": ""}, {"name": 5}, {"ip_address": "  "}],
)
def test_parse_filter_rejects_bad_input(attributes: dict) -> None:
    with pytest.raises(ValueError):
        parse_filter(attributes)


def test_malformed_rows_are_skipped() -> None:
    rows, _ = rows_from_hosts(
        {
            "value": [
                {"id": "ok"},
                {"extensions": {}},
                "x",
                {"id": "bad", "extensions": [1]},
                {"id": "odd", "extensions": {"attributes": "text", "folder": None}},
            ]
        },
        HostFilter(),
    )
    assert [r["name"] for r in rows] == ["bad", "odd", "ok"]


# ----------------------------------------------------------------- host policy (review finding 1)


def rows(*hosts: tuple[str, str | None]) -> tuple[list[dict], int]:
    return rows_from_hosts({"value": [host(n, "/", ip) for n, ip in hosts]}, HostFilter())


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "169.254.169.254",
        "0.0.0.0",
        "224.0.0.1",
        "::ffff:127.0.0.1",
        "10.1.0.1/24",
        "10.01.0.1",
        "999.1.1.1",
        "router.example.com",
    ],
)
def test_an_address_the_step_would_reject_is_left_out_but_the_host_stays(address: str) -> None:
    found, skipped = rows(("sw-1", address))
    assert found == [{"name": "sw-1"}] and skipped == 0


@pytest.mark.parametrize(
    "name",
    [
        "127.0.0.1",
        "169.254.169.254",
        "metadata.google.internal",
        "localhost",
        "LOCALHOST",
        "bad name",
        "-x",
    ],
)
def test_an_unusable_name_keeps_the_address(name: str) -> None:
    assert rows((name, "10.1.0.1")) == ([{"ip_address": "10.1.0.1"}], 0)


def test_a_host_with_nothing_usable_is_skipped_and_counted() -> None:
    found, skipped = rows(("127.0.0.1", None), ("localhost", "127.0.0.1"), ("ok", "10.0.0.1"))
    assert found == [{"name": "ok", "ip_address": "10.0.0.1"}] and skipped == 2


def test_every_returned_row_passes_the_apps_host_policy() -> None:
    import ipaddress

    from manus_agent.hostpolicy import host_blocked

    found, _ = rows(("a", "127.0.0.1"), ("b", "10.0.0.2"), ("127.0.0.2", "10.0.0.3"))
    for row in found:
        for value in row.values():
            assert not host_blocked(value, loopback_blocked=True)
        if "ip_address" in row:
            ipaddress.ip_address(row["ip_address"])


# ------------------------------------------------------------------ CIDR and IP matching (3, 4)


@pytest.mark.parametrize(
    "pattern", ["10.1.0.0/33", "10.1.0.0/99", "not-a-network/x", "10.1.0.11/24"]
)
def test_a_bad_or_widened_network_is_an_error_not_an_empty_answer(pattern: str) -> None:
    with pytest.raises(ValueError, match="not a network"):
        parse_filter({"ip_address": pattern})
    with pytest.raises(ValueError, match="not a network"):
        HostFilter(ip_address=pattern)


def test_a_host_route_is_a_valid_network() -> None:
    assert parse_filter({"ip_address": "10.1.0.11/32"}).ip_address == "10.1.0.11/32"


def test_exact_ip_compares_addresses_not_text() -> None:
    response = {"value": [host("v6", "/", "2001:db8::1"), host("v4", "/", "10.1.0.1")]}
    for spelling in ("2001:DB8::1", "2001:0db8:0:0:0:0:0:1", "2001:db8::1"):
        found, _ = rows_from_hosts(response, HostFilter(ip_address=spelling))
        assert [r["name"] for r in found] == ["v6"], spelling
    found, _ = rows_from_hosts(response, HostFilter(ip_address="2001:db8::/32"))
    assert [r["name"] for r in found] == ["v6"]  # exact and CIDR now agree


def test_an_ipv6_network_against_ipv4_hosts_matches_nothing() -> None:
    assert names(HostFilter(ip_address="2001:db8::/32")) == []


def test_glob_star_crosses_dots() -> None:
    response = {"value": [host("a", "/", "10.1.0.12"), host("b", "/", "10.199.1.1")]}
    narrow, _ = rows_from_hosts(response, HostFilter(ip_address="10.1.*"))
    wide, _ = rows_from_hosts(response, HostFilter(ip_address="10.1*"))
    assert [r["name"] for r in narrow] == ["a"] and [r["name"] for r in wide] == ["a", "b"]


def test_parse_filter_rejects_a_non_mapping() -> None:
    with pytest.raises(ValueError, match="mapping"):
        parse_filter(["name"])  # type: ignore[arg-type]
