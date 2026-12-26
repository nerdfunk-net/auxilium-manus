"""Input and description of ``search_config_backups``."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

RepositoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._ -]{1,255}$")
]


class SearchConfigBackupsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        min_length=1,
        max_length=200,
        description="Text to look for (e.g. 'logging host 1.2.3.4'), or a regular expression "
        "when mode is 'regex'",
    )
    mode: Literal["text", "regex"] = Field(
        default="text",
        description="'text' is a plain substring match (use it for words and IP addresses); "
        "'regex' is a Python regular expression applied per line (escape dots)",
    )
    case_sensitive: bool = Field(default=False)
    kind: Literal["running", "startup"] = Field(
        default="running", description="Which backed-up configuration to search"
    )
    repository: RepositoryName | None = Field(
        default=None,
        description="Repository name from list_config_backups; only needed when several match",
    )
    limit: int = Field(
        default=50,
        ge=1,
        le=200,
        description="Most files to list; over selected devices, most devices with quoted lines",
    )
    location: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Only devices in this location or below it",
    )
    role: str | None = Field(
        default=None, min_length=1, max_length=100, description="Only devices with this role"
    )
    term: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description=(
            "A local word for a group of devices from the glossary; the server selects them. "
            "Do not translate the word into location or role."
        ),
    )
    match: Literal["present", "absent"] = Field(
        default="present",
        description="'absent' answers which devices do NOT have the text in their backup",
    )

    @field_validator("query")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must contain more than spaces")
        return value


SEARCH_DESCRIPTION = (
    "Find which devices have a text or regular expression in their backed-up running or startup "
    "configuration (git backup, no SSH). Use it for 'which devices have X configured', and with "
    "match='absent' for 'which devices do not have X'; never loop get_config_backup over devices. "
    "location, role and term restrict the devices. Returns device names with the first matching "
    "lines; says when the result is partial and, over selected devices, which are unknown. Needs "
    "the content switch, and location, role, term and match='absent' also the inventory switch."
)
