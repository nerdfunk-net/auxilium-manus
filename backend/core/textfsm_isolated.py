"""Run TextFSM in a killable child process (review finding 1, doc/AI_TOOL_CHAIN.md §43).

The device output is CLI text from a device the user chose; TextFSM matches it with ``re``, which
holds the GIL. A thread would not help (it cannot be stopped, and ``wait_for`` only stops waiting),
so the parse runs in a child with CPU and memory limits and an empty environment that is killed on
timeout, the same shape as ``core.regex_isolated``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.isolated_process import ChildSlots, run_child

logger = logging.getLogger(__name__)

_WORKER = Path(__file__).with_name("textfsm_worker.py")
DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_CONCURRENT_JOBS = 2
MAX_RESPONSE_BYTES = 20_000_000

# Fixed codes the worker returns per item.
NO_TEMPLATE = "no_template"
NO_MATCH = "no_match"
CUSTOM_NO_MATCH = "custom_no_match"
BAD_TEMPLATE = "bad_template"
FAILED = "failed"
TIMEOUT = "timeout"

STOPPED = "The TextFSM parser was stopped: it used too much time or memory"
BUSY = "The TextFSM parser is busy; try again in a moment"

_SLOTS = ChildSlots(MAX_CONCURRENT_JOBS)


@dataclass(frozen=True)
class TextfsmLimits:
    item_seconds: float
    cpu_seconds: int
    timeout_seconds: float
    max_response_bytes: int


# A workflow step parses whole ARP / MAC tables and nobody waits in a request for it.
STEP_LIMITS = TextfsmLimits(
    item_seconds=60, cpu_seconds=180, timeout_seconds=240, max_response_bytes=200_000_000
)


@dataclass(frozen=True)
class TextfsmItem:
    rows: list[dict[str, Any]] | None
    error: str | None


@dataclass(frozen=True)
class TextfsmOutcome:
    ok: bool
    items: tuple[TextfsmItem, ...] = ()
    error: str | None = None


async def run_textfsm(
    platform: str,
    items: Sequence[tuple[str, str]],
    *,
    templates: Mapping[str, str] | None = None,
    limits: TextfsmLimits | None = None,
    slots: ChildSlots | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    wait_seconds: float | None = 1.0,
) -> TextfsmOutcome:
    """Parse each ``(command, output)`` of ``platform`` in a child.

    Without ``templates`` the ntc-templates are used. With them (file name -> text, including
    ``index``) only those are, and ``NO_TEMPLATE`` means "not overridden". ``wait_seconds=None``
    waits for a free slot instead of answering ``BUSY``.
    """
    async with (slots or _SLOTS).hold(wait_seconds=wait_seconds) as got:
        if not got:
            return TextfsmOutcome(ok=False, error=BUSY)
        request: dict[str, Any] = {"platform": platform, "items": [list(i) for i in items]}
        if limits is not None:
            request["item_seconds"] = limits.item_seconds
            request["cpu_seconds"] = limits.cpu_seconds
            timeout = limits.timeout_seconds
        # The parent owns the directory, so it is removed even when the child is killed.
        directory = tempfile.TemporaryDirectory(prefix="manus-textfsm-")
        try:
            if templates is not None:
                # In a thread: a full template set is a thousand files.
                await asyncio.to_thread(_write_templates, directory.name, templates)
                request["template_dir"] = directory.name
            stdout = await run_child(
                _WORKER,
                json.dumps(request).encode(),
                timeout=timeout,
                max_response_bytes=limits.max_response_bytes if limits else MAX_RESPONSE_BYTES,
            )
        finally:
            await asyncio.to_thread(directory.cleanup)
    if stdout is None:
        return TextfsmOutcome(ok=False, error=STOPPED)
    return _decode(stdout, len(items))


def _write_templates(directory: str, templates: Mapping[str, str]) -> None:
    for name, text in templates.items():
        if name in (".", "..") or Path(name).name != name:
            raise ValueError("a template name must be a plain file name")
        Path(directory, name).write_text(text, encoding="utf-8")


def _decode(stdout: bytes, expected: int) -> TextfsmOutcome:
    try:
        data = json.loads(stdout)
        answers = data["result"]
        if not data["ok"] or len(answers) != expected:
            raise ValueError("unexpected worker answer")
        items = tuple(TextfsmItem(rows=a["rows"], error=a["error"]) for a in answers)
    except ValueError, KeyError, TypeError:
        logger.warning("The TextFSM worker returned an unusable result")
        return TextfsmOutcome(ok=False, error=STOPPED)
    return TextfsmOutcome(ok=True, items=items)
