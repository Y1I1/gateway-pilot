import pytest
from fastapi.testclient import TestClient

from harbor import __version__
from harbor.api import create_app
from harbor.store import CatalogStore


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
    )
    assert created.status_code == 201
    product_id = created.json()["id"]
    assert client.get(f"/v1/products/{product_id}").json()["name"] == "Tote Bag"
    patched = client.patch(f"/v1/products/{product_id}", json={"stock": 4})
    assert patched.json()["stock"] == 4
    assert client.delete(f"/v1/products/{product_id}").status_code == 204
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


def test_products_paginated(client: TestClient) -> None:
    response = client.get("/v1/products", params={"page": 1, "page_size": 2})
    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "3"
    assert response.headers["X-Page-Count"] == "2"
    body = response.json()
    assert len(body) <= 2
    assert body[0]["id"] == "prd_1001"


def test_products_pagination_validation(client: TestClient) -> None:
    assert client.get("/v1/products", params={"page": 0, "page_size": 2}).status_code == 422
    assert client.get("/v1/products", params={"page_size": 500}).status_code == 422


def test_products_unpaginated_by_default(client: TestClient) -> None:
    assert len(client.get("/v1/products").json()) == 3
