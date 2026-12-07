"""Child process: parse the outputs of one request with one TTP template, then exit.

The template is CODE (TTP runs macros, Python loaders and function arguments), so everything
here assumes it is hostile. One process per request, an empty environment, resource limits, and
nothing that outlives the request. The container around it is what keeps it away from the
application (docker/ttp/docker-compose.yml).

Reads ``{"template", "outputs": [...], "cpu_seconds"}`` on stdin and writes
``{"results": [{"parsed", "error"}, ...]}`` on the original stdout. Run with ``python -I``;
only the standard library and ``ttp`` are importable.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from typing import Any

MEMORY_BYTES = 768 * 1024 * 1024
MAX_WRITTEN_FILE_BYTES = 10 * 1024 * 1024
_PR_SET_DUMPABLE = 4

MATCHED_NOTHING = "TTP template matched nothing"
FAILED = "TTP could not parse with this template"


def no_dump() -> None:
    """Close ``/proc/<pid>/{mem,environ,fd}`` of this process to others of the same user.

    So a process left behind by one template cannot read the next request's data, nor the
    server's token. Linux only; a no-op elsewhere.
    """
    with contextlib.suppress(OSError, AttributeError, ImportError):
        import ctypes

        ctypes.CDLL(None).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)


def _limit_resources(cpu_seconds: int) -> None:
    for name, value in (
        ("RLIMIT_CPU", cpu_seconds),
        ("RLIMIT_AS", MEMORY_BYTES),
        ("RLIMIT_FSIZE", MAX_WRITTEN_FILE_BYTES),
        ("RLIMIT_CORE", 0),
    ):
        with contextlib.suppress(ImportError, ValueError, OSError, AttributeError):
            import resource

            resource.setrlimit(getattr(resource, name), (value, value))


def _is_empty(value: Any) -> bool:
    if isinstance(value, list):
        return all(_is_empty(item) for item in value)
    return value == {}


def parse_one(template: str, output: str) -> dict[str, Any]:
    """``{"parsed", "error"}`` for one output; never raises."""
    from ttp import ttp

    try:
        # The leading newline: TTP opens a string that names a file or directory (and fetches
        # "ttp://" references) instead of reading it as text. Neither can start with one.
        parser = ttp(data="\n" + output, template="\n" + template)
        parser.parse(one=True)
        result = parser.result()
    except BaseException:  # noqa: BLE001 - TTP also calls sys.exit() on some template errors
        return {"parsed": None, "error": FAILED}
    # One template and one input: hand back their data, not the two lists around it.
    if len(result) == 1 and len(result[0]) == 1:
        result = result[0][0]
    if _is_empty(result):
        return {"parsed": None, "error": MATCHED_NOTHING}
    return {"parsed": result, "error": None}


def _private_stdout() -> int:
    """Keep the real stdout for the answer; whatever the template prints is thrown away."""
    answer = os.dup(1)
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    sys.stdout = open(null, "w", closefd=False)  # noqa: SIM115 - lives as long as the process
    return answer


def main() -> None:
    no_dump()  # before the request is read
    answer = _private_stdout()
    request = json.loads(sys.stdin.buffer.read())
    _limit_resources(int(request["cpu_seconds"]))
    results = [parse_one(request["template"], output) for output in request["outputs"]]
    payload = json.dumps({"results": results}, default=str).encode()
    while payload:
        payload = payload[os.write(answer, payload) :]
    os._exit(0)  # nothing the template registered (atexit, threads) runs after the answer


if __name__ == "__main__":
    main()
