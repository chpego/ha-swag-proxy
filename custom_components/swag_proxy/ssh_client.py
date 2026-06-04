"""SSH client for SWAG Proxy Manager.

Handles all remote operations over a persistent (auto-reconnecting) SSH
connection using paramiko.  All public methods are synchronous and meant to be
called via hass.async_add_executor_job().

IQS rules covered here:
  - test-before-configure  : test_connection() used in config_flow
  - test-before-setup      : connect() called in async_setup_entry
  - log-when-unavailable   : connect/disconnect logged once at INFO level
  - action-exceptions      : every method raises typed SWAGError subclasses
  - common-modules         : exceptions imported from exceptions.py
"""
from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

import paramiko

from .const import (
    AUTH_METHOD_KEY,
    AUTH_METHOD_PASSWORD,
    CONF_AUTH_METHOD,
    CONF_CONTAINER_NAME,
    CONF_PROXY_CONFS_PATH,
    CONF_SITE_CONFS_PATH,
    CONF_SSH_HOST,
    CONF_SSH_KEY_PATH,
    CONF_SSH_PASSWORD,
    CONF_SSH_PORT,
    CONF_SSH_USER,
    DEFAULT_CONTAINER_NAME,
    DEFAULT_PROXY_CONFS_PATH,
    DEFAULT_SITE_CONFS_PATH,
    MANAGEABLE_SUFFIXES,
    NGINX_RELOAD_CMD,
    NGINX_TEST_CMD,
    SSH_AUTH_TIMEOUT,
    SSH_BANNER_TIMEOUT,
    SSH_CONNECT_TIMEOUT,
    SSH_EXEC_TIMEOUT,
    SUFFIX_ACTIVE,
    SUFFIX_DISABLED,
)
from .exceptions import (
    SWAGAuthError,
    SWAGCommandError,
    SWAGConnectionError,
    SWAGNginxError,
)
from .models import ConfDirectory, CoordinatorData, ProxyConf

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)

# Map path config key → ConfDirectory enum
_DIR_MAP: dict[str, ConfDirectory] = {
    "proxy": ConfDirectory.PROXY,
    "site": ConfDirectory.SITE,
}


class SWAGSSHClient:
    """Manages a persistent SSH connection to the Docker host running SWAG."""

    def __init__(self, config: dict) -> None:
        self._host: str = config[CONF_SSH_HOST]
        self._port: int = int(config.get(CONF_SSH_PORT, 22))
        self._user: str = config[CONF_SSH_USER]
        self._auth_method: str = config.get(CONF_AUTH_METHOD, AUTH_METHOD_PASSWORD)
        self._password: str | None = config.get(CONF_SSH_PASSWORD)
        self._key_path: str | None = config.get(CONF_SSH_KEY_PATH)
        self._proxy_path: str = config.get(CONF_PROXY_CONFS_PATH, DEFAULT_PROXY_CONFS_PATH)
        self._site_path: str = config.get(CONF_SITE_CONFS_PATH, DEFAULT_SITE_CONFS_PATH)
        self._container: str = config.get(CONF_CONTAINER_NAME, DEFAULT_CONTAINER_NAME)

        self._client: paramiko.SSHClient | None = None
        self._was_unavailable: bool = False  # IQS: log-when-unavailable state tracker

    # ── Connection ────────────────────────────────────────────────────────────

    def connect(self) -> None:
        """Open the SSH connection.  Raises SWAGAuthError / SWAGConnectionError."""
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        kwargs: dict = {
            "hostname": self._host,
            "port": self._port,
            "username": self._user,
            "timeout": SSH_CONNECT_TIMEOUT,
            "banner_timeout": SSH_BANNER_TIMEOUT,
            "auth_timeout": SSH_AUTH_TIMEOUT,
        }

        if self._auth_method == AUTH_METHOD_KEY:
            kwargs["key_filename"] = os.path.expanduser(self._key_path or "~/.ssh/id_rsa")
            kwargs["look_for_keys"] = False
            kwargs["allow_agent"] = False
        else:
            kwargs["password"] = self._password
            kwargs["look_for_keys"] = False
            kwargs["allow_agent"] = False

        try:
            client.connect(**kwargs)
        except paramiko.AuthenticationException as exc:
            raise SWAGAuthError(
                f"SSH authentication failed for {self._user}@{self._host}"
            ) from exc
        except (paramiko.SSHException, OSError) as exc:
            raise SWAGConnectionError(
                f"Cannot connect to {self._host}:{self._port} — {exc}"
            ) from exc

        self._client = client
        _LOGGER.debug("SSH connected to %s:%s", self._host, self._port)

    def disconnect(self) -> None:
        """Gracefully close the SSH connection."""
        if self._client:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None
            _LOGGER.debug("SSH disconnected from %s", self._host)

    def _ensure_connected(self) -> None:
        """Reconnect transparently if the transport has dropped."""
        if self._client is None:
            self.connect()
            return
        transport = self._client.get_transport()
        if transport is None or not transport.is_active():
            _LOGGER.debug("SSH transport lost — reconnecting to %s", self._host)
            self.disconnect()
            self.connect()

    # ── Low-level execution ───────────────────────────────────────────────────

    def _exec(self, command: str) -> tuple[str, str]:
        """Run *command* over SSH.

        Returns (stdout, stderr).
        Raises SWAGConnectionError or SWAGCommandError on failure.
        """
        self._ensure_connected()
        _LOGGER.debug("SSH exec: %s", command)
        try:
            _, stdout_fh, stderr_fh = self._client.exec_command(  # type: ignore[union-attr]
                command, timeout=SSH_EXEC_TIMEOUT
            )
            exit_code = stdout_fh.channel.recv_exit_status()
            out = stdout_fh.read().decode("utf-8", errors="replace").strip()
            err = stderr_fh.read().decode("utf-8", errors="replace").strip()
        except (paramiko.SSHException, OSError) as exc:
            raise SWAGConnectionError(f"SSH exec failed: {exc}") from exc

        if exit_code != 0:
            raise SWAGCommandError(
                f"Command exited {exit_code}: {command!r} — stderr={err}"
            )
        return out, err

    # ── SWAG directory scanning ───────────────────────────────────────────────

    def _scan_directory(self, path: str, directory: ConfDirectory) -> dict[str, ProxyConf]:
        """Scan *path* and return manageable conf files keyed by unique_key.

        .conf.sample files are intentionally ignored — they are read-only
        examples bundled by SWAG and must not be managed by this integration.
        """
        # Build a shell glob that matches only .conf and .conf.disabled
        cmd = (
            f"find {path} -maxdepth 1 -type f "
            r"\( -name '*.conf' -o -name '*.conf.disabled' \) "
            "| sort"
        )
        try:
            out, _ = self._exec(cmd)
        except (SWAGCommandError, SWAGConnectionError) as exc:
            _LOGGER.warning("Cannot scan %s: %s", path, exc)
            return {}

        confs: dict[str, ProxyConf] = {}
        for filepath in out.splitlines():
            filepath = filepath.strip()
            if not filepath:
                continue
            filename = os.path.basename(filepath)

            if filename.endswith(SUFFIX_DISABLED):
                base = filename[: -len(SUFFIX_DISABLED)]
                is_active = False
            elif filename.endswith(SUFFIX_ACTIVE):
                base = filename[: -len(SUFFIX_ACTIVE)]
                is_active = True
            else:
                continue

            conf = ProxyConf(
                base_name=base,
                filename=filename,
                directory=directory,
                is_active=is_active,
            )
            # Active entry wins over disabled for the same base name
            existing = confs.get(conf.unique_key)
            if existing is None or not existing.is_active:
                confs[conf.unique_key] = conf

        _LOGGER.debug(
            "Scanned %s: found %d manageable conf(s)", path, len(confs)
        )
        return confs

    def list_all_confs(self) -> CoordinatorData:
        """Scan proxy-confs and site-confs and return aggregated data.

        IQS log-when-unavailable: logs once on failure, once on recovery.
        """
        try:
            proxy = self._scan_directory(self._proxy_path, ConfDirectory.PROXY)
            site = self._scan_directory(self._site_path, ConfDirectory.SITE)
        except (SWAGConnectionError, SWAGAuthError) as exc:
            if not self._was_unavailable:
                _LOGGER.warning(
                    "SWAG host %s is unavailable: %s. Will retry silently.", self._host, exc
                )
                self._was_unavailable = True
            return CoordinatorData(confs={}, ssh_available=False)

        if self._was_unavailable:
            _LOGGER.info("SWAG host %s is back online.", self._host)
            self._was_unavailable = False

        return CoordinatorData(confs={**proxy, **site}, ssh_available=True)

    # ── Enable / Disable ──────────────────────────────────────────────────────

    def enable_conf(self, conf: ProxyConf) -> None:
        """Rename *conf* from .conf.disabled → .conf, then gracefully reload nginx.

        Raises SWAGCommandError / SWAGNginxError on failure.
        """
        dir_path = self._path_for(conf.directory)
        src = f"{dir_path}/{conf.base_name}{SUFFIX_DISABLED}"
        dst = f"{dir_path}/{conf.base_name}{SUFFIX_ACTIVE}"

        # Guard: source must exist
        self._exec(f"test -f {src}")
        _LOGGER.info("Enabling: %s → %s", src, dst)
        self._exec(f"mv -- {src} {dst}")
        self._nginx_reload()

    def disable_conf(self, conf: ProxyConf) -> None:
        """Rename *conf* from .conf → .conf.disabled, then gracefully reload nginx.

        Raises SWAGCommandError / SWAGNginxError on failure.
        """
        dir_path = self._path_for(conf.directory)
        src = f"{dir_path}/{conf.base_name}{SUFFIX_ACTIVE}"
        dst = f"{dir_path}/{conf.base_name}{SUFFIX_DISABLED}"

        self._exec(f"test -f {src}")
        _LOGGER.info("Disabling: %s → %s", src, dst)
        self._exec(f"mv -- {src} {dst}")
        self._nginx_reload()

    def _nginx_reload(self) -> None:
        """Test nginx config, then graceful reload.  Raises SWAGNginxError on bad config."""
        test_cmd = NGINX_TEST_CMD.format(container=self._container)
        reload_cmd = NGINX_RELOAD_CMD.format(container=self._container)
        try:
            self._exec(test_cmd)
        except SWAGCommandError as exc:
            raise SWAGNginxError(
                f"nginx -t failed — reload aborted to protect your config: {exc}"
            ) from exc
        self._exec(reload_cmd)
        _LOGGER.info("nginx reloaded in container '%s'", self._container)

    # ── Validation helpers (used in config_flow) ──────────────────────────────

    def test_connection(self) -> None:
        """Open then immediately close an SSH connection.  Used in config_flow step 1."""
        self.connect()
        self.disconnect()

    def test_proxy_path(self) -> bool:
        """Return True if the proxy-confs directory exists on the remote host."""
        try:
            self._exec(f"test -d {self._proxy_path}")
            return True
        except (SWAGCommandError, SWAGConnectionError):
            return False

    def test_site_path(self) -> bool:
        """Return True if the site-confs directory exists on the remote host."""
        try:
            self._exec(f"test -d {self._site_path}")
            return True
        except (SWAGCommandError, SWAGConnectionError):
            return False

    def test_container(self) -> bool:
        """Return True if the SWAG Docker container is currently running."""
        try:
            out, _ = self._exec(
                f"docker inspect --format='{{{{.State.Running}}}}' {self._container}"
            )
            return out.strip().lower() == "true"
        except (SWAGCommandError, SWAGConnectionError):
            return False

    def get_container_version(self) -> str | None:
        """Return the OCI image version label of the SWAG container, or None.

        Executes:
            docker inspect -f '{{ index .Config.Labels "org.opencontainers.image.version" }}' <container>

        This label is set by LinuxServer.io on every published image and reflects
        the exact image version currently running (e.g. "1.29.0-ls218").
        """
        try:
            out, _ = self._exec(
                f"docker inspect -f "
                f"'{{{{ index .Config.Labels \"org.opencontainers.image.version\" }}}}' "
                f"{self._container}"
            )
            version = out.strip().strip("'\"")
            return version if version else None
        except (SWAGCommandError, SWAGConnectionError) as exc:
            _LOGGER.debug("Could not retrieve container version: %s", exc)
            return None

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _path_for(self, directory: ConfDirectory) -> str:
        return self._proxy_path if directory == ConfDirectory.PROXY else self._site_path
