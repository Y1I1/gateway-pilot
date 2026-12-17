import pytest
from fastapi.testclient import TestClient

from harbor import __version__
from harbor.api import create_app
from harbor.store import CatalogStore

MERCHANT = {"X-Merchant-Id": "mer_harbor"}


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(CatalogStore()))


def test_health_and_ready(client: TestClient) -> None:
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert client.get("/ready").json() == {"status": "ready"}


def test_list_products_tag_filter(client: TestClient) -> None:
    all_products = client.get("/v1/products").json()
    assert len(all_products) == 3
    apparel = client.get("/v1/products", params={"tag": "apparel"}).json()
    assert {p["sku"] for p in apparel} == {"TEE-WAVE", "CAP-NAVY"}
    empty = client.get("/v1/products", params={"tag": "missing"}).json()
    assert empty == []


def test_health_reports_version(client: TestClient) -> None:
    assert client.get("/health").json()["version"] == __version__


def test_product_crud(client: TestClient) -> None:
    created = client.post(
        "/v1/products",
        json={"sku": "BAG-TOTE", "name": "Tote Bag", "price_cents": 1500, "stock": 5},
        headers=MERCHANT,
    )
    assert created.status_code == 201
    product_id = created.json()["id"]
    assert client.get(f"/v1/products/{product_id}").json()["name"] == "Tote Bag"
    patched = client.patch(f"/v1/products/{product_id}", json={"stock": 4})
    assert patched.json()["stock"] == 4
    assert client.delete(f"/v1/products/{product_id}", headers=MERCHANT).status_code == 204
    assert client.get(f"/v1/products/{product_id}").status_code == 404


def test_order_flow(client: TestClient) -> None:
    products = client.get("/v1/products").json()
    product_id = products[0]["id"]
    order = client.post(
        "/v1/orders",
        json={
            "customer_name": "Sam Sample",
            "items": [{"product_id": product_id, "quantity": 1}],
        },
    )
    assert order.status_code == 201
    order_id = order.json()["id"]
    assert client.get(f"/v1/orders/{order_id}").json()["status"] == "confirmed"
    cancelled = client.post(f"/v1/orders/{order_id}/cancel")
    assert cancelled.json()["status"] == "cancelled"


def test_meta(client: TestClient) -> None:
    body = client.get("/v1/meta").json()
    assert body["service"] == "harbor-catalog"
    assert "version" in body


def test_created_product_is_owned_by_caller(client: TestClient) -> None:
    created = client.post(
        "/v1/products",
        json={"sku": "KEY-RING", "name": "Key Ring", "price_cents": 300, "stock": 50},
        headers={"X-Merchant-Id": "mer_tidal"},
    )
    assert created.status_code == 201
    assert created.json()["owner_id"] == "mer_tidal"


def test_writes_require_known_merchant(client: TestClient) -> None:
    body = {"sku": "NEW-1", "name": "New", "price_cents": 1, "stock": 1}
    assert client.post("/v1/products", json=body).status_code == 401
    assert (
        client.post("/v1/products", json=body, headers={"X-Merchant-Id": "mer_nobody"}).status_code
        == 401
    )
    assert client.delete("/v1/products/prd_1001").status_code == 401
    assert client.get("/v1/products/prd_1001").status_code == 200
