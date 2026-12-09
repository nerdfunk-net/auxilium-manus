"""
Utility functions for determining CheckMK sites and device placement.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any

from checkmk_sync.cmk_folder_utils import parse_folder_value
from checkmk_sync.mapping_config import get_config_service

logger = logging.getLogger(__name__)


def get_monitored_site(
    device_data: dict[str, Any], checkmk_config: dict[str, Any] | None = None
) -> str:
    """Get the correct CheckMK site for a device based on configuration rules.

    Priority order: by_name > by_nautobot > by_ip > by_location > default

    Args:
        device_data: Device data from Nautobot
        checkmk_config: Pre-loaded config dict; loads from disk when None

    Returns:
        CheckMK site name
    """
    try:
        config_service = get_config_service()
        config = (
            checkmk_config if checkmk_config is not None else config_service.load_checkmk_config()
        )
        site_config = config.get("monitored_site", {})

        device_name = device_data.get("name", "")
        device_location = (
            device_data.get("location", {}).get("name", "") if device_data.get("location") else ""
        )
        device_ip = _extract_device_ip(device_data)

        # 1. Check by_name (highest priority)
        by_name_config = site_config.get("by_name", {})
        if device_name and device_name in by_name_config:
            logger.debug(
                "Found site for device '%s' by name: %s",
                device_name,
                by_name_config[device_name],
            )
            return by_name_config[device_name]

        # 2. Check by_nautobot (second priority)
        by_nautobot_config = site_config.get("by_nautobot")
        if by_nautobot_config:
            custom_field_data = device_data.get("_custom_field_data", {})
            if by_nautobot_config in custom_field_data:
                site_value = custom_field_data[by_nautobot_config]
                if site_value and site_value != "default":
                    logger.debug(
                        "Found site for device '%s' by Nautobot field '%s': %s",
                        device_name,
                        by_nautobot_config,
                        site_value,
                    )
                    return site_value

        # 3. Check by_ip (third priority)
        by_ip_config = site_config.get("by_ip", {})
        if device_ip and by_ip_config:
            site = _match_ip_to_site(device_ip, by_ip_config)
            if site:
                logger.debug(
                    "Found site for device '%s' by IP '%s': %s",
                    device_name,
                    device_ip,
                    site,
                )
                return site

        # 4. Check by_location (fourth priority)
        by_location_config = site_config.get("by_location", {})
        if device_location and by_location_config and device_location in by_location_config:
            logger.debug(
                "Found site for device '%s' by location '%s': %s",
                device_name,
                device_location,
                by_location_config[device_location],
            )
            return by_location_config[device_location]

        # 5. Return default site
        logger.debug("Returning default site for device '%s'", device_name)
        default_site = config.get("monitored_site", {}).get("default", "cmk")
        return default_site

    except Exception as e:
        logger.error("Error determining site for device: %s", e)
        return get_config_service().get_default_site()


def get_device_site_from_normalized_data(normalized_data: dict[str, Any]) -> str:
    """Extract site from normalized device data, falling back to default site.

    Args:
        normalized_data: Normalized device data with attributes

    Returns:
        CheckMK site name
    """
    try:
        config_service = get_config_service()
        # Check if site is in the attributes
        attributes = normalized_data.get("attributes", {})
        if "site" in attributes and attributes["site"]:
            return attributes["site"]

        # Fall back to default site
        return config_service.get_default_site()

    except Exception as e:
        logger.error("Error getting device site from normalized data: %s", e)
        return config_service.get_default_site()


def get_device_folder(
    device_data: dict[str, Any], checkmk_config: dict[str, Any] | None = None
) -> str:
    """Get the correct CheckMK folder for a device based on configuration rules.

    Priority order: by_name > by_ip > by_location > default
    Role-based folder selection: Uses device role to determine folder configuration

    Args:
        device_data: Device data from Nautobot
        checkmk_config: Pre-loaded config dict; loads from disk when None

    Returns:
        CheckMK folder path
    """

    try:
        config_service = get_config_service()
        config = (
            checkmk_config if checkmk_config is not None else config_service.load_checkmk_config()
        )
        folders_config = config.get("folders", {})

        device_name = device_data.get("name", "")
        device_location = (
            device_data.get("location", {}).get("name", "") if device_data.get("location") else ""
        )
        device_ip = _extract_device_ip(device_data)

        # Extract device role
        device_role = (
            device_data.get("role", {}).get("name", "").lower() if device_data.get("role") else ""
        )

        # Determine which role configuration to use
        if device_role and device_role in folders_config:
            role_config = folders_config[device_role]
            logger.debug("Using role-specific folder config for role '%s'", device_role)
        elif "default" in folders_config:
            role_config = folders_config["default"]
            logger.debug("Using default folder config (device role: '%s')", device_role)
        else:
            logger.warning("No default folder configuration found")
            role_config = {}

        # 1. Check by_name first (highest priority)
        by_name_config = role_config.get("by_name", {})
        if device_name and device_name in by_name_config:
            folder_template = by_name_config[device_name]
            folder = parse_folder_value(folder_template, device_data)
            return folder.replace("//", "/")

        # 2. Check by_ip (second priority)
        by_ip_config = role_config.get("by_ip", {})
        if device_ip and by_ip_config:
            folder_template = _match_ip_to_folder(device_ip, by_ip_config)
            if folder_template:
                folder = parse_folder_value(folder_template, device_data)
                return folder.replace("//", "/")

        # 3. Check by_location (third priority)
        by_location_config = role_config.get("by_location", {})
        if device_location and by_location_config and device_location in by_location_config:
            folder_template = by_location_config[device_location]
            folder = parse_folder_value(folder_template, device_data)
            return folder.replace("//", "/")

        # 4. Use default folder (lowest priority) with template processing
        default_folder_template = role_config.get("default", "/")
        folder = parse_folder_value(default_folder_template, device_data)
        return folder.replace("//", "/")

    except Exception as e:
        logger.error("Error determining folder for device: %s", e)
        return "/"


def _extract_device_ip(device_data: dict[str, Any]) -> str:
    """Extract IP address from device data.

    Args:
        device_data: Device data from Nautobot

    Returns:
        IP address string without CIDR notation
    """
    primary_ip4 = device_data.get("primary_ip4")
    if primary_ip4 and primary_ip4.get("address"):
        ip_address = primary_ip4.get("address")
        return ip_address.split("/")[0] if "/" in ip_address else ip_address
    return ""


def _match_ip_to_site(device_ip: str, by_ip_config: dict[str, str]) -> str | None:
    """Match device IP to a site based on IP/CIDR configuration.

    Args:
        device_ip: Device IP address
        by_ip_config: IP to site mapping configuration

    Returns:
        Site name if matched, None otherwise
    """
    try:
        device_ip_obj = ipaddress.ip_address(device_ip)

        # Check each CIDR network in by_ip config
        for cidr_network, site_value in by_ip_config.items():
            try:
                network = ipaddress.ip_network(cidr_network, strict=False)
                if device_ip_obj in network:
                    return site_value
            except ipaddress.AddressValueError:
                logger.warning("Invalid CIDR network in site config: %s", cidr_network)
                continue

    except ipaddress.AddressValueError:
        logger.warning("Invalid device IP address for site matching: %s", device_ip)

    return None


def _match_ip_to_folder(device_ip: str, by_ip_config: dict[str, str]) -> str | None:
    """Match device IP to a folder template based on IP/CIDR configuration.

    Args:
        device_ip: Device IP address
        by_ip_config: IP to folder mapping configuration

    Returns:
        Folder template if matched, None otherwise
    """
    try:
        device_ip_obj = ipaddress.ip_address(device_ip)

        # Check each CIDR network in by_ip config
        for cidr_network, folder_template in by_ip_config.items():
            try:
                network = ipaddress.ip_network(cidr_network, strict=False)
                if device_ip_obj in network:
                    return folder_template
            except ipaddress.AddressValueError:
                logger.warning("Invalid CIDR network in folder config: %s", cidr_network)
                continue

    except ipaddress.AddressValueError:
        logger.warning("Invalid device IP address for folder matching: %s", device_ip)

    return None
