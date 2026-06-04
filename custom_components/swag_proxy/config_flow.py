"""Config flow for SWAG Proxy Manager.

IQS rules implemented here:
  - config-flow            : full UI setup
  - test-before-configure  : SSH validated at each step before proceeding
  - unique-config-entry    : abort if the same host:port is already configured
  - reauthentication-flow  : async_step_reauth / async_step_reauth_confirm
  - reconfiguration-flow   : async_step_reconfigure
"""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
import homeassistant.helpers.config_validation as cv

from .const import (
    AUTH_METHOD_KEY,
    AUTH_METHOD_PASSWORD,
    AUTH_METHODS,
    CONF_AUTH_METHOD,
    CONF_CONTAINER_NAME,
    CONF_PROXY_CONFS_PATH,
    CONF_SCAN_INTERVAL,
    CONF_SITE_CONFS_PATH,
    CONF_SSH_HOST,
    CONF_SSH_KEY_PATH,
    CONF_SSH_PASSWORD,
    CONF_SSH_PORT,
    CONF_SSH_USER,
    DEFAULT_CONTAINER_NAME,
    DEFAULT_PROXY_CONFS_PATH,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SITE_CONFS_PATH,
    DEFAULT_SSH_PORT,
    DOMAIN,
)
from .exceptions import SWAGAuthError, SWAGConnectionError
from .ssh_client import SWAGSSHClient

_LOGGER = logging.getLogger(__name__)

# ── Schemas ───────────────────────────────────────────────────────────────────

STEP_SSH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SSH_HOST): cv.string,
        vol.Optional(CONF_SSH_PORT, default=DEFAULT_SSH_PORT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Required(CONF_SSH_USER): cv.string,
        vol.Required(CONF_AUTH_METHOD, default=AUTH_METHOD_PASSWORD): vol.In(AUTH_METHODS),
        vol.Optional(CONF_SSH_PASSWORD): cv.string,
        vol.Optional(CONF_SSH_KEY_PATH): cv.string,
    }
)

STEP_SWAG_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PROXY_CONFS_PATH, default=DEFAULT_PROXY_CONFS_PATH): cv.string,
        vol.Required(CONF_SITE_CONFS_PATH, default=DEFAULT_SITE_CONFS_PATH): cv.string,
        vol.Required(CONF_CONTAINER_NAME, default=DEFAULT_CONTAINER_NAME): cv.string,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            vol.Coerce(int), vol.Range(min=5, max=3600)
        ),
    }
)

# ── Validation helpers ────────────────────────────────────────────────────────


async def _validate_ssh(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    """Return error dict (empty = OK).  Test SSH credentials only."""
    errors: dict[str, str] = {}
    auth = data.get(CONF_AUTH_METHOD, AUTH_METHOD_PASSWORD)
    if auth == AUTH_METHOD_PASSWORD and not data.get(CONF_SSH_PASSWORD):
        errors[CONF_SSH_PASSWORD] = "password_required"
        return errors
    if auth == AUTH_METHOD_KEY and not data.get(CONF_SSH_KEY_PATH):
        errors[CONF_SSH_KEY_PATH] = "key_path_required"
        return errors

    client = SWAGSSHClient(data)
    try:
        await hass.async_add_executor_job(client.test_connection)
    except SWAGAuthError:
        errors["base"] = "invalid_auth"
    except SWAGConnectionError:
        errors["base"] = "cannot_connect"
    except Exception:  # noqa: BLE001
        errors["base"] = "unknown"
    return errors


async def _validate_swag(
    hass: HomeAssistant, ssh_data: dict[str, Any], swag_data: dict[str, Any]
) -> dict[str, str]:
    """Validate proxy-confs path, site-confs path, and container name."""
    errors: dict[str, str] = {}
    client = SWAGSSHClient({**ssh_data, **swag_data})
    try:
        await hass.async_add_executor_job(client.connect)
        if not await hass.async_add_executor_job(client.test_proxy_path):
            errors[CONF_PROXY_CONFS_PATH] = "invalid_path"
        if not await hass.async_add_executor_job(client.test_site_path):
            errors[CONF_SITE_CONFS_PATH] = "invalid_path"
        if not await hass.async_add_executor_job(client.test_container):
            errors[CONF_CONTAINER_NAME] = "container_not_found"
    except SWAGAuthError:
        errors["base"] = "invalid_auth"
    except SWAGConnectionError:
        errors["base"] = "cannot_connect"
    except Exception:  # noqa: BLE001
        errors["base"] = "unknown"
    finally:
        await hass.async_add_executor_job(client.disconnect)
    return errors


def _unique_id(data: dict[str, Any]) -> str:
    """Build a stable unique ID from host + port."""
    return f"{data[CONF_SSH_HOST]}:{data.get(CONF_SSH_PORT, DEFAULT_SSH_PORT)}"


# ── Config flow ───────────────────────────────────────────────────────────────


class SWAGProxyConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Two-step config flow: SSH → SWAG settings."""

    VERSION = 1

    def __init__(self) -> None:
        self._ssh_data: dict[str, Any] = {}

    # Step 1 — SSH credentials
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await _validate_ssh(self.hass, user_input)
            if not errors:
                # IQS: unique-config-entry
                uid = _unique_id(user_input)
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_configured()
                self._ssh_data = user_input
                return await self.async_step_swag()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_SSH_SCHEMA,
            errors=errors,
        )

    # Step 2 — SWAG-specific settings
    async def async_step_swag(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await _validate_swag(self.hass, self._ssh_data, user_input)
            if not errors:
                return self.async_create_entry(
                    title=f"SWAG @ {self._ssh_data[CONF_SSH_HOST]}",
                    data={**self._ssh_data, **user_input},
                )

        return self.async_show_form(
            step_id="swag",
            data_schema=STEP_SWAG_SCHEMA,
            errors=errors,
        )

    # IQS: reauthentication-flow — triggered automatically when SSH auth fails
    async def async_step_reauth(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            new_ssh = {**reauth_entry.data, **user_input}
            errors = await _validate_ssh(self.hass, new_ssh)
            if not errors:
                self.hass.config_entries.async_update_entry(
                    reauth_entry, data={**reauth_entry.data, **user_input}
                )
                await self.hass.config_entries.async_reload(reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        # Show only auth fields — host/port are already known
        current = reauth_entry.data
        auth = current.get(CONF_AUTH_METHOD, AUTH_METHOD_PASSWORD)
        schema = vol.Schema(
            {
                vol.Required(CONF_AUTH_METHOD, default=auth): vol.In(AUTH_METHODS),
                vol.Optional(CONF_SSH_PASSWORD): cv.string,
                vol.Optional(CONF_SSH_KEY_PATH): cv.string,
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": current.get(CONF_SSH_HOST, "")},
        )

    # IQS: reconfiguration-flow — lets user change SWAG paths without re-adding
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        reconfig_entry = self._get_reconfigure_entry()

        if user_input is not None:
            errors = await _validate_swag(self.hass, dict(reconfig_entry.data), user_input)
            if not errors:
                self.hass.config_entries.async_update_entry(
                    reconfig_entry,
                    data={**reconfig_entry.data, **user_input},
                )
                await self.hass.config_entries.async_reload(reconfig_entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")

        current = reconfig_entry.data
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PROXY_CONFS_PATH,
                    default=current.get(CONF_PROXY_CONFS_PATH, DEFAULT_PROXY_CONFS_PATH),
                ): cv.string,
                vol.Required(
                    CONF_SITE_CONFS_PATH,
                    default=current.get(CONF_SITE_CONFS_PATH, DEFAULT_SITE_CONFS_PATH),
                ): cv.string,
                vol.Required(
                    CONF_CONTAINER_NAME,
                    default=current.get(CONF_CONTAINER_NAME, DEFAULT_CONTAINER_NAME),
                ): cv.string,
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )

    # ── Options flow ──────────────────────────────────────────────────────────

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "SWAGProxyOptionsFlow":
        return SWAGProxyOptionsFlow(config_entry)


class SWAGProxyOptionsFlow(config_entries.OptionsFlow):
    """Let the user update scan interval without full reconfigure."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options or self.config_entry.data
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
