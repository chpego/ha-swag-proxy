"""Custom exceptions for the SWAG Proxy Manager integration.

IQS rule: common-modules — shared error types live in one place.
IQS rule: action-exceptions — all public methods raise these typed exceptions.
"""


class SWAGError(Exception):
    """Base exception for all SWAG Proxy Manager errors."""


class SWAGAuthError(SWAGError):
    """Raised when SSH authentication fails (wrong password / key)."""


class SWAGConnectionError(SWAGError):
    """Raised when the SSH transport cannot be established."""


class SWAGCommandError(SWAGError):
    """Raised when a remote command exits with a non-zero status."""


class SWAGNginxError(SWAGError):
    """Raised when nginx -t fails, preventing an unsafe reload."""
