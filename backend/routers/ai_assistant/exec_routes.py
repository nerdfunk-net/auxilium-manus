"""The confirm routes of the proposal cards: device commands, released workflow runs, reports.

Each verifies its signed token (``services/ai_assistant/signed_token.py``) and runs as the user.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import Depends, HTTPException, status

from core.auth import get_current_user, require_permission
from core.config import settings
from core.domain_exceptions import DomainError
from core.models.users import User
from core.rate_limit import rate_limited
from core.safe_http_errors import raise_internal_server_error
from models.ai_assistant import (
    CommandParseError,
    DeviceCommandConfirmRequest,
    DeviceCommandResponse,
    ReportGenerateRequest,
    ReportGenerateResponse,
    WorkflowRunConfirmRequest,
    WorkflowRunConfirmResponse,
)
from routers.ai_assistant.api import router
from routers.ai_assistant.deps import (
    ASSISTANT_ENABLED,
    OPERATOR,
    USE,
    get_ai_settings_service,
    raise_http,
)
from services.ai_assistant.command_policy import CommandNotAllowedError
from services.ai_assistant.device_access import (
    DbDeviceCommandRunner,
    DbDeviceResolver,
    DeviceAccessDeniedError,
    DeviceAccessError,
    DeviceAmbiguousError,
    DeviceNoAddressError,
    DeviceNotFoundError,
    DeviceUnsupportedPlatformError,
)
from services.ai_assistant.device_exec_service import (
    DeviceChangedError,
    DeviceCommandExecutor,
    InvalidConfirmationError,
    SecretsUnavailableError,
    TooManyRunsError,
)
from services.ai_assistant.exceptions import AiAssistantError
from services.ai_assistant.released_run_builder import ReleasedRunError
from services.ai_assistant.released_workflow_reader import (
    DbReleasedWorkflowReader,
    ReleasedWorkflowAccessError,
)
from services.ai_assistant.report_run_exec import ReportRunExecutor
from services.ai_assistant.report_run_token import InvalidReportTokenError
from services.ai_assistant.results.factory import get_result_store
from services.ai_assistant.settings_service import AiSettingsService
from services.ai_assistant.token_once import ConfirmationStoreUnavailableError
from services.ai_assistant.workflow_run_exec import WorkflowRunExecutor
from services.ai_assistant.workflow_run_token import InvalidRunTokenError
from services.reports.report_service import InvalidReportError

logger = logging.getLogger(__name__)


# -- confirmed device commands (doc/AI_TOOL_CHAIN.md §29) -------------------------------------


def require_device_commands_enabled() -> None:
    """The operator switch ``AI_DEVICE_COMMANDS_ENABLED``: off means the route does not exist."""
    if not settings.ai_device_commands_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


# Each confirmed run opens an SSH session; the budget matches the Netmiko preview API.
_DEVICE_BUDGET = rate_limited("ai-device-command", attempts=10, window_seconds=60)

_DEVICE_ERRORS: tuple[tuple[type[Exception], int, str, str], ...] = (
    (
        InvalidConfirmationError,
        status.HTTP_400_BAD_REQUEST,
        "invalid_confirmation",
        "This confirmation expired or is not valid. Ask the assistant again.",
    ),
    (
        DeviceChangedError,
        status.HTTP_409_CONFLICT,
        "device_changed",
        "The device name no longer points at the device that was shown. Ask again.",
    ),
    (
        TooManyRunsError,
        status.HTTP_429_TOO_MANY_REQUESTS,
        "too_many_runs",
        "You already have device commands running. Wait for them to finish.",
    ),
    (
        SecretsUnavailableError,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "secrets_unavailable",
        "The output cannot be scrubbed safely right now, so nothing was run. Try again later.",
    ),
)
_DEVICE_ACCESS_ERRORS: tuple[tuple[type[DeviceAccessError], int, str], ...] = (
    (DeviceAccessDeniedError, status.HTTP_403_FORBIDDEN, "device_access_denied"),
    (DeviceNotFoundError, status.HTTP_404_NOT_FOUND, "device_not_found"),
    (DeviceAmbiguousError, status.HTTP_409_CONFLICT, "device_ambiguous"),
    (DeviceNoAddressError, status.HTTP_409_CONFLICT, "device_no_address"),
    (DeviceUnsupportedPlatformError, status.HTTP_409_CONFLICT, "device_platform_unsupported"),
)


def get_device_executor(current_user: User = Depends(get_current_user)) -> DeviceCommandExecutor:
    return DeviceCommandExecutor(
        DbDeviceResolver(current_user.id), DbDeviceCommandRunner(), get_result_store()
    )


def _device_http_error(exc: Exception) -> HTTPException | None:
    for kind, code_status, code, message in _DEVICE_ERRORS:
        if isinstance(exc, kind):
            return HTTPException(status_code=code_status, detail={"code": code, "message": message})
    for access_kind, code_status, code in _DEVICE_ACCESS_ERRORS:
        if isinstance(exc, access_kind):
            return HTTPException(
                status_code=code_status, detail={"code": code, "message": str(exc)}
            )
    if isinstance(exc, CommandNotAllowedError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "command_not_allowed", "message": str(exc)},
        )
    return None


@router.post(
    "/exec/device-command",
    response_model=DeviceCommandResponse,
    dependencies=[
        OPERATOR,
        Depends(require_device_commands_enabled),
        USE,
        Depends(require_permission("netmiko", "execute")),
        Depends(_DEVICE_BUDGET),
    ],
)
async def confirm_device_command(
    body: DeviceCommandConfirmRequest,
    current_user: User = Depends(get_current_user),
    executor: DeviceCommandExecutor = Depends(get_device_executor),
    service: AiSettingsService = Depends(get_ai_settings_service),
) -> DeviceCommandResponse:
    """The user clicked Run on a proposed device command.

    The device and commands come from the signed token, the SSH credential from the body (and is
    checked against the user's own credentials). Everything is verified again here.
    """
    # The card is offered only with the content opt-in, and a token lives for ten minutes: turning
    # sharing off in between must stop the run (no SSH session, nothing stored), not only the offer.
    try:
        config = await asyncio.to_thread(service.require_runtime_config, current_user.id)
    except AiAssistantError as exc:
        raise_http(exc)
    if not config.sharing.content:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "content_sharing_off",
                "message": "Sharing run and device content with the assistant is switched off.",
            },
        )
    try:
        result = await executor.execute(
            user_id=current_user.id,
            token=body.token,
            credential_id=body.credential_id,
            network_driver=body.network_driver,
        )
    except DomainError:
        raise
    except Exception as exc:
        mapped = _device_http_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise_internal_server_error(logger, "Failed to run the device command", exc)
    return DeviceCommandResponse(
        success=result.success,
        error=result.error,
        device_name=result.device_name,
        commands=list(result.commands),
        output=result.output,
        truncated=result.truncated,
        handle=result.handle,
        parser=result.parser,
        parsed_handle=result.parsed_handle,
        parsed_text=result.parsed_text,
        parse_errors=[
            CommandParseError(command=command, error=error)
            for command, error in result.parse_errors
        ],
    )


# -- confirmed workflow runs (doc/AI_TOOL_CHAIN.md §16) ----------------------------------------

# Each confirmed start creates a run; the budget bounds a loop of proposals and clicks.
_WORKFLOW_START_BUDGET = rate_limited("ai-workflow-start", attempts=10, window_seconds=60)


def get_workflow_run_executor(
    current_user: User = Depends(get_current_user),
) -> WorkflowRunExecutor:
    return WorkflowRunExecutor(DbReleasedWorkflowReader(current_user.id))


@router.post(
    "/exec/workflow-run",
    response_model=WorkflowRunConfirmResponse,
    dependencies=[
        OPERATOR,
        USE,
        ASSISTANT_ENABLED,
        Depends(require_permission("workflows", "execute")),
        Depends(_WORKFLOW_START_BUDGET),
    ],
)
async def confirm_workflow_run(
    body: WorkflowRunConfirmRequest,
    current_user: User = Depends(get_current_user),
    executor: WorkflowRunExecutor = Depends(get_workflow_run_executor),
) -> WorkflowRunConfirmResponse:
    """The user clicked Run on a proposed workflow run.

    Workflow, inputs and devices come from the signed token. The run starts as the user, and only
    while the workflow is still released.
    """
    try:
        started = await executor.execute(
            user_id=current_user.id,
            token=body.token,
            credentials=body.credentials,
            free_ip_driver=body.free_ip_driver,
        )
    except InvalidRunTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_confirmation",
                "message": "This confirmation expired or is not valid. Ask the assistant again.",
            },
        ) from exc
    except ReleasedWorkflowAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "workflow_not_released", "message": str(exc)},
        ) from exc
    except ConfirmationStoreUnavailableError as exc:
        # Fail closed: a start that cannot be recorded as used is not started.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "confirmation_unavailable",
                "message": "The workflow could not be confirmed right now. Try again shortly.",
            },
        ) from exc
    except ReleasedRunError as exc:
        # The message is written by us (no exception text from a deeper layer).
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_workflow_start", "message": str(exc)},
        ) from exc
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to start the workflow run", exc)
    return WorkflowRunConfirmResponse(run_id=started.run_id, workflow_id=started.workflow_id)


# -- confirmed reports (doc/AI_TOOL_CHAIN.md §53) ----------------------------------------------

# Each confirmed report runs its queries (Nautobot reads can take seconds); bound a click loop.
_REPORT_GENERATE_BUDGET = rate_limited("ai-report-generate", attempts=10, window_seconds=60)


def get_report_run_executor() -> ReportRunExecutor:
    return ReportRunExecutor()


@router.post(
    "/exec/report-generate",
    response_model=ReportGenerateResponse,
    dependencies=[
        OPERATOR,
        USE,
        ASSISTANT_ENABLED,
        Depends(require_permission("reports", "write")),
        Depends(_REPORT_GENERATE_BUDGET),
    ],
)
async def confirm_report_generate(
    body: ReportGenerateRequest,
    current_user: User = Depends(get_current_user),
    executor: ReportRunExecutor = Depends(get_report_run_executor),
) -> ReportGenerateResponse:
    """The user clicked Generate on a proposed report.

    The report comes from the signed token. It runs as the user and is stored as a snapshot
    without a saved report; the card then offers the snapshot, its PDF and its data.
    """
    try:
        generated = await asyncio.to_thread(
            executor.execute,
            user_id=current_user.id,
            actor_name=current_user.username,
            token=body.token,
        )
    except InvalidReportTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_confirmation",
                "message": "This confirmation expired or is not valid. Ask the assistant again.",
            },
        ) from exc
    except InvalidReportError as exc:
        # The message is written by the report service (no exception text from a deeper layer).
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_report", "message": str(exc)},
        ) from exc
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to generate the report", exc)
    return ReportGenerateResponse(
        snapshot_id=generated.snapshot_id,
        name=generated.name,
        status=generated.status,
        sections_failed=generated.sections_failed,
    )
