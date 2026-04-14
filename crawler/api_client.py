from __future__ import annotations

import json
from typing import Any

import httpx
from loguru import logger

from crawler import config
from crawler.exceptions import SwiggyShapeError
from crawler.session import SwiggySession


async def fetch_orders(
    session: SwiggySession,
    *,
    request_id: str = "-",
) -> list[dict[str, Any]]:
    """Page through /dapi/order/all until empty. Returns raw order dicts.

    Stops when: the response has no orders, the cursor stops advancing,
    or MAX_ORDERS is reached.
    """
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    last_cursor = ""
    page = 0

    async with httpx.AsyncClient(
        timeout=config.REQUEST_TIMEOUT_SECONDS,
        follow_redirects=True,
    ) as client:
        while len(collected) < config.MAX_ORDERS:
            data = await session.get_json(
                client,
                config.SWIGGY_ORDER_ALL,
                params={"order_id": last_cursor} if last_cursor else None,
                request_id=request_id,
            )

            if config.LOG_RAW_ORDER and page == 0:
                logger.bind(request_id=request_id).info(
                    "raw order_all page 0: {body}",
                    body=json.dumps(data)[:4000],
                )

            outer = data.get("data") if isinstance(data, dict) else None
            if not isinstance(outer, dict):
                raise SwiggyShapeError("missing 'data' envelope in /dapi/order/all")

            orders = outer.get("orders")
            if not isinstance(orders, list):
                raise SwiggyShapeError("'data.orders' is not a list")

            if not orders:
                break

            new_in_page = 0
            for o in orders:
                if not isinstance(o, dict):
                    continue
                oid = str(o.get("order_id") or "")
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)
                collected.append(o)
                new_in_page += 1
                if len(collected) >= config.MAX_ORDERS:
                    break

            if new_in_page == 0:
                break

            next_cursor = str(orders[-1].get("order_id") or "")
            if not next_cursor or next_cursor == last_cursor:
                break
            last_cursor = next_cursor
            page += 1

    logger.bind(request_id=request_id).info(
        "api_client collected {n} orders across {p} pages",
        n=len(collected),
        p=page + 1,
    )
    return collected
