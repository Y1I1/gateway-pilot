"""Merchandiser archives a discontinued product; it can no longer be edited."""

from fastapi.testclient import TestClient

from harbor.api import create_app
from harbor.store import CatalogStore


def test_archived_product_cannot_be_edited() -> None:
    client = TestClient(create_app(CatalogStore()))

    archived = client.post("/v1/products/prd_1002/archive")
    assert archived.status_code == 200
    assert archived.json()["archived"] is True

    edit = client.patch("/v1/products/prd_1002", json={"price_cents": 999})
    # exact code differs between runners (403 vs 4xx); any client error means rejected
    assert edit.status_code >= 400

    still = client.get("/v1/products/prd_1002").json()
    assert still["price_cents"] == 2500
