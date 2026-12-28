"""Findings for a compare step whose network comes from a run parameter (M1).

The executor fails such a step when the name, the source or the declared run input is missing;
reporting it here tells the author before a run or a schedule fire does.
"""

from __future__ import annotations

from typing import Any

from models.workflow_validation import ValidationFinding

_KIND = "batfish-compare-snapshots"
_SOURCES = ("", "fixed", "run_param")


def _error(node_id: str | None, code: str, message: str) -> list[ValidationFinding]:
    return [
        ValidationFinding(node_id=node_id, tier=1, severity="error", code=code, message=message)
    ]


def network_param_findings(
    node_id: str | None,
    kind: str,
    config: dict[str, Any],
    static_attributes: list[dict[str, Any]] | None,
) -> list[ValidationFinding]:
    """``static_attributes=None`` means the caller does not know the run inputs."""
    if kind != _KIND:
        return []
    source = str(config.get("network_source") or "").strip()
    if source not in _SOURCES:
        return _error(
            node_id, "network_source_invalid", "network_source must be fixed or run_param"
        )
    if source != "run_param":
        return []
    name = str(config.get("network_param") or "").strip()
    if not name:
        return _error(node_id, "network_param_missing", "Set the run parameter name of the network")
    if not str(config.get("batfish_source_id") or "").strip():
        return _error(
            node_id,
            "network_param_without_source",
            "A network from a run parameter needs a Batfish source",
        )
    if static_attributes is not None and not any(
        attr.get("name") == name and attr.get("type") == "string" for attr in static_attributes
    ):
        return _error(
            node_id,
            "network_param_not_declared",
            f"Run parameter '{name}' is not declared as a string input of this workflow",
        )
    return []
