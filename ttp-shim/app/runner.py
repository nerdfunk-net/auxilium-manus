"""Run one parse request in its own killable process."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("worker.py")
MAX_RESPONSE_BYTES = 20 * 1024 * 1024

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
    # A socket, not pipes: another process of the same user can reopen a pipe through
    # /proc/<pid>/fd and read the request, a socket cannot be opened that way.
    ours, theirs = socket.socketpair()
    with ours:
        with theirs:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                str(WORKER),
                env={},  # the template must not see the token
                cwd="/",
                stdin=theirs,
                stdout=theirs,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
        ours.setblocking(False)
        try:
            stdout = await asyncio.wait_for(_exchange(process, ours, payload), timeout=timeout)
        except TimeoutError:
            return None
        finally:
            # The worker cannot create processes; the group kill is a second line only.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return stdout if process.returncode == 0 else None


async def _exchange(
    process: asyncio.subprocess.Process, channel: socket.socket, payload: bytes
) -> bytes | None:
    """Send the request and read at most ``MAX_RESPONSE_BYTES`` of the answer."""
    loop = asyncio.get_running_loop()
    with contextlib.suppress(OSError):  # the worker may die before it has read everything
        await loop.sock_sendall(channel, payload)
        channel.shutdown(socket.SHUT_WR)
    chunks: list[bytes] = []
    size = 0
    with contextlib.suppress(ConnectionError):
        while chunk := await loop.sock_recv(channel, 65_536):
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                return None
            chunks.append(chunk)
    await process.wait()
    return b"".join(chunks)
