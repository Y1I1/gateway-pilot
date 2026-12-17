from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse

from harbor import __version__
from harbor.models import Order, OrderCreate, Product, ProductCreate, ProductUpdate
from harbor.pagination import MAX_PAGE_SIZE, page_count, paginate
from harbor.store import CatalogStore, ConflictError, NotFoundError
from harbor.store import store as default_store


def create_app(catalog: CatalogStore | None = None) -> FastAPI:
    app = FastAPI(title="Harbor Catalog", version=__version__)
    app.state.store = catalog or default_store

    @app.exception_handler(NotFoundError)
    async def not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": f"not found: {exc}"}, status_code=404)

    @app.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/ready")
    def ready(request: Request) -> dict[str, str]:
        _ = request.app.state.store.list_products()
        return {"status": "ready"}

    @app.get("/v1/products", response_model=list[Product])
    def list_products(
        request: Request,
        response: Response,
        tag: str | None = None,
        page: int = Query(default=1, ge=1),
        page_size: int | None = Query(default=None, ge=1, le=MAX_PAGE_SIZE),
    ) -> list[Product]:
        products = request.app.state.store.list_products(tag=tag)
        response.headers["X-Total-Count"] = str(len(products))
        if page_size is None:
            return products
        response.headers["X-Page-Count"] = str(page_count(len(products), page_size))
        return paginate(products, page, page_size)

    @app.get("/v1/products/{product_id}", response_model=Product)
    def get_product(product_id: str, request: Request) -> Product:
        return request.app.state.store.get_product(product_id)

    @app.post("/v1/products", response_model=Product, status_code=201)
    def create_product(body: ProductCreate, request: Request) -> Product:
        return request.app.state.store.create_product(body)

    @app.patch("/v1/products/{product_id}", response_model=Product)
    def update_product(product_id: str, body: ProductUpdate, request: Request) -> Product:
        return request.app.state.store.update_product(product_id, body)

    @app.delete("/v1/products/{product_id}", status_code=204)
    def delete_product(product_id: str, request: Request) -> None:
        request.app.state.store.delete_product(product_id)

    @app.get("/v1/orders", response_model=list[Order])
    def list_orders(request: Request) -> list[Order]:
        return request.app.state.store.list_orders()

    @app.post("/v1/orders", response_model=Order, status_code=201)
    def create_order(body: OrderCreate, request: Request) -> Order:
        return request.app.state.store.create_order(body)

    @app.get("/v1/orders/{order_id}", response_model=Order)
    def get_order(order_id: str, request: Request) -> Order:
        return request.app.state.store.get_order(order_id)

    @app.post("/v1/orders/{order_id}/cancel", response_model=Order)
    def cancel_order(order_id: str, request: Request) -> Order:
        return request.app.state.store.cancel_order(order_id)

    @app.get("/v1/meta")
    def meta() -> dict[str, str]:
        return {"service": "harbor-catalog", "version": __version__}

    return app


app = create_app()
