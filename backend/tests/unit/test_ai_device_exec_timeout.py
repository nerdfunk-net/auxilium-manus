"""A device run that outlives its budget (AT3-06): the session must still be closed.

The run goes through the real ``DeviceSessionPool`` in its disposable mode (the one the Netmiko
preview service uses) with a fake session whose command blocks past the budget.
"""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import patch

from services.ai_assistant import device_exec_service as ex
from services.ai_assistant.device_access import DeviceCommandOutput, ResolvedDevice
from services.network.netmiko.session_pool import DeviceSessionPool

DEVICE = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", "cisco_ios", "cisco_ios")


class BlockingSession:
    """Its command blocks until ``release`` is set, like a device that does not answer."""

    instances: list[BlockingSession] = []
    release = threading.Event()
    in_command = threading.Event()
    done = threading.Event()

    def __init__(self, **_: object) -> None:
        self.connected = False
        self.disconnects = 0
        BlockingSession.instances.append(self)

    def connect(self, **_: object) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.disconnects += 1
        self.connected = False
        BlockingSession.done.set()

    def send_command(self) -> str:
        BlockingSession.in_command.set()
        BlockingSession.release.wait(timeout=10)
        return "late output"


class PoolRunner:
    """The shape of ``NetmikoPreviewService.run_commands``: a throw-away pool, closed in finally."""

    async def run(self, device, commands, *, credential_id, user_id, network_driver=None):
        pool = DeviceSessionPool(max_workers=1, enabled=False)
        try:
            await pool.run_on_device(
                host=device.host,
                device_type="cisco_ios",
                credential_reference="credential:1",
                username="u",
                password="p",
                op=lambda session: session.send_command(),
            )
        finally:
            await pool.close()
        return DeviceCommandOutput(True, None, ())


async def _timed_out_run(monkeypatch) -> DeviceCommandOutput:
    for event in (BlockingSession.release, BlockingSession.in_command, BlockingSession.done):
        event.clear()
    BlockingSession.instances.clear()
    monkeypatch.setattr(ex, "run_budget_seconds", lambda *_: 0.2)
    executor = ex.DeviceCommandExecutor(resolver=None, runner=PoolRunner(), store=None)  # type: ignore[arg-type]
    with patch("services.network.netmiko.session_pool.NetmikoDeviceSession", BlockingSession):
        return await executor._run_within_budget(DEVICE, ["show version"], 1, 7, None)


def test_a_timed_out_run_is_reported_failed(monkeypatch) -> None:
    async def go() -> None:
        try:
            out = await _timed_out_run(monkeypatch)
            assert out.success is False
            assert "did not finish within 0.2 seconds" in (out.error or "")
        finally:
            BlockingSession.release.set()
            await asyncio.to_thread(BlockingSession.done.wait, 5)

    asyncio.run(go())


def test_the_session_of_a_timed_out_run_is_closed_when_its_thread_ends(monkeypatch) -> None:
    async def go() -> None:
        try:
            await _timed_out_run(monkeypatch)
            (session,) = BlockingSession.instances
            # The budget is over, the command still blocks: the thread is the only thing left.
            assert BlockingSession.in_command.is_set()
            assert session.connected is True
        finally:
            BlockingSession.release.set()
        assert await asyncio.to_thread(BlockingSession.done.wait, 5), "session never disconnected"
        assert session.disconnects == 1
        assert session.connected is False

    asyncio.run(go())
