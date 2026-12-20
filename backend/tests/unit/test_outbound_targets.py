"""WEBHOOK_ALLOWED_TARGETS: parsing and the connect-time check (core/outbound_targets.py)."""

from __future__ import annotations

import ipaddress
from unittest.mock import patch

import pytest

from core.outbound_targets import check_connect_target, parse_allowed_targets
from core.safe_urls import UnsafeURLError


def _ips(*values: str):
    return [ipaddress.ip_address(value) for value in values]


@pytest.fixture(autouse=True)
def _no_loopback():
    with patch("core.safe_urls.settings") as policy:
        policy.allow_loopback_source_urls = False
        yield


def test_parses_blocks_addresses_names_and_suffixes() -> None:
    allowed = parse_allowed_targets(
        ["10.0.0.0/8", " 192.168.1.5 ", "fd00::/8", "API.corp.example", ".svc.example", ""]
    )
    assert [str(n) for n in allowed.networks] == ["10.0.0.0/8", "192.168.1.5/32", "fd00::/8"]
    assert allowed.hosts == ("api.corp.example",)
    assert allowed.suffixes == ("svc.example",)
    assert allowed.restricted


@pytest.mark.parametrize("bad", ["http://x", "10.0.0.0/99", "bad host", "-x.example", "a..b"])
def test_a_bad_entry_is_refused_by_name(bad: str) -> None:
    with pytest.raises(ValueError, match="WEBHOOK_ALLOWED_TARGETS"):
        parse_allowed_targets(["10.0.0.0/8", bad])


def test_empty_list_allows_private_ranges() -> None:
    allowed = parse_allowed_targets([])
    assert not allowed.restricted
    check_connect_target("nautobot.lan", _ips("10.1.2.3", "192.168.0.9"), allowed)


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "::1", "169.254.169.254", "0.0.0.0", "::ffff:127.0.0.1"]
)
def test_loopback_link_local_and_mapped_addresses_are_refused_even_when_listed(
    address: str,
) -> None:
    for entries in ([], ["127.0.0.0/8", "::/0", "0.0.0.0/0", "169.254.0.0/16"], ["evil.example"]):
        with pytest.raises(UnsafeURLError):
            check_connect_target("evil.example", _ips(address), parse_allowed_targets(entries))


def test_a_restricted_list_admits_only_listed_blocks() -> None:
    allowed = parse_allowed_targets(["10.20.0.0/16", "fd00::/8"])
    check_connect_target("a.lan", _ips("10.20.1.1"), allowed)
    check_connect_target("a.lan", _ips("fd00::5"), allowed)
    for outside in ("10.21.0.1", "192.168.1.1", "8.8.8.8", "2001:db8::1"):
        with pytest.raises(UnsafeURLError, match="WEBHOOK_ALLOWED_TARGETS"):
            check_connect_target("a.lan", _ips(outside), allowed)


def test_every_resolved_address_must_be_inside_the_list() -> None:
    allowed = parse_allowed_targets(["10.20.0.0/16"])
    with pytest.raises(UnsafeURLError):
        check_connect_target("a.lan", _ips("10.20.0.1", "10.99.0.1"), allowed)


def test_a_listed_name_or_suffix_is_trusted_for_its_addresses() -> None:
    allowed = parse_allowed_targets(["api.corp.example", ".svc.example"])
    check_connect_target("API.corp.example", _ips("10.9.9.9"), allowed)
    check_connect_target("a.b.svc.example.", _ips("172.16.0.4"), allowed)
    for host in ("other.corp.example", "svc.example", "evilsvc.example"):
        with pytest.raises(UnsafeURLError):
            check_connect_target(host, _ips("10.9.9.9"), allowed)


def test_no_addresses_is_unresolvable() -> None:
    with pytest.raises(UnsafeURLError, match="could not be resolved"):
        check_connect_target("x.lan", [], parse_allowed_targets([]))
