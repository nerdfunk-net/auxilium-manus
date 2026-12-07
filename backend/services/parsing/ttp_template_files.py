"""The TTP templates in the ``ttp/`` folder of the templates repository.

Only the text is read here. A TTP template is code: it is never parsed or run by the
application, only sent to the TTP shim (doc/TTP_INTEGRATION.md).
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from services.git.safe_read import SafeReadError, contain, read_text_under
from services.parsing.templates_repository import CustomTemplatesError, templates_checkout

FOLDER = "ttp"
MAX_FILE_BYTES = 256_000  # the shim's own limit
MAX_FILES = 1_000

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:ttp|txt)$")
_NO_REPOSITORY = "No Git repository of category 'templates' is configured"


def valid_name(name: str) -> bool:
    return _NAME.fullmatch(name) is not None


def _folder(root: Path) -> Path:
    try:
        folder = contain(root, FOLDER)
    except SafeReadError as exc:
        raise CustomTemplatesError(f"The '{FOLDER}/' folder cannot be read ({exc.code})") from exc
    if not folder.is_dir():
        raise CustomTemplatesError(f"The templates repository has no '{FOLDER}/' folder")
    return folder


def list_ttp_templates() -> list[str]:
    """The template file names, sorted. Symlinks and other files are left out."""
    with templates_checkout() as checkout:
        if checkout is None:
            raise CustomTemplatesError(_NO_REPOSITORY)
        names = sorted(
            entry.name
            for entry in _folder(checkout[1]).iterdir()
            if valid_name(entry.name) and entry.is_file() and not entry.is_symlink()
        )
    return names[:MAX_FILES]


def read_ttp_template(name: str) -> str:
    if not valid_name(name):
        raise CustomTemplatesError("A TTP template is a plain '.ttp' or '.txt' file name")
    with templates_checkout() as checkout:
        if checkout is None:
            raise CustomTemplatesError(_NO_REPOSITORY)
        _folder(checkout[1])
        try:
            text, _ = read_text_under(
                checkout[1],
                f"{FOLDER}/{name}",
                max_chars=MAX_FILE_BYTES,
                max_bytes=MAX_FILE_BYTES,
            )
        except SafeReadError as exc:
            raise CustomTemplatesError(
                f"TTP template '{name}' cannot be read ({exc.code}); did you Sync?"
            ) from exc
    if not text.strip():
        raise CustomTemplatesError(f"TTP template '{name}' is empty")
    return text


async def aread_ttp_template(name: str) -> str:
    return await asyncio.to_thread(read_ttp_template, name)
