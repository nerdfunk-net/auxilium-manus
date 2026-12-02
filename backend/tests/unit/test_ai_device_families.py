"""The platform-family and VRF vocabulary of the device-command catalogues (WP-8, AT7-05).

The neighbour catalogue, the learn catalogue and the probes each had their own copy of the default
VRF and of the VRF name check, and two of them borrowed the family table from the neighbour
catalogue. One module now owns them; the catalogues must agree.
"""

from __future__ import annotations

import pytest

from services.ai_assistant import device_families as fam
from services.ai_assistant import probes
from services.ai_assistant.learn import catalogue as learn
from services.ai_assistant.neighbors import catalogue as neighbors


@pytest.mark.parametrize(
    ("driver", "family"),
    [
        ("cisco_ios", "ios"),
        ("cisco_xe", "ios"),
        ("cisco_nxos", "nxos"),
        ("cisco_xr", "xr"),
        ("arista_eos", "eos"),
        ("juniper_junos", "junos"),
        ("hp_comware", None),
        (None, None),
    ],
)
def test_the_family_of_a_netmiko_type(driver: str | None, family: str | None) -> None:
    assert fam.family_of(driver) == family


def test_the_families_are_the_ones_the_catalogues_cover() -> None:
    assert fam.FAMILIES == ("ios", "nxos", "xr", "eos", "junos")
    assert set(fam.FAMILIES) >= {fam.family_of(d) for d in ("cisco_ios", "juniper_junos")}


@pytest.mark.parametrize("vrf", ["default", "BLUE", "a.b_c-1", "a" * 32])
def test_a_vrf_name_is_accepted(vrf: str) -> None:
    assert fam.is_vrf_name(vrf)
    assert fam.check_vrf(vrf, ValueError) == vrf


@pytest.mark.parametrize("vrf", ["", "a b", "x;reload", "a" * 33, "../x", "vrf|include"])
def test_a_bad_vrf_name_is_refused_with_the_one_sentence(vrf: str) -> None:
    assert not fam.is_vrf_name(vrf)
    with pytest.raises(KeyError) as caught:
        fam.check_vrf(vrf, KeyError)
    assert caught.value.args == (fam.VRF_RULE,)
    assert fam.VRF_RULE == ("A VRF name is 1 to 32 letters, digits, '.', '_' or '-', or 'default'.")


def test_the_catalogues_use_the_one_default_and_the_one_rule() -> None:
    assert neighbors.DEFAULT_VRF == learn.DEFAULT_VRF == probes.DEFAULT_VRF == fam.DEFAULT_VRF
    bad = "x;reload"
    with pytest.raises(neighbors.UnsupportedDiscoveryError) as first:
        neighbors.plan_discovery("ios", "l3", "routing_table", bad)
    with pytest.raises(learn.UnsupportedLearnError) as second:
        learn.plan_learn("ios", "bgp", bad)
    with pytest.raises(learn.UnsupportedLearnError) as third:
        learn.plan_bgp_neighbor("ios", "192.0.2.1", bad)
    assert str(first.value) == str(second.value) == str(third.value) == fam.VRF_RULE


def test_the_probes_share_the_family_table_and_the_name_check() -> None:
    assert probes.FAMILIES is fam.FAMILIES
    with pytest.raises(probes.CommandNotAllowedError, match="unsafe characters"):
        probes.plan_probes("ios", "ping", "192.0.2.1", "a b", 3, None)
