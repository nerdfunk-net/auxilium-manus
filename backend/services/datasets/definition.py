"""What a dataset is: its fields, their meaning and what reading each one needs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from models.reports import DEVICE_NAME_FIELD, DatasetInfo, FieldInfo, FieldType

# The user's data switches a field can need; the assistant maps them to its own data classes.
Sharing = Literal["inventory", "addresses", "custom_fields", "content"]


@dataclass(frozen=True)
class FieldDef:
    name: str
    type: FieldType
    # Written for the model: what the value means and what it does not mean.
    meaning: str
    sharing: Sharing
    # On top of the dataset's base permissions, as ``resource:action``.
    permission: str | None = None
    # The value is a path "Parent → Child": eq / in / ne match a location and all below it.
    hierarchy: bool = False
    # The value is several entries shown as one text: eq / in / ne match a whole entry. A row
    # keeps the entries under ``<name>__items``.
    multi: bool = False
    # eq / in / ne match any of the other spellings under ``<name>__items``; contains still
    # searches the value.
    aliases: bool = False
    # eq / in / ne ask whether an address under ``<name>__items`` lies inside a named network.
    network: bool = False


ITEMS_SUFFIX = "__items"


@dataclass(frozen=True)
class DatasetDef:
    name: str
    label: str
    description: str
    # Needed to build the rows at all.
    base_permissions: frozenset[str]
    base_sharing: frozenset[Sharing]
    fields: tuple[FieldDef, ...]
    max_rows: int

    def field(self, name: str) -> FieldDef | None:
        return next((f for f in self.fields if f.name == name), None)

    def info(self) -> DatasetInfo:
        """The shape ``row_evaluator`` reads. The device name is the key of every row, which the
        evaluator adds itself."""
        return DatasetInfo(
            name=self.name,
            mode="items",
            fields=[
                FieldInfo(name=f.name, type=f.type, null_share=0.0, sample_values=[])
                for f in self.fields
                if f.name != DEVICE_NAME_FIELD
            ],
        )
