"""Nautobot source operations — preview, field metadata, resolve, analyze."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

import service_factory
from core.auth import get_current_user, require_permission
from core.database import get_db
from core.domain_exceptions import (
    AccessDeniedError,
    DomainError,
    InvalidFilterInputError,
    NotFoundError,
)
from core.models.users import User
from core.rate_limit import rate_limited
from core.safe_http_errors import client_error_message, raise_internal_server_error
from dependencies import (
    get_inventory_service,
    nautobot_credentials_from_source_id,
    nautobot_credentials_from_source_ref,
)
from models.sources_nautobot import (
    DeviceAttributesRequest,
    DeviceIdsPreviewRequest,
    DeviceSearchRequest,
    DeviceSearchResponse,
    DeviceSummary,
    GroupsResponse,
    InventoryPreviewRequest,
    InventoryPreviewResponse,
    NautobotConfiguredSourcesResponse,
    NautobotContactListResponse,
    NautobotContactRoleListResponse,
    NautobotJobListResponse,
    NautobotJobSummary,
    NautobotJobVariable,
    NautobotJobVariablesResponse,
    NautobotLocationTypeListResponse,
    NautobotLocationTypeSummary,
    NautobotNamedObject,
    NautobotObjectResolveRequest,
    NautobotObjectResolveResponse,
    NautobotStatusListResponse,
    NautobotStatusSummary,
    NautobotTestConnectionRequest,
    NautobotTestConnectionResponse,
    RenameGroupRequest,
    RenameGroupResponse,
)
from services.nautobot.common.exceptions import (
    NautobotAPIError,
    NautobotValidationError,
)
from services.nautobot.contacts import NautobotContactsService
from services.nautobot.credentials import NautobotCredentials
from services.nautobot.credentials_bound_client import CredentialsBoundNautobotClient
from services.nautobot.devices.common import DeviceCommonService
from services.nautobot.devices.uuid_resolver import resolve_nautobot_uuid
from services.nautobot.jobs import NautobotJobsService
from services.nautobot.location_types import NautobotLocationTypesService
from services.nautobot.statuses import NautobotStatusesService, StatusContentType
from services.settings.settings_service import SettingsService
from services.sources.nautobot.connection import test_nautobot_connection
from services.sources.nautobot.evaluator import InventoryEvaluationError
from services.sources.nautobot.persistence_service import InventoryService
from services.sources.nautobot.source_service import NautobotSourceService

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/sources/nautobot",
    tags=["sources-nautobot"],
    dependencies=[Depends(require_permission("sources.nautobot", "read"))],
)


def _build_source_service(
    credentials: NautobotCredentials,
    persistence: InventoryService | None = None,
) -> NautobotSourceService:
    return NautobotSourceService(
        nautobot=service_factory.get_nautobot_app_service(),
        credentials=credentials,
        cache_service=service_factory.build_cache_service(),
        persistence_service=persistence,
    )


def _build_jobs_service(credentials: NautobotCredentials) -> NautobotJobsService:
    client = CredentialsBoundNautobotClient(service_factory.get_nautobot_app_service(), credentials)
    return NautobotJobsService(client)


def _build_location_types_service(
    credentials: NautobotCredentials,
) -> NautobotLocationTypesService:
    client = CredentialsBoundNautobotClient(service_factory.get_nautobot_app_service(), credentials)
    return NautobotLocationTypesService(client)


def _build_statuses_service(credentials: NautobotCredentials) -> NautobotStatusesService:
    client = CredentialsBoundNautobotClient(service_factory.get_nautobot_app_service(), credentials)
    return NautobotStatusesService(client)


def _build_device_common_service(credentials: NautobotCredentials) -> DeviceCommonService:
    client = CredentialsBoundNautobotClient(service_factory.get_nautobot_app_service(), credentials)
    return DeviceCommonService(client)


@router.post(
    "/test-connection",
    response_model=NautobotTestConnectionResponse,
    dependencies=[
        Depends(require_permission("sources.nautobot", "write")),
        Depends(rate_limited("nautobot-test-connection", attempts=10, window_seconds=60)),
    ],
)
async def test_connection(
    request: NautobotTestConnectionRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NautobotTestConnectionResponse:
    """Test Nautobot connectivity using form values or a saved source."""
    try:
        return await test_nautobot_connection(request, db)
    except NautobotValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except NautobotAPIError as exc:
        error_id = uuid.uuid4()
        logger.warning("Nautobot test connection failed (error_id=%s): %s", error_id, exc)
        return NautobotTestConnectionResponse(
            success=False,
            message=(
                f"Connection failed (ref: {error_id}). "
                "Check the URL, token, and network reachability."
            ),
        )
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(logger, "Nautobot test connection failed: ", exc)


@router.get("/configured-sources", response_model=NautobotConfiguredSourcesResponse)
def list_configured_sources(
    db: Session = Depends(get_db),
) -> NautobotConfiguredSourcesResponse:
    """The configured Nautobot sources with URL and readiness.

    ``sources.nautobot:read`` (the router's gate) is enough: a page that uses a source must
    be able to find it without ``settings:read``, which the ``viewer`` role does not hold.
    """
    return SettingsService(db).list_nautobot_source_summaries()


@router.get("/get-all-groups", response_model=GroupsResponse)
async def get_all_groups(
    current_user: User = Depends(get_current_user),
    persistence: InventoryService = Depends(get_inventory_service),
) -> GroupsResponse:
    try:
        groups = persistence.get_all_groups(current_user.username)
        return GroupsResponse(groups=groups)
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to fetch inventory groups: ", exc)


@router.post(
    "/rename-group",
    response_model=RenameGroupResponse,
    dependencies=[Depends(require_permission("sources.nautobot", "write"))],
)
async def rename_group(
    request: RenameGroupRequest,
    current_user: User = Depends(get_current_user),
    persistence: InventoryService = Depends(get_inventory_service),
) -> RenameGroupResponse:
    try:
        result = persistence.rename_group(
            old_path=request.old_path,
            new_name=request.new_name,
            username=current_user.username,
        )
        return RenameGroupResponse(
            updated_count=result["updated_count"],
            new_path=result["new_path"],
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=client_error_message(exc)
        ) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to rename group: ", exc)


@router.post("/preview", response_model=InventoryPreviewResponse)
async def preview_inventory(
    request: InventoryPreviewRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InventoryPreviewResponse:
    credentials = nautobot_credentials_from_source_ref(request, db)
    source_service = _build_source_service(credentials)
    try:
        if not request.operations:
            return InventoryPreviewResponse(
                devices=[],
                total_count=0,
                operations_executed=0,
            )
        # strict, like a run: a failed condition inside a NOT group excludes nothing, so a
        # degraded preview would show more devices than the filter allows.
        devices, operations_count = await source_service.preview_inventory(
            request.operations, strict=True
        )
        return InventoryPreviewResponse(
            devices=devices,
            total_count=len(devices),
            operations_executed=operations_count,
        )
    except InventoryEvaluationError as exc:
        # Its message names only the field and operator.
        raise InvalidFilterInputError(str(exc)) from exc
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to preview Nautobot source: ", exc)


@router.post("/preview-device-ids", response_model=InventoryPreviewResponse)
async def preview_device_ids(
    request: DeviceIdsPreviewRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InventoryPreviewResponse:
    """Preview an explicit, static list of device IDs (Selection Mode inventories)."""
    credentials = nautobot_credentials_from_source_ref(request, db)
    source_service = _build_source_service(credentials)
    try:
        if not request.device_ids:
            return InventoryPreviewResponse(devices=[], total_count=0, operations_executed=0)
        devices = await source_service.resolve_devices_by_ids(request.device_ids)
        return InventoryPreviewResponse(
            devices=devices,
            total_count=len(devices),
            operations_executed=0,
        )
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to preview device IDs: ", exc)


@router.post("/devices/search", response_model=DeviceSearchResponse)
async def search_devices(
    request: DeviceSearchRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DeviceSearchResponse:
    credentials = nautobot_credentials_from_source_ref(request, db)
    source_service = _build_source_service(credentials)
    try:
        devices = await source_service.search_devices_by_name(request.search, request.limit)
        return DeviceSearchResponse(
            devices=[
                DeviceSummary(
                    id=device.id,
                    name=device.name,
                    primary_ip4=device.primary_ip4,
                    platform=device.platform,
                    network_driver=device.platform_network_driver,
                )
                for device in devices
            ]
        )
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to search Nautobot devices: ", exc)


@router.post("/resolve-object", response_model=NautobotObjectResolveResponse)
async def resolve_object(
    request: NautobotObjectResolveRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NautobotObjectResolveResponse:
    """Resolve a name to its Nautobot UUID — used by the step config UI's "Test resolve"."""
    credentials = nautobot_credentials_from_source_ref(request, db)
    common = _build_device_common_service(credentials)
    try:
        object_id = await resolve_nautobot_uuid(
            common, request.resource_type, request.value, content_type=request.content_type
        )
        return NautobotObjectResolveResponse(resolved=True, id=object_id)
    except ValueError:
        return NautobotObjectResolveResponse(resolved=False)
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to resolve Nautobot object: ", exc)


@router.post("/devices/attributes")
async def get_device_attributes(
    request: DeviceAttributesRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    credentials = nautobot_credentials_from_source_ref(request, db)
    source_service = _build_source_service(credentials)
    try:
        return await source_service.get_device_attributes(
            request.device_id, request.list_of_attributes
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=client_error_message(exc)
        ) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to fetch device attributes: ", exc)


@router.get("/field-options")
async def get_field_options(_: User = Depends(get_current_user)) -> dict:
    return {
        "fields": [
            # Selects every device; combine with other conditions to build "all but ...".
            {"value": "all_devices", "label": "All Devices"},
            {"value": "name", "label": "Device Name"},
            {"value": "location", "label": "Location"},
            {"value": "role", "label": "Role"},
            {"value": "status", "label": "Status"},
            {"value": "tag", "label": "Tag"},
            {"value": "tenant", "label": "Tenant"},
            {"value": "contact_team", "label": "Contact / Team"},
            {"value": "device_type", "label": "Device Type"},
            {"value": "manufacturer", "label": "Manufacturer"},
            {"value": "platform", "label": "Platform"},
            {"value": "has_primary", "label": "Has Primary"},
            {"value": "ip_prefix", "label": "IP Prefix"},
            {"value": "primary_prefix", "label": "Primary Prefix"},
            {"value": "custom_fields", "label": "Custom Fields..."},
        ],
        "operators": [
            {"value": "equals", "label": "Equals"},
            {"value": "not_equals", "label": "Not Equals"},
            {"value": "contains", "label": "Contains"},
            {"value": "not_contains", "label": "Not Contains"},
        ],
        "logical_operations": [
            {"value": "AND", "label": "AND"},
            {"value": "OR", "label": "OR"},
            {"value": "NOT", "label": "NOT"},
        ],
    }


@router.get("/custom-fields")
async def get_custom_fields(
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        source_service = _build_source_service(credentials)
        custom_fields = await source_service.get_custom_fields(strict=True)
        return {"custom_fields": custom_fields}
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to get custom fields: ", exc)


_contacts_budget = rate_limited("nautobot-contacts", attempts=30, window_seconds=60)


def _field_values_budget(field_name: str, current_user: User = Depends(get_current_user)) -> None:
    if field_name == "contact_team":
        _contacts_budget(current_user)


@router.get("/field-values/{field_name}", dependencies=[Depends(_field_values_budget)])
async def get_field_values(
    field_name: str,
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> dict:
    try:
        source_service = _build_source_service(credentials)
        field_values = await source_service.get_field_values(field_name)
        return {
            "field": field_name,
            "values": field_values,
            "input_type": "select" if field_values else "text",
        }
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to get field values: ", exc)


@router.get("/jobs", response_model=NautobotJobListResponse)
async def list_jobs(
    enabled_only: bool = True,
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotJobListResponse:
    try:
        jobs = await _build_jobs_service(credentials).list_jobs(enabled_only=enabled_only)
        return NautobotJobListResponse(
            jobs=[
                NautobotJobSummary(
                    id=str(job.get("id")),
                    name=str(job.get("name") or job.get("module_name") or job.get("id")),
                    module_name=job.get("module_name"),
                    grouping=job.get("grouping"),
                    enabled=bool(job.get("enabled", True)),
                    description=job.get("description") or None,
                )
                for job in jobs
            ]
        )
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list Nautobot jobs: ", exc)


@router.get(
    "/location-types",
    response_model=NautobotLocationTypeListResponse,
    dependencies=[Depends(rate_limited("nautobot-location-types", attempts=30, window_seconds=60))],
)
async def list_location_types(
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotLocationTypeListResponse:
    try:
        raw = await _build_location_types_service(credentials).list_location_types()
        items = []
        for entry in raw:
            parent = entry.get("parent")
            name = str(entry.get("name") or "")
            if not name or not entry.get("id"):
                continue
            items.append(
                NautobotLocationTypeSummary(
                    id=str(entry.get("id")),
                    name=name,
                    display=str(entry.get("display") or name),
                    parent_name=(
                        str(parent["name"])
                        if isinstance(parent, dict) and parent.get("name")
                        else None
                    ),
                    nestable=bool(entry.get("nestable", False)),
                )
            )
        return NautobotLocationTypeListResponse(location_types=items)
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list Nautobot location types: ", exc)


@router.get(
    "/statuses",
    response_model=NautobotStatusListResponse,
    dependencies=[Depends(rate_limited("nautobot-statuses", attempts=30, window_seconds=60))],
)
async def list_statuses(
    content_type: StatusContentType = "ipam.ipaddress",
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotStatusListResponse:
    try:
        raw = await _build_statuses_service(credentials).list_statuses(content_type)
        return NautobotStatusListResponse(
            statuses=[
                NautobotStatusSummary(id=str(entry["id"]), name=str(entry["name"]))
                for entry in raw
                if entry.get("id") and entry.get("name")
            ]
        )
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list Nautobot statuses: ", exc)


def _build_contacts_service(credentials: NautobotCredentials) -> NautobotContactsService:
    client = CredentialsBoundNautobotClient(service_factory.get_nautobot_app_service(), credentials)
    return NautobotContactsService(client)


def _named_objects(raw: list[dict]) -> list[NautobotNamedObject]:
    return [
        NautobotNamedObject(id=str(entry["id"]), name=str(entry["name"]))
        for entry in raw
        if entry.get("id") and entry.get("name")
    ]


@router.get(
    "/contacts",
    response_model=NautobotContactListResponse,
    dependencies=[Depends(rate_limited("nautobot-contacts", attempts=30, window_seconds=60))],
)
async def list_contacts(
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotContactListResponse:
    """The contacts and teams that can be assigned to a device (names only)."""
    try:
        service = _build_contacts_service(credentials)
        return NautobotContactListResponse(
            contacts=_named_objects(await service.list_contacts()),
            teams=_named_objects(await service.list_teams()),
        )
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list Nautobot contacts: ", exc)


@router.get(
    "/contact-roles",
    response_model=NautobotContactRoleListResponse,
    dependencies=[Depends(rate_limited("nautobot-contact-roles", attempts=30, window_seconds=60))],
)
async def list_contact_roles(
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotContactRoleListResponse:
    try:
        raw = await _build_contacts_service(credentials).list_roles()
        return NautobotContactRoleListResponse(roles=_named_objects(raw))
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list Nautobot contact roles: ", exc)


@router.get("/jobs/{job_id}/variables", response_model=NautobotJobVariablesResponse)
async def get_job_variables(
    job_id: uuid.UUID,
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    _: User = Depends(get_current_user),
) -> NautobotJobVariablesResponse:
    try:
        variables = await _build_jobs_service(credentials).get_job_variables(str(job_id))
        return NautobotJobVariablesResponse(
            variables=[NautobotJobVariable(**variable) for variable in variables]
        )
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to get Nautobot job variables: ", exc)


@router.get("/{inventory_id}/devices", response_model=InventoryPreviewResponse)
async def get_inventory_devices(
    inventory_id: int,
    credentials: NautobotCredentials = Depends(nautobot_credentials_from_source_id),
    current_user: User = Depends(get_current_user),
    persistence: InventoryService = Depends(get_inventory_service),
) -> InventoryPreviewResponse:
    """Resolve a saved inventory (either type) to full DeviceInfo records."""
    try:
        inventory = persistence.get_inventory(inventory_id, username=current_user.username)
        if not inventory:
            raise NotFoundError(f"Inventory with ID {inventory_id} not found")

        source_service = _build_source_service(credentials, persistence)
        return await source_service.resolve_saved_inventory_devices(inventory)
    except InventoryEvaluationError as exc:
        raise InvalidFilterInputError(str(exc)) from exc
    except ValidationError as exc:
        # A stored condition the model no longer accepts (saved before it was checked).
        raise InvalidFilterInputError(client_error_message(exc)) from exc
    except PermissionError as exc:
        raise AccessDeniedError(str(exc)) from exc
    except DomainError:
        raise
    except Exception as exc:
        raise_internal_server_error(
            logger,
            "Failed to resolve inventory devices",
            exc,
            extra={"inventory_id": inventory_id},
        )
