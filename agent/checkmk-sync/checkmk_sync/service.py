"""Normalize, compare and sync one device (the cockpit logic without FastAPI, Celery or a database).

Everything here is synchronous (``requests``); the handlers call it through ``asyncio.to_thread``.
Failures raise :class:`CheckmkSyncError` with a short text that is safe to show in a run: it never
contains attribute values, request bodies or credentials.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from checkmk_sync.base import parse_checkmk_url, slash_to_tilde
from checkmk_sync.client import CheckMKClient
from checkmk_sync.cmk_folder_utils import normalize_folder_path, split_checkmk_folder_path
from checkmk_sync.cmk_site_utils import get_device_site_from_normalized_data
from checkmk_sync.exceptions import CheckMKAPIError
from checkmk_sync.mapping_config import get_config_service
from checkmk_sync.masking import (
    mask_leaves,
    mask_value,
)
from checkmk_sync.masking import secret_key as _secret_key
from checkmk_sync.normalization import DeviceNormalizationService
from checkmk_sync.priority_rule_evaluator import PriorityRuleEvaluator
from manus_agent.hostpolicy import address_blocked

logger = logging.getLogger(__name__)

HOSTNAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$")
MAX_DIFFS = 100


class CheckmkSyncError(RuntimeError):
    """A safe, short failure text (``status_code`` is CheckMK's, when it gave one)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Connection:
    url: str
    site: str
    username: str
    password: str
    verify_ssl: bool
    timeout: int


def build_client(connection: Connection) -> CheckMKClient:
    protocol, host, site = parse_checkmk_url(connection.url, connection.site)
    return CheckMKClient(
        host=host,
        site_name=site,
        username=connection.username,
        password=connection.password,
        protocol=protocol,
        verify_ssl=connection.verify_ssl,
        timeout=connection.timeout,
    )


# --------------------------------------------------------------------------- normalization


def _check_address(device_data: dict[str, Any]) -> None:
    """The primary IPv4 must be an IP address CheckMK may poll.

    CheckMK contacts this address with the SNMP credentials of the mapping file (service discovery),
    so a loopback, link-local (cloud metadata), multicast or unspecified address is refused, and a
    value that is not an IP address is never forwarded.
    """
    primary = device_data.get("primary_ip4")
    address = primary.get("address") if isinstance(primary, dict) else None
    if not address:
        return
    try:
        ip = ipaddress.ip_address(str(address).split("/")[0])
    except ValueError as exc:
        raise CheckmkSyncError("the primary IP address is not a valid IP address") from exc
    if address_blocked(ip, loopback=True):
        raise CheckmkSyncError(
            "the primary IP address is not allowed (loopback, link-local, multicast or unspecified)"
        )


def normalize(device_data: dict[str, Any], *, check_address: bool = True) -> dict[str, Any]:
    """The device as CheckMK wants it: ``{folder, attributes, internal}`` (rule file applied).

    ``check_address=False`` is for a read that sends the address nowhere (``is_in_checkmk`` only
    looks the host name up): a device whose primary IP CheckMK must not poll still has an answer.
    """
    if check_address:
        _check_address(device_data)
    config = get_config_service()
    rule = PriorityRuleEvaluator().find_matching_rule(device_data)
    rule_config = None
    if rule is not None:
        try:
            rule_config = config.load_config_file(rule.filename, force_reload=True)
        except FileNotFoundError:
            logger.warning("rule file for rule %s not found, using checkmk.yaml", rule.id)
            rule = None
    try:
        if rule_config is None:
            rule_config = config.load_checkmk_config(force_reload=True)
        config.load_snmp_mapping(force_reload=True)
        result = DeviceNormalizationService().normalize_device(device_data, config=rule_config)
    except (OSError, ValueError) as exc:
        raise CheckmkSyncError("the mapping configuration could not be applied") from exc
    normalized = result.model_dump()
    normalized["internal"]["matched_rule"] = (
        {"id": rule.id, "filename": rule.filename, "is_default": False}
        if rule
        else {"id": None, "filename": "checkmk.yaml", "is_default": True}
    )
    hostname = normalized["internal"].get("hostname")
    if not isinstance(hostname, str) or not HOSTNAME.fullmatch(hostname):
        raise CheckmkSyncError("the device has no usable host name")
    return normalized


# --------------------------------------------------------------------------- comparison


def _value_diffs(path: str, key: str, nb: Any, cmk: Any) -> list[str]:
    """Differences of one attribute, down to the sub-key; secret values are never shown.

    A secret leaf that differs is reported as ``differs`` so you can see *which* field is wrong
    (for example ``auth_password``) without seeing either value.
    """
    if nb == cmk:
        return []
    if isinstance(nb, dict) and isinstance(cmk, dict):
        lines: list[str] = []
        for sub in dict.fromkeys([*nb, *cmk]):
            sub_path = f"{path}.'{sub}'"
            if sub not in cmk:
                lines.append(
                    f"{sub_path}: Present in Nautobot ('{mask_value(str(sub), nb[sub])}') "
                    "but missing in CheckMK"
                )
            elif sub not in nb:
                lines.append(
                    f"{sub_path}: Present in CheckMK ('{mask_value(str(sub), cmk[sub])}') "
                    "but missing in Nautobot"
                )
            else:
                lines.extend(_value_diffs(sub_path, str(sub), nb[sub], cmk[sub]))
        return lines
    if _secret_key(key) and not isinstance(nb, (dict, list)) and not isinstance(cmk, (dict, list)):
        return [f"{path}: values differ (both hidden)"]
    return [f"{path}: Nautobot='{mask_value(key, nb)}' vs CheckMK='{mask_value(key, cmk)}'"]


# CheckMK does not return these SNMP secrets when a host is read, so they cannot be compared. They are
# removed from both sides before the comparison (a sync still writes them).
SNMP_UNCOMPARABLE_KEYS = ("privacy_password", "auth_password", "community")


def _without_snmp_secrets(attributes: dict[str, Any]) -> dict[str, Any]:
    """A copy of *attributes* whose ``snmp_community`` dict has no SNMP secret keys."""
    snmp = attributes.get("snmp_community")
    if not isinstance(snmp, dict):
        return attributes
    return {
        **attributes,
        "snmp_community": {k: v for k, v in snmp.items() if k not in SNMP_UNCOMPARABLE_KEYS},
    }


def compare_configs(nb_config: dict[str, Any], cmk_config: dict[str, Any]) -> list[str]:
    """Differences as readable lines; values of secret-looking attributes are masked."""
    config = get_config_service()
    differences: list[str] = []
    ignore = config.get_ignore_attributes()
    for compare_key in config.get_comparison_keys():
        if compare_key == "attributes":
            nb_attributes = _without_snmp_secrets(nb_config.get("attributes") or {})
            cmk_attributes = _without_snmp_secrets(cmk_config.get("attributes") or {})
            nb = {k: v for k, v in nb_attributes.items() if k not in ignore}
            cmk = {k: v for k, v in cmk_attributes.items() if k not in ignore}
            for key, value in nb.items():
                if key not in cmk:
                    differences.append(
                        f"attributes.'{key}': Present in Nautobot ('{mask_value(key, value)}') "
                        "but missing in CheckMK"
                    )
                else:
                    differences.extend(_value_diffs(f"attributes.'{key}'", key, value, cmk[key]))
            for key, value in cmk.items():
                if key not in nb:
                    differences.append(
                        f"attributes.'{key}': Present in CheckMK ('{mask_value(key, value)}') "
                        "but missing in Nautobot"
                    )
        else:
            nb_value, cmk_value = nb_config.get(compare_key), cmk_config.get(compare_key)
            if nb_value != cmk_value:
                differences.append(
                    f"'{compare_key}': Nautobot='{nb_value}' vs CheckMK='{cmk_value}'"
                )
    return differences


def _read_failure(exc: CheckMKAPIError) -> CheckmkSyncError:
    """A short failure text. CheckMK's own text (it can echo values) is never included; a failure
    without an HTTP answer (timeout, refused, unresolvable) names its kind, which is ours."""
    text = "CheckMK could not be read"
    if exc.status_code is None:
        text += f" ({exc})"
    return CheckmkSyncError(text, exc.status_code)


def find_host(client: CheckMKClient, hostname: str) -> dict[str, Any] | None:
    """The host as CheckMK returns it, or ``None`` when CheckMK does not have it."""
    try:
        return client.get_host(hostname, False)
    except CheckMKAPIError as exc:
        if exc.status_code == 404:
            return None
        raise _read_failure(exc) from exc


def list_hosts(client: CheckMKClient) -> dict[str, Any]:
    """All configured hosts (the raw collection). No ``columns``: the accepted names differ per
    CheckMK version and a wrong one is a 400; the host's own attributes are small without
    ``effective_attributes``."""
    try:
        return client.get_all_hosts()
    except CheckMKAPIError as exc:
        raise _read_failure(exc) from exc


def compare(normalized: dict[str, Any], client: CheckMKClient) -> dict[str, Any]:
    """``status`` is ``equal``, ``diff`` or ``missing``; a missing host is not an error."""
    hostname = normalized["internal"]["hostname"]
    host = find_host(client, hostname)
    if host is None:
        return {
            "status": "missing",
            "diff": [f"Host '{hostname}' not found in CheckMK"],
            "diff_count": 1,
            "folder_nautobot": normalized.get("folder", ""),
            "folder_checkmk": "",
        }
    extensions = host.get("extensions", {}) or {}
    cmk_attributes = dict(extensions.get("attributes") or {})
    cmk_attributes.pop("meta_data", None)
    cmk_config = {k: v for k, v in extensions.items() if k != "internal"}
    cmk_config["attributes"] = cmk_attributes
    logger.info(
        "compare CHECKMK host=%s folder=%s attributes=%s",
        hostname,
        extensions.get("folder", ""),
        json.dumps(mask_leaves(cmk_attributes), default=str, sort_keys=True),
    )
    nb_config = {k: v for k, v in normalized.items() if k != "internal"}
    differences = compare_configs(nb_config, cmk_config)
    return {
        "status": "diff" if differences else "equal",
        "diff": differences[:MAX_DIFFS],
        "diff_count": len(differences),
        "folder_nautobot": normalized.get("folder", ""),
        "folder_checkmk": extensions.get("folder", ""),
    }


# --------------------------------------------------------------------------- sync


def _error_from(exc: CheckMKAPIError, action: str) -> CheckmkSyncError:
    """CheckMK's reason without the request: title, detail and the failing field names."""
    data = exc.response_data or {}
    parts = [f"CheckMK refused to {action}"]
    if exc.status_code:
        parts.append(f"(HTTP {exc.status_code})")
    for key in ("title", "detail"):
        if isinstance(data.get(key), str):
            parts.append(data[key][:200])
    fields = data.get("fields")
    if isinstance(fields, dict):
        attrs = fields.get("attributes")
        names = sorted(attrs) if isinstance(attrs, dict) else sorted(fields)
        parts.append("fields: " + ", ".join(str(n) for n in names[:10]))
    return CheckmkSyncError(" ".join(parts), exc.status_code)


def _folder_exists(client: CheckMKClient, path: str) -> bool:
    """A shortcut only: any failure to ask means "not known", and the folder is created."""
    try:
        client.get_folder(path)
    except CheckMKAPIError:
        return False
    return True


def create_folder_path(client: CheckMKClient, folder: str) -> None:
    """Create every missing folder of *folder* (``/a/b``).

    An HTTP 400 on create is taken to mean "the folder already exists" (CheckMK answers 400 for it,
    and this is how cockpit has always worked), so the loop goes on. If the folder was in fact
    refused (illegal name, missing parent), the host creation or move that follows fails with
    CheckMK's reason. Any other error stops the sync here.
    """
    if not folder or folder in ("/", "~"):
        return
    parts = split_checkmk_folder_path(folder)
    for index, name in enumerate(parts):
        if _folder_exists(client, "/" + "/".join(parts[: index + 1])):
            continue
        parent = "/" if index == 0 else "~" + "~".join(parts[:index])
        try:
            client.create_folder(
                name=name, title=name, parent=slash_to_tilde(parent), attributes={}
            )
        except CheckMKAPIError as exc:
            if exc.status_code == 400:
                logger.info("folder '%s' not created (HTTP 400), taken as existing", name)
                continue
            raise _error_from(exc, f"create the folder '{name}'") from exc


def _discovery(client: CheckMKClient, hostname: str, mode: str) -> bool:
    try:
        client.start_service_discovery(hostname, mode=mode)
    except CheckMKAPIError:
        logger.warning("service discovery could not be started")
        return False
    return True


def add_host(
    normalized: dict[str, Any], client: CheckMKClient, *, start_discovery: bool
) -> dict[str, Any]:
    hostname = normalized["internal"]["hostname"]
    folder = normalized.get("folder") or "/"
    create_folder_path(client, folder)
    try:
        client.create_host(
            hostname=hostname,
            folder=slash_to_tilde(folder),
            attributes=normalized.get("attributes", {}),
            bake_agent=False,
        )
    except CheckMKAPIError as exc:
        raise _error_from(exc, "create the host") from exc
    discovery = _discovery(client, hostname, "tabula_rasa") if start_discovery else False
    return {
        "status": "added",
        "message": f"Host {hostname} created in CheckMK",
        "folder": folder,
        "discovery_started": discovery,
    }


def update_host(
    normalized: dict[str, Any], client: CheckMKClient, *, start_discovery: bool
) -> dict[str, Any] | None:
    """Update an existing host; ``None`` when CheckMK does not know it (caller adds it)."""
    hostname = normalized["internal"]["hostname"]
    new_folder = normalize_folder_path(normalized.get("folder") or "/")
    try:
        current = client.get_host(hostname)
    except CheckMKAPIError as exc:
        if exc.status_code == 404:
            return None
        raise CheckmkSyncError("CheckMK could not be read", exc.status_code) from exc
    current_folder = normalize_folder_path((current.get("extensions") or {}).get("folder", "/"))
    moved = current_folder != new_folder
    if moved:
        create_folder_path(client, new_folder)
        try:
            client.move_host(hostname, slash_to_tilde(new_folder))
        except CheckMKAPIError as exc:
            raise _error_from(exc, "move the host") from exc
    try:
        # ignore_attributes (compared with CheckMK defaults) never go into the write either.
        ignore = get_config_service().get_ignore_attributes()
        body = {k: v for k, v in normalized.get("attributes", {}).items() if k not in ignore}
        client.update_host(hostname, body)
    except CheckMKAPIError as exc:
        raise _error_from(exc, "update the host") from exc
    discovery = _discovery(client, hostname, "new") if start_discovery else False
    return {
        "status": "synced",
        "message": f"Host {hostname} updated in CheckMK",
        "folder": new_folder,
        "folder_changed": moved,
        "discovery_started": discovery,
    }


def sync(
    normalized: dict[str, Any],
    client: CheckMKClient,
    *,
    start_discovery: bool,
    dry_run: bool,
) -> dict[str, Any]:
    """Update the host, or add it when CheckMK does not have it. Safe to repeat."""
    hostname = normalized["internal"]["hostname"]
    if dry_run:
        result = compare(normalized, client)
        action = {"missing": "added", "diff": "synced", "equal": "synced"}[result["status"]]
        return {
            "status": action,
            "message": f"Dry run: host {hostname} would be "
            + (
                "created"
                if action == "added"
                else "updated"
                if result["status"] == "diff"
                else "left unchanged"
            ),
            "dry_run": True,
        }
    updated = update_host(normalized, client, start_discovery=start_discovery)
    if updated is not None:
        return updated
    return add_host(normalized, client, start_discovery=start_discovery)


def activate_changes(client: CheckMKClient, site: str) -> bool:
    """Activate the pending changes of *site* (the site the host is monitored by) and wait.

    Returns ``True`` when CheckMK confirmed the activation finished, ``False`` when there was nothing
    to activate. Activation is global for the site, not per device.
    """
    try:
        started = client.activate_changes(sites=[site])
    except CheckMKAPIError as exc:
        if exc.status_code == 422 and "no changes" in str(exc).lower():
            return False
        raise _error_from(exc, "activate the changes") from exc
    activation_id = started.get("id") if isinstance(started, dict) else None
    if not activation_id:
        raise CheckmkSyncError("CheckMK accepted the activation but gave no activation id")
    try:
        client.wait_for_activation_completion(activation_id)
    except CheckMKAPIError as exc:
        raise CheckmkSyncError(
            "the activation was started but CheckMK did not confirm that it finished",
            exc.status_code,
        ) from exc
    return True


def site_of(normalized: dict[str, Any]) -> str:
    return get_device_site_from_normalized_data(normalized)
