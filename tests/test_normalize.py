from datetime import datetime, timezone

from crawler.normalize import raw_to_order


def _complete_order() -> dict:
    return {
        "order_id": "12345",
        "order_time": 1_700_000_000_000,
        "order_status": "Delivered",
        "order_total": 523.5,
        "order_items_total": 420.0,
        "packing_charges": 20.0,
        "delivery_charges": 40.0,
        "gst_charges": 33.5,
        "tip_amount": 10.0,
        "order_discount": 0.0,
        "restaurant_id": "rest-9",
        "restaurant_name": "Test Kitchen",
        "restaurant_city_name": "Bengaluru",
        "restaurant_area_name": "Indiranagar",
        "restaurant_cuisine": "Indian, Chinese",
        "restaurant_lat_lng": "12.9716,77.5946",
        "order_items": [
            {
                "name": "Butter Chicken",
                "quantity": 1,
                "base_price": 350.0,
                "final_price": 350.0,
                "is_veg": False,
                "addons": [{"name": "Extra gravy"}],
                "variants": [{"name": "Large"}],
            },
            {
                "name": "Naan",
                "quantity": 2,
                "base_price": 35.0,
                "final_price": 70.0,
                "is_veg": True,
            },
        ],
        "delivery_address": {
            "annotation": "Home",
            "address_line1": "Flat 42",
            "address_line2": "HAL 2nd Stage",
            "city": "Bengaluru",
            "area_code": "560008",
            "lat": 12.97,
            "lng": 77.59,
        },
        "payment_method": "UPI",
        "payment_transaction_id": "TXN-42",
        "payment_status": "SUCCESS",
        "delivery_boy": {"name": "Rahul", "rating": 4.8},
    }


def test_complete_order_maps_all_fields():
    warnings: list[str] = []
    order = raw_to_order(_complete_order(), warnings)
    assert order is not None
    assert warnings == []
    assert order.order_id == "12345"
    assert order.status == "Delivered"
    assert order.placed_at == datetime.fromtimestamp(1_700_000_000, tz=timezone.utc)
    assert order.restaurant.name == "Test Kitchen"
    assert order.restaurant.city == "Bengaluru"
    assert order.restaurant.cuisine == ["Indian", "Chinese"]
    assert order.restaurant.lat == 12.9716
    assert len(order.items) == 2
    assert order.items[0].name == "Butter Chicken"
    assert order.items[0].addons == ["Extra gravy"]
    assert order.items[0].variants == ["Large"]
    assert order.items[0].is_veg is False
    assert order.items[1].quantity == 2
    assert order.bill.total == 523.5
    assert order.bill.subtotal == 420.0
    assert order.bill.delivery_fee == 40.0
    assert order.bill.tip == 10.0
    assert order.address.tag == "Home"
    assert order.address.pincode == "560008"
    assert order.payment.method == "UPI"
    assert order.payment.transaction_id == "TXN-42"
    assert order.rider is not None
    assert order.rider.name == "Rahul"
    assert order.rider.rating == 4.8
    assert order.raw_total == 523.5


def test_missing_rider_yields_none():
    raw = _complete_order()
    raw.pop("delivery_boy")
    order = raw_to_order(raw)
    assert order is not None
    assert order.rider is None


def test_zero_items():
    raw = _complete_order()
    raw["order_items"] = []
    order = raw_to_order(raw)
    assert order is not None
    assert order.items == []


def test_malformed_order_time_becomes_none():
    raw = _complete_order()
    raw["order_time"] = "not-a-date"
    order = raw_to_order(raw)
    assert order is not None
    assert order.placed_at is None


def test_missing_order_id_returns_none():
    raw = _complete_order()
    raw.pop("order_id")
    warnings: list[str] = []
    order = raw_to_order(raw, warnings)
    assert order is None
    assert warnings == ["order missing order_id"]


def test_non_dict_input_returns_none():
    assert raw_to_order(None) is None  # type: ignore[arg-type]
    assert raw_to_order("not a dict") is None  # type: ignore[arg-type]


def test_iso_order_time_parses():
    raw = _complete_order()
    raw["order_time"] = "2024-05-01T12:30:45Z"
    order = raw_to_order(raw)
    assert order is not None
    assert order.placed_at is not None
    assert order.placed_at.year == 2024
    assert order.placed_at.month == 5
