"""
Configuration management service for Nautobot to CheckMK integration.
Handles loading and caching of YAML configuration files.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)


class ConfigService:
    """Service for managing configuration files that are used to compare devices in nautobot
    with devices in checkmk."""

    def __init__(self, config_dir: str | Path):
        self._checkmk_config: dict[str, Any] | None = None
        self._snmp_mapping: dict[str, Any] | None = None
        self._queries: dict[str, Any] | None = None
        self._named_configs: dict[str, dict[str, Any]] = {}
        # Same layout as cockpit's config/ directory (mounted read-only into the container):
        #   <dir>/snmp_mapping.yaml, <dir>/checkmk/{checkmk.yaml,checkmk_queries.yaml,
        #   priority_rules.yaml, <rule files>}
        self._config_dir = Path(config_dir)
        self._checkmk_dir = self._config_dir / "checkmk"

    def load_checkmk_config(self, force_reload: bool = False) -> dict[str, Any]:
        """Load CheckMK configuration from YAML file.

        Args:
            force_reload: If True, forces reading from file even if cached

        Returns:
            Dictionary containing CheckMK configuration

        Raises:
            FileNotFoundError: If configuration file is not found
            yaml.YAMLError: If YAML parsing fails
        """
        if self._checkmk_config is None or force_reload:
            config_path = self._checkmk_dir / "checkmk.yaml"

            try:
                with open(config_path) as f:
                    self._checkmk_config = yaml.safe_load(f) or {}
                logger.info("Loaded CheckMK configuration from %s", config_path)
            except FileNotFoundError:
                logger.error("CheckMK configuration file not found: %s", config_path)
                raise
            except yaml.YAMLError as e:
                logger.error("Error parsing CheckMK configuration YAML: %s", e)
                raise

        return self._checkmk_config

    def load_snmp_mapping(self, force_reload: bool = False) -> dict[str, Any]:
        """Load SNMP mapping configuration from YAML file.

        Args:
            force_reload: If True, forces reading from file even if cached

        Returns:
            Dictionary containing SNMP mapping configuration

        Raises:
            FileNotFoundError: If configuration file is not found
            yaml.YAMLError: If YAML parsing fails
        """
        if self._snmp_mapping is None or force_reload:
            config_path = self._config_dir / "snmp_mapping.yaml"

            try:
                with open(config_path) as f:
                    self._snmp_mapping = yaml.safe_load(f) or {}
                logger.info("Loaded SNMP mapping configuration from %s", config_path)
            except FileNotFoundError:
                logger.error("SNMP mapping configuration file not found: %s", config_path)
                raise
            except yaml.YAMLError as e:
                logger.error("Error parsing SNMP mapping configuration YAML: %s", e)
                raise

        return self._snmp_mapping

    def load_queries(self, force_reload: bool = False) -> dict[str, Any]:
        """Load GraphQL queries from checkmk_queries.yaml file.

        Args:
            force_reload: If True, forces reading from file even if cached

        Returns:
            Dictionary containing GraphQL queries

        Raises:
            FileNotFoundError: If configuration file is not found
            yaml.YAMLError: If YAML parsing fails
        """
        if self._queries is None or force_reload:
            config_path = self._checkmk_dir / "checkmk_queries.yaml"

            try:
                with open(config_path) as f:
                    self._queries = yaml.safe_load(f) or {}
                logger.info("Loaded queries configuration from %s", config_path)
            except FileNotFoundError:
                logger.error("Queries configuration file not found: %s", config_path)
                raise
            except yaml.YAMLError as e:
                logger.error("Error parsing queries configuration YAML: %s", e)
                raise

        return self._queries

    def get_query(self, query_name: str) -> str | None:
        """Get a specific GraphQL query by name.

        Args:
            query_name: Name of the query to retrieve

        Returns:
            Query string or None if not found
        """
        try:
            queries_config = self.load_queries()
            queries = queries_config.get("queries", {})
            query = queries.get(query_name)
            if query:
                # Strip extra whitespace and normalize the query
                return query.strip()
            logger.warning("Query '%s' not found in queries configuration", query_name)
            return None
        except Exception as e:
            logger.error("Error getting query '%s': %s", query_name, e)
            return None

    def get_default_site(self) -> str:
        """Get the default CheckMK site from configuration.

        Returns:
            Default site name, defaults to 'cmk' if not configured
        """
        try:
            config = self.load_checkmk_config()
            site_config = config.get("monitored_site", {})
            return site_config.get("default", "cmk")
        except Exception as e:
            logger.error("Error getting default site: %s", e)
            return "cmk"

    def get_comparison_keys(self) -> list[str]:
        """Get list of keys to compare between Nautobot and CheckMK.

        Returns:
            List of comparison keys, defaults to ['attributes', 'folder']
        """
        try:
            config = self.load_checkmk_config()
            return config.get("compare", ["attributes", "folder"])
        except Exception as e:
            logger.error("Error getting comparison keys: %s", e)
            return ["attributes", "folder"]

    def get_ignore_attributes(self) -> list[str]:
        """Get list of attributes to ignore during comparison.

        Returns:
            List of attributes to ignore
        """
        try:
            config = self.load_checkmk_config()
            return config.get("ignore_attributes", [])
        except Exception as e:
            logger.error("Error getting ignore attributes: %s", e)
            return []

    def load_config_file(self, filename: str, force_reload: bool = False) -> dict[str, Any]:
        """Load a priority-rule configuration file from config/checkmk/.

        Args:
            filename: Filename (e.g. "role_network.yaml") — must not contain path separators
            force_reload: If True, bypass the per-filename cache

        Returns:
            Parsed YAML dict

        Raises:
            FileNotFoundError: If the file does not exist in config/checkmk/
            yaml.YAMLError: If YAML parsing fails
        """
        if not filename or filename != Path(filename).name or filename.startswith("."):
            raise FileNotFoundError(f"invalid rule config file name {filename!r}")
        if filename not in self._named_configs or force_reload:
            config_path = self._checkmk_dir / filename
            try:
                with open(config_path) as f:
                    self._named_configs[filename] = yaml.safe_load(f) or {}
                logger.info("Loaded named config '%s' from %s", filename, config_path)
            except FileNotFoundError:
                logger.error(
                    "Named config file not found: %s (checkmk config dir: %s)",
                    filename,
                    self._checkmk_dir,
                )
                raise FileNotFoundError(
                    f"Priority rule config file '{filename}' not found in {self._checkmk_dir}"
                )
            except yaml.YAMLError as e:
                logger.error("Error parsing named config '%s': %s", filename, e)
                raise
        return self._named_configs[filename]

    def reload_config(self) -> None:
        """Reload all cached configuration files."""
        self._checkmk_config = None
        self._snmp_mapping = None
        self._queries = None
        self._named_configs = {}
        logger.info("Configuration cache cleared, will reload on next access")


_SERVICE: ConfigService | None = None


def configure(config_dir: str | Path) -> ConfigService:
    """Point the mapping configuration at *config_dir* (done once at start)."""
    global _SERVICE
    _SERVICE = ConfigService(config_dir)
    return _SERVICE


def get_config_service() -> ConfigService:
    if _SERVICE is None:
        raise RuntimeError("mapping configuration is not initialised")
    return _SERVICE
