"""DataUpdateCoordinator for SWAG Proxy Manager.

IQS rules:
  - appropriate-polling    : configurable interval, default 30 s
  - log-when-unavailable   : delegated to SWAGSSHClient.list_all_confs()
  - entity-unavailable     : ssh_available flag propagated to entities
  - action-exceptions      : async_enable / async_disable raise UpdateFailed
  - common-modules         : shared CoordinatorData / ProxyConf from models.py
"""
from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEFAULT_SCAN_INTERVAL, DOMAIN
from .exceptions import SWAGError
from .models import CoordinatorData, ProxyConf
from .ssh_client import SWAGSSHClient

_LOGGER = logging.getLogger(__name__)


class SWAGProxyCoordinator(DataUpdateCoordinator[CoordinatorData]):
    """Central coordinator — polls SWAG over SSH and exposes conf state."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: SWAGSSHClient,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self.swag_version: str | None = None  # cached after first successful read

    # ── DataUpdateCoordinator protocol ────────────────────────────────────────

    async def _async_update_data(self) -> CoordinatorData:
        """Fetch current conf state.  Called by the coordinator on every poll."""
        data: CoordinatorData = await self.hass.async_add_executor_job(
            self.client.list_all_confs
        )
        # If SSH is completely broken raise UpdateFailed so HA marks all
        # entities unavailable and stops spamming the log.
        if not data.ssh_available and not data.confs:
            raise UpdateFailed("SSH host unreachable — see previous log entry for details.")

        # Fetch SWAG container image version (org.opencontainers.image.version label).
        # Only refresh when version is not yet known — the Docker label is stable
        # until the image is updated, so polling it every cycle is unnecessary.
        if data.ssh_available and self.swag_version is None:
            version: str | None = await self.hass.async_add_executor_job(
                self.client.get_container_version
            )
            data.swag_version = version
            if version:
                self.swag_version = version
                _LOGGER.debug("SWAG container version detected: %s", version)
        else:
            # Re-use the cached value from the previous successful fetch
            data.swag_version = self.swag_version

        return data

    # ── Action helpers (called by switch entities) ────────────────────────────

    async def async_enable_conf(self, conf: ProxyConf) -> None:
        """Enable a conf file and refresh immediately."""
        try:
            await self.hass.async_add_executor_job(self.client.enable_conf, conf)
        except SWAGError as exc:
            raise UpdateFailed(f"Failed to enable '{conf.unique_key}': {exc}") from exc
        await self.async_request_refresh()

    async def async_disable_conf(self, conf: ProxyConf) -> None:
        """Disable a conf file and refresh immediately."""
        try:
            await self.hass.async_add_executor_job(self.client.disable_conf, conf)
        except SWAGError as exc:
            raise UpdateFailed(f"Failed to disable '{conf.unique_key}': {exc}") from exc
        await self.async_request_refresh()
