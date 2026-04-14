from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Restaurant(BaseModel):
    id: str
    name: str
    city: str | None = None
    area: str | None = None
    cuisine: list[str] = Field(default_factory=list)
    lat: float | None = None
    lng: float | None = None


class OrderItem(BaseModel):
    name: str
    quantity: int = 1
    base_price: float = 0.0
    final_price: float = 0.0
    is_veg: bool | None = None
    variants: list[str] = Field(default_factory=list)
    addons: list[str] = Field(default_factory=list)
    category: str | None = None


class Bill(BaseModel):
    subtotal: float = 0.0
    packing_charge: float = 0.0
    delivery_fee: float = 0.0
    gst: float = 0.0
    convenience_fee: float = 0.0
    tip: float = 0.0
    discount: float = 0.0
    total: float = 0.0


class DeliveryAddress(BaseModel):
    tag: str | None = None
    line1: str | None = None
    line2: str | None = None
    landmark: str | None = None
    city: str | None = None
    pincode: str | None = None
    lat: float | None = None
    lng: float | None = None


class Payment(BaseModel):
    method: str | None = None
    transaction_id: str | None = None
    status: str | None = None


class Rider(BaseModel):
    name: str | None = None
    rating: float | None = None


class Order(BaseModel):
    order_id: str
    placed_at: datetime | None = None
    delivered_at: datetime | None = None
    status: str | None = None
    restaurant: Restaurant
    items: list[OrderItem] = Field(default_factory=list)
    bill: Bill
    address: DeliveryAddress = Field(default_factory=DeliveryAddress)
    payment: Payment = Field(default_factory=Payment)
    rider: Rider | None = None
    raw_total: float = 0.0


class ScrapeResult(BaseModel):
    success: bool
    source: Literal["api", "browser", "hybrid"]
    orders: list[Order] = Field(default_factory=list)
    total_orders: int = 0
    warnings: list[str] = Field(default_factory=list)
