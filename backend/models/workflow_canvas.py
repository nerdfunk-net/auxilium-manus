"""Allow-list for stored canvas JSON (``workflows.canvas_nodes`` / ``canvas_edges``).

React Flow spreads some node and edge fields (``domAttributes``, ``style``, ``className``) onto
the DOM of the builder, so a field a writer stores is rendered for everyone who opens the
workflow. These models list what the builder really stores; every other key is dropped when the
API validates a write (``extra="ignore"``, not ``forbid``: the gallery files and older clients
carry transient React Flow state such as ``dragging`` and ``resizing``, which must keep
importing). The frontend applies the same list on load and save
(``frontend/.../workflows/utils/canvas-allow-list.ts``); keep the two in step.

The executor reads ``id``, ``type``, ``data``, ``source``, ``target`` and ``sourceHandle``;
``data`` is passed through whole (it is the step configuration, not rendered as DOM attributes).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

_STYLE_SIZE_KEYS = ("width", "height")


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class CanvasNodeModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    type: str | None = None
    position: dict[str, Any] | None = None
    parentId: str | None = None  # noqa: N815 - React Flow field name
    width: int | float | None = None
    height: int | float | None = None
    zIndex: int | float | None = None  # noqa: N815
    data: dict[str, Any] | None = None
    selected: bool | None = None
    measured: dict[str, Any] | None = None
    # Decorations are sized through ``style``; only numeric width and height survive.
    style: dict[str, Any] | None = None

    @field_validator("style")
    @classmethod
    def _numeric_size_only(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        kept = {k: value[k] for k in _STYLE_SIZE_KEYS if _is_number(value.get(k))}
        return kept or None


class CanvasEdgeModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | None = None  # the executor reads only source / target / sourceHandle
    type: str | None = None
    source: str
    target: str
    sourceHandle: str | None = None  # noqa: N815
    targetHandle: str | None = None  # noqa: N815
    data: dict[str, Any] | None = None
    selected: bool | None = None


def clean_canvas_nodes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate nodes and return them with only the allowed fields (strict: raises on a bad row)."""
    cleaned = [CanvasNodeModel.model_validate(row).model_dump(exclude_unset=True) for row in rows]
    # A style with no numeric size is dropped, not stored as null.
    return [{k: v for k, v in n.items() if not (k == "style" and v is None)} for n in cleaned]


def clean_canvas_edges(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [CanvasEdgeModel.model_validate(row).model_dump(exclude_unset=True) for row in rows]


def strip_canvas_row(row: Any, allowed: frozenset[str]) -> Any:
    """Lenient variant for rows already stored: drop unknown keys, never raise, keep odd rows."""
    if not isinstance(row, dict):
        return row
    kept = {k: v for k, v in row.items() if k in allowed}
    if "style" in kept:
        style = kept["style"]
        sized = (
            {k: style[k] for k in _STYLE_SIZE_KEYS if _is_number(style.get(k))}
            if isinstance(style, dict)
            else {}
        )
        if sized:
            kept["style"] = sized
        else:
            del kept["style"]
    return kept


NODE_FIELDS = frozenset(CanvasNodeModel.model_fields)
EDGE_FIELDS = frozenset(CanvasEdgeModel.model_fields)


def strip_stored_nodes(rows: list[Any] | None) -> list[Any] | None:
    return None if rows is None else [strip_canvas_row(r, NODE_FIELDS) for r in rows]


def strip_stored_edges(rows: list[Any] | None) -> list[Any] | None:
    return None if rows is None else [strip_canvas_row(r, EDGE_FIELDS) for r in rows]
