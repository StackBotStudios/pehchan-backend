import os
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

SWIGGY_ORDER_API = "https://www.swiggy.com/dapi/order/all"
MAX_PAGES = 20
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

app = FastAPI(title="Pehchan Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class OrdersRequest(BaseModel):
    cookies: str


class Transaction(BaseModel):
    id: str
    platform: str
    merchant: str
    amount: float
    date: str
    category: str


class OrdersResponse(BaseModel):
    success: bool
    transactions: list[Transaction] = []
    totalPages: int = 0
    totalOrders: int = 0
    error: str | None = None


def map_order(order: dict[str, Any]) -> Transaction | None:
    order_id = order.get("order_id")
    raw_amount = order.get("order_total", 0)
    try:
        amount = float(raw_amount)
    except (ValueError, TypeError):
        amount = 0.0

    if not order_id or amount < 50:
        return None

    merchant = (order.get("restaurant_name") or "Unknown").strip()
    date = order.get("order_time") or "Unknown Date"

    return Transaction(
        id=f"swiggy-{order_id}",
        platform="swiggy",
        merchant=merchant,
        amount=amount,
        date=date,
        category="food",
    )


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/swiggy/orders", response_model=OrdersResponse)
async def fetch_swiggy_orders(body: OrdersRequest):
    cookies = body.cookies.strip()
    if not cookies:
        raise HTTPException(status_code=400, detail="Missing or empty cookies string")

    all_transactions: list[Transaction] = []
    last_order_id = ""
    pages = 0

    headers = {
        "Cookie": cookies,
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Referer": "https://www.swiggy.com/my-account/orders",
        "Origin": "https://www.swiggy.com",
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            while pages < MAX_PAGES:
                url = f"{SWIGGY_ORDER_API}?order_id={last_order_id}"
                resp = await client.get(url, headers=headers)

                if resp.status_code != 200:
                    if pages == 0:
                        raise HTTPException(
                            status_code=401,
                            detail=(
                                f"Swiggy returned {resp.status_code}. "
                                "Cookies may be expired — re-login in the browser."
                            ),
                        )
                    break

                data = resp.json()
                orders = (data.get("data") or {}).get("orders") or []

                if not isinstance(orders, list) or len(orders) == 0:
                    break

                for order in orders:
                    txn = map_order(order)
                    if txn:
                        all_transactions.append(txn)

                last_order = orders[-1]
                next_id = str(last_order.get("order_id", ""))
                if not next_id or next_id == last_order_id:
                    break

                last_order_id = next_id
                pages += 1

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return OrdersResponse(
        success=True,
        transactions=all_transactions,
        totalPages=pages + 1,
        totalOrders=len(all_transactions),
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3001))
    print(f"Pehchan backend running on http://0.0.0.0:{port}")
    uvicorn.run(app, host="0.0.0.0", port=port)
