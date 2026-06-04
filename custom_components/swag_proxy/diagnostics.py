"""Diagnostics support for SWAG Proxy Manager.

IQS rule: diagnostics — provides a downloadable JSON snapshot for debugging.
Sensitive data (passwords, key paths) are redacted automatically.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_SSH_KEY_PATH,
    CONF_SSH_PASSWORD,
    DATA_COORDINATOR,
    DOMAIN,
)
from .coordinator import SWAGProxyCoordinator

# Fields that must never appear in diagnostic output
_REDACT = {CONF_SSH_PASSWORD, CONF_SSH_KEY_PATH}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the given config entry."""
    coordinator: SWAGProxyCoordinator = config_entry.runtime_data[DATA_COORDINATOR]
    data = coordinator.data

    confs_snapshot: list[dict[str, Any]] = []
    if data is not None:
        for conf in data.confs.values():
            confs_snapshot.append(
                {
                    "unique_key": conf.unique_key,
                    "directory": conf.directory.value,
                    "base_name": conf.base_name,
                    "filename": conf.filename,
                    "is_active": conf.is_active,
                }
            )

    return {
        "config_entry": async_redact_data(dict(config_entry.data), _REDACT),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "ssh_available": data.ssh_available if data else None,
            "swag_version": data.swag_version if data else None,
            "conf_count": len(confs_snapshot),
        },
        "confs": confs_snapshot,
    }
