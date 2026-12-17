"""In-memory store seeded with made-up catalog data (no real customers or systems)."""

from copy import deepcopy
from threading import Lock
from uuid import uuid4

from harbor.models import (
    Order,
    OrderCreate,
    OrderStatus,
    Product,
    ProductCreate,
    ProductUpdate,
)

_SEED_PRODUCTS = [
    Product(
        id="prd_1001",
        sku="MUG-BLUE",
        name="Harbor Blue Mug",
        price_cents=1200,
        stock=40,
        tags=["kitchen", "ceramic"],
    ),
    Product(
        id="prd_1002",
        sku="TEE-WAVE",
        name="Wave Tee",
        price_cents=2500,
        stock=18,
        tags=["apparel"],
    ),
    Product(
        id="prd_1003",
        sku="CAP-NAVY",
        name="Navy Cap",
        price_cents=1800,
        stock=25,
        tags=["apparel", "accessories"],
    ),
]


class NotFoundError(LookupError):
    pass


class ConflictError(RuntimeError):
    pass


class ForbiddenError(PermissionError):
    pass


class CatalogStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._products: dict[str, Product] = {p.id: deepcopy(p) for p in _SEED_PRODUCTS}
        self._orders: dict[str, Order] = {}

    def list_products(self, tag: str | None = None) -> list[Product]:
        with self._lock:
            products = list(self._products.values())
            if tag is not None:
                needle = tag.casefold()
                products = [p for p in products if any(t.casefold() == needle for t in p.tags)]
            return sorted(products, key=lambda p: p.id)

    def get_product(self, product_id: str) -> Product:
        with self._lock:
            product = self._products.get(product_id)
            if product is None:
                raise NotFoundError(product_id)
            return deepcopy(product)

    def create_product(self, data: ProductCreate) -> Product:
        with self._lock:
            if any(p.sku == data.sku for p in self._products.values()):
                raise ConflictError(f"sku already exists: {data.sku}")
            product = Product(id=f"prd_{uuid4().hex[:8]}", **data.model_dump())
            self._products[product.id] = product
            return deepcopy(product)

    def update_product(self, product_id: str, data: ProductUpdate) -> Product:
        with self._lock:
            current = self._products.get(product_id)
            if current is None:
                raise NotFoundError(product_id)
            if current.archived:
                raise ForbiddenError(f"product is archived: {product_id}")
            updated = current.model_copy(
                update={k: v for k, v in data.model_dump().items() if v is not None}
            )
            self._products[product_id] = updated
            return deepcopy(updated)

    def archive_product(self, product_id: str) -> Product:
        with self._lock:
            current = self._products.get(product_id)
            if current is None:
                raise NotFoundError(product_id)
            archived = current.model_copy(update={"archived": True})
            self._products[product_id] = archived
            return deepcopy(archived)

    def delete_product(self, product_id: str) -> None:
        with self._lock:
            if product_id not in self._products:
                raise NotFoundError(product_id)
            del self._products[product_id]

    def list_orders(self) -> list[Order]:
        with self._lock:
            return sorted(self._orders.values(), key=lambda o: o.id)

    def get_order(self, order_id: str) -> Order:
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise NotFoundError(order_id)
            return deepcopy(order)

    def create_order(self, data: OrderCreate) -> Order:
        with self._lock:
            total = 0
            reserved: list[tuple[str, int]] = []
            for item in data.items:
                product = self._products.get(item.product_id)
                if product is None:
                    raise NotFoundError(item.product_id)
                if product.stock < item.quantity:
                    raise ConflictError(f"insufficient stock for {item.product_id}")
                reserved.append((item.product_id, item.quantity))
                total += product.price_cents * item.quantity
            for product_id, quantity in reserved:
                product = self._products[product_id]
                self._products[product_id] = product.model_copy(
                    update={"stock": product.stock - quantity}
                )
            order = Order(
                id=f"ord_{uuid4().hex[:8]}",
                customer_name=data.customer_name,
                items=list(data.items),
                status=OrderStatus.CONFIRMED,
                total_cents=total,
            )
            self._orders[order.id] = order
            return deepcopy(order)

    def cancel_order(self, order_id: str) -> Order:
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise NotFoundError(order_id)
            if order.status is OrderStatus.CANCELLED:
                raise ConflictError("order already cancelled")
            for item in order.items:
                product = self._products.get(item.product_id)
                if product is not None:
                    self._products[item.product_id] = product.model_copy(
                        update={"stock": product.stock + item.quantity}
                    )
            cancelled = order.model_copy(update={"status": OrderStatus.CANCELLED})
            self._orders[order_id] = cancelled
            return deepcopy(cancelled)


# Module-level singleton used by the API; tests can replace app.state.store.
store = CatalogStore()
