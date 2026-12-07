"""The user's own TextFSM templates, read from the ``templates`` git repository.

The repository holds an ``index`` file (the ntc-templates format) at its root or in
``templates/``, with the ``.textfsm`` files beside it. Only the user's own entries are needed: a
command without one is parsed with the pip-installed ntc-templates, exactly as without a
repository. A matching entry is authoritative.

Nothing is pulled here (the user syncs on the Git Repositories page). The files are read into
memory under the repository lease, so a sync never changes them half-way through a step, and are
parsed in a child process (``core.textfsm_isolated``): the regular expressions are user-written.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from netmiko.utilities import get_structured_data_textfsm

from core import textfsm_isolated
from core.database import get_db_session
from core.isolated_process import STEP_CHILD_SLOTS
from services.git.repository_service import GitRepositoryService
from services.git.safe_read import SafeReadError, read_text_under
from services.git.tree_scope import git_work_tree

logger = logging.getLogger(__name__)

CATEGORY = "templates"
INDEX_NAME = "index"
SUBDIRECTORY = "templates"
# Room for a full copy of ntc-templates (about 1,000 files, 1.2 MB) and the user's own on top.
MAX_TEMPLATE_FILES = 5_000
MAX_FILE_BYTES = 256_000
MAX_TOTAL_BYTES = 10_000_000

# "Any host" as written in an index; ".*^" is a row of the stock ntc-templates index.
_ANY_HOST = frozenset({"", ".*", ".*^"})
_PLAIN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

NO_NTC_MATCH = "TextFSM did not match this command's output (no template found)"
_ERRORS = {
    textfsm_isolated.CUSTOM_NO_MATCH: "The custom TextFSM template for this command did not "
    "match the output",
    textfsm_isolated.BAD_TEMPLATE: "The custom TextFSM template (or its index) is invalid",
    textfsm_isolated.TIMEOUT: "The custom TextFSM template took too long",
}
_FAILED = "The custom TextFSM template failed on this output"


class CustomTemplatesError(ValueError):
    """The templates repository is configured but unusable. The message is safe to show."""


@dataclass(frozen=True)
class CustomTemplates:
    repository: str
    files: Mapping[str, str]  # "index" and every template it names


@dataclass(frozen=True)
class ParsedOutput:
    rows: list[dict[str, Any]] | None
    error: str | None
    custom: bool = False  # the user's template was used (or tried), not ntc-templates


def has_columns(rows: Sequence[Mapping[str, Any]], groups: Sequence[Sequence[str]]) -> bool:
    """Whether the table has one column of every group. All rows of a TextFSM table share
    their columns, so the first one answers for all."""
    return bool(rows) and all(any(name in rows[0] for name in group) for group in groups)


def find_repository() -> dict[str, Any] | None:
    """The one active ``templates`` repository, or ``None``."""
    db = get_db_session()
    try:
        found = GitRepositoryService(db).get_repositories(category=CATEGORY, active_only=True)
    finally:
        db.close()
    if len(found) > 1:
        raise CustomTemplatesError(
            "More than one Git repository of category 'templates' is active; keep one"
        )
    return found[0] if found else None


def _template_names(index_text: str) -> list[str]:
    """The files the index names (its first column; ``a:b`` names several)."""
    rows = [line for line in index_text.splitlines() if line.strip() and not line.startswith("#")]
    header = [column.strip() for column in rows[0].split(",")] if rows else []
    if "Template" not in header:
        raise CustomTemplatesError("The TextFSM index has no 'Template' column")
    position = header.index("Template")
    host = header.index("Hostname") if "Hostname" in header else None
    names: dict[str, None] = {}
    for line in rows[1:]:
        columns = line.split(",")
        if len(columns) != len(header):
            raise CustomTemplatesError("A line of the TextFSM index has the wrong column count")
        # As in ntc-templates and Netmiko, the parser never knows the device's name: a row
        # written for one host would silently apply to every device.
        if host is not None and columns[host].strip() not in _ANY_HOST:
            raise CustomTemplatesError("The Hostname column of the TextFSM index must be '.*'")
        for name in columns[position].strip().split(":"):
            if not _PLAIN_NAME.match(name):
                raise CustomTemplatesError(
                    "The TextFSM index may only name files that lie beside it"
                )
            names[name] = None
    if len(names) > MAX_TEMPLATE_FILES:
        raise CustomTemplatesError(f"The TextFSM index names more than {MAX_TEMPLATE_FILES} files")
    return list(names)


def _read(root: Path, relative: str) -> str:
    try:
        text, _ = read_text_under(
            root, relative, max_chars=MAX_FILE_BYTES, max_bytes=MAX_FILE_BYTES
        )
    except SafeReadError as exc:
        raise CustomTemplatesError(
            f"TextFSM template file '{relative}' cannot be read ({exc.code})"
        ) from exc
    return text


def _find_index(root: Path) -> str:
    """The directory prefix of the index: the repository root, else ``templates/``."""
    for prefix in ("", f"{SUBDIRECTORY}/"):
        if (root / f"{prefix}{INDEX_NAME}").is_file():
            return prefix
    raise CustomTemplatesError(
        f"The templates repository has no '{INDEX_NAME}' file (root or {SUBDIRECTORY}/)"
    )


def read_templates(root: Path) -> dict[str, str]:
    prefix = _find_index(root)
    files = {INDEX_NAME: _read(root, f"{prefix}{INDEX_NAME}")}
    total = len(files[INDEX_NAME])
    for name in _template_names(files[INDEX_NAME]):
        files[name] = _read(root, f"{prefix}{name}")
        total += len(files[name])
        if total > MAX_TOTAL_BYTES:
            raise CustomTemplatesError("The TextFSM templates are too large in total")
    return files


def load_custom_templates() -> CustomTemplates | None:
    """``None`` without a templates repository. Call once per step, not per device."""
    repository = find_repository()
    if repository is None:
        return None
    name = str(repository.get("name"))
    try:
        # ``never``: the user decides when to sync. A missing clone is still made.
        with git_work_tree(repository, sync="never") as tree:
            files = read_templates(tree.path)
    except CustomTemplatesError:
        raise
    except Exception as exc:  # clone, lock or URL problem: the details go to the log only
        logger.warning("The templates repository could not be opened", exc_info=True)
        raise CustomTemplatesError(
            f"The templates repository '{name}' could not be opened; try Sync"
        ) from exc
    return CustomTemplates(repository=name, files=files)


async def aload_custom_templates() -> CustomTemplates | None:
    return await asyncio.to_thread(load_custom_templates)


async def parse_overrides(
    templates: CustomTemplates,
    platform: str,
    items: Sequence[tuple[str, str]],
    *,
    interactive: bool = False,
) -> list[ParsedOutput | None]:
    """One entry per ``(command, output)``; ``None`` where no custom entry applies.

    One child per command: the CPU and wall-clock limits are a child's, so a template that
    gets its child killed loses that command only, never the ones around it.

    A step waits for a child slot and has long limits; ``interactive`` (a chat request) uses
    the short limits and the assistant's own slots.
    """
    return [await _parse_override(templates, platform, item, interactive) for item in items]


async def _parse_override(
    templates: CustomTemplates, platform: str, item: tuple[str, str], interactive: bool
) -> ParsedOutput | None:
    if interactive:
        outcome = await textfsm_isolated.run_textfsm(platform, [item], templates=templates.files)
    else:
        outcome = await textfsm_isolated.run_textfsm(
            platform,
            [item],
            templates=templates.files,
            limits=textfsm_isolated.STEP_LIMITS,
            slots=STEP_CHILD_SLOTS,
            wait_seconds=None,
        )
    if not outcome.ok:
        return ParsedOutput(None, outcome.error, custom=True)
    answer = outcome.items[0]
    if answer.error == textfsm_isolated.NO_TEMPLATE:
        return None
    error = _ERRORS.get(answer.error, _FAILED) if answer.error else None
    return ParsedOutput(answer.rows, error, custom=True)


def parse_ntc(platform: str, command: str, output: str) -> ParsedOutput:
    """ntc-templates exactly as Netmiko applies them; never raises."""
    try:
        rows = get_structured_data_textfsm(output, platform=platform, command=command)
    except Exception as exc:  # TextFSM raises assorted errors on a template/output mismatch
        return ParsedOutput(None, f"TextFSM failed: {type(exc).__name__}")
    if not isinstance(rows, list):
        return ParsedOutput(None, NO_NTC_MATCH)  # Netmiko hands back the raw text
    return ParsedOutput(rows, None)


async def parse_cli_outputs(
    templates: CustomTemplates, platform: str, items: Sequence[tuple[str, str]]
) -> list[ParsedOutput]:
    """Custom templates first, then ntc-templates exactly as Netmiko applies them."""
    if not items:
        return []
    overrides = await parse_overrides(templates, platform, items)
    return [
        override
        if override is not None
        else await asyncio.to_thread(parse_ntc, platform, command, output)
        for override, (command, output) in zip(overrides, items, strict=True)
    ]
