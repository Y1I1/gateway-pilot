from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NonEmpty = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: NonEmpty
    name: NonEmpty
    price_cents: int = Field(ge=0, strict=True)
    stock: int = Field(ge=0, strict=True)
    tags: list[NonEmpty] = Field(default_factory=list)


class ProductUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonEmpty | None = None
    price_cents: int | None = Field(default=None, ge=0, strict=True)
    stock: int | None = Field(default=None, ge=0, strict=True)


class Restock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=1, strict=True)


class Product(ProductCreate):
    id: str


class OrderStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class OrderItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: NonEmpty
    quantity: int = Field(ge=1, strict=True)


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_name: NonEmpty
    items: list[OrderItem] = Field(min_length=1)


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    customer_name: NonEmpty
    items: list[OrderItem]
    status: OrderStatus
    total_cents: int = Field(ge=0, strict=True)
