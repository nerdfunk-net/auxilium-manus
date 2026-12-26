"""The datasets ``prefixes`` and ``ip_addresses``: one row per object, with its custom fields
(GENERIC_QUERY.md §66.24). A prefix or address is unique only within a namespace, so every
answer carries the namespace."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from nautobot_read import networks

from models.reports import Filter, ReportQuery
from services.datasets.definition import ITEMS_SUFFIX, DatasetDef, FieldDef
from services.datasets.device_custom_fields import object_field_defs, object_values
from services.datasets.query import DatasetError

MAX_ROWS = 5000
NAUTOBOT_READ = "sources.nautobot:read"
NAMESPACE = "namespace"
_Definitions = Sequence[Mapping[str, Any]]

_COMMON = (
    FieldDef(
        NAMESPACE, "string", "IPAM namespace; the same value can exist in several.", "addresses"
    ),
    FieldDef("status", "string", "Status, for example Active.", "addresses"),
    FieldDef("role", "string", "Role.", "addresses"),
    FieldDef("type", "string", "Type.", "addresses"),
    FieldDef("tenant", "string", "Tenant.", "addresses"),
    FieldDef(
        "tags",
        "string",
        "All tags; filter with eq or in, which match one whole tag name.",
        "addresses",
        multi=True,
    ),
    FieldDef("description", "string", "Free text description.", "content"),
)
_PREFIX_FIELDS = (
    FieldDef("prefix", "string", "The network in CIDR notation.", "addresses", aliases=True),
    *_COMMON,
    FieldDef("vlan", "string", "VLAN id and name.", "addresses"),
    FieldDef(
        "locations",
        "string",
        "Locations of the prefix; filter with eq or in, which match one whole name. Child "
        "locations are not included.",
        "inventory",
        multi=True,
    ),
    FieldDef("parent", "string", "The prefix this one lies in.", "addresses"),
)
_IP_FIELDS = (
    FieldDef(
        "address",
        "string",
        "The address with its mask; eq and in also match it without the mask.",
        "addresses",
        aliases=True,
    ),
    FieldDef(
        "prefix",
        "string",
        "The smallest prefix that contains the address. eq / in / ne ask whether the address "
        "lies inside the named prefix, child prefixes included.",
        "addresses",
        network=True,
    ),
    FieldDef("dns_name", "string", "DNS name.", "addresses"),
    *_COMMON,
)

PREFIXES = DatasetDef(
    name="prefixes",
    label="IP prefixes",
    description=(
        "One row per prefix of the Nautobot IPAM, with every custom field of prefixes (for "
        "example when it was last scanned). Documented values, not live state."
    ),
    base_permissions=frozenset({NAUTOBOT_READ}),
    base_sharing=frozenset({"addresses"}),
    max_rows=MAX_ROWS,
    fields=_PREFIX_FIELDS,
)
IP_ADDRESSES = DatasetDef(
    name="ip_addresses",
    label="IP addresses",
    description=(
        "One row per IP address of the Nautobot IPAM, with every custom field of IP addresses. "
        "Documented values, not live state."
    ),
    base_permissions=frozenset({NAUTOBOT_READ}),
    base_sharing=frozenset({"addresses"}),
    max_rows=MAX_ROWS,
    fields=_IP_FIELDS,
)
IPAM_DATASETS = {d.name: d for d in (PREFIXES, IP_ADDRESSES)}
CONTENT_TYPES = {PREFIXES.name: "ipam.prefix", IP_ADDRESSES.name: "ipam.ipaddress"}
# The column that names the object; it and the namespace are part of every answer.
KEY_FIELDS = {PREFIXES.name: "prefix", IP_ADDRESSES.name: "address"}
# Filters Nautobot applies itself, so that a narrow question does not load everything.
_NARROWING: dict[str, dict[str, Callable[[str], str]]] = {
    PREFIXES.name: {"prefix": networks.prefix, NAMESPACE: str},
    IP_ADDRESSES.name: {"address": networks.address, "prefix": networks.prefix, NAMESPACE: str},
}


def ipam_dataset(name: str, definitions: _Definitions) -> DatasetDef:
    base = IPAM_DATASETS[name]
    custom = object_field_defs(definitions, "the object")
    return DatasetDef(
        name=base.name,
        label=base.label,
        description=base.description,
        base_permissions=base.base_permissions,
        base_sharing=base.base_sharing,
        max_rows=base.max_rows,
        fields=(*base.fields, *custom),
    )


def prepare(name: str, query: ReportQuery) -> tuple[ReportQuery, dict[str, list[str]]]:
    """The query with its network values checked and normalised and with the key and namespace
    columns added, and the filters Nautobot can apply."""
    checks = _NARROWING[name]
    narrow: dict[str, list[str]] = {}
    filters = []
    for condition in query.filters:
        check = checks.get(condition.field)
        if check is not None and condition.op in ("eq", "ne", "in"):
            condition = _checked(condition, check)
            if condition.op != "ne" and condition.field not in narrow:
                value = condition.value
                narrow[condition.field] = value if condition.op == "in" else [value]
        filters.append(condition)
    select = query.select
    if select:
        keys = [k for k in (KEY_FIELDS[name], NAMESPACE) if k not in select]
        select = [*select, *keys]
    return query.model_copy(update={"filters": filters, "select": select}), narrow


def _checked(condition: Filter, check: Callable[[str], str]) -> Filter:
    values = condition.value if condition.op == "in" else [condition.value]
    if not all(isinstance(value, str) for value in values):
        raise DatasetError(f"{condition.field} takes text values")
    try:
        found = [check(value) for value in values]
    except networks.InvalidInputError as exc:
        raise DatasetError(str(exc)) from exc
    return condition.model_copy(update={"value": found if condition.op == "in" else found[0]})


def build_prefix_rows(
    found: Sequence[Mapping[str, Any]], definitions: _Definitions
) -> list[dict[str, Any]]:
    rows = []
    for item in sorted(found, key=_prefix_order):
        vlan = item.get("vlan")
        row = _common(item, _named(item.get(NAMESPACE))) | {
            "prefix": item.get("prefix"),
            "vlan": f"{vlan['vid']} {vlan['name']}" if vlan else None,
            "parent": (item.get("parent") or {}).get("prefix"),
        }
        row |= _listed("locations", item.get("locations"))
        row[f"prefix{ITEMS_SUFFIX}"] = [row["prefix"]]
        rows.append(row | object_values(item, definitions))
    return rows


def build_ip_rows(
    found: Sequence[Mapping[str, Any]], definitions: _Definitions
) -> list[dict[str, Any]]:
    rows = []
    for item in sorted(found, key=_address_order):
        parent = item.get("parent") or {}
        address = str(item.get("address"))
        row = _common(item, _named(parent.get(NAMESPACE))) | {
            "address": address,
            "prefix": parent.get("prefix"),
            "dns_name": item.get("dns_name") or None,
        }
        row[f"address{ITEMS_SUFFIX}"] = [address, address.partition("/")[0]]
        row[f"prefix{ITEMS_SUFFIX}"] = [address.partition("/")[0]]
        rows.append(row | object_values(item, definitions))
    return rows


def _common(item: Mapping[str, Any], namespace: str | None) -> dict[str, Any]:
    return {
        NAMESPACE: namespace,
        "status": _named(item.get("status")),
        "role": _named(item.get("role")),
        "type": item.get("type") or None,
        "tenant": _named(item.get("tenant")),
        "description": item.get("description") or None,
    } | _listed("tags", item.get("tags"))


def _listed(name: str, entries: Any) -> dict[str, Any]:
    names = sorted(entry["name"] for entry in entries or [])
    return {name: ", ".join(names) or None, f"{name}{ITEMS_SUFFIX}": names}


def _named(value: Any) -> str | None:
    return (value or {}).get("name")


def _prefix_order(item: Mapping[str, Any]) -> tuple[int, int, int, str]:
    network = ipaddress.ip_network(str(item.get("prefix")), strict=False)
    space = str(_named(item.get(NAMESPACE)))
    return network.version, int(network.network_address), network.prefixlen, space


def _address_order(item: Mapping[str, Any]) -> tuple[int, int]:
    host = ipaddress.ip_interface(str(item.get("address"))).ip
    return host.version, int(host)
