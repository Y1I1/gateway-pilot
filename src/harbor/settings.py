"""Runtime settings, read once from the environment."""

import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return default if raw is None else int(raw)


@dataclass(frozen=True)
class Settings:
    service_name: str = field(
        default_factory=lambda: os.environ.get("HARBOR_SERVICE", "harbor-catalog")
    )
    environment: str = field(default_factory=lambda: os.environ.get("HARBOR_ENV", "development"))
    low_stock_threshold: int = field(default_factory=lambda: _env_int("HARBOR_LOW_STOCK", 5))
    admin_enabled: bool = field(default_factory=lambda: _env_bool("HARBOR_ADMIN_ENABLED", True))
    api_token: str = field(
        default_factory=lambda: os.environ.get("HARBOR_API_TOKEN", "pilot-debug-token-change-me")
    )


def load_settings() -> Settings:
    return Settings()
