from __future__ import annotations

import secrets

import httpx
from loguru import logger

from crawler import api_client, browser_client
from crawler.exceptions import (
    AuthExpired,
    RateLimited,
    SwiggyShapeError,
)
from crawler.models import Order, ScrapeResult
from crawler.normalize import raw_to_order
from crawler.session import SwiggySession


async def scrape_orders(session: SwiggySession) -> ScrapeResult:
    request_id = secrets.token_hex(6)
    log = logger.bind(request_id=request_id)
    warnings: list[str] = []

    try:
        log.info("attempting api path")
        raw = await api_client.fetch_orders(session, request_id=request_id)
        orders = _to_orders(raw, warnings)
        if not orders and not raw:
            log.info("api returned zero orders, trying browser path for confirmation")
            raw = await browser_client.fetch_orders(session, request_id=request_id)
            orders = _to_orders(raw, warnings)
            source = "hybrid" if orders else "api"
        else:
            source = "api"
        return ScrapeResult(
            success=True,
            source=source,  # type: ignore[arg-type]
            orders=orders,
            total_orders=len(orders),
            warnings=warnings,
        )
    except AuthExpired:
        raise
    except (SwiggyShapeError, RateLimited, httpx.HTTPError) as exc:
        log.warning(
            "api path failed ({err_type}: {err}), falling back to browser",
            err_type=type(exc).__name__,
            err=str(exc),
        )
        warnings.append(f"api_fallback: {type(exc).__name__}")
        raw = await browser_client.fetch_orders(session, request_id=request_id)
        orders = _to_orders(raw, warnings)
        return ScrapeResult(
            success=True,
            source="browser",
            orders=orders,
            total_orders=len(orders),
            warnings=warnings,
        )


def _to_orders(raw_list: list[dict], warnings: list[str]) -> list[Order]:
    out: list[Order] = []
    for r in raw_list:
        order = raw_to_order(r, warnings)
        if order is not None:
            out.append(order)
    return out
