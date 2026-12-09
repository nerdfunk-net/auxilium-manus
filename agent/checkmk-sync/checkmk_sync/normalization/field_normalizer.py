"""Field normalization for device data."""

import logging
from typing import Any

from checkmk_sync.cmk_folder_utils import _resolve_location_type_filter, _resolve_plain_field
from checkmk_sync.mapping_config import get_config_service
from checkmk_sync.masking import mask_leaves, mask_value
from checkmk_sync.models import DeviceExtensions

logger = logging.getLogger(__name__)


class FieldNormalizer:
    """Handles field mapping and extraction from Nautobot device data."""

    def __init__(self):

        self._config = get_config_service()

    def process_field_mappings(
        self,
        device_data: dict[str, Any],
        extensions: DeviceExtensions,
        config: dict[str, Any] | None = None,
    ) -> None:
        """Process field mappings from Nautobot to CheckMK attributes.

        Args:
            device_data: Device data from Nautobot
            extensions: Extensions object to update
            config: Pre-loaded config dict; loads from disk when None
        """
        try:
            config = config if config is not None else self._config.load_checkmk_config()
            mapping_config = config.get("mapping", {})
            device_name = device_data.get("name", "")

            logger.info(
                "Processing mapping config for device '%s': %s",
                device_name,
                mapping_config,
            )

            logger.debug("Full device data: %s", mask_leaves(device_data))

            # Log device data structure for debugging
            logger.info("Device data keys: %s", list(device_data.keys()))
            if "_custom_field_data" in device_data:
                # Names only: values can be secrets (they are logged at DEBUG, masked, above).
                logger.info(
                    "_custom_field_data fields: %s",
                    sorted(device_data["_custom_field_data"] or {}),
                )
            else:
                logger.info("No _custom_field_data found in device data")

            if mapping_config:
                for nautobot_field, checkmk_attribute in mapping_config.items():
                    try:
                        # Handle modifier syntax: "location.name__location_type=City"
                        # The __ separator indicates a filter modifier; strip it before lookup
                        if "__" in nautobot_field:
                            field_path, modifier = nautobot_field.split("__", 1)
                            field_path = field_path.strip()
                            if "=" in modifier:
                                filter_method, filter_value = modifier.split("=", 1)
                                filter_method = filter_method.strip()
                                filter_value = filter_value.strip()
                                if filter_method == "location_type":
                                    raw = _resolve_location_type_filter(
                                        device_data, field_path, filter_value
                                    )
                                    if raw:
                                        value = raw
                                    else:
                                        # Fallback: use base field without modifier
                                        value = (
                                            _resolve_plain_field(device_data, field_path) or None
                                        )
                                        logger.info(
                                            "Mapping '%s': location_type filter '%s' found no match, falling back to base field '%s'",
                                            nautobot_field,
                                            filter_value,
                                            field_path,
                                        )
                                    logger.info(
                                        "Resolved modifier mapping '%s' (location_type=%s) for device '%s'",
                                        nautobot_field,
                                        filter_value,
                                        device_name,
                                    )
                                    logger.debug(
                                        "  value: %s", mask_value(checkmk_attribute, value)
                                    )
                                else:
                                    logger.warning(
                                        "Unsupported filter method '%s' in mapping key '%s', skipping",
                                        filter_method,
                                        nautobot_field,
                                    )
                                    continue
                            else:
                                logger.warning(
                                    "Invalid modifier format in mapping key '%s' (expected 'method=value'), skipping",
                                    nautobot_field,
                                )
                                continue
                        else:
                            value = self.extract_field_value(device_data, nautobot_field)

                        # Add the mapped attribute if value exists and is not empty
                        if value is not None and value != "":
                            # Handle nested objects (e.g., role.name, location.name)
                            if isinstance(value, dict) and "name" in value:
                                logger.info(
                                    "Extracting 'name' from nested object for '%s'",
                                    nautobot_field,
                                )
                                value = value["name"]

                            extensions.attributes[checkmk_attribute] = str(value)
                            logger.info(
                                "Added mapping for device '%s': %s → %s",
                                device_name,
                                nautobot_field,
                                checkmk_attribute,
                            )
                            logger.debug("  value: %s", mask_value(checkmk_attribute, value))
                        else:
                            logger.info("Skipping mapping '%s' - no value found", nautobot_field)

                    except Exception as e:
                        logger.warning(
                            "Error processing mapping '%s' → '%s': %s",
                            nautobot_field,
                            checkmk_attribute,
                            e,
                        )
                        continue

        except Exception as e:
            logger.error("Error processing field mappings for device: %s", e)
            # Don't fail the whole process, just log the error

    def extract_field_value(self, device_data: dict[str, Any], field_path: str) -> Any:
        """Extract field value from device data using dot notation.

        Args:
            device_data: Device data from Nautobot
            field_path: Field path with dot notation (e.g., "location.name")

        Returns:
            Field value or None if not found
        """
        logger.info("Processing mapping: %s", field_path)

        if "." in field_path:
            # Handle nested field access (e.g., "location.name")
            field_parts = field_path.split(".")
            current_data = device_data

            for part in field_parts:
                if isinstance(current_data, dict) and part in current_data:
                    current_data = current_data[part]
                else:
                    logger.info(
                        "Nested field '%s' failed at part '%s' - not found or not dict",
                        field_path,
                        part,
                    )
                    return None
            return current_data
        else:
            # Simple field access
            return device_data.get(field_path)
