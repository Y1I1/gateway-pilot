import pytest

from harbor.models import OrderCreate, OrderItem, OrderStatus, ProductCreate, ProductUpdate
from harbor.store import CatalogStore, ConflictError, NotFoundError


@pytest.fixture
def catalog() -> CatalogStore:
    return CatalogStore()


def test_seed_products(catalog: CatalogStore) -> None:
    products = catalog.list_products()
    assert len(products) == 3
    assert products[0].sku == "CAP-NAVY" or any(p.sku == "MUG-BLUE" for p in products)


def test_list_products_filters_by_tag(catalog: CatalogStore) -> None:
    apparel = catalog.list_products(tag="apparel")
    assert {p.sku for p in apparel} == {"TEE-WAVE", "CAP-NAVY"}
    kitchen = catalog.list_products(tag="KITCHEN")
    assert [p.sku for p in kitchen] == ["MUG-BLUE"]
    assert catalog.list_products(tag="no-such-tag") == []


def test_create_and_get_product(catalog: CatalogStore) -> None:
    created = catalog.create_product(
        ProductCreate(sku="PIN-GOLD", name="Gold Pin", price_cents=900, stock=10)
    )
    assert catalog.get_product(created.id).name == "Gold Pin"


def test_duplicate_sku_conflicts(catalog: CatalogStore) -> None:
    with pytest.raises(ConflictError):
        catalog.create_product(ProductCreate(sku="MUG-BLUE", name="Other", price_cents=1, stock=1))


def test_update_and_delete_product(catalog: CatalogStore) -> None:
    product = catalog.list_products()[0]
    updated = catalog.update_product(product.id, ProductUpdate(stock=99))
    assert updated.stock == 99
    catalog.delete_product(product.id)
    with pytest.raises(NotFoundError):
        catalog.get_product(product.id)


def test_order_reserves_stock_and_cancel_restores(catalog: CatalogStore) -> None:
    product = catalog.get_product("prd_1001")
    before = product.stock
    order = catalog.create_order(
        OrderCreate(
            customer_name="Alex Example",
            items=[OrderItem(product_id=product.id, quantity=2)],
        )
    )
    assert order.status is OrderStatus.CONFIRMED
    assert catalog.get_product(product.id).stock == before - 2
    cancelled = catalog.cancel_order(order.id)
    assert cancelled.status is OrderStatus.CANCELLED
    assert catalog.get_product(product.id).stock == before


def test_order_insufficient_stock(catalog: CatalogStore) -> None:
    with pytest.raises(ConflictError):
        catalog.create_order(
            OrderCreate(
                customer_name="Alex Example",
                items=[OrderItem(product_id="prd_1002", quantity=10_000)],
            )
        )


def test_restock_adds_stock(catalog: CatalogStore) -> None:
    before = catalog.get_product("prd_1003").stock
    assert catalog.restock_product("prd_1003", 5).stock == before + 5


def test_restock_unknown_product(catalog: CatalogStore) -> None:
    with pytest.raises(NotFoundError):
        catalog.restock_product("prd_missing", 1)
