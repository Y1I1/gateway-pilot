"""Merchandiser restocks a product after a sale."""

from fastapi.testclient import TestClient

from harbor.api import create_app
from harbor.store import CatalogStore


def test_merchandiser_restocks_after_sale() -> None:
    client = TestClient(create_app(CatalogStore()))
    cap = client.get("/v1/products/prd_1003").json()

    restocked = client.post("/v1/products/prd_1003/restock", json={"quantity": 10})
    assert restocked.status_code == 200
    assert restocked.json()["stock"] == cap["stock"] + 10
