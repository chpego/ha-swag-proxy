"""Switch platform for SWAG Proxy Manager.

One SwitchEntity per manageable .conf / .conf.disabled file found in
proxy-confs and site-confs.  New files discovered on subsequent polls are
added dynamically without restarting Home Assistant.

IQS rules implemented here:
  - has-entity-name        : _attr_has_entity_name = True
  - entity-unique-id       : stable per entry_id + unique_key
  - entity-unavailable     : propagated from coordinator ssh_available flag
  - entity-translations    : _attr_translation_key used for state labels
  - parallel-updates       : PARALLEL_UPDATES = 1  (serialised SSH writes)
  - dynamic-devices        : coordinator listener adds new entities at runtime
  - devices                : all switches grouped under one DeviceInfo
  - entity-category        : switches are primary controls (no category set)
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_SSH_HOST,
    DATA_COORDINATOR,
    DOMAIN,
    PARALLEL_UPDATES,
)
from .coordinator import SWAGProxyCoordinator
from .models import ConfDirectory, CoordinatorData, ProxyConf

_LOGGER = logging.getLogger(__name__)

# IQS: parallel-updates — limit concurrent SSH write operations
PARALLEL_UPDATES = PARALLEL_UPDATES  # re-exported so HA picks it up at module level


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up switch entities and register a listener for dynamic discovery."""
    coordinator: SWAGProxyCoordinator = config_entry.runtime_data[DATA_COORDINATOR]
    ssh_host: str = config_entry.data[CONF_SSH_HOST]

    known_keys: set[str] = set()

    @callback
    def _add_new_entities() -> None:
        """Called on every coordinator refresh — create entities for new confs."""
        if coordinator.data is None:
            return
        new: list[SWAGConfSwitch] = []
        for unique_key, conf in coordinator.data.confs.items():
            if unique_key not in known_keys:
                known_keys.add(unique_key)
                new.append(SWAGConfSwitch(coordinator, config_entry, conf, ssh_host))
        if new:
            _LOGGER.debug("Adding %d new SWAG switch(es)", len(new))
            async_add_entities(new)

    # Register listener for future polls (dynamic discovery)
    config_entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))

    # Bootstrap with data already in coordinator
    _add_new_entities()


class SWAGConfSwitch(CoordinatorEntity[SWAGProxyCoordinator], SwitchEntity):
    """A switch entity representing a single SWAG nginx conf file.

    ON  → file is <base_name>.conf          → nginx serves it
    OFF → file is <base_name>.conf.disabled → nginx ignores it
    """

    _attr_has_entity_name = True  # IQS: has-entity-name

    def __init__(
        self,
        coordinator: SWAGProxyCoordinator,
        config_entry: ConfigEntry,
        conf: ProxyConf,
        ssh_host: str,
    ) -> None:
        super().__init__(coordinator)
        self._conf = conf
        self._unique_key = conf.unique_key
        self._ssh_host = ssh_host
        self._config_entry = config_entry

        # IQS: entity-unique-id — stable across restarts
        self._attr_unique_id = (
            f"{DOMAIN}_{config_entry.entry_id}_{conf.entity_unique_id_suffix}"
        )

        # IQS: entity-translations — key drives the label in strings.json
        self._attr_translation_key = (
            "proxy_conf" if conf.directory == ConfDirectory.PROXY else "site_conf"
        )

        # Simple, user-friendly name — inspired by nginx-proxy-manager-switches:
        # just the application name, no technical bracket prefixes.
        # proxy-confs: "Radarr", "Sonarr", "Nextcloud"
        # site-confs:  "Default (site)", "My Site (site)"
        self._attr_name = conf.friendly_name

        # Icon differs by directory for quick visual differentiation
        self._attr_icon = (
            "mdi:swap-horizontal-bold"
            if conf.directory == ConfDirectory.PROXY
            else "mdi:web"
        )

    # ── Device grouping (IQS: devices) ───────────────────────────────────────

    @property
    def device_info(self) -> DeviceInfo:
        version: str | None = None
        if self.coordinator.data:
            version = self.coordinator.data.swag_version
        return DeviceInfo(
            identifiers={(DOMAIN, self._config_entry.entry_id)},
            name=f"SWAG @ {self._ssh_host}",
            manufacturer="LinuxServer.io",
            model="SWAG – Secure Web Application Gateway",
            sw_version=version,
        )

    # ── State ─────────────────────────────────────────────────────────────────

    @property
    def _current_conf(self) -> ProxyConf | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.confs.get(self._unique_key)

    @property
    def is_on(self) -> bool | None:
        conf = self._current_conf
        return conf.is_active if conf is not None else None

    @property
    def available(self) -> bool:
        """IQS: entity-unavailable — mark unavailable if SSH is down or conf vanished."""
        if not super().available:
            return False
        data: CoordinatorData | None = self.coordinator.data
        if data is None or not data.ssh_available:
            return False
        return self._unique_key in data.confs

    # ── Extra attributes ──────────────────────────────────────────────────────

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        conf = self._current_conf
        if conf is None:
            return {}
        return {
            "directory": conf.directory.value,
            "base_name": conf.base_name,
            "filename": conf.filename,
        }

    # ── Actions ───────────────────────────────────────────────────────────────

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the conf file: rename to .conf and reload nginx."""
        conf = self._current_conf
        if conf is None or conf.is_active:
            return
        _LOGGER.info("Enabling SWAG conf: %s", self._unique_key)
        await self.coordinator.async_enable_conf(conf)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the conf file: rename to .conf.disabled and reload nginx."""
        conf = self._current_conf
        if conf is None or not conf.is_active:
            return
        _LOGGER.info("Disabling SWAG conf: %s", self._unique_key)
        await self.coordinator.async_disable_conf(conf)

    # ── Coordinator callback ───────────────────────────────────────────────────

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()
