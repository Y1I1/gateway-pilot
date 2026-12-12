"""End-to-end journey against a fresh app instance (no external network)."""

from fastapi.testclient import TestClient

from harbor.api import create_app
from harbor.store import CatalogStore


def test_shopper_journey() -> None:
    client = TestClient(create_app(CatalogStore()))

    listing = client.get("/v1/products")
    assert listing.status_code == 200
    assert len(listing.json()) >= 3

    mug = next(p for p in listing.json() if p["sku"] == "MUG-BLUE")
    order = client.post(
        "/v1/orders",
        json={
            "customer_name": "Jordan Demo",
            "items": [{"product_id": mug["id"], "quantity": 2}],
        },
    )
    assert order.status_code == 201
    body = order.json()
    assert body["total_cents"] == mug["price_cents"] * 2
    assert body["status"] == "confirmed"

    after = client.get(f"/v1/products/{mug['id']}").json()
    assert after["stock"] == mug["stock"] - 2

    cancelled = client.post(f"/v1/orders/{body['id']}/cancel")
    assert cancelled.status_code == 200
    restored = client.get(f"/v1/products/{mug['id']}").json()
    assert restored["stock"] == mug["stock"]
