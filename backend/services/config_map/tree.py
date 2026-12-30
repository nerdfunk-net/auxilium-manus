"""A device config as a grouped indentation tree (pure functions, doc/CONFIG_MAP.md).

Every line ends up in the tree; only blank lines and ``!`` separators are left out. The input is
redacted here, before anything else looks at it.
"""

from __future__ import annotations

import re

from models.config_map import ConfigMapGroup, ConfigMapNode
from services.ai_assistant.config_sections import TOPICS, banner_end, matches_prefix
from services.ai_assistant.redaction import Redactor

SECRET_LABEL = "(secret hidden)"
CERTIFICATE_LABEL = "(certificate data hidden)"
_TOKEN = re.compile(r"__SECRET_\d+__")
_HEX_LINE = re.compile(r"^[ \t]+[0-9A-Fa-f]{2,8}(?:[ \t]+[0-9A-Fa-f]{2,8})*[ \t]*$")
# The redactor leaves Jinja spans alone. A device config is not a template, and a banner holding
# "{#" would shield the lines after it, so braces are hidden from it while it works.
_HIDE_BRACES = str.maketrans("{}", "\ue010\ue011")
_SHOW_BRACES = str.maketrans("\ue010\ue011", "{}")

_ROUTE_POLICY = TOPICS["route_policy"]
# First match wins, so the order matters; the display order is DISPLAY_ORDER.
_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Interfaces", TOPICS["interfaces"]),
    ("Route policy", _ROUTE_POLICY),
    ("Routing", tuple(p for p in TOPICS["routing"] if p not in _ROUTE_POLICY)),
    ("ACLs", TOPICS["access_lists"]),
    ("QoS", ("class-map", "policy-map", "table-map", "mls qos", "qos", "priority-queue")),
    ("VLANs", ("vlan", "spanning-tree", "vtp")),
    (
        "Management",
        (
            *TOPICS["authentication"],
            *TOPICS["vty_lines"],
            "line",
            "snmp-server",
            "logging",
            "ntp",
            "clock",
            "service",
            "hostname",
            "banner",
            "ip domain",
            "ip domain-name",
            "ip name-server",
            "ip http",
            "ip tacacs",
            "ip radius",
            "ip scp",
            "archive",
            "crypto",
            "version",
            "boot",
            "privilege",
            "management",
            "feature",
        ),
    ),
)
# Top-level lines collected under their own heading: group -> (heading, prefixes).
_SUBSECTIONS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "Routing": (("Static routes", ("ip route", "ipv6 route")),),
    "Management": (
        ("AAA", ("aaa",)),
        ("SNMP", ("snmp-server",)),
        ("Line", ("line",)),
        ("Service", ("service",)),
    ),
}
DISPLAY_ORDER = (
    "Interfaces",
    "Routing",
    "ACLs",
    "Route policy",
    "QoS",
    "VLANs",
    "Management",
    "Other",
)


def redact_config(text: str, *, max_chars: int) -> str:
    redacted = Redactor(max_chars=max_chars).redact(text.translate(_HIDE_BRACES))
    return _TOKEN.sub(SECRET_LABEL, redacted).translate(_SHOW_BRACES)


def parse_tree(text: str) -> list[ConfigMapNode]:
    """Top-level nodes with their indented lines nested below them."""
    lines = text.lstrip("\ufeff").splitlines()
    roots: list[ConfigMapNode] = []
    stack: list[tuple[int, ConfigMapNode]] = []
    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()
        if not stripped or stripped == "!":
            if line == "!":
                stack = []
            index += 1
            continue
        indent = len(line) - len(line.lstrip())
        end = banner_end(lines, index) if indent == 0 else index
        if end > index:
            line = "\n".join(lines[index : end + 1])
        while stack and stack[-1][0] >= indent:
            stack.pop()
        siblings = stack[-1][1].children if stack else roots
        if _HEX_LINE.match(line) and _in_certificate(stack):
            if not siblings or siblings[-1].text.strip() != CERTIFICATE_LABEL:
                siblings.append(ConfigMapNode(text=" " * indent + CERTIFICATE_LABEL, children=[]))
        else:
            node = ConfigMapNode(text=line, children=[])
            siblings.append(node)
            stack.append((indent, node))
        index = end + 1
    return roots


def _in_certificate(stack: list[tuple[int, ConfigMapNode]]) -> bool:
    return any(node.text.strip().startswith(("certificate", "crypto pki")) for _, node in stack)


def _head(line: str) -> str:
    return " ".join(line.split()).removeprefix("no ")


def _starts_with(line: str, prefixes: tuple[str, ...]) -> bool:
    head = _head(line)
    return any(matches_prefix(head, prefix, False) for prefix in prefixes)


def group_of(line: str) -> str:
    return next((name for name, prefixes in _GROUPS if _starts_with(line, prefixes)), "Other")


def _with_subsections(group: str, nodes: list[ConfigMapNode]) -> list[ConfigMapNode]:
    """Collect matching lines under a heading, placed where the first of them stood."""
    for title, prefixes in _SUBSECTIONS.get(group, ()):
        members = [n for n in nodes if not n.heading and _starts_with(n.text, prefixes)]
        if not members:
            continue
        first = nodes.index(members[0])
        rest = [n for n in nodes if n not in members]
        heading = ConfigMapNode(text=title, children=members, heading=True)
        nodes = [*rest[:first], heading, *rest[first:]]
    return nodes


def group_nodes(nodes: list[ConfigMapNode]) -> list[ConfigMapGroup]:
    grouped: dict[str, list[ConfigMapNode]] = {name: [] for name in DISPLAY_ORDER}
    for node in nodes:
        grouped[group_of(node.text)].append(node)
    return [
        ConfigMapGroup(name=name, children=_with_subsections(name, found))
        for name, found in grouped.items()
        if found
    ]


def hostname_of(nodes: list[ConfigMapNode]) -> str | None:
    for node in nodes:
        words = node.text.split()
        if len(words) == 2 and words[0] == "hostname":
            return words[1]
    return None
