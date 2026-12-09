"""The work behind the two handlers (kept out of ``handlers/`` so it is importable in tests)."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from checkmk_sync import masking, service
from checkmk_sync.mapping_config import ConfigService, get_config_service
from checkmk_sync.masking import MASK, secret_key
from manus_agent.checkmk_config import AgentConfig
from manus_agent.nautobot import fetch_device, validate_device_id

logger = logging.getLogger(__name__)

# Used when checkmk_queries.yaml has no ``get_device_normalized`` entry.
DEFAULT_QUERY = """
query getDevice($deviceId: ID!) {
  device(id: $deviceId) {
    id name
    primary_ip4 { address }
    location { name location_type { name }
      parent { name location_type { name }
        parent { name location_type { name } } } }
    role { name }
    device_type { model manufacturer { name } }
    platform { name }
    status { name }
    _custom_field_data
    tags { name }
  }
}
"""
# The step output of one value is capped by the app (STEP_OUTPUT_VALUE_MAX_BYTES, 64 KiB).
MAX_DIFF_BYTES = 40_000


def connection(config: AgentConfig) -> service.Connection:
    cmk = config.checkmk
    return service.Connection(
        cmk.url, cmk.site, cmk.username, cmk.password, cmk.verify_ssl, cmk.timeout_seconds
    )


def device_id_from(inputs: dict[str, Any], params: dict[str, Any]) -> str:
    """The Nautobot device id: the attribute named by ``params.device_id_attribute``, else the only one."""
    attributes = inputs.get("attributes") or {}
    name = params.get("device_id_attribute")
    if name is not None:
        if not isinstance(name, str) or name not in attributes:
            raise ValueError("the attribute named by device_id_attribute was not sent")
        return validate_device_id(attributes[name])
    if len(attributes) != 1:
        raise ValueError(
            "send exactly one attribute: the Nautobot device id (for example nautobot.id)"
        )
    return validate_device_id(next(iter(attributes.values())))


def _query(mapping: ConfigService) -> str:
    return mapping.get_query("get_device_normalized") or DEFAULT_QUERY


def _log_request(handler: str, device: dict[str, Any], normalized: dict[str, Any]) -> None:
    """INFO lines per request (``docker logs -f``): the Nautobot side, secrets masked.

    ``NAUTOBOT normalized`` is what the mapping made of the device (what would be sent to CheckMK);
    ``NAUTOBOT raw`` is the device as the GraphQL query returned it (INFO in development, else DEBUG).
    """
    logger.info(
        "%s NAUTOBOT normalized host=%s rule=%s folder=%s attributes=%s",
        handler,
        normalized["internal"].get("hostname"),
        (normalized["internal"].get("matched_rule") or {}).get("filename"),
        normalized.get("folder"),
        json.dumps(_mask(normalized.get("attributes", {})), default=str, sort_keys=True),
    )
    logger.log(
        logging.INFO if masking.reveal_secrets() else logging.DEBUG,
        "%s NAUTOBOT raw device=%s",
        handler,
        json.dumps(_mask(device), default=str, sort_keys=True),
    )


async def _normalized(config: AgentConfig, device_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(nautobot device, normalized config)``."""
    mapping = get_config_service()
    device = await fetch_device(config.nautobot, _query(mapping), device_id)
    return device, await asyncio.to_thread(service.normalize, device)


def _mask(value: Any) -> Any:
    """A copy with the value of every secret-looking key replaced (any depth)."""
    if isinstance(value, dict):
        return {k: (MASK if secret_key(str(k)) else _mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def _debug(
    params: dict[str, Any], device: dict[str, Any], normalized: dict[str, Any]
) -> dict[str, Any] | None:
    """What the agent saw and will send to CheckMK (``params.debug: true``), secrets masked.

    ``nautobot_device`` is the device as the GraphQL query returned it (the fields the mapping can
    use, for example ``location.name`` or ``_custom_field_data.net``); ``checkmk_attributes`` is
    the folder and host attributes the mapping produced. Dropped first when too large.
    """
    if not params.get("debug", False):
        return None
    info: dict[str, Any] = {
        "matched_rule": normalized["internal"].get("matched_rule"),
        "folder": normalized.get("folder"),
        "checkmk_attributes": _mask(normalized.get("attributes", {})),
        "checkmk_attribute_names": sorted(normalized.get("attributes", {})),
        "nautobot_device": _mask(device),
    }
    if len(json.dumps(info, default=str)) > MAX_DIFF_BYTES:
        info.pop("nautobot_device")
    if len(json.dumps(info, default=str)) > MAX_DIFF_BYTES:
        info.pop("checkmk_attributes")
        info["truncated"] = True
    return info


def _check_debug(params: dict[str, Any]) -> None:
    if "debug" in params and not isinstance(params["debug"], bool):
        raise ValueError("param debug must be true or false")


def _fit(diff: list[str]) -> tuple[list[str], bool]:
    """Cut the list so its JSON stays below ``MAX_DIFF_BYTES``."""
    kept: list[str] = []
    size = 2
    for line in diff:
        size += len(json.dumps(line)) + 2
        if size > MAX_DIFF_BYTES:
            return kept, True
        kept.append(line)
    return kept, False


async def compare_device(
    config: AgentConfig, params: dict[str, Any], inputs: dict[str, Any]
) -> dict[str, Any]:
    _check_debug(params)
    device_id = device_id_from(inputs, params)
    device, normalized = await _normalized(config, device_id)
    _log_request("compare_device", device, normalized)
    client = service.build_client(connection(config))
    result = await asyncio.to_thread(service.compare, normalized, client)
    debug = _debug(params, device, normalized)
    if debug is not None:
        result["debug"] = debug
    result["diff"], result["truncated"] = _fit(result["diff"])
    result["hostname"] = normalized["internal"]["hostname"]
    result["site"] = service.site_of(normalized)
    return result


async def sync_device(
    config: AgentConfig, params: dict[str, Any], inputs: dict[str, Any]
) -> dict[str, Any]:
    if not config.sync_enabled:
        raise PermissionError("sync is disabled on this agent (config.yaml: sync.enabled)")
    for name in ("activate_changes", "start_discovery", "dry_run"):
        if name in params and not isinstance(params[name], bool):
            raise ValueError(f"param {name} must be true or false")
    _check_debug(params)
    device_id = device_id_from(inputs, params)
    device, normalized = await _normalized(config, device_id)
    _log_request("sync_device", device, normalized)
    client = service.build_client(connection(config))
    result = await asyncio.to_thread(
        service.sync,
        normalized,
        client,
        start_discovery=params.get("start_discovery", True),
        dry_run=params.get("dry_run", False),
    )
    result["activated"] = False
    if params.get("activate_changes", False) and not result.get("dry_run"):
        # The site that monitors the host (mapping), not necessarily the site in the URL.
        result["activated"] = await asyncio.to_thread(
            service.activate_changes, client, service.site_of(normalized)
        )
    result["hostname"] = normalized["internal"]["hostname"]
    debug = _debug(params, device, normalized)
    if debug is not None:
        result["debug"] = debug
    return result
