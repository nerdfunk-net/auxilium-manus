"""Secret-bearing device config lines the redactor must cover (IOS, IOS-XE, NX-OS, XR, EOS)."""

from __future__ import annotations

import pytest

from services.ai_assistant.redaction import Redactor

SECRET = "Zq9SecretVal"

LINES = (
    "enable secret 9 {s}",
    "enable secret level 5 9 {s}",
    "enable password sha512 {s}",
    "username a privilege 15 secret 9 {s}",
    " secret 10 {s}",
    "  password encrypted {s}",
    "tacacs server X\n key {s}",
    "radius server Y\n key 7 {s}",
    "snmp-server host 10.0.0.1 {s}",
    "snmp-server host 10.0.0.1 vrf MGMT traps {s}",
    "snmp-server user u g auth md5 0xaaaa1111 priv {s} localizedkey",
    "snmp-server user u g auth sha abcdefgh123 priv aes-128 {s} localizedkey",
    " vrrp 1 authentication text {s}",
    " standby 1 authentication {s}",
    " key-string password 7 {s}",
    " isis password {s}",
    " area-password {s}",
    " domain-password {s}",
    " pre-shared-key address 1.1.1.1 key {s}",
    " pre-shared-key address 1.1.1.0 255.255.255.0 key {s}",
    " ip nhrp authentication {s}",
    " server-private 1.1.1.1 key 7 {s}",
    " failover key {s}",
    " cluster-password {s}",
    "vtp password {s}",
    " key config-key password-encrypt {s}",
    " path ftp://user:{s}@10.0.0.1/cfg",
    "boot system tftp://u:{s}@1.1.1.1/x",
    "snmp-server community 7 {s} RO",
    "snmp-server community 0 {s} RO",
    "snmp-server host 10.0.0.1 version 2c 7 {s}",
    "snmp-server host 10.0.0.1 traps version 2c 0 {s}",
    "snmp-server host 10.0.0.1 7 {s}",
    "snmp-server user U G v3 auth md5 AuthPass123 priv des56 {s}",
    "snmp-server user U G v3 auth sha AuthPass123 priv des56 {s} access 10",
    "enable algorithm-type sha256 secret {s}",
    "enable algorithm-type scrypt secret 9 {s}",
    "parser view VIEW\n secret 5 {s}",
    "parser view VIEW secret 5 {s}",
    "cts credentials id SWITCH password {s}",
    "cts credentials id SWITCH password 7 {s}",
    " ospfv3 authentication ipsec spi 256 sha1 {s}",
    " ipv6 ospf authentication ipsec spi 500 md5 0 {s}",
    " area 0 authentication ipsec spi 256 sha1 {s}",
    " ospfv3 encryption ipsec spi 256 esp aes-cbc 128 {s} sha1 0123456789",
    " ipv6 ospf encryption ipsec spi 256 esp null sha1 {s}",
    "l2tp tunnel password 7 {s}",
    "ip msdp password peer 10.0.0.1 {s}",
    "ip msdp vrf A password peer 10.0.0.1 0 {s}",
)

KEPT = (
    "key chain EIGRP\n key 1\n  key-string 7 {s}",
    "snmp-server host 10.0.0.1 use-vrf management",
    "snmp-server host 10.0.0.1 version 2c {s}",
)


@pytest.mark.parametrize("line", LINES)
def test_secret_is_removed(line: str) -> None:
    out = Redactor().redact(line.format(s=SECRET))

    assert SECRET not in out


@pytest.mark.parametrize("line", KEPT)
def test_surrounding_words_survive(line: str) -> None:
    out = Redactor().redact(line.format(s=SECRET))

    assert SECRET not in out
    assert out.splitlines()[0] == line.format(s=SECRET).splitlines()[0].replace(
        SECRET, "__SECRET_1__"
    )
