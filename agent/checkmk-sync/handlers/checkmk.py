"""Handlers ``compare_device``, ``sync_device``, ``get_from_checkmk``, ``is_in_checkmk``.

Docs: README.md. ``compare_device`` and ``sync_device`` take the Nautobot device id as the one
attribute the step sends (input path ``nautobot.id``).

* ``compare_device`` answers ``status`` (``equal`` | ``diff`` | ``missing``), ``diff`` (a list of
  lines, secret values masked), ``diff_count``, ``truncated``, ``folder_nautobot``,
  ``folder_checkmk``, ``hostname`` and ``site``.
* ``sync_device`` (``params``: ``start_discovery``, ``activate_changes``, ``dry_run``) updates the
  host, or adds it when CheckMK does not have it, and answers ``status`` (``synced`` | ``added``),
  ``message``, ``folder``, ``discovery_started``, ``activated`` and ``hostname``. A refusal by
  CheckMK fails the call with CheckMK's reason.
* ``get_from_checkmk`` (Get from Agent step) takes the optional attributes ``name`` (glob),
  ``ip_address`` (exact, CIDR or glob) and ``folder`` (prefix) and answers ``{"devices": [...]}``.
* ``is_in_checkmk`` (Route to Agent, input ``nautobot.id``) answers ``found`` (and ``hostname``,
  ``folder``, ``ip_address``, ``attributes`` when the host exists).
"""

from __future__ import annotations

import logging
import sys
from typing import Any

from checkmk_sync import handlers_impl, masking
from checkmk_sync.mapping_config import configure
from manus_agent.checkmk_config import ConfigFileError, load_config
from manus_agent.registry import handler

# Read when the handlers are loaded, so a bad config.yaml stops the agent at start (exit code 3).
try:
    _CONFIG = load_config()
except ConfigFileError as exc:
    print(f"manus-agent: {exc}", file=sys.stderr)
    raise
configure(_CONFIG.mapping_dir)
# The normalizers log section banners at INFO; keep them for DEBUG so the INFO log is just the data.
if logging.getLogger().getEffectiveLevel() > logging.DEBUG:
    logging.getLogger("checkmk_sync.normalization").setLevel(logging.WARNING)
masking.set_reveal_secrets(_CONFIG.environment == "development")
if masking.reveal_secrets():
    logging.getLogger("manus_agent").warning(
        "environment: development - secret values (SNMP credentials) appear in diffs, the debug "
        "output of the step, the attributes answered by is_in_checkmk (which the workflow keeps "
        "on the device) and the logs. Use 'production' for real data."
    )


@handler("compare_device")
async def compare_device(params: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    return await handlers_impl.compare_device(_CONFIG, params, inputs)


@handler("sync_device")
async def sync_device(params: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    return await handlers_impl.sync_device(_CONFIG, params, inputs)


@handler("get_from_checkmk")
async def get_from_checkmk(params: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    return await handlers_impl.get_from_checkmk(_CONFIG, params, inputs)


@handler("is_in_checkmk")
async def is_in_checkmk(params: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    return await handlers_impl.is_in_checkmk(_CONFIG, params, inputs)
