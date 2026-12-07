"""The shared MAC spelling used by the ACI service, the interface values and Catalyst Center."""

from __future__ import annotations

import pytest

from core.mac_address import colon_mac, mac_chars, mac_digits


@pytest.mark.parametrize(
    "raw",
    [
        "aabb.cc00.0100",
        "AA-BB-CC-00-01-00",
        "aa:bb:cc:00:01:00",
        "aabbcc000100",
    ],
)
def test_every_notation_gives_the_same_digits(raw: str) -> None:
    assert mac_digits(raw) == "aabbcc000100"
    assert colon_mac(raw) == "AA:BB:CC:00:01:00"
    assert colon_mac(raw, upper=False) == "aa:bb:cc:00:01:00"


@pytest.mark.parametrize("raw", ["", "aabb.cc00", "zz:bb:cc:00:01:00", "aabbcc0001000", None, 5])
def test_not_a_mac_is_none(raw: object) -> None:
    assert mac_digits(raw) is None
    assert colon_mac(raw) is None


@pytest.mark.parametrize(
    "address",
    [
        "192.168.100.100",
        "192.168.180.200",
        "100.100.100.100",
        "1111:2222:3333::",
        "abcd:ef01::2345",
        "::ffff:10.20.30.40",
        "aa:bb-cc:dd-ee:ff",  # mixed separators are no notation of a MAC
        "aabb.ccdd:eeff",
    ],
)
def test_an_address_or_odd_spelling_is_not_a_mac(address: str) -> None:
    # Twelve hex digits behind arbitrary separators are not enough: 192.168.100.100 has twelve.
    assert mac_digits(address) is None
    assert colon_mac(address) is None


def test_partial_input_still_loses_its_separators() -> None:
    assert mac_chars("AA:BB.cc-") == "aabbcc"
