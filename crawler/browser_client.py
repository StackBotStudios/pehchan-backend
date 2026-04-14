from __future__ import annotations

import asyncio
import json
from typing import Any

from loguru import logger

from crawler import config
from crawler.exceptions import LoginFailed
from crawler.session import SwiggySession


async def fetch_orders(
    session: SwiggySession,
    *,
    request_id: str = "-",
) -> list[dict[str, Any]]:
    """Playwright fallback: open /my-account/orders, intercept XHR responses
    to /dapi/order/all, scroll to trigger pagination, collect raw orders.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise LoginFailed(
            "playwright not installed — run `pip install playwright && playwright install chromium`"
        ) from exc

    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=not config.PW_HEADED)
        try:
            context = await browser.new_context(
                user_agent=session.user_agent,
                viewport={"width": 1440, "height": 900},
            )
            if session.cookies:
                await context.add_cookies(
                    [
                        {
                            "name": k,
                            "value": v,
                            "domain": ".swiggy.com",
                            "path": "/",
                        }
                        for k, v in session.cookies.items()
                    ]
                )
            page = await context.new_page()

            async def on_response(resp: Any) -> None:
                try:
                    if "/dapi/order/all" not in resp.url:
                        return
                    if resp.status != 200:
                        return
                    body = await resp.json()
                except Exception:
                    return
                outer = body.get("data") if isinstance(body, dict) else None
                orders = outer.get("orders") if isinstance(outer, dict) else None
                if not isinstance(orders, list):
                    return
                for o in orders:
                    if not isinstance(o, dict):
                        continue
                    oid = str(o.get("order_id") or "")
                    if not oid or oid in seen_ids:
                        continue
                    seen_ids.add(oid)
                    collected.append(o)

            page.on("response", on_response)

            await page.goto(
                config.SWIGGY_ORDERS_PAGE,
                wait_until="domcontentloaded",
                timeout=config.PW_LOGIN_NAV_TIMEOUT_MS,
            )
            await page.wait_for_timeout(2500)

            previous_count = -1
            stable_rounds = 0
            for _ in range(40):
                if len(collected) >= config.MAX_ORDERS:
                    break
                await page.mouse.wheel(0, 4000)
                await page.wait_for_timeout(1200)
                if len(collected) == previous_count:
                    stable_rounds += 1
                    if stable_rounds >= 3:
                        break
                else:
                    stable_rounds = 0
                    previous_count = len(collected)

            try:
                cookie_list = await context.cookies()
                session.cookies = {c["name"]: c["value"] for c in cookie_list}
            except Exception:
                pass
        finally:
            await browser.close()

    if config.LOG_RAW_ORDER and collected:
        logger.bind(request_id=request_id).info(
            "browser raw sample: {sample}",
            sample=json.dumps(collected[0])[:4000],
        )

    logger.bind(request_id=request_id).info(
        "browser_client collected {n} orders", n=len(collected)
    )
    return collected


# Silence unused-import warnings in sync linters when playwright is absent.
_ = asyncio
