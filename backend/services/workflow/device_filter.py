"""Questions about the stored device filter of an inventory step.

Shared by the ``get-nautobot-devices`` executor and the pre-run validator
(``workflow_validation_service``), so both agree on what "no selection" means. The executor
lives in ``workflow_steps`` and services must not import it, hence this module.
"""

from __future__ import annotations

from typing import Any

# The step's own default when ``inventory_type`` is not set (``get_config()["inventory_type"]``).
DEFAULT_INVENTORY_TYPE = "filter"


def filter_has_condition(tree: dict[str, Any] | None) -> bool:
    """True when the filter tree holds at least one condition, at any depth.

    An empty tree, or one that only holds empty groups, evaluates to every device in Nautobot.
    """
    if not isinstance(tree, dict):
        return False
    return any(
        filter_has_condition(item) if "items" in item else True
        for item in tree.get("items") or []
        if isinstance(item, dict)
    )


def selects_every_device(config: dict[str, Any]) -> bool:
    """True when a ``get-nautobot-devices`` config names no inventory and no filter condition.

    Mirrors the executor's branches: a run parameter or a saved ``inventory_id`` names an
    inventory; a ``static`` list selects exactly its ids (nothing when empty); only the ad-hoc
    filter branch can expand an empty filter to the whole Nautobot inventory.
    """
    if str(config.get("inventory_source") or "").strip() == "run_param":
        return False
    if config.get("inventory_id") not in (None, "", 0):
        return False
    if (config.get("inventory_type") or DEFAULT_INVENTORY_TYPE) == "static":
        return False
    return not filter_has_condition(config.get("device_filter"))
