import pytest

from harbor.settings import load_settings


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARBOR_ENV", "staging")
    monkeypatch.setenv("HARBOR_LOW_STOCK", "10")
    monkeypatch.setenv("HARBOR_ADMIN_ENABLED", "false")
    settings = load_settings()
    assert settings.environment == "staging"
    assert settings.low_stock_threshold == 10
    assert settings.admin_enabled is False


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HARBOR_ENV", raising=False)
    settings = load_settings()
    assert settings.environment == "development"
    assert settings.service_name == "harbor-catalog"
