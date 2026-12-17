import pytest
from fastapi.testclient import TestClient

from harbor.api import create_app
from harbor.settings import Settings, load_settings
from harbor.store import CatalogStore


@pytest.fixture
def settings() -> Settings:
    return load_settings()


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(CatalogStore(), settings))


def auth(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.api_token}"}


def test_stock_report_requires_token(client: TestClient) -> None:
    assert client.get("/v1/admin/stock-report").status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert client.get("/v1/admin/stock-report", headers=bad).status_code == 401


def test_stock_report(client: TestClient, settings: Settings) -> None:
    body = client.get("/v1/admin/stock-report", headers=auth(settings)).json()
    assert body["products"] == 3
    assert body["units_in_stock"] == 40 + 18 + 25
    assert body["low_stock"] == []


def test_reset_restores_seed_data(client: TestClient, settings: Settings) -> None:
    client.delete("/v1/products/prd_1001")
    assert client.post("/v1/admin/reset", headers=auth(settings)).status_code == 204
    assert client.get("/v1/products/prd_1001").status_code == 200


def test_admin_can_be_disabled() -> None:
    off = TestClient(create_app(CatalogStore(), Settings(admin_enabled=False)))
    assert off.get("/v1/admin/stock-report").status_code == 404
