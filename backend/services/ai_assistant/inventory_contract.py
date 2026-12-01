"""The contract between the Ask the Net inventory tools and their reader (AT1-04).

``InventoryReader`` is what the tools call; ``DbInventoryReader`` (``inventory_reader.py``)
implements it over Nautobot, and the tests implement it with fakes. The three errors are the only
ones a reader raises besides ``controller_reader.BudgetExceededError``. Kept apart from both sides
because ``glossary_kinds`` needs the access error and ``inventory_reader`` imports the glossary
service: a tool module never imports the reader's database imports, and the reader never imports a
tool module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from models.sources_nautobot import LogicalOperation


class InventoryAccessError(Exception):
    """The calling user may not read Nautobot data, or the source is unavailable."""


class InventoryQueryError(Exception):
    """Nautobot could not evaluate a filter (a condition failed): the result is not an answer."""


class InventoryNotFoundError(Exception):
    """No such inventory, or it is private to someone else (indistinguishable on purpose)."""


class InventoryReader(Protocol):
    """What the inventory tools read through; ``DbInventoryReader`` implements it.

    Every method that reaches Nautobot (``resolve_inventory``, ``search_devices``,
    ``get_device_attributes``, ``field_values``, ``preview_operations``) may raise
    ``controller_reader.BudgetExceededError`` when the user's ``ai-nautobot-read`` budget is spent
    (D4-a); the tools turn it into the refusal sentence. ``list_inventories`` and the glossary
    lookups read the local database and cost nothing.
    """

    async def list_inventories(self) -> list[dict[str, Any]]: ...

    async def resolve_inventory(self, inventory_id: int) -> dict[str, Any]: ...

    async def search_devices(self, search: str, limit: int) -> list[dict[str, Any]]: ...

    async def get_device_attributes(
        self, device_id: str, attributes: list[str] | None
    ) -> dict[str, Any]: ...

    async def field_values(self, field: str) -> list[dict[str, str]]:
        """Nautobot's names for a builder field (roles, statuses, locations, ...)."""
        ...

    async def preview_operations(self, operations: list[LogicalOperation]) -> list[dict[str, Any]]:
        """Devices a filter selects now, as dicts (the same shape as ``resolve_inventory``)."""
        ...

    async def glossary_lookup(self, term: str) -> list[dict[str, Any]]:
        """Glossary entries for a word: ``{term, aliases, payload}`` (doc: AI_ASSISTANT.md)."""
        ...

    async def glossary_suggest(self, term: str) -> list[str]:
        """Glossary names close to a word that matched nothing (names only, no payload)."""
        ...
