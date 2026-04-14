from __future__ import annotations

import asyncio
import os

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from pydantic import BaseModel, Field

from crawler import login as login_module
from crawler.exceptions import (
    AuthExpired,
    CrawlerError,
    LoginFailed,
    OtpRequired,
    RateLimited,
    SessionNotFound,
)
from crawler.models import ScrapeResult
from crawler.orchestrator import scrape_orders
from crawler.session import SwiggySession

app = FastAPI(title="Pehchan Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _start_sweeper() -> None:
    asyncio.create_task(login_module.sweeper_loop())


class LoginStartRequest(BaseModel):
    phone: str = Field(min_length=6, max_length=15)


class LoginStartResponse(BaseModel):
    session_id: str
    expires_in: int


class LoginVerifyRequest(BaseModel):
    session_id: str
    otp: str = Field(min_length=4, max_length=8)


class LoginVerifyResponse(BaseModel):
    success: bool


class OrdersRequest(BaseModel):
    session_id: str | None = None
    cookies: str | None = None


class ManualLoginResponse(BaseModel):
    success: bool
    session_id: str


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/swiggy/login/start", response_model=LoginStartResponse)
async def swiggy_login_start(body: LoginStartRequest) -> LoginStartResponse:
    try:
        result = await login_module.start_login(body.phone)
    except LoginFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except CrawlerError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return LoginStartResponse(**result)


@app.post("/api/swiggy/login/manual", response_model=ManualLoginResponse)
async def swiggy_login_manual() -> ManualLoginResponse:
    """Open a real browser window for the user to log in by hand.

    Blocks until Swiggy auth cookies appear (or MANUAL_LOGIN_WAIT_SECONDS).
    Use this when the automated login flow is blocked by WAF fingerprinting.
    """
    import secrets as _secrets

    try:
        session = await login_module.manual_login()
    except LoginFailed as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except CrawlerError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    session_id = _secrets.token_urlsafe(24)
    await login_module.store.put_ready(session_id, session)
    return ManualLoginResponse(success=True, session_id=session_id)


@app.post("/api/swiggy/manual-scrape", response_model=ScrapeResult)
async def swiggy_manual_scrape() -> ScrapeResult:
    """Open a browser for human login, then scrape orders IN THE SAME BROWSER.

    One-shot: login and scrape share a single authenticated browser context,
    so requests inherit the real Chrome TLS fingerprint and cookie jar the
    WAF just signed off on. No httpx handoff, no second browser.
    """
    import secrets as _secrets

    from crawler import browser_api
    from crawler.normalize import raw_to_order

    try:
        live = await login_module.manual_login_live()
    except LoginFailed as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except CrawlerError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    request_id = _secrets.token_hex(6)
    warnings: list[str] = []
    try:
        try:
            await live.page.goto(
                "https://www.swiggy.com/my-account/orders",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            await live.page.wait_for_timeout(1500)
        except Exception as exc:
            logger.warning("orders page nav failed: {err}", err=exc)
            warnings.append(f"orders_nav_failed: {type(exc).__name__}")

        try:
            raw = await browser_api.fetch_orders_in_page(
                live.page, request_id=request_id
            )
        except CrawlerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("browser_api scrape failed")
            raise HTTPException(
                status_code=500, detail=f"browser_api failure: {exc}"
            ) from exc

        orders = []
        for r in raw:
            o = raw_to_order(r, warnings)
            if o is not None:
                orders.append(o)

        # Also cache the session for follow-up /orders calls.
        session_id = _secrets.token_urlsafe(24)
        await login_module.store.put_ready(session_id, live.session)
        logger.info(
            "manual-scrape done: {n} orders, session_id={sid} kept for reuse",
            n=len(orders),
            sid=session_id,
        )

        return ScrapeResult(
            success=True,
            source="browser",
            orders=orders,
            total_orders=len(orders),
            warnings=warnings,
        )
    finally:
        await live.close()


@app.post("/api/swiggy/login/verify", response_model=LoginVerifyResponse)
async def swiggy_login_verify(body: LoginVerifyRequest) -> LoginVerifyResponse:
    try:
        await login_module.verify_otp(body.session_id, body.otp)
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OtpRequired as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except LoginFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except CrawlerError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return LoginVerifyResponse(success=True)


@app.post("/api/swiggy/orders", response_model=ScrapeResult)
async def swiggy_orders(body: OrdersRequest) -> ScrapeResult:
    if body.session_id:
        try:
            session = await login_module.store.get_ready(body.session_id)
        except SessionNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    elif body.cookies:
        session = SwiggySession.from_cookie_header(body.cookies)
    else:
        raise HTTPException(
            status_code=400, detail="provide either session_id or cookies"
        )

    try:
        return await scrape_orders(session)
    except AuthExpired as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except CrawlerError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("unexpected scrape failure")
        raise HTTPException(status_code=500, detail="internal crawler error") from exc


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3001))
    logger.info("Pehchan backend running on http://0.0.0.0:{port}", port=port)
    uvicorn.run(app, host="0.0.0.0", port=port)
