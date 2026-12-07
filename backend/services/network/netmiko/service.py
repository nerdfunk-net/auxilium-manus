"""Async Netmiko orchestration for workflow steps, backed by a DeviceSessionPool.

Every public method leaves the session in privileged-exec base state (config
mode always exited, no pending interactive prompts) before returning, so a
pooled session is always safe for a later step to reuse — see
doc/WORKFLOW-STEPS.md "Device sessions".
"""

from __future__ import annotations

import logging
from dataclasses import replace

from services.network.netmiko.connection import (
    DEFAULT_CONFIG_READ_TIMEOUT,
    DEFAULT_READ_TIMEOUT,
    CommandResult,
    ConfigResult,
    DeployResult,
    FileTransferResult,
    NetmikoConnectionError,
    NetmikoDeviceSession,
    RetryPolicy,
    serialize_command_output,
)
from services.network.netmiko.platform import resolve_netmiko_device_type
from services.network.netmiko.session_pool import DeviceSessionPool
from services.parsing.textfsm_templates import (
    NO_NTC_MATCH,
    CustomTemplates,
    parse_cli_outputs,
)

logger = logging.getLogger(__name__)


async def _parse_result(
    result: CommandResult, commands: list[str], device_type: str, templates: CustomTemplates
) -> CommandResult:
    """``result`` (raw text) with every parsable output replaced by its rows as JSON."""
    items = [(c, result.command_outputs[c]) for c in commands if c in result.command_outputs]
    parsed = await parse_cli_outputs(templates, device_type, items)
    outputs = dict(result.command_outputs)
    structured: list[str] = []
    errors: dict[str, str] = {}
    for (command, _), entry in zip(items, parsed, strict=True):
        if entry.rows is not None:
            outputs[command] = serialize_command_output(entry.rows)
            structured.append(command)
        elif entry.error and entry.error != NO_NTC_MATCH:
            errors[command] = entry.error
    return replace(
        result,
        command_outputs=outputs,
        output="\n".join(outputs[command] for command, _ in items),
        structured_commands=structured,
        parse_errors=errors,
        custom_commands=[c for (c, _), entry in zip(items, parsed, strict=True) if entry.custom],
    )


class NetmikoService:
    """Run Netmiko operations against a run-segment-scoped DeviceSessionPool."""

    def __init__(
        self, *, pool: DeviceSessionPool, custom_templates: CustomTemplates | None = None
    ) -> None:
        """``custom_templates``: the user's TextFSM templates. With them ``use_textfsm`` reads
        raw text from the device and parses it here; the result looks the same to the caller."""
        self._pool = pool
        self._custom_templates = custom_templates

    async def send_command(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        command: str,
        credential_reference: str,
        privileged: bool = True,
    ) -> CommandResult:
        return await self.send_commands(
            host=host,
            network_driver=network_driver,
            platform=platform,
            username=username,
            password=password,
            commands=[command],
            credential_reference=credential_reference,
            privileged=privileged,
        )

    async def send_commands(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        commands: list[str],
        credential_reference: str,
        privileged: bool = True,
        use_textfsm: bool = False,
        device_type: str | None = None,
        read_timeout: int | None = None,
        auto_confirm_prompts: bool = False,
        retry: RetryPolicy | None = None,
        fail_on_cli_error: bool = False,
        interrupt_on_timeout: bool = False,
    ) -> CommandResult:
        del privileged  # pooled sessions always connect privileged; see module docstring
        resolved_device_type = device_type or resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        # An interrupted command is never parsed (as without custom templates).
        templates = self._custom_templates if use_textfsm and not interrupt_on_timeout else None
        if templates is not None and auto_confirm_prompts:
            raise ValueError(
                "send_commands: use_textfsm and auto_confirm_prompts are mutually exclusive"
            )
        # Passed only when set, so a caller that does not use it is unchanged.
        extra = {"interrupt_on_timeout": True} if interrupt_on_timeout else {}

        def _op(session: NetmikoDeviceSession) -> CommandResult:
            return session.send_commands(
                commands,
                use_textfsm=use_textfsm and templates is None,
                read_timeout=read_timeout or DEFAULT_READ_TIMEOUT,
                auto_confirm_prompts=auto_confirm_prompts,
                fail_on_cli_error=fail_on_cli_error,
                **extra,
            )

        result = await self._pool.run_on_device(
            host=host,
            device_type=resolved_device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
            retry=retry,
        )
        if templates is None:
            return result
        return await _parse_result(result, commands, resolved_device_type, templates)

    async def deploy_config(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        commands: list[str],
        mode: str,
        write_config: bool,
        credential_reference: str,
        device_type: str | None = None,
        read_timeout: int | None = None,
        auto_confirm_prompts: bool = False,
        retry: RetryPolicy | None = None,
        fail_on_cli_error: bool = True,
    ) -> DeployResult:
        resolved_device_type = device_type or resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        def _op(session: NetmikoDeviceSession) -> DeployResult:
            result = session.deploy_config(
                commands,
                mode=mode,
                read_timeout=read_timeout or DEFAULT_READ_TIMEOUT,
                auto_confirm_prompts=auto_confirm_prompts,
                fail_on_cli_error=fail_on_cli_error,
            )
            if not result.success or not write_config:
                return result
            try:
                save_output = session.save_running_config()
                return DeployResult(
                    success=True,
                    config_output=result.config_output,
                    save_output=save_output,
                    confirmed_prompts=result.confirmed_prompts,
                )
            except NetmikoConnectionError as exc:
                return DeployResult(
                    success=False,
                    config_output=result.config_output,
                    confirmed_prompts=result.confirmed_prompts,
                    error=str(exc),
                    failure=exc.failure,
                )

        return await self._pool.run_on_device(
            host=host,
            device_type=resolved_device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
            retry=retry,
        )

    async def merge_config(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        source_filename: str,
        credential_reference: str,
        device_type: str | None = None,
        read_timeout: int | None = None,
        retry: RetryPolicy | None = None,
        fail_on_cli_error: bool = True,
    ) -> CommandResult:
        """Merge a partial config file already on the device into the running
        config via ``copy <source_filename> running-config`` (the merge-config
        step). Answers the ``Destination filename [running-config]? `` prompt and
        leaves the session at the base prompt -- see
        ``NetmikoDeviceSession.merge_running_config``.
        """
        resolved_device_type = device_type or resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        def _op(session: NetmikoDeviceSession) -> CommandResult:
            return session.merge_running_config(
                source_filename,
                read_timeout=read_timeout or DEFAULT_READ_TIMEOUT,
                fail_on_cli_error=fail_on_cli_error,
            )

        return await self._pool.run_on_device(
            host=host,
            device_type=resolved_device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
            retry=retry,
        )

    async def get_running_config(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        credential_reference: str,
    ) -> str:
        device_type = resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        def _op(session: NetmikoDeviceSession) -> str:
            return session.get_running_config()

        return await self._pool.run_on_device(
            host=host,
            device_type=device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
        )

    async def get_startup_config(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        credential_reference: str,
    ) -> str:
        device_type = resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        def _op(session: NetmikoDeviceSession) -> str:
            return session.get_startup_config()

        return await self._pool.run_on_device(
            host=host,
            device_type=device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
        )

    async def upload_file(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        local_path: str,
        dest_file: str,
        file_system: str,
        overwrite: bool,
        inline_transfer: bool,
        socket_timeout: float,
        credential_reference: str,
        device_type: str | None = None,
        verify_file: bool | None = None,
    ) -> FileTransferResult:
        resolved_device_type = device_type or resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        def _op(session: NetmikoDeviceSession) -> FileTransferResult:
            return session.upload_file(
                local_path=local_path,
                dest_file=dest_file,
                file_system=file_system,
                overwrite=overwrite,
                inline_transfer=inline_transfer,
                socket_timeout=socket_timeout,
                verify_file=verify_file,
            )

        return await self._pool.run_on_device(
            host=host,
            device_type=resolved_device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
        )

    async def test_login(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        credential_reference: str,
        device_type: str | None = None,
    ) -> bool:
        """Always opens a disposable SSH session to verify authentication.

        Existing pooled sessions for the same host are left untouched so a
        failed probe can still use them to roll back config. The probe
        session is disconnected before this method returns and is never
        reused. ``credential_reference`` is kept for call-site compatibility
        / logging only; the probe is not keyed and never enters the pool.
        """
        resolved_device_type = device_type or resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )

        return await self._pool.probe_login(
            host=host,
            device_type=resolved_device_type,
            username=username,
            password=password,
        )

    async def get_configs(
        self,
        *,
        host: str,
        network_driver: str | None,
        platform: str | None,
        username: str,
        password: str,
        credential_reference: str,
        include_running: bool = True,
        include_startup: bool = True,
        read_timeout: int | None = None,
        retry: RetryPolicy | None = None,
    ) -> ConfigResult:
        device_type = resolve_netmiko_device_type(
            network_driver=network_driver,
            platform=platform,
        )
        resolved_read_timeout = read_timeout or DEFAULT_CONFIG_READ_TIMEOUT

        def _op(session: NetmikoDeviceSession) -> ConfigResult:
            # The session method rejects a refused or empty show (C2-07).
            return session.get_configs(
                read_timeout=resolved_read_timeout,
                include_running=include_running,
                include_startup=include_startup,
            )

        return await self._pool.run_on_device(
            host=host,
            device_type=device_type,
            credential_reference=credential_reference,
            username=username,
            password=password,
            op=_op,
            retry=retry,
        )
