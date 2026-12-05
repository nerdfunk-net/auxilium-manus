"""What the ACI tool modules share: the reader key, the budget costs, the common inputs and the
``Controller`` of the family (its fixed sentences and failure wording).

The four ``aci_*_tools`` modules import from here and not from one another, so
``aci_tools.build_aci_tools`` can name its siblings at module level.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from services.aci.common.exceptions import (
    AciAuthError,
    AciError,
    AciNotFoundError,
    AciRateLimitError,
    AciTooManyDevicesError,
)
from services.ai_assistant.aci_reader import (
    AciAccessError,
    AciNotConfiguredError,
    AciSourcesUnusableError,
)
from services.ai_assistant.tools.base import ToolOutput
from services.ai_assistant.tools.controller_common import Controller
from services.ai_assistant.tools.output import no_access

ACI_READER_KEY = "aci_reader"
# What a call costs in the reader's budget (``aci_reader.BUDGET``), per APIC it reads: one slot
# per call is right for a cached or single read, but a leaf walk (include_deployed_on: up to 50
# leaves, three class reads each), a full subnet read or a call that asks for many facts puts
# many requests on the APIC.
COST_FULL_SUBNET_READ = 2
COST_LEAF_WALK = 5

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

_NOT_CONFIGURED = ToolOutput(
    "No Cisco ACI source is configured. Tell the user that an administrator must add one under "
    "Settings -> Sources; do not guess ACI data.",
    is_error=True,
)
_UNUSABLE = ToolOutput(
    "Cisco ACI sources are configured but none is usable (credentials or settings fail). Tell "
    "the user to check the sources under Settings -> Sources; do not guess ACI data.",
    is_error=True,
)
_RATE_LIMITED = ToolOutput(
    "Too many ACI reads in a short time (each APIC a question reads counts against the "
    "budget); ask the user to try again in a minute.",
    is_error=True,
)
_NO_ACCESS = no_access("You cannot read ACI data here (the user lacks the permission).")


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceInput(_Input):
    source: Text | None = Field(None, description="ACI source id; omit to search every source")


# -- errors --------------------------------------------------------------------------------


def failure_sentence(exc: BaseException) -> str:
    """A short, fixed sentence for a failed call; never text from the response."""
    if isinstance(exc, AciAuthError):
        return "The APIC rejected the credentials of this source (check the source)."
    if isinstance(exc, AciTooManyDevicesError) or getattr(exc, "code", None) == "too_many_objects":
        return "Too many objects match; narrow the lookup (a tenant, profile or EPG)."
    if getattr(exc, "code", None) == "unsafe_endpoint_dn":
        return "The APIC returned an endpoint name this tool cannot query safely."
    if isinstance(exc, AciRateLimitError):
        return "The APIC is rate limiting requests; try again later."
    if isinstance(exc, AciNotFoundError):
        return "The APIC does not know this resource."
    if isinstance(exc, AciError):
        return "The APIC did not answer as expected."
    return "The APIC could not be reached."


_SOURCE_ERRORS = (AciError, TimeoutError, OSError)

#: The family's reader key, reader errors and fixed sentences (``controller_common``).
ACI = Controller(
    reader_key=ACI_READER_KEY,
    audit_kind="aci",
    subject="The ACI fabric",
    access_error=AciAccessError,
    not_configured_error=AciNotConfiguredError,
    unusable_error=AciSourcesUnusableError,
    not_configured=_NOT_CONFIGURED,
    unusable=_UNUSABLE,
    no_access=_NO_ACCESS,
    rate_limited=_RATE_LIMITED,
    unknown_source="No usable ACI source '{only}'.",
    failure_sentence=failure_sentence,
    source_errors=_SOURCE_ERRORS,
)
