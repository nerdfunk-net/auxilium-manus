from __future__ import annotations


def get_config() -> dict:
    return {
        "nautobot_source_id": "",
        # "fixed" → resolve the saved inventory selected in the builder (inventory_id)
        # live at run time; with no inventory_id, the ad-hoc device_filter /
        # device_ids below are used.
        # "run_param" → resolve the inventory id held in the run parameter named
        # by inventory_param (a workflow static_attribute of type "reference",
        # ref_kind "inventory"), scoped to the triggering user.
        "inventory_source": "fixed",
        "inventory_param": "",
        "inventory_id": None,
        "inventory_name": "",
        "inventory_type": "filter",
        "device_filter": {"logic": "AND", "negate": False, "id": "root", "items": []},
        "device_ids": [],
        # Optional subset of the resolved devices (sorted by name first). None/blank =
        # all devices; offset counts from 0.
        "limit": None,
        "offset": None,
        "fan_out": {
            "enabled": False,
            "mode": "per_device",
            "chunk_size": 1,
            "max_concurrency": 0,
        },
    }
