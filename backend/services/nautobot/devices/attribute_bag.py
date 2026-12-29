"""Shared Nautobot device attribute-bag query and builder.

Single source of truth for the ``nautobot`` attribute bag exposed to Jinja
templates. Both the ``get-nautobot-attributes`` workflow step and the template
editor preview endpoint use this module so a template author sees identical
``nautobot.*`` fields in both places.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nautobot_read.queries.contacts import fetch_contact_associations

from services.nautobot.graphql_client import NautobotServiceClient
from services.nautobot.version import detect_nautobot_version

if TYPE_CHECKING:
    from services.nautobot.client import NautobotService
    from services.nautobot.credentials import NautobotCredentials

# Attribute group config key -> GraphQL boolean variable used by @include.
ATTR_TO_VAR: dict[str, str] = {
    "interfaces": "get_interfaces",
    "custom_fields": "get_custom_fields",
    "tags": "get_tags",
    "config_context": "get_config_context",
    "secret_groups": "get_secret_groups",
    "console_ports": "get_console_port",
    "power_ports": "get_power_port",
    "cables": "get_cables",
}

# Not part of the device query: contact associations are a separate REST read (``with_contacts``).
CONTACTS_GROUP = "contacts"

# Valid attribute group keys (order matches the frontend selector).
ATTRIBUTE_GROUP_KEYS: tuple[str, ...] = (
    "interfaces",
    "custom_fields",
    "tags",
    "config_context",
    "secret_groups",
    "console_ports",
    "power_ports",
    "cables",
    CONTACTS_GROUP,
)

_DEVICE_FIELDS = """
    id
    name
    hostname: name
    asset_tag
    serial
    position
    face
    config_context @include(if: $get_config_context)
    local_config_context_data @include(if: $get_config_context)
    _custom_field_data @include(if: $get_custom_fields)
    primary_ip4 @include(if: $get_primary_ipv4) {
      id
      address
      description
      ip_version
      host
      mask_length
      dns_name
      status {
        id
        name
      }
      parent {
        id
        prefix
      }
    }
    role {
      id
      name
    }
    tenant {
      id
      name
    }
    device_type {
      id
      model
      manufacturer {
        id
        name
      }
      _custom_field_data @include(if: $get_custom_fields)
    }
    platform {
      id
      name
      network_driver
      manufacturer {
        id
        name
      }
    }
    location {
      id
      name
      description
      parent {
        id
        name
      }
    }
    status {
      id
      name
    }
    interfaces @include(if: $get_interfaces) {
      id
      name
      type
      enabled
      mtu
      mac_address
      description
      status {
        id
        name
      }
      ip_addresses {
        id
        address
        ip_version
        status {
          id
          name
        }
        parent {
          id
          prefix
          locations {
            id
            name
          }
          namespace {
            id
            name
          }
        }
      }
      tagged_vlans {
        id
        name
        description
        vid
        locations {
          id
          name
        }
        vlan_group {
          id
          name
        }
        status {
          id
          name
        }
      }
      untagged_vlan {
        id
        name
        description
        vid
        locations {
          id
          name
        }
        vlan_group {
          id
          name
        }
        status {
          id
          name
        }
      }
      interface_redundancy_groups {
        id
        name
        description
        protocol
        protocol_group_id
        virtual_ip {
          id
          address
          parent {
            namespace {
              name
            }
          }
        }
      }
      interface_redundancy_group_associations {
        priority
        interface_redundancy_group {
          id
        }
      }
    }
    console_ports @include(if: $get_console_port) {
      id
      name
      type
      description
    }
    console_server_ports @include(if: $get_console_port) {
      id
      name
      type
      description
    }
    power_ports @include(if: $get_power_port) {
      id
      name
      type
      description
    }
    power_outlets @include(if: $get_power_port) {
      id
      name
      type
      description
    }
    secrets_group @include(if: $get_secret_groups) {
      id
      name
    }
    tags @include(if: $get_tags) {
      id
      name
      color
    }
"""

_QUERY_VARIABLES = """
  $get_primary_ipv4: Boolean = false,
  $get_interfaces: Boolean = false,
  $get_config_context: Boolean = false,
  $get_custom_fields: Boolean = false,
  $get_tags: Boolean = false,
  $get_secret_groups: Boolean = false,
  $get_console_port: Boolean = false,
  $get_power_port: Boolean = false
"""

# Cable selections, one per Nautobot layout. They are NOT part of the static query:
# GraphQL validates the whole document before ``@include`` is evaluated, so a field the
# server does not know (``CableType.interfaces`` on 3.1) would fail every query, even
# with ``get_cables=false``. The matching fragment is appended only when the ``cables``
# group is requested. GraphQL merges the same-named ``interfaces`` selections, so with
# both groups selected ``interfaces[]`` carries the union.
#
# Nautobot < 3.2: verified against 3.1.1 (cable type, tags and status included).
_CABLES_FRAGMENT_LEGACY = """
    interfaces @include(if: $get_cables) {
      id
      name
      cable {
        id
        type
        label
        tags {
          id
          name
        }
        status {
          id
          name
        }
      }
      connected_endpoint {
        __typename
        ... on InterfaceType {
          id
          name
          device {
            id
            name
          }
        }
      }
    }
"""

# Nautobot >= 3.2 (multi-connector cables): from the maintainer's query, not yet run
# against a 3.2 server.
_CABLES_FRAGMENT_V32 = """
    interfaces @include(if: $get_cables) {
      id
      name
      cable {
        id
        type
        label
        tags {
          id
          name
        }
        status {
          id
          name
        }
        interfaces {
          id
          name
          device {
            id
            name
          }
        }
      }
    }
"""

CABLES_LAYOUT_LEGACY = "legacy"
CABLES_LAYOUT_V32 = "v32"
_CABLES_FRAGMENTS: dict[str, str] = {
    CABLES_LAYOUT_LEGACY: _CABLES_FRAGMENT_LEGACY,
    CABLES_LAYOUT_V32: _CABLES_FRAGMENT_V32,
}


def build_device_attributes_query(cables_layout: str | None = None) -> str:
    """Build the device query; ``cables_layout`` adds that layout's cable selection.

    ``None`` (the default) yields a query that works on every Nautobot version.
    """
    fragment = ""
    variables = _QUERY_VARIABLES
    if cables_layout is not None:
        fragment = _CABLES_FRAGMENTS[cables_layout]
        variables = _QUERY_VARIABLES.rstrip("\n") + ",\n  $get_cables: Boolean = false\n"
    return (
        "query DeviceDetails(\n  $deviceId: ID!,\n"
        + variables
        + ") {\n  device(id: $deviceId) {"
        + _DEVICE_FIELDS
        + fragment
        + "  }\n}"
    )


# Version-independent query (no cables); used where cables are never requested.
DEVICE_ATTRIBUTES_QUERY = build_device_attributes_query()


def cables_layout_for_version(version: tuple[int, int] | None) -> str:
    """3.2+ uses the multi-connector cable layout; older or unknown, the legacy one."""
    if version is not None and version >= (3, 2):
        return CABLES_LAYOUT_V32
    return CABLES_LAYOUT_LEGACY


async def cables_layout_for_groups(
    service: NautobotService,
    credentials: NautobotCredentials,
    groups: list[str],
) -> str | None:
    """The cable layout to query, or ``None`` when ``cables`` is not requested.

    Reads the server version only when ``cables`` is requested.
    """
    if "cables" not in groups:
        return None
    return cables_layout_for_version(await detect_nautobot_version(service, credentials))


async def device_query_for_groups(
    service: NautobotService,
    credentials: NautobotCredentials,
    groups: list[str],
) -> str:
    """The device query for ``groups``; reads the server version only for ``cables``."""
    return build_device_attributes_query(
        await cables_layout_for_groups(service, credentials, groups)
    )


def normalize_attribute_groups(list_of_attributes: list[str] | None) -> list[str]:
    """Keep only recognised attribute group keys, preserving order."""
    if not list_of_attributes:
        return []
    return [key for key in list_of_attributes if key in ATTR_TO_VAR]


def build_attribute_variables(list_of_attributes: list[str] | None) -> dict[str, Any]:
    """Build GraphQL @include toggles; the primary IPv4 is always requested."""
    variables: dict[str, Any] = {"get_primary_ipv4": True}
    for attr_key in normalize_attribute_groups(list_of_attributes):
        variables[ATTR_TO_VAR[attr_key]] = True
    return variables


def _rename_custom_fields(data: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``data`` with ``_custom_field_data`` named ``custom_fields``."""
    renamed = dict(data)
    custom_fields = renamed.pop("_custom_field_data", None)
    if custom_fields is not None:
        renamed["custom_fields"] = custom_fields
    return renamed


def attributes_from_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """Turn a raw GraphQL device object into the ``nautobot`` bag.

    Renames ``_custom_field_data`` to ``custom_fields`` (of the device and of its
    device type); everything else is passed through verbatim so the bag matches the
    GraphQL response shape.
    """
    attributes = _rename_custom_fields(detail)
    device_type = attributes.get("device_type")
    if isinstance(device_type, dict):
        attributes["device_type"] = _rename_custom_fields(device_type)
    if isinstance(attributes.get("interfaces"), list):
        attributes["interfaces"] = [
            _with_association_priorities(item) for item in attributes["interfaces"]
        ]
    return attributes


def _with_association_priorities(interface: Any) -> Any:
    """Move each association's priority onto the matching redundancy group.

    The priority belongs to the interface's association with the group, not to the group, so
    Nautobot returns it next to the groups. The bag carries it on the group (where the write
    steps read it) and drops the association list. The secrets group of a redundancy group is
    deliberately not fetched: nothing reads it, and its name would end up in the run data.
    """
    if (
        not isinstance(interface, dict)
        or "interface_redundancy_group_associations" not in interface
    ):
        return interface
    priorities: dict[str, Any] = {}
    for association in interface["interface_redundancy_group_associations"] or []:
        group = (
            association.get("interface_redundancy_group") if isinstance(association, dict) else None
        )
        if isinstance(group, dict) and group.get("id") is not None:
            priorities[str(group["id"])] = association.get("priority")
    cleaned = {k: v for k, v in interface.items() if k != "interface_redundancy_group_associations"}
    groups = cleaned.get("interface_redundancy_groups")
    if isinstance(groups, list):
        cleaned["interface_redundancy_groups"] = [
            {**group, "priority": priorities[str(group["id"])]}
            if isinstance(group, dict) and str(group.get("id")) in priorities
            else group
            for group in groups
        ]
    return cleaned


async def with_contacts(
    bag: dict[str, Any],
    service: NautobotService,
    credentials: NautobotCredentials,
    device_id: str,
) -> dict[str, Any]:
    """A copy of ``bag`` with the device's contacts and teams as ``contacts``."""
    reader = NautobotServiceClient(service, credentials)
    return {**bag, CONTACTS_GROUP: await fetch_contact_associations(reader, device_id)}
