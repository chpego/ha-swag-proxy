"""Shared data models for the SWAG Proxy Manager integration.

IQS rule: common-modules — domain objects used by coordinator, switch and diagnostics.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ConfDirectory(str, Enum):
    """Which SWAG nginx directory a conf file belongs to."""

    PROXY = "proxy-confs"
    SITE = "site-confs"


@dataclass(frozen=True)
class ProxyConf:
    """Immutable snapshot of a single SWAG nginx conf file.

    Only .conf and .conf.disabled files are represented here.
    .conf.sample files are intentionally excluded from management.
    """

    base_name: str
    """e.g. 'radarr.subdomain' or 'default'"""

    filename: str
    """Exact filename on disk, e.g. 'radarr.subdomain.conf.disabled'"""

    directory: ConfDirectory
    """Whether this file lives in proxy-confs or site-confs."""

    is_active: bool
    """True  → file ends with .conf (nginx loads it).
       False → file ends with .conf.disabled (nginx ignores it)."""

    @property
    def unique_key(self) -> str:
        """Stable key: '<directory>/<base_name>'."""
        return f"{self.directory.value}/{self.base_name}"

    @property
    def entity_unique_id_suffix(self) -> str:
        """Safe suffix for HA unique_id (no dots, slashes or hyphens)."""
        return self.unique_key.replace("/", "_").replace(".", "_").replace("-", "_")

    @property
    def friendly_name(self) -> str:
        """Human-readable label shown in HA UI.

        Naming convention inspired by nginx-proxy-manager-switches:
        simple, readable names — application name only, no technical prefix.

        Examples (proxy-confs):
          radarr.subdomain    → "Radarr"
          sonarr.subfolder    → "Sonarr"
          my-app.subdomain    → "My App"
          nextcloud.subdomain → "Nextcloud"

        Examples (site-confs):
          default             → "Default (site)"
          my-site             → "My Site (site)"

        The nginx method suffix (.subdomain / .subfolder / .subfolder2) is
        stripped so only the application name is exposed.  site-confs receive
        a short "(site)" disambiguator since they share the device with proxy
        entries.
        """
        name = self.base_name

        if self.directory == ConfDirectory.PROXY:
            # Strip trailing nginx method suffix
            for suffix in (".subdomain", ".subfolder2", ".subfolder"):
                if name.endswith(suffix):
                    name = name[: -len(suffix)]
                    break
            return name.replace("-", " ").replace("_", " ").title()

        # site-confs: readable name + short type hint
        return name.replace("-", " ").replace("_", " ").title() + " (site)"


@dataclass
class CoordinatorData:
    """Aggregated data returned by a single coordinator refresh."""

    confs: dict[str, ProxyConf] = field(default_factory=dict)
    """Keyed by ProxyConf.unique_key."""

    ssh_available: bool = True
    """False when the last SSH poll failed — used for availability tracking."""

    swag_version: str | None = None
    """SWAG Docker image version from org.opencontainers.image.version label.
    e.g. '1.29.0-ls218'. Populates DeviceInfo.sw_version."""
