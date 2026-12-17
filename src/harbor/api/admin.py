"""Operator endpoints: stock report and demo-data reset."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from harbor.settings import Settings
from harbor.store import CatalogStore

router = APIRouter(prefix="/v1/admin", tags=["admin"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def require_operator(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> None:
    settings = _settings(request)
    if not settings.admin_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    expected = f"Bearer {settings.api_token}"
    if authorization is None or not secrets.compare_digest(authorization, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="operator token required"
        )


Operator = Annotated[None, Depends(require_operator)]


@router.get("/stock-report")
def stock_report(request: Request, _: Operator) -> dict[str, object]:
    settings = _settings(request)
    products = request.app.state.store.list_products()
    low = [p.id for p in products if p.stock <= settings.low_stock_threshold]
    return {
        "environment": settings.environment,
        "products": len(products),
        "units_in_stock": sum(p.stock for p in products),
        "low_stock": low,
    }


@router.post("/reset", status_code=204)
def reset_demo_data(request: Request, _: Operator) -> None:
    request.app.state.store = CatalogStore()
