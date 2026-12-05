"""Explicit configuration for the local API."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8750
APP_DATA_ENV = "CUNYANIMATE_APP_DATA"
TOKEN_ENV = "CUNYANIMATE_LOCAL_TOKEN"
HOST_ENV = "CUNYANIMATE_HOST"
PORT_ENV = "CUNYANIMATE_PORT"
LESSONS_ENV = "CUNYANIMATE_LESSONS_DIR"


class ConfigError(ValueError):
    """Raised when configuration is unsafe or invalid."""


def default_app_data_dir() -> Path:
    """Development app-data directory, always outside the repository."""
    override = os.environ.get(APP_DATA_ENV)
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CUNYAnimate-dev"
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".local" / "share"
    return root / "CUNYAnimate-dev"


@dataclass(frozen=True)
class AppConfig:
    local_token: str
    app_data_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    # None means no limit. Tests and operators can still set a positive cap.
    max_pdf_bytes: int | None = None
    max_pdf_pages: int | None = None
    chunk_chars: int = 1200
    preview_ttl_seconds: int = 1800
    preview_retention_seconds: int = 86400
    preview_max_excerpts: int = 5
    preview_excerpt_chars: int = 1200
    job_concurrency: int = 2
    job_poll_seconds: float = 0.25
    # Optional folder that receives a plain copy of each published lesson (development aid).
    lessons_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.host not in LOOPBACK_HOSTS:
            raise ConfigError(
                "host must be a loopback address (127.0.0.1, ::1 or localhost)"
            )
        if not isinstance(self.port, int) or not 0 <= self.port <= 65535:
            raise ConfigError("port must be an integer between 0 and 65535")
        for name in ("max_pdf_bytes", "max_pdf_pages"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, int) or value < 1):
                raise ConfigError(f"{name} must be a positive integer or None")
        for name in (
            "chunk_chars", "preview_ttl_seconds",
            "preview_retention_seconds", "preview_max_excerpts", "preview_excerpt_chars", "job_concurrency",
        ):
            if not isinstance(getattr(self, name), int) or getattr(self, name) < 1:
                raise ConfigError(f"{name} must be a positive integer")
        if not isinstance(self.job_poll_seconds, (int, float)) or self.job_poll_seconds <= 0:
            raise ConfigError("job_poll_seconds must be a positive number")
        if not self.local_token:
            raise ConfigError("local_token must not be empty")
        object.__setattr__(self, "app_data_dir", Path(self.app_data_dir))
        if self.lessons_dir is not None:
            object.__setattr__(self, "lessons_dir", Path(self.lessons_dir))

    @property
    def db_path(self) -> Path:
        return self.app_data_dir / "cunyanimate.db"

    @property
    def media_dir(self) -> Path:
        """Private media root: videos/ (published), staging/ and work/ (transient)."""
        return self.app_data_dir / "media"

    def __repr__(self) -> str:  # never expose the token
        return (
            f"AppConfig(host={self.host!r}, port={self.port!r}, "
            f"app_data_dir={str(self.app_data_dir)!r}, local_token='***')"
        )
