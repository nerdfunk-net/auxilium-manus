"""Child process: parse the outputs of one request with one TTP template, then exit.

The template is CODE (TTP runs macros, Python loaders and function arguments), so everything
here assumes it is hostile. One process per request, an empty environment, resource limits, and
nothing that outlives the request: it may not create a process or write a file. The container
around it is what keeps it away from the application (docker/ttp/docker-compose.yml).

Reads ``{"template", "outputs": [...], "cpu_seconds"}`` from stdin and writes
``{"results": [{"parsed", "error"}, ...]}`` to the original stdout (both are one socket). Run
with ``python -I``; only the standard library and ``ttp`` are importable.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from typing import Any

# Times the concurrent jobs, this must stay well below the container's mem_limit.
MEMORY_BYTES = 384 * 1024 * 1024
_PR_SET_DUMPABLE = 4

MATCHED_NOTHING = "TTP template matched nothing"
FAILED = "TTP could not parse with this template"


def no_dump() -> None:
    """Close ``/proc/<pid>/{mem,environ,fd}`` of this process to others of the same user.

    So a template running at the same time cannot read this request's data, nor the server's
    token. Linux only; a no-op elsewhere.
    """
    with contextlib.suppress(OSError, AttributeError, ImportError):
        import ctypes

        ctypes.CDLL(None).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)


def _prefer_for_oom() -> None:
    """Out of memory, the kernel should take a worker, never the server."""
    with contextlib.suppress(OSError), open("/proc/self/oom_score_adj", "w") as handle:
        handle.write("1000")


def _limit_resources(cpu_seconds: int) -> None:
    for name, value in (
        ("RLIMIT_CPU", cpu_seconds),
        ("RLIMIT_AS", MEMORY_BYTES),
        # No new process or thread, so nothing can detach and wait for the next request.
        # An unprivileged process cannot raise a hard limit again.
        ("RLIMIT_NPROC", 0),
        ("RLIMIT_FSIZE", 0),  # no data left in a file for a later request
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
    answer = os.dup(1)  # becomes descriptor 3
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    sys.stdout = open(null, "w", closefd=False)  # noqa: SIM115 - lives as long as the process
    return answer


def main() -> None:
    _prefer_for_oom()  # first: after no_dump() this process's /proc files belong to root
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
