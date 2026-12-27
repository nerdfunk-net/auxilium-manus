"""Write the verdict of a comparison onto the devices of the run (attribute bag per device)."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from models.workflow_context import Capability, DeviceContext
from workflow_steps.common.batfish_node_names import batfish_node_name
from workflow_steps.common.batfish_results import batfish_node_device


def _short_index(nodes: Mapping[str, str]) -> dict[str, str]:
    """``{name without domain: node}``; a short name two nodes share matches neither."""
    index: dict[str, list[str]] = {}
    for full, node in nodes.items():
        index.setdefault(batfish_node_name(full, short_hostname=True), []).append(node)
    return {short: found[0] for short, found in index.items() if len(found) == 1}


def _node_of(
    device: DeviceContext, nodes: Mapping[str, str], short_nodes: Mapping[str, str]
) -> str | None:
    """The Batfish node of a device: its hostname or name, full first, then without domain on
    either side (only a name that has no domain may match a node that has one)."""
    values = [value for value in (device.hostname, device.name) if value]
    for short in (False, True):
        for value in values:
            if node := nodes.get(batfish_node_name(value, short_hostname=short)):
                return node
    for value in values:
        full = batfish_node_name(value, short_hostname=False)
        if full == batfish_node_name(value, short_hostname=True) and full in short_nodes:
            return short_nodes[full]
    return None


def _with_bag(device: DeviceContext, bag_name: str, bag: dict) -> DeviceContext:
    return device.model_copy(
        update={
            "attribute_bags": {**device.attribute_bags, bag_name: bag},
            "capabilities": {*device.capabilities, Capability.ATTRIBUTES},
        }
    )


def devices_with_verdict(
    devices: Mapping[str, DeviceContext],
    *,
    changes: Mapping[str, str],
    snapshot_nodes: Collection[str],
    bag_name: str,
    snapshot: str,
    reference: str,
) -> dict[str, DeviceContext]:
    """The run's devices, each with ``attribute_bags[bag_name]``, plus changed nodes among
    ``changes`` that no run device stands for (so ``diff`` always names something).

    ``changed`` is ``None`` for a device Batfish does not know: it was not compared.
    """
    nodes = {batfish_node_name(n, short_hostname=False): n for n in (*snapshot_nodes, *changes)}
    short_nodes = _short_index(nodes)
    common = {"snapshot": snapshot, "reference": reference}
    result: dict[str, DeviceContext] = {}
    matched: set[str] = set()
    for device_id, device in devices.items():
        node = _node_of(device, nodes, short_nodes)
        if node is None:
            bag = {"changed": None, "summary": "not in snapshot", **common}
        else:
            matched.add(node)
            summary = changes.get(node)
            bag = {"changed": summary is not None, "summary": summary or "no changes", **common}
        result[device_id] = _with_bag(device, bag_name, bag)
    for node, summary in changes.items():
        if node not in matched:
            bag = {"changed": True, "summary": summary, **common}
            added = batfish_node_device(node)
            if node in devices:  # never replace a run device that happens to use this id
                added = added.model_copy(update={"id": f"batfish-{node}"})
            result[added.id] = _with_bag(added, bag_name, bag)
    return result
