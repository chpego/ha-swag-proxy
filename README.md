# SWAG Proxy Manager

[![GitHub Release](https://img.shields.io/github/release/chpego/ha-swag-proxy?style=for-the-badge)](https://github.com/chpego/ha-swag-proxy/releases)
[![HACS](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://hacs.xyz)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](LICENSE)

A Home Assistant custom integration that manages [SWAG (Secure Web Application Gateway)](https://github.com/linuxserver/docker-swag) proxy configuration files via SSH.

Each `.conf` / `.conf.disabled` file found in `proxy-confs` and `site-confs` becomes a **switch entity** in Home Assistant. Turning a switch **on** renames the file to `.conf` and gracefully reloads nginx. Turning it **off** renames it to `.conf.disabled`.

> **Note:** `.conf.sample` files are intentionally excluded — they are read-only examples bundled by SWAG and are not meant to be managed.

---

## How It Works

```
switch.radarr   ON  →  radarr.subdomain.conf           (nginx active)
switch.radarr   OFF →  radarr.subdomain.conf.disabled  (nginx ignoring it)
```

On every state change, the integration runs over SSH on the Docker host:

```bash
mv /path/proxy-confs/app.subdomain.conf{,.disabled}   # or the reverse
docker exec swag nginx -t && docker exec swag nginx -s reload
```

nginx is only reloaded if `nginx -t` passes first — your configuration is protected against bad files.

---

## Entity Naming

Entity names are kept simple and user-friendly, inspired by [nginx-proxy-manager-switches](https://github.com/InTheDaylight14/nginx-proxy-manager-switches):

| File | Entity name |
|---|---|
| `radarr.subdomain.conf` | **Radarr** |
| `sonarr.subfolder.conf` | **Sonarr** |
| `nextcloud.subdomain.conf.disabled` | **Nextcloud** |
| `my-app.subdomain.conf` | **My App** |
| `default.conf` (site-confs) | **Default (site)** |

The nginx method suffix (`.subdomain`, `.subfolder`) is stripped automatically so only the application name is shown.

---

## Requirements

| Requirement | Detail |
|---|---|
| Home Assistant | ≥ 2024.1 |
| Python dependency | `paramiko` (auto-installed) |
| SSH access | From the HA host to the Docker host running SWAG |
| Docker permissions | The SSH user must be able to run `docker exec` |

### Preparing SSH access

The integration connects to the Docker host over SSH to rename files and reload nginx. Generate a dedicated key pair on your Home Assistant host:

```bash
ssh-keygen -t ed25519 -f /config/.ssh/swag_key -N ""
```

Then add the public key to the Docker host:

```bash
# On the Docker host
mkdir -p ~/.ssh && chmod 700 ~/.ssh
cat >> ~/.ssh/authorized_keys << EOF
<paste content of /config/.ssh/swag_key.pub here>
EOF
chmod 600 ~/.ssh/authorized_keys
```

Verify the SSH user can run Docker commands:

```bash
ssh user@docker-host "docker exec swag nginx -t"
```

Find the exact path of your proxy-confs directory on the Docker host:

```bash
docker inspect swag | grep -A5 '"Binds"'
# Example output: "/mnt/data/swag/config:/config"
# → proxy-confs path: /mnt/data/swag/config/nginx/proxy-confs
# → site-confs path:  /mnt/data/swag/config/nginx/site-confs
```

---

## Installation

### Via HACS (recommended)

1. In HACS → **Integrations** → **⋮** → **Custom repositories**
2. Add this repository URL, category **Integration**
3. Search for **SWAG Proxy Manager** → **Download**
4. Restart Home Assistant

### Manual

```bash
cp -r custom_components/swag_proxy /config/custom_components/swag_proxy
```
Restart Home Assistant.

---

## Configuration

Go to **Settings → Devices & Services → + Add Integration → SWAG Proxy Manager**

### Step 1 — SSH Connection

| Field | Example | Description |
|---|---|---|
| SSH Host | `192.168.1.10` | IP or hostname of the Docker host |
| SSH Port | `22` | SSH port (default: 22) |
| Username | `user` | SSH username |
| Auth method | `password` / `key` | |
| Password | `••••` | If using password auth |
| Private key path | `/config/.ssh/swag_key` | Path **on the HA host** if using key auth |

### Step 2 — SWAG Settings

| Field | Example | Description |
|---|---|---|
| proxy-confs path | `/mnt/data/swag/config/nginx/proxy-confs` | Path **on the Docker host** |
| site-confs path | `/mnt/data/swag/config/nginx/site-confs` | Path **on the Docker host** |
| Container name | `swag` | Docker container name |
| Scan interval | `30` | Seconds between directory polls (5–3600) |

---

## Entities

One switch entity per `.conf` or `.conf.disabled` file found across both directories:

| Entity | Source file | State |
|---|---|---|
| `switch.radarr` | `proxy-confs/radarr.subdomain.conf` | ON |
| `switch.sonarr` | `proxy-confs/sonarr.subfolder.conf.disabled` | OFF |
| `switch.default_site` | `site-confs/default.conf` | ON |

All entities are grouped under a single **Device** named `SWAG @ <host>`, which also displays the running image version (e.g. `1.29.0-ls218`).

**Extra state attributes** available on each entity:

| Attribute | Example value |
|---|---|
| `directory` | `proxy-confs` |
| `base_name` | `radarr.subdomain` |
| `filename` | `radarr.subdomain.conf` |

---

## Data Update

The integration uses a `DataUpdateCoordinator` that polls both SWAG directories over SSH every N seconds (configurable, default 30 s).

After every enable/disable action, an immediate refresh is triggered so the HA state reflects the change without waiting for the next poll.

If the SSH host becomes unreachable, a single warning is logged. When it comes back online, a recovery message is logged. All entities become **unavailable** during the outage.

---

## Re-authentication

If SSH credentials change (password rotation, key replacement), Home Assistant will automatically display a re-authentication notification in **Settings → Devices & Services**. Update your credentials without removing and re-adding the integration.

## Reconfiguration

To change directory paths, container name, or scan interval without removing the entry: **Settings → Devices & Services → SWAG Proxy Manager → ⋮ → Reconfigure**.

---

## Automation Examples

### Disable a proxy at night

```yaml
automation:
  - alias: "Disable Radarr after midnight"
    trigger:
      - platform: time
        at: "00:00:00"
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.radarr
```

### Enable a proxy only when home

```yaml
automation:
  - alias: "Internal site only when home"
    trigger:
      - platform: state
        entity_id: person.me
        to: "home"
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.intranet_site
```

### Toggle multiple proxies at once

```yaml
automation:
  - alias: "Maintenance mode — disable all external proxies"
    trigger:
      - platform: state
        entity_id: input_boolean.maintenance_mode
        to: "on"
    action:
      - service: switch.turn_off
        target:
          entity_id:
            - switch.radarr
            - switch.sonarr
            - switch.nextcloud
```

---

## Known Limitations

- **`.conf.sample` files are not managed** — intentional exclusion; they are read-only SWAG examples.
- The nginx reload is **blocked if `nginx -t` fails** — fix the broken conf file before retrying.
- Files physically deleted from disk cause their switch entity to become **unavailable** but are not automatically removed from the HA entity registry (manual cleanup via Developer Tools if desired).
- The integration requires the SSH user to have **Docker access** on the remote host.

---

## Troubleshooting

**Entity is unavailable**
→ Test SSH manually: `ssh user@docker-host -p 22`
→ Check HA logs: **Settings → System → Logs → swag_proxy**

**`container_not_found` error during setup**
→ Check the container is running: `docker inspect swag | grep Running`
→ Verify the SSH user can run: `docker exec swag nginx -t`

**nginx won't reload / nginx -t fails**
→ The integration protects your config: reload is cancelled if `nginx -t` fails
→ Fix the error in the relevant conf file, then retry the switch

**Diagnostics**
→ **Settings → Devices → SWAG @ \<host\> → Download diagnostics**
→ Produces a full JSON snapshot (credentials redacted) for bug reports

---

## Removal

1. **Settings → Devices & Services → SWAG Proxy Manager → Delete**
2. Remove `custom_components/swag_proxy/` if manually installed
3. Revoke the SSH key on the Docker host: remove the line from `~/.ssh/authorized_keys`

---

## Code Structure

```
custom_components/swag_proxy/
├── __init__.py          # Entry setup / unload (runtime_data, ConfigEntryAuthFailed)
├── manifest.json        # HA / HACS metadata
├── const.py             # All constants
├── exceptions.py        # Typed exceptions (SWAGError, SWAGAuthError …)
├── models.py            # Shared dataclasses (ProxyConf, CoordinatorData)
├── ssh_client.py        # Paramiko SSH client + SWAG operations
├── coordinator.py       # DataUpdateCoordinator (polling + version detection)
├── config_flow.py       # UI setup, reauth, reconfigure flows
├── switch.py            # SwitchEntity per conf file
├── diagnostics.py       # Downloadable diagnostics
├── quality_scale.yaml   # IQS compliance tracking
├── brand/
│   ├── icon.png         # 256×256 integration icon
│   └── logo.png         # LinuxServer.io horizontal logo
├── strings.json         # UI labels (base)
└── translations/
    ├── en.json
    └── fr.json
```

---

## License

MIT — see [LICENSE](LICENSE).
