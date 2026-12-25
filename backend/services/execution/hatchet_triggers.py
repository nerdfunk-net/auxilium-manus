"""Registering and removing Hatchet cron / one-time triggers, for workflow and report schedules.

The client is passed in by the caller (each service holds its own ``hatchet`` name).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from hatchet_sdk import Hatchet
from hatchet_sdk.clients.rest.exceptions import NotFoundError as HatchetNotFoundError
from hatchet_sdk.clients.rest.exceptions import RestTransportError, ServiceException
from pydantic import ValidationError

from core.domain_exceptions import DomainError, ValidationFailedError
from core.safe_http_errors import raise_internal_server_error
from services.execution.dispatch_breaker import ENGINE_UNAVAILABLE_MESSAGE

logger = logging.getLogger(__name__)


def validate_timing(
    schedule_type: str, cron_expression: str | None, run_at: datetime | None
) -> None:
    if schedule_type == "cron":
        if not cron_expression:
            raise ValidationFailedError("cron_expression is required for a recurring schedule")
    else:
        if run_at is None:
            raise ValidationFailedError("run_at is required for a one-time schedule")
        if run_at <= datetime.now(UTC):
            raise ValidationFailedError("run_at must be in the future")


def create_trigger(
    client: Hatchet,
    *,
    workflow_name: str,
    cron_name: str,
    schedule_type: str,
    cron_expression: str | None,
    run_at: datetime | None,
    trigger_input: dict[str, Any],
    metadata: dict[str, Any],
    label: str,
) -> tuple[str | None, str | None]:
    """Register one trigger and return ``(cron_id, scheduled_id)``; one of them is ``None``."""
    try:
        if schedule_type == "cron":
            result = client.crons.create(
                workflow_name=workflow_name,
                cron_name=cron_name,
                expression=cron_expression or "",
                input=trigger_input,
                additional_metadata=metadata,
            )
            return str(result.id), None
        if run_at is None:
            raise ValidationFailedError("run_at is required for a one-time schedule")
        result = client.scheduled.create(
            workflow_name=workflow_name,
            trigger_at=run_at,
            input=trigger_input,
            additional_metadata=metadata,
        )
        return None, str(result.id)
    except ValidationError as exc:
        # The engine SDK validated the request; its raw text names library classes and echoes
        # input values, so only the field and the rule reach the user. The rest is logged.
        logger.warning("Hatchet SDK rejected the schedule for %s: %s", label, exc)
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise ValidationFailedError(f"Invalid schedule configuration ({problems})") from exc
    except DomainError:
        raise
    except (RestTransportError, ServiceException) as exc:
        # O4-09: the engine cannot be reached (or answered 5xx): the same 503 and message as a
        # manual trigger gets, not a generic 500.
        raise_internal_server_error(
            logger,
            f"Hatchet unavailable while registering a schedule for {label}",
            exc,
            status_code=503,
            public_message=ENGINE_UNAVAILABLE_MESSAGE,
        )
    except Exception as exc:
        raise_internal_server_error(logger, f"Failed to register Hatchet schedule for {label}", exc)


def delete_trigger(
    client: Hatchet,
    cron_id: str | None,
    scheduled_id: str | None,
    *,
    best_effort: bool,
    label: str,
) -> bool:
    """Removal of a Hatchet cron/scheduled entry by id.

    A 404 means Hatchet already has no such entry (a consumed one-time trigger, an entry lost
    across a Hatchet restart, a double delete): the desired end state, so it is logged and
    ignored. With ``best_effort`` any other failure is only logged and ``False`` is returned.
    """
    try:
        if cron_id:
            client.crons.delete(cron_id)
        if scheduled_id:
            client.scheduled.delete(scheduled_id)
    except HatchetNotFoundError:
        logger.info("Hatchet schedule entry already gone for %s", label)
    except Exception as exc:
        if best_effort:
            logger.warning(
                "Could not remove old Hatchet schedule entry cron_id=%s scheduled_id=%s: %s",
                cron_id,
                scheduled_id,
                type(exc).__name__,
            )
            return False
        raise_internal_server_error(logger, f"Failed to remove Hatchet schedule for {label}", exc)
    return True
