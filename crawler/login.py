from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from crawler import config
from crawler.exceptions import LoginFailed, OtpRequired, SessionNotFound
from crawler.session import SwiggySession


@dataclass
class _PendingLogin:
    session_id: str
    phone: str
    started_at: float
    playwright: Any
    browser: Any
    context: Any
    page: Any


@dataclass
class _SessionStore:
    pending: dict[str, _PendingLogin] = field(default_factory=dict)
    ready: dict[str, tuple[SwiggySession, float]] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def put_pending(self, entry: _PendingLogin) -> None:
        async with self.lock:
            self.pending[entry.session_id] = entry

    async def pop_pending(self, session_id: str) -> _PendingLogin:
        async with self.lock:
            entry = self.pending.pop(session_id, None)
        if entry is None:
            raise SessionNotFound(f"no pending login for session_id={session_id}")
        return entry

    async def put_ready(self, session_id: str, session: SwiggySession) -> None:
        async with self.lock:
            self.ready[session_id] = (session, time.time())

    async def get_ready(self, session_id: str) -> SwiggySession:
        async with self.lock:
            entry = self.ready.get(session_id)
        if entry is None:
            raise SessionNotFound(f"no ready session for session_id={session_id}")
        session, _ = entry
        if session.is_expired():
            async with self.lock:
                self.ready.pop(session_id, None)
            raise SessionNotFound(f"session {session_id} expired")
        return session

    async def sweep(self) -> None:
        now = time.time()
        async with self.lock:
            stale_pending = [
                sid
                for sid, e in self.pending.items()
                if (now - e.started_at) > config.SESSION_TTL_SECONDS
            ]
            for sid in stale_pending:
                entry = self.pending.pop(sid)
                try:
                    await entry.browser.close()
                except Exception:
                    pass
                try:
                    await entry.playwright.stop()
                except Exception:
                    pass
            stale_ready = [
                sid
                for sid, (s, _ts) in self.ready.items()
                if s.is_expired()
            ]
            for sid in stale_ready:
                self.ready.pop(sid, None)
            if stale_pending or stale_ready:
                logger.info(
                    "session sweep: closed {p} pending, {r} ready",
                    p=len(stale_pending),
                    r=len(stale_ready),
                )


store = _SessionStore()


async def sweeper_loop() -> None:
    while True:
        await asyncio.sleep(config.SESSION_SWEEP_INTERVAL_SECONDS)
        try:
            await store.sweep()
        except Exception as exc:
            logger.warning("session sweeper error: {err}", err=exc)


PHONE_INPUT_SELECTOR = (
    "input[type='tel'], "
    "input[name='mobile'], "
    "input[name='phone'], "
    "input[inputmode='numeric'], "
    "input[inputmode='tel'], "
    "input[maxlength='10'], "
    "input[placeholder*='mobile' i], "
    "input[placeholder*='phone' i], "
    "input[placeholder*='number' i]"
)

# Injected before every page script to defeat common WAF/bot fingerprints.
STEALTH_INIT_SCRIPT = r"""
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins', {
  get: () => [
    { name: 'Chrome PDF Plugin' },
    { name: 'Chrome PDF Viewer' },
    { name: 'Native Client' },
  ],
});
Object.defineProperty(navigator, 'languages', {
  get: () => ['en-US', 'en', 'en-IN'],
});
Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });
Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
window.chrome = window.chrome || { runtime: {}, app: {} };
const originalQuery = window.navigator.permissions && window.navigator.permissions.query;
if (originalQuery) {
  window.navigator.permissions.query = (p) =>
    p && p.name === 'notifications'
      ? Promise.resolve({ state: Notification.permission })
      : originalQuery(p);
}
try {
  const getParameter = WebGLRenderingContext.prototype.getParameter;
  WebGLRenderingContext.prototype.getParameter = function (parameter) {
    if (parameter === 37445) return 'Intel Inc.';
    if (parameter === 37446) return 'Intel Iris OpenGL Engine';
    return getParameter.call(this, parameter);
  };
} catch (e) {}
"""

STEALTH_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-features=IsolateOrigins,site-per-process",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-web-security",
    "--disable-setuid-sandbox",
]

SIGNIN_TRIGGER_SELECTORS = [
    "a:has-text('Sign In')",
    "div:has-text('Sign In')",
    "button:has-text('Sign In')",
    "[data-testid*='signin' i]",
    "[class*='SignIn' i]",
    "[class*='signin' i]",
]


async def _dump_debug(page: Any, tag: str) -> str:
    ts = int(time.time())
    shot_path = f"/tmp/swiggy_login_{tag}_{ts}.png"
    html_path = f"/tmp/swiggy_login_{tag}_{ts}.html"
    try:
        await page.screenshot(path=shot_path, full_page=True)
    except Exception as exc:
        logger.warning("screenshot failed: {err}", err=exc)
        shot_path = ""
    try:
        html = await page.content()
        with open(html_path, "w") as f:
            f.write(html)
    except Exception as exc:
        logger.warning("html dump failed: {err}", err=exc)
        html_path = ""
    return f"screenshot={shot_path} html={html_path}"


async def _open_login_modal(page: Any) -> None:
    """Try several strategies to surface Swiggy's login form."""
    for sel in SIGNIN_TRIGGER_SELECTORS:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                logger.info("clicking sign-in trigger: {sel}", sel=sel)
                await btn.click(timeout=3000)
                await page.wait_for_timeout(800)
                return
        except Exception:
            continue
    logger.info("no sign-in trigger matched; relying on auto-redirect from /my-account/orders")


async def _launch_stealth_browser(pw: Any, *, headless: bool) -> tuple[Any, Any]:
    """Launch Chromium with stealth flags + context with stealth init script."""
    browser = await pw.chromium.launch(
        headless=headless,
        args=STEALTH_LAUNCH_ARGS,
    )
    context = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        extra_http_headers={
            "Accept-Language": "en-IN,en;q=0.9",
            "Upgrade-Insecure-Requests": "1",
        },
    )
    await context.add_init_script(STEALTH_INIT_SCRIPT)
    return browser, context


async def _wait_for_auth_probe(
    page: Any,
    context: Any,
    *,
    timeout_seconds: int,
) -> dict[str, str]:
    """Poll /dapi/order/all from inside the page until it returns a logged-in shape.

    This is the authoritative signal — cookie-name heuristics are unreliable
    because Swiggy sets tracking cookies (tid, deviceId) long before a real
    session cookie lands. Returns the final cookie jar once auth succeeds.
    """
    from crawler.browser_api import probe_auth

    deadline = time.time() + timeout_seconds
    last_report = 0.0
    last_diag = ""
    while time.time() < deadline:
        try:
            ok, diag = await probe_auth(page)
        except Exception as exc:
            ok, diag = False, f"probe raised: {exc}"
        if ok:
            try:
                cookie_list = await context.cookies()
                return {c["name"]: c["value"] for c in cookie_list if c.get("name")}
            except Exception:
                return {}
        last_diag = diag
        now = time.time()
        if now - last_report > 10:
            logger.info(
                "waiting for Swiggy login… ({left:.0f}s left) {d}",
                left=deadline - now,
                d=diag,
            )
            last_report = now
        await asyncio.sleep(2.0)
    raise LoginFailed(
        f"login not detected after {timeout_seconds}s — last probe: {last_diag}"
    )


@dataclass
class LiveBrowserSession:
    """A logged-in Playwright browser kept alive for in-page scraping.

    Caller MUST call `close()` when done.
    """

    pw: Any
    browser: Any
    context: Any
    page: Any
    session: SwiggySession

    async def close(self) -> None:
        try:
            await self.browser.close()
        except Exception:
            pass
        try:
            await self.pw.stop()
        except Exception:
            pass


async def manual_login() -> SwiggySession:
    """Backward-compat: manual login that closes the browser and returns cookies only.

    Prefer `manual_login_live()` if you plan to scrape — it keeps the browser
    open so you can issue requests from the same authenticated context.
    """
    live = await manual_login_live()
    try:
        return live.session
    finally:
        await live.close()


async def manual_login_live() -> LiveBrowserSession:
    """Open a headed browser, wait for human login, return the live browser.

    The caller is responsible for calling `.close()` on the returned object.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise LoginFailed(
            "playwright not installed — run `pip install playwright && playwright install chromium`"
        ) from exc

    logger.info("manual login mode: opening headed browser for human login")
    pw = await async_playwright().start()
    browser = None
    try:
        browser, context = await _launch_stealth_browser(pw, headless=False)
        page = await context.new_page()
        await page.goto(
            config.SWIGGY_BASE,
            wait_until="domcontentloaded",
            timeout=config.PW_LOGIN_NAV_TIMEOUT_MS,
        )
        logger.info(
            "please log in manually in the open browser window "
            "(waiting up to {t}s)",
            t=config.MANUAL_LOGIN_WAIT_SECONDS,
        )
        cookies = await _wait_for_auth_probe(
            page, context, timeout_seconds=config.MANUAL_LOGIN_WAIT_SECONDS
        )
        logger.info("captured {n} cookies from manual login", n=len(cookies))
        session = SwiggySession(cookies=cookies)
        return LiveBrowserSession(
            pw=pw,
            browser=browser,
            context=context,
            page=page,
            session=session,
        )
    except Exception:
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
        try:
            await pw.stop()
        except Exception:
            pass
        raise


async def start_login(phone: str) -> dict[str, Any]:
    """Launch Playwright, go to login page, enter phone, request OTP.

    Returns {"session_id": str, "expires_in": int}.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise LoginFailed(
            "playwright not installed — run `pip install playwright && playwright install chromium`"
        ) from exc

    pw = await async_playwright().start()
    browser = None
    try:
        browser, context = await _launch_stealth_browser(
            pw, headless=not config.PW_HEADED
        )
        page = await context.new_page()

        # Hitting /my-account/orders while unauthenticated reliably forces
        # Swiggy to open its login modal/redirect.
        logger.info("navigating to orders page to force login")
        await page.goto(
            config.SWIGGY_ORDERS_PAGE,
            wait_until="domcontentloaded",
            timeout=config.PW_LOGIN_NAV_TIMEOUT_MS,
        )
        await page.wait_for_timeout(1500)

        # If the modal didn't auto-open, try clicking the Sign In trigger.
        phone_locator = page.locator(PHONE_INPUT_SELECTOR).first
        if not await phone_locator.is_visible(timeout=1500):
            await _open_login_modal(page)

        try:
            await phone_locator.wait_for(timeout=15000)
        except Exception as exc:
            debug = await _dump_debug(page, "phone_wait")
            raise LoginFailed(
                f"phone input not found on login screen ({debug}). "
                "Swiggy form may have changed — inspect the screenshot."
            ) from exc

        logger.info("phone input found; filling and submitting")
        await phone_locator.fill(phone)

        # Trigger OTP send: button with text "Login"/"Continue"/"Get OTP", else Enter.
        submitted = False
        for name in ("Login", "Continue", "Get OTP", "Send OTP", "Verify", "Submit"):
            try:
                btn = page.get_by_role("button", name=name).first
                if await btn.is_visible(timeout=800):
                    await btn.click(timeout=3000)
                    submitted = True
                    break
            except Exception:
                continue
        if not submitted:
            try:
                await phone_locator.press("Enter")
            except Exception:
                pass

        # Wait for OTP input to appear.
        otp_locator = page.locator(
            "input[maxlength='1'], input[name='otp'], input[inputmode='numeric']"
        ).first
        try:
            await otp_locator.wait_for(timeout=config.PW_LOGIN_OTP_WAIT_MS)
        except Exception as exc:
            debug = await _dump_debug(page, "otp_wait")
            raise LoginFailed(
                f"OTP input did not appear ({debug}). "
                "Phone may be invalid, rate-limited, or form layout changed."
            ) from exc

        session_id = secrets.token_urlsafe(24)
        entry = _PendingLogin(
            session_id=session_id,
            phone=phone,
            started_at=time.time(),
            playwright=pw,
            browser=browser,
            context=context,
            page=page,
        )
        await store.put_pending(entry)
        return {"session_id": session_id, "expires_in": config.SESSION_TTL_SECONDS}
    except Exception:
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
        try:
            await pw.stop()
        except Exception:
            pass
        raise


async def verify_otp(session_id: str, otp: str) -> SwiggySession:
    entry = await store.pop_pending(session_id)
    page = entry.page
    context = entry.context
    browser = entry.browser
    pw = entry.playwright

    try:
        boxes = page.locator("input[maxlength='1']")
        box_count = await boxes.count()
        if box_count >= len(otp):
            for i, ch in enumerate(otp):
                await boxes.nth(i).fill(ch)
        else:
            otp_input = page.locator(
                "input[name='otp'], input[type='tel'], input[type='number']"
            ).first
            await otp_input.fill(otp)
            try:
                await otp_input.press("Enter")
            except Exception:
                pass

        try:
            await page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        await page.wait_for_timeout(1500)

        cookie_list = await context.cookies()
        cookies = {c["name"]: c["value"] for c in cookie_list if c.get("name")}

        must_have = any(
            name in cookies for name in ("_session_tid", "_sid", "tid")
        )
        if not must_have:
            raise OtpRequired("auth cookies not set — OTP may be wrong or expired")

        session = SwiggySession(cookies=cookies)
        await store.put_ready(session_id, session)
        return session
    finally:
        try:
            await browser.close()
        except Exception:
            pass
        try:
            await pw.stop()
        except Exception:
            pass
