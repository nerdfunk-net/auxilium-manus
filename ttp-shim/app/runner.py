"""Run one parse request in its own killable process."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("worker.py")
MAX_RESPONSE_BYTES = 50 * 1024 * 1024

STOPPED = "The TTP parser was stopped: too much time, memory or output"


async def run_parse(
    template: str, outputs: list[str], *, timeout: float
) -> list[dict[str, Any]]:
    """One ``{"parsed", "error"}`` per output. A process that dies spoils the whole request."""
    request = {"template": template, "outputs": outputs, "cpu_seconds": int(timeout) + 1}
    stdout = await _run_worker(json.dumps(request).encode(), timeout=timeout)
    if stdout is not None:
        with contextlib.suppress(ValueError, KeyError, TypeError):
            results = json.loads(stdout)["results"]
            if len(results) == len(outputs):
                return [{"parsed": r["parsed"], "error": r["error"]} for r in results]
    return [{"parsed": None, "error": STOPPED} for _ in outputs]


async def _run_worker(payload: bytes, *, timeout: float) -> bytes | None:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(WORKER),
        env={},  # the template must not see the token
        cwd="/tmp",  # noqa: S108 - the only writable place of the container
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,  # its own process group, so its children die with it
    )
    try:
        stdout = await asyncio.wait_for(_exchange(process, payload), timeout=timeout)
    except TimeoutError:
        return None
    finally:
        # Always, also after a normal exit: a process the template started may still run.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
    return stdout if process.returncode == 0 else None


async def _exchange(process: asyncio.subprocess.Process, payload: bytes) -> bytes | None:
    """Send the request and read at most ``MAX_RESPONSE_BYTES`` of the answer."""
    assert process.stdin is not None and process.stdout is not None
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        process.stdin.write(payload)
        await process.stdin.drain()
    process.stdin.close()
    chunks: list[bytes] = []
    size = 0
    while chunk := await process.stdout.read(65_536):
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            return None
        chunks.append(chunk)
    await process.wait()
    return b"".join(chunks)
