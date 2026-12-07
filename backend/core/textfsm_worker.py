"""Child process for ``core.textfsm_isolated``: one TextFSM job, then exit.

Reads ``{"platform", "items": [[command, output], ...], "template_dir"?, "item_seconds"?,
"cpu_seconds"?}`` as JSON on stdin and writes
``{"ok", "result": [{"rows", "error"}, ...]}`` on stdout. Run with ``python -I`` and an EMPTY
environment. TextFSM compiles and runs its templates with ``re``, which holds the GIL while it
matches, so a slow match in the API process would stall every request; here the operating system
stops it (CPU limit) and the parent kills it on timeout.

Without ``template_dir`` the pip-installed ntc-templates are used. With it, ONLY the templates of
that directory (the user's own, with their ``index``) are used: ``no_template`` then means "no
custom entry for this command", and the caller falls back to ntc-templates itself.

The ``error`` of an item is a fixed code (``no_template``, ``no_match``, ``custom_no_match``,
``bad_template``, ``failed``, ``timeout``), never text from the device or from an exception.
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
from typing import Any

CPU_SECONDS = 20
MEMORY_BYTES = 1024 * 1024 * 1024
ITEM_SECONDS = 8  # one command; ``re`` checks for signals while it matches


def _limit_resources(cpu_seconds: int = CPU_SECONDS) -> None:
    with contextlib.suppress(ImportError, ValueError, OSError):
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 2))
    with contextlib.suppress(ImportError, ValueError, OSError):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


class _ItemTimeout(Exception):
    """Raised from the SIGALRM handler when one command takes too long."""


def _on_alarm(signum: int, frame: object) -> None:
    raise _ItemTimeout


def _platforms(platform: str) -> list[str]:
    # Netmiko's own helper retries cisco_xe with the cisco_ios templates: ntc-templates has none
    # for cisco_xe, but IOS-XE is stored under that driver name.
    return [platform, "cisco_ios"] if "cisco_xe" in platform else [platform]


def _parse_one(command: str, output: str, platform: str) -> dict[str, Any]:
    from ntc_templates.parse import ParsingException, parse_output

    template_found = False
    for name in _platforms(platform):
        try:
            rows = parse_output(platform=name, command=command, data=output)
        except ParsingException:
            rows = None  # no template under this platform name; the next name may have one
        else:
            template_found = True
            if rows:
                return {"rows": rows, "error": None}
    return {"rows": None, "error": "no_match" if template_found else "no_template"}


def _parse_custom(command: str, output: str, platform: str, template_dir: str) -> dict[str, Any]:
    import textfsm
    from textfsm import clitable

    matched = False
    for name in _platforms(platform):
        attributes = {"Command": command, "Platform": name}
        try:
            # The index is cached per path for the life of the process; this child is a new
            # one for every job, so a synced index is always read again.
            table = clitable.CliTable("index", template_dir)
            index: Any = table.index  # the IndexTable, not TextTable's ``index`` method
            if not index.GetRowMatch(attributes):
                continue
            matched = True
            table.ParseCmd(output, attributes)
        except textfsm.TextFSMTemplateError, clitable.IndexTableError, re.error:
            return {"rows": None, "error": "bad_template"}
        except clitable.CliTableError:
            return {"rows": None, "error": "bad_template"}
        # The template's own ``Error`` action: try the next platform (the child has no log).
        except textfsm.TextFSMError:  # noqa: S112
            continue
        header = [column.lower() for column in table.header]
        rows = [dict(zip(header, list(row), strict=True)) for row in table]
        if rows:
            return {"rows": rows, "error": None}
    # A user entry is authoritative: no rows is reported, never replaced by ntc.
    return {"rows": None, "error": "custom_no_match" if matched else "no_template"}


def parse_items(
    platform: str,
    items: list[list[str]],
    *,
    item_seconds: float = ITEM_SECONDS,
    template_dir: str | None = None,
) -> list[dict[str, Any]]:
    import signal

    timed = hasattr(signal, "setitimer")
    if timed:
        signal.signal(signal.SIGALRM, _on_alarm)
    answers: list[dict[str, Any]] = []
    for command, output in items:
        try:
            if timed:
                signal.setitimer(signal.ITIMER_REAL, item_seconds)
            if template_dir is None:
                answers.append(_parse_one(command, output, platform))
            else:
                answers.append(_parse_custom(command, output, platform, template_dir))
        except _ItemTimeout:
            answers.append({"rows": None, "error": "timeout"})
        except Exception:  # a template that crashes on odd output only spoils its own item
            answers.append({"rows": None, "error": "failed"})
        finally:
            if timed:
                signal.setitimer(signal.ITIMER_REAL, 0)
    return answers


def main() -> None:
    request = json.loads(sys.stdin.read())
    _limit_resources(int(request.get("cpu_seconds") or CPU_SECONDS))
    answers = parse_items(
        str(request["platform"]),
        request["items"],
        item_seconds=float(request.get("item_seconds") or ITEM_SECONDS),
        template_dir=request.get("template_dir"),
    )
    sys.stdout.write(json.dumps({"ok": True, "result": answers}, default=str))


if __name__ == "__main__":
    main()
