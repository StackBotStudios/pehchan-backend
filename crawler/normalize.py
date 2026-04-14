from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from loguru import logger

from crawler.models import (
    Bill,
    DeliveryAddress,
    Order,
    OrderItem,
    Payment,
    Restaurant,
    Rider,
)


def _to_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _to_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            return _parse_datetime(int(s))
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%d-%m-%Y %H:%M:%S",
        ):
            try:
                return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _split_cuisine(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        parts = [p.strip() for p in value.replace("|", ",").split(",")]
        return [p for p in parts if p]
    return []


def _parse_latlng(value: Any) -> tuple[float | None, float | None]:
    if not value:
        return (None, None)
    if isinstance(value, dict):
        return (_to_float(value.get("lat"), None), _to_float(value.get("lng"), None))  # type: ignore[arg-type]
    if isinstance(value, str) and "," in value:
        lat_s, lng_s = value.split(",", 1)
        return (_to_float(lat_s, None), _to_float(lng_s, None))  # type: ignore[arg-type]
    return (None, None)


def _map_restaurant(raw: dict[str, Any]) -> Restaurant:
    lat, lng = _parse_latlng(raw.get("restaurant_lat_lng"))
    return Restaurant(
        id=_to_str(raw.get("restaurant_id")) or "unknown",
        name=_to_str(raw.get("restaurant_name")) or "Unknown",
        city=_to_str(raw.get("restaurant_city_name") or raw.get("restaurant_city")),
        area=_to_str(
            raw.get("restaurant_area_name") or raw.get("restaurant_locality")
        ),
        cuisine=_split_cuisine(raw.get("restaurant_cuisine")),
        lat=lat,
        lng=lng,
    )


def _map_items(raw: dict[str, Any]) -> list[OrderItem]:
    items_raw = raw.get("order_items") or raw.get("items") or []
    if not isinstance(items_raw, list):
        return []
    out: list[OrderItem] = []
    for it in items_raw:
        if not isinstance(it, dict):
            continue
        variants = it.get("variants") or it.get("variantName") or []
        if isinstance(variants, str):
            variants = [variants]
        elif isinstance(variants, list):
            variants = [
                v.get("name") if isinstance(v, dict) else str(v)
                for v in variants
                if v
            ]
            variants = [v for v in variants if v]
        else:
            variants = []

        addons = it.get("addons") or it.get("addonName") or []
        if isinstance(addons, str):
            addons = [addons]
        elif isinstance(addons, list):
            addons = [
                a.get("name") if isinstance(a, dict) else str(a)
                for a in addons
                if a
            ]
            addons = [a for a in addons if a]
        else:
            addons = []

        out.append(
            OrderItem(
                name=_to_str(it.get("name")) or "Unknown item",
                quantity=_to_int(it.get("quantity"), 1),
                base_price=_to_float(it.get("base_price") or it.get("price")),
                final_price=_to_float(
                    it.get("final_price")
                    or it.get("effective_item_price")
                    or it.get("price")
                ),
                is_veg=_parse_is_veg(it.get("is_veg")),
                variants=variants,
                addons=addons,
                category=_to_str(it.get("category")),
            )
        )
    return out


def _parse_is_veg(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "yes", "veg"):
            return True
        if v in ("0", "false", "no", "non-veg", "nonveg"):
            return False
    return None


def _map_bill(raw: dict[str, Any]) -> Bill:
    total = _to_float(raw.get("order_total"))
    subtotal = _to_float(
        raw.get("order_items_total")
        or raw.get("item_total")
        or raw.get("net_total_with_gst")
    )
    return Bill(
        subtotal=subtotal,
        packing_charge=_to_float(raw.get("packing_charges")),
        delivery_fee=_to_float(raw.get("delivery_charges")),
        gst=_to_float(raw.get("gst_charges") or raw.get("cgst") or 0)
        + _to_float(raw.get("sgst") or 0),
        convenience_fee=_to_float(raw.get("convenience_fee")),
        tip=_to_float(raw.get("tip_amount") or raw.get("tip")),
        discount=_to_float(raw.get("order_discount") or raw.get("discount")),
        total=total,
    )


def _map_address(raw: dict[str, Any]) -> DeliveryAddress:
    addr = raw.get("delivery_address") or raw.get("address") or {}
    if not isinstance(addr, dict):
        return DeliveryAddress()
    return DeliveryAddress(
        tag=_to_str(addr.get("annotation") or addr.get("tag")),
        line1=_to_str(addr.get("address_line1") or addr.get("address") or addr.get("flat_no")),
        line2=_to_str(addr.get("address_line2") or addr.get("area")),
        landmark=_to_str(addr.get("landmark")),
        city=_to_str(addr.get("city")),
        pincode=_to_str(addr.get("area_code") or addr.get("pincode")),
        lat=_to_float(addr.get("lat"), None),  # type: ignore[arg-type]
        lng=_to_float(addr.get("lng") or addr.get("lon"), None),  # type: ignore[arg-type]
    )


def _map_payment(raw: dict[str, Any]) -> Payment:
    payments = raw.get("payment_transactions") or raw.get("payments") or []
    method = _to_str(raw.get("payment_method"))
    txn_id = _to_str(raw.get("payment_transaction_id"))
    status = _to_str(raw.get("payment_status"))
    if isinstance(payments, list) and payments:
        first = payments[0]
        if isinstance(first, dict):
            method = method or _to_str(first.get("paymentMethod") or first.get("method"))
            txn_id = txn_id or _to_str(first.get("transactionId") or first.get("txn_id"))
            status = status or _to_str(first.get("paymentStatus") or first.get("status"))
    return Payment(method=method, transaction_id=txn_id, status=status)


def _map_rider(raw: dict[str, Any]) -> Rider | None:
    boy = raw.get("delivery_boy") or raw.get("rider")
    if not isinstance(boy, dict):
        return None
    name = _to_str(boy.get("name"))
    rating = _to_float(boy.get("rating"), None)  # type: ignore[arg-type]
    if not name and rating is None:
        return None
    return Rider(name=name, rating=rating)


def raw_to_order(raw: dict[str, Any], warnings: list[str] | None = None) -> Order | None:
    """Map a single Swiggy order payload to a structured Order.

    Returns None if the payload lacks a usable order_id.
    """
    if not isinstance(raw, dict):
        return None
    order_id = _to_str(raw.get("order_id"))
    if not order_id:
        if warnings is not None:
            warnings.append("order missing order_id")
        return None

    try:
        return Order(
            order_id=order_id,
            placed_at=_parse_datetime(raw.get("order_time") or raw.get("ordered_time_in_seconds")),
            delivered_at=_parse_datetime(
                raw.get("delivered_time_in_seconds") or raw.get("delivered_time")
            ),
            status=_to_str(raw.get("order_status") or raw.get("order_status_code")),
            restaurant=_map_restaurant(raw),
            items=_map_items(raw),
            bill=_map_bill(raw),
            address=_map_address(raw),
            payment=_map_payment(raw),
            rider=_map_rider(raw),
            raw_total=_to_float(raw.get("order_total")),
        )
    except Exception as exc:
        logger.warning("failed to normalize order {id}: {err}", id=order_id, err=exc)
        if warnings is not None:
            warnings.append(f"normalize_failed: {order_id}")
        return None
