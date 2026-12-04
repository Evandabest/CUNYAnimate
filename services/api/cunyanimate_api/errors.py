"""Service errors that map to the versioned error shape."""

from __future__ import annotations


class ServiceError(Exception):
    """Carries an HTTP status, a stable snake_case code and a safe message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
