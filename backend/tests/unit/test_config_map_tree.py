"""Config Map tree: nothing is lost, nothing secret survives (doc/CONFIG_MAP.md)."""

from __future__ import annotations

import pytest

from models.config_map import ConfigMapNode
from services.config_map.tree import (
    CERTIFICATE_LABEL,
    SECRET_LABEL,
    group_nodes,
    group_of,
    hostname_of,
    parse_tree,
    redact_config,
)

IOS = """\
version 15.2
hostname LAB
!
enable secret 9 Zq9SecretVal
banner motd ^C
Authorized {# only
!
^C
crypto pki certificate chain TP
 certificate self-signed 01
  30820229 30820192 A0030201
  02020101 300D0609
  \tquit
interface Ethernet0/1
 description uplink
 ip address 192.168.179.240 255.255.255.0
!
router bgp 65000
 bgp router-id 1.1.1.1
 !
 address-family ipv4
  network 192.168.178.0
 exit-address-family
ip route 0.0.0.0 0.0.0.0 192.168.255.1
ip access-list extended IN
 110 permit tcp any any eq www
no ip http server
snmp-server community Zq9SecretVal RO
end
"""

NXOS = """\
hostname NX
feature bgp
vlan 10
  name users
interface Ethernet1/1
  switchport access vlan 10
router bgp 65000
  neighbor 10.0.0.2
    password 3 Zq9SecretVal
"""

XR = """\
hostname XR
username admin
 secret 10 Zq9SecretVal
!
router bgp 65000
 neighbor 10.0.0.2
  password encrypted Zq9SecretVal
 !
!
route-policy PASS
  pass
end-policy
"""

EOS = """\
hostname EOS
enable password sha512 Zq9SecretVal
banner motd
hello
EOF
interface Ethernet1
   no switchport
"""

SAMPLES = (IOS, NXOS, XR, EOS)


def _texts(nodes: list[ConfigMapNode]) -> list[str]:
    found: list[str] = []
    for node in nodes:
        found.extend(node.text.split("\n"))
        found.extend(_texts(node.children))
    return found


def _significant(text: str) -> list[str]:
    return [line.rstrip() for line in text.splitlines() if line.strip() not in ("", "!")]


@pytest.mark.parametrize("config", [NXOS, XR, EOS])
def test_every_line_is_in_the_tree(config: str) -> None:
    assert sorted(_texts(parse_tree(config))) == sorted(_significant(config))


def test_banner_lines_are_kept_including_separators() -> None:
    banner = next(n for n in parse_tree(IOS) if n.text.startswith("banner"))

    assert banner.text == "banner motd ^C\nAuthorized {# only\n!\n^C"
    assert banner.children == []


def test_an_unclosed_banner_does_not_swallow_the_config() -> None:
    nodes = parse_tree("banner motd ^C\nhello\nhostname LAB\ninterface Gi0/1\n shutdown\n")

    assert [n.text for n in nodes] == ["banner motd ^C", "hello", "hostname LAB", "interface Gi0/1"]
    assert [c.text for c in nodes[-1].children] == [" shutdown"]


def test_certificate_hex_lines_become_one_placeholder() -> None:
    texts = _texts(parse_tree(IOS))

    assert [t.strip() for t in texts].count(CERTIFICATE_LABEL) == 1
    assert not any("30820229" in t for t in texts)
    assert any(t.strip() == "quit" for t in texts)


def test_nesting_follows_indentation() -> None:
    bgp = next(n for n in parse_tree(IOS) if n.text == "router bgp 65000")

    assert [c.text for c in bgp.children] == [
        " bgp router-id 1.1.1.1",
        " address-family ipv4",
        " exit-address-family",
    ]
    assert [c.text for c in bgp.children[1].children] == ["  network 192.168.178.0"]


@pytest.mark.parametrize("config", SAMPLES)
def test_no_secret_survives(config: str) -> None:
    out = redact_config(config, max_chars=1_000_000)

    assert "Zq9SecretVal" not in out
    assert SECRET_LABEL in out


def test_a_banner_cannot_shield_later_secrets() -> None:
    out = redact_config("banner motd ^C {# ^C\nenable secret 9 Zq9SecretVal\n#}", max_chars=999)

    assert "Zq9SecretVal" not in out
    assert "{#" in out and "#}" in out


@pytest.mark.parametrize(
    ("line", "group"),
    [
        ("interface Loopback0", "Interfaces"),
        ("router ospf 100", "Routing"),
        ("ip route 0.0.0.0 0.0.0.0 10.0.0.1", "Routing"),
        ("ip access-list extended IN", "ACLs"),
        ("route-map X permit 10", "Route policy"),
        ("policy-map P", "QoS"),
        ("vlan 10", "VLANs"),
        ("no ip http server", "Management"),
        ("line vty 0 4", "Management"),
        ("something new", "Other"),
    ],
)
def test_grouping(line: str, group: str) -> None:
    assert group_of(line) == group


def test_static_routes_are_collected_under_one_heading() -> None:
    config = (
        "router ospf 1\nip route 0.0.0.0 0.0.0.0 10.0.0.1\nip routing\n"
        "router bgp 1\nipv6 route ::/0 2001:db8::1\n"
    )

    routing = group_nodes(parse_tree(config))[0]

    assert [n.text for n in routing.children] == [
        "router ospf 1",
        "Static routes",
        "ip routing",
        "router bgp 1",
    ]
    heading = routing.children[1]
    assert heading.heading
    assert [n.text for n in heading.children] == [
        "ip route 0.0.0.0 0.0.0.0 10.0.0.1",
        "ipv6 route ::/0 2001:db8::1",
    ]


def test_aaa_lines_are_collected_and_keep_their_children() -> None:
    config = (
        "hostname A\naaa new-model\naaa group server tacacs+ T\n server name X\n"
        "ntp server 1.1.1.1\naaa authentication login default local\n"
    )

    management = group_nodes(parse_tree(config))[0]

    assert [n.text for n in management.children] == ["hostname A", "AAA", "ntp server 1.1.1.1"]
    members = management.children[1].children
    assert [n.text for n in members] == [
        "aaa new-model",
        "aaa group server tacacs+ T",
        "aaa authentication login default local",
    ]
    assert [c.text for c in members[1].children] == [" server name X"]


def test_snmp_and_line_have_their_own_headings() -> None:
    config = (
        "snmp-server location lab\nline con 0\n logging synchronous\n"
        "no snmp-server enable traps\nline vty 0 4\n"
    )

    management = group_nodes(parse_tree(config))[0]

    assert [n.text for n in management.children] == ["SNMP", "Line"]
    snmp, line = management.children
    assert [n.text for n in snmp.children] == [
        "snmp-server location lab",
        "no snmp-server enable traps",
    ]
    assert [n.text for n in line.children] == ["line con 0", "line vty 0 4"]
    assert [c.text for c in line.children[0].children] == [" logging synchronous"]


def test_service_lines_have_their_own_heading() -> None:
    config = "service timestamps log\nhostname A\nno service pad\n"

    management = group_nodes(parse_tree(config))[0]

    assert [n.text for n in management.children] == ["Service", "hostname A"]
    assert [n.text for n in management.children[0].children] == [
        "service timestamps log",
        "no service pad",
    ]


def test_groups_hold_every_top_level_node_in_display_order() -> None:
    nodes = parse_tree(IOS)
    groups = group_nodes(nodes)

    assert sum(len(g.children) for g in groups) == len(nodes)
    assert [g.name for g in groups] == ["Interfaces", "Routing", "ACLs", "Management", "Other"]
    assert hostname_of(nodes) == "LAB"
