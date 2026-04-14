from __future__ import annotations

import json
from typing import Any

from loguru import logger

from crawler import config
from crawler.exceptions import SwiggyShapeError


_FETCH_ORDERS_JS = r"""
async ({ cursor }) => {
  const url = '/dapi/order/all' + (cursor ? ('?order_id=' + encodeURIComponent(cursor)) : '');
  const resp = await fetch(url, {
    method: 'GET',
    credentials: 'include',
    headers: {
      'Accept': 'application/json, text/plain, */*',
      'X-Requested-With': 'XMLHttpRequest',
    },
  });
  const text = await resp.text();
  let body = null;
  try { body = JSON.parse(text); } catch (e) { body = null; }
  return { status: resp.status, body, text_preview: text.slice(0, 500) };
}
"""


async def probe_auth(page: Any) -> tuple[bool, str]:
    """Check whether /dapi/order/all returns a logged-in response.

    Returns (is_logged_in, diagnostic_message).
    """
    result = await page.evaluate(_FETCH_ORDERS_JS, {"cursor": ""})
    if not isinstance(result, dict):
        return False, "probe: non-dict eval result"
    status = result.get("status")
    body = result.get("body")
    if status != 200:
        preview = result.get("text_preview") or ""
        return False, f"probe: status={status} preview={preview[:200]!r}"
    if not isinstance(body, dict):
        return False, f"probe: non-json body preview={result.get('text_preview')!r}"
    data = body.get("data")
    if isinstance(data, dict) and isinstance(data.get("orders"), list):
        return True, "probe: ok"
    sc = body.get("statusCode")
    sm = body.get("statusMessage")
    return False, f"probe: statusCode={sc} statusMessage={sm!r}"


async def fetch_orders_in_page(
    page: Any,
    *,
    request_id: str = "-",
) -> list[dict[str, Any]]:
    """Call /dapi/order/all from inside the authenticated browser page.

    Runs via page.evaluate so requests inherit the browser's real TLS
    fingerprint and cookie jar — WAF treats them as legitimate XHRs.
    """
    log = logger.bind(request_id=request_id)
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cursor = ""
    page_num = 0

    while len(collected) < config.MAX_ORDERS:
        result = await page.evaluate(_FETCH_ORDERS_JS, {"cursor": cursor})
        status = result.get("status") if isinstance(result, dict) else None
        body = result.get("body") if isinstance(result, dict) else None
        preview = result.get("text_preview") if isinstance(result, dict) else None

        log.info(
            "browser_api GET /dapi/order/all cursor={c} -> {s}",
            c=cursor or "<empty>",
            s=status,
        )

        if status != 200 or not isinstance(body, dict):
            raise SwiggyShapeError(
                f"browser_api non-200/non-json: status={status} preview={preview!r}"
            )

        outer = body.get("data")
        if not isinstance(outer, dict):
            sc = body.get("statusCode")
            sm = body.get("statusMessage")
            raise SwiggyShapeError(
                f"browser_api error envelope: statusCode={sc} "
                f"statusMessage={sm!r} keys={list(body.keys())[:8]}"
            )

        orders = outer.get("orders")
        if not isinstance(orders, list):
            raise SwiggyShapeError("browser_api 'data.orders' is not a list")

        if config.LOG_RAW_ORDER and page_num == 0 and orders:
            log.info("raw browser_api page 0 first order: {o}", o=json.dumps(orders[0])[:4000])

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
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        page_num += 1

        await page.wait_for_timeout(config.REQUEST_DELAY_MS)

    log.info(
        "browser_api collected {n} orders across {p} pages",
        n=len(collected),
        p=page_num + 1,
    )
    return collected
