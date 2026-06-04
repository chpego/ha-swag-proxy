"""SWAG Proxy Manager — Home Assistant custom integration.

IQS rules implemented here:
  - runtime-data           : coordinator stored in config_entry.runtime_data
  - test-before-setup      : SSH connection validated before completing setup
  - config-entry-unloading : async_unload_entry properly tears down resources
  - reauthentication-flow  : SWAGAuthError triggers config_entries.flow.async_init reauth
  - log-when-unavailable   : delegated to SWAGSSHClient / coordinator
"""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .const import (
    CONF_SCAN_INTERVAL,
    DATA_COORDINATOR,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import SWAGProxyCoordinator
from .exceptions import SWAGAuthError, SWAGConnectionError, SWAGError
from .ssh_client import SWAGSSHClient

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SWITCH]

# TypeVar for runtime_data
type SWAGRuntimeData = dict[str, SWAGProxyCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up SWAG Proxy Manager from a config entry.

    IQS runtime-data: coordinator is stored in entry.runtime_data, not hass.data.
    IQS test-before-setup: SSH connect verified — raises ConfigEntryNotReady or
                           ConfigEntryAuthFailed if it fails.
    """
    config: dict = {**entry.data, **(entry.options or {})}
    client = SWAGSSHClient(config)

    try:
        await hass.async_add_executor_job(client.connect)
    except SWAGAuthError as exc:
        # IQS: reauthentication-flow — HA will offer the reauth UI automatically
        raise ConfigEntryAuthFailed(
            f"SSH authentication failed for {config.get('ssh_host')}: {exc}"
        ) from exc
    except SWAGConnectionError as exc:
        raise ConfigEntryNotReady(
            f"Cannot reach SWAG host via SSH: {exc}"
        ) from exc
    except SWAGError as exc:
        raise ConfigEntryNotReady(f"SWAG setup error: {exc}") from exc

    scan_interval = int(config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    coordinator = SWAGProxyCoordinator(hass, client, scan_interval)

    # IQS: test-before-setup — first refresh must succeed or entry is not ready
    await coordinator.async_config_entry_first_refresh()

    # IQS: runtime-data — store on the entry, not hass.data
    entry.runtime_data = {DATA_COORDINATOR: coordinator}

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    _LOGGER.info(
        "SWAG Proxy Manager started — host=%s, confs loaded=%d",
        config.get("ssh_host"),
        len(coordinator.data.confs) if coordinator.data else 0,
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload config entry — disconnect SSH, unload platforms."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: SWAGProxyCoordinator = entry.runtime_data[DATA_COORDINATOR]
        await hass.async_add_executor_job(coordinator.client.disconnect)
        _LOGGER.debug("SWAG SSH connection closed for %s", entry.entry_id)
    return unload_ok


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration when options change (e.g. scan interval)."""
    await hass.config_entries.async_reload(entry.entry_id)
