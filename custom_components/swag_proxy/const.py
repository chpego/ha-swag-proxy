"""Constants for the SWAG Proxy Manager integration."""

DOMAIN = "swag_proxy"

# ── Config entry keys ────────────────────────────────────────────────────────
CONF_SSH_HOST = "ssh_host"
CONF_SSH_PORT = "ssh_port"
CONF_SSH_USER = "ssh_user"
CONF_SSH_PASSWORD = "ssh_password"
CONF_SSH_KEY_PATH = "ssh_key_path"
CONF_AUTH_METHOD = "auth_method"
CONF_PROXY_CONFS_PATH = "proxy_confs_path"
CONF_SITE_CONFS_PATH = "site_confs_path"
CONF_CONTAINER_NAME = "container_name"
CONF_SCAN_INTERVAL = "scan_interval"

# ── Auth methods ─────────────────────────────────────────────────────────────
AUTH_METHOD_PASSWORD = "password"
AUTH_METHOD_KEY = "key"
AUTH_METHODS = [AUTH_METHOD_PASSWORD, AUTH_METHOD_KEY]

# ── Defaults ─────────────────────────────────────────────────────────────────
DEFAULT_SSH_PORT = 22
DEFAULT_CONTAINER_NAME = "swag"
DEFAULT_PROXY_CONFS_PATH = "/config/nginx/proxy-confs"
DEFAULT_SITE_CONFS_PATH = "/config/nginx/site-confs"
DEFAULT_SCAN_INTERVAL = 30

# ── Runtime data keys (IQS: runtime-data) ────────────────────────────────────
DATA_COORDINATOR = "coordinator"

# ── Conf directory types ─────────────────────────────────────────────────────
CONF_DIR_PROXY = "proxy-confs"
CONF_DIR_SITE = "site-confs"
CONF_DIRS = [CONF_DIR_PROXY, CONF_DIR_SITE]

# ── Nginx file suffixes ───────────────────────────────────────────────────────
# .sample files are EXCLUDED — they are read-only examples, never managed
SUFFIX_ACTIVE = ".conf"
SUFFIX_DISABLED = ".conf.disabled"
# Only these two are manageable; .conf.sample is intentionally omitted
MANAGEABLE_SUFFIXES = (SUFFIX_ACTIVE, SUFFIX_DISABLED)

# ── Nginx commands ────────────────────────────────────────────────────────────
NGINX_TEST_CMD = "docker exec {container} nginx -t"
NGINX_RELOAD_CMD = "docker exec {container} nginx -s reload"

# ── IQS: parallel-updates — we serialize SSH writes to avoid race conditions ─
PARALLEL_UPDATES = 1

# ── SSH timeouts (seconds) ───────────────────────────────────────────────────
SSH_CONNECT_TIMEOUT = 10
SSH_BANNER_TIMEOUT = 10
SSH_AUTH_TIMEOUT = 10
SSH_EXEC_TIMEOUT = 15
