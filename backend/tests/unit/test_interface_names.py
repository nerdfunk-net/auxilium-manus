"""Interface-name canonicalisation (doc/AI_TOOL_CHAIN.md §24.14)."""

from __future__ import annotations

import pytest

from services.network.interface_names import (
    abbreviation_clash,
    abbreviation_matches,
    canonical_interface_name,
    same_interface,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Gig 1/0/1", "GigabitEthernet1/0/1"),
        ("Gi1/0/1", "GigabitEthernet1/0/1"),
        ("gigabitethernet1/0/1", "GigabitEthernet1/0/1"),
        ("GigabitEthernet1/0/1", "GigabitEthernet1/0/1"),
        ("Fas 0/1", "FastEthernet0/1"),
        ("Fa0/1", "FastEthernet0/1"),
        ("Ten 1/1/1", "TenGigabitEthernet1/1/1"),
        ("Te1/1/1", "TenGigabitEthernet1/1/1"),
        ("Twe1/0/1", "TwentyFiveGigE1/0/1"),
        ("Fo1/1/1", "FortyGigabitEthernet1/1/1"),
        ("Hu1/0/1", "HundredGigE1/0/1"),
        ("Eth1/1", "Ethernet1/1"),
        ("Ethernet1/1", "Ethernet1/1"),
        ("Po1", "Port-channel1"),
        ("port-channel 10", "Port-channel10"),
        ("Lo0", "Loopback0"),
        ("Vl100", "Vlan100"),
        ("Gi0/0/0/1", "GigabitEthernet0/0/0/1"),
        ("  Gi1/0/1.100 ", "GigabitEthernet1/0/1.100"),
        ("mgmt0", "mgmt0"),
        ("ge-0/0/1", "ge-0/0/1"),
    ],
)
def test_canonical_interface_name(raw: str, expected: str) -> None:
    assert canonical_interface_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "Management"])
def test_unknown_or_empty_names_are_kept_trimmed(raw: str) -> None:
    assert canonical_interface_name(raw) == raw.strip()


def test_same_interface_compares_canonical_forms() -> None:
    assert same_interface("Gig 1/0/1", "GigabitEthernet1/0/1")
    assert same_interface("Eth1/1", "ethernet1/1")
    assert not same_interface("Gi1/0/1", "Gi1/0/2")
    assert not same_interface("", "")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Po51", ("Po51", "Port-channel51")),
        ("port-channel 51", ("port-channel 51", "Port-channel51", "Po51")),
        ("Port-channel51", ("Port-channel51", "Po51")),
        ("Gi1/0/1", ("Gi1/0/1", "GigabitEthernet1/0/1")),
        ("mgmt0", ("mgmt0",)),
    ],
)
def test_interface_name_variants_cover_the_spellings_of_one_port(
    raw: str, expected: tuple[str, ...]
) -> None:
    from services.network.interface_names import interface_name_variants

    assert interface_name_variants(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Et1/5", ("Et1/5", "Ethernet1/5", "Eth1/5")),
        ("Eth1/5", ("Eth1/5", "Ethernet1/5", "Et1/5")),
        ("GigabitEthernet1/0/1 extra", ("GigabitEthernet1/0/1 extra",)),
        ("", ()),
    ],
)
def test_variants_cover_ios_et_and_ignore_text_that_is_not_a_name(
    raw: str, expected: tuple[str, ...]
) -> None:
    from services.network.interface_names import interface_name_variants

    assert interface_name_variants(raw) == expected


@pytest.mark.parametrize(
    ("raw", "complete"),
    [("Po51", True), ("Gi1/0/1", True), ("Gi1/0/", False), ("Gi", False), ("mgmt0", False)],
)
def test_is_complete_interface_name(raw: str, complete: bool) -> None:
    from services.network.interface_names import is_complete_interface_name

    assert is_complete_interface_name(raw) is complete


# -- a typed name against the names of one device (WP-8, D8-c, AT6-03) -----------------------


@pytest.mark.parametrize(
    ("name", "wanted", "expected"),
    [
        # the full name, in any case
        ("GigabitEthernet0/1", "GigabitEthernet0/1", True),
        ("GigabitEthernet0/1", "gigabitethernet0/1", True),
        # the abbreviations the table knows, with and without a space (CDP summary prints "Gig 0/1")
        ("GigabitEthernet0/1", "Gi0/1", True),
        ("GigabitEthernet0/1", "Gig 0/1", True),
        ("TenGigabitEthernet1/0/1", "Te1/0/1", True),
        ("TenGigabitEthernet1/0/1", "TenGigE1/0/1", True),
        ("Port-channel1", "Po1", True),
        ("Port-channel1", "Portchannel1", True),
        ("Ethernet0/0", "Eth0/0", True),
        ("Vlan10", "Vl10", True),
        # numbers are equal, subinterfaces are included only for a name without one
        ("GigabitEthernet0/10", "Gi0/1", False),
        ("GigabitEthernet0/1.100", "Gi0/1", True),
        ("GigabitEthernet0/1.100", "Gi0/1.100", True),
        ("GigabitEthernet0/1.200", "Gi0/1.100", False),
        ("GigabitEthernet0/1", "Gi0/1.100", False),
        ("GigabitEthernet0/1", "Gi0/2", False),
        # a different type is never the same port
        ("FastEthernet0/1", "Gi0/1", False),
        # not an abbreviation: one letter, no number, nothing
        ("GigabitEthernet0/1", "G0/1", False),
        ("GigabitEthernet0/1", "Gi", False),
        ("GigabitEthernet0/1", "", False),
        # a prefix the table does not know still works (today's spellings)
        ("GigabitEthernet0/1", "Giga0/1", True),
        ("Serial0/1", "Se0/1", True),
        ("mgmt0", "mgmt0", True),
    ],
)
def test_a_typed_name_matches_in_full_or_as_an_abbreviation(
    name: str, wanted: str, expected: bool
) -> None:
    assert abbreviation_matches(name, wanted) is expected


def test_a_prefix_the_table_does_not_know_can_fit_two_types() -> None:
    names = ["Serial0/1", "Service-Engine0/1"]
    assert abbreviation_clash(names, "Se0/1") == tuple(names)


def test_the_table_names_the_type_so_po1_is_not_a_clash() -> None:
    # The prefix rule used to refuse this when "Port1" also exists; Po is Port-channel.
    names = ["Port-channel1", "Port1"]
    assert abbreviation_clash(names, "Po1") == ()
    assert [n for n in names if abbreviation_matches(n, "Po1")] == ["Port-channel1"]


def test_a_name_some_interface_has_exactly_is_never_a_clash() -> None:
    assert abbreviation_clash(["Se0/1", "Serial0/1"], "Se0/1") == ()


def test_a_full_name_or_a_single_type_is_not_a_clash() -> None:
    assert abbreviation_clash(["Port-channel1", "Port1"], "Port-channel1") == ()
    assert abbreviation_clash(["GigabitEthernet0/1", "GigabitEthernet0/1.5"], "Gi0/1") == ()
    assert abbreviation_clash(["Serial0/1"], "Se0/1") == ()
