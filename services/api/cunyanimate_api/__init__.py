"""CUNYAnimate local API (Flask)."""

from .app import create_app
from .config import AppConfig, ConfigError

CONTRACT_VERSION = "1.0.0"

__all__ = ["create_app", "AppConfig", "ConfigError", "CONTRACT_VERSION"]
