"""Config Map API models (doc/CONFIG_MAP.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ConfigMapNode(BaseModel):
    # The redacted config line with its indentation; a banner is one node with several lines.
    text: str
    children: list[ConfigMapNode] = []
    # True for a subsection the map adds ("Static routes"): not a line of the config.
    heading: bool = False


class ConfigMapGroup(BaseModel):
    name: str
    children: list[ConfigMapNode]


class ConfigMapRepository(BaseModel):
    name: str
    kinds: list[Literal["running", "startup"]]


class ConfigMapRepositories(BaseModel):
    repositories: list[ConfigMapRepository]


class ConfigMapResponse(BaseModel):
    title: str
    repository: str
    committed_at: str | None
    groups: list[ConfigMapGroup]
