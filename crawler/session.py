from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from loguru import logger
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from crawler import config
from crawler.exceptions import AuthExpired, RateLimited, SwiggyShapeError


@dataclass
class SwiggySession:
    cookies: dict[str, str] = field(default_factory=dict)
    user_agent: str = field(default_factory=lambda: random.choice(config.USER_AGENT_POOL))
    created_at: float = field(default_factory=time.time)
    _semaphore: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(config.REQUEST_CONCURRENCY)
    )

    @classmethod
    def from_cookie_header(cls, cookie_header: str) -> "SwiggySession":
        jar: dict[str, str] = {}
        for part in cookie_header.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            k, v = part.split("=", 1)
            jar[k.strip()] = v.strip()
        return cls(cookies=jar)

    def header_bag(self) -> dict[str, str]:
        headers = dict(config.DEFAULT_HEADERS)
        headers["User-Agent"] = self.user_agent
        return headers

    def is_expired(self, ttl_seconds: int | None = None) -> bool:
        ttl = ttl_seconds if ttl_seconds is not None else config.SESSION_TTL_SECONDS
        return (time.time() - self.created_at) > ttl

    async def _pace(self) -> None:
        base = config.REQUEST_DELAY_MS / 1000.0
        jitter = random.uniform(0, config.REQUEST_DELAY_JITTER_MS / 1000.0)
        await asyncio.sleep(base + jitter)

    async def get_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        request_id: str = "-",
    ) -> dict[str, Any]:
        async with self._semaphore:
            await self._pace()
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(config.RETRY_MAX_ATTEMPTS),
                wait=wait_exponential_jitter(
                    initial=config.RETRY_BACKOFF_BASE,
                    max=config.RETRY_BACKOFF_MAX,
                ),
                retry=retry_if_exception_type(
                    (httpx.TransportError, httpx.HTTPStatusError, RateLimited)
                ),
                reraise=True,
            ):
                with attempt:
                    started = time.perf_counter()
                    resp = await client.get(
                        url,
                        params=params,
                        headers=self.header_bag(),
                        cookies=self.cookies,
                        timeout=config.REQUEST_TIMEOUT_SECONDS,
                    )
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    logger.bind(request_id=request_id).info(
                        "swiggy GET {url} -> {status} ({ms:.0f}ms, {bytes}B)",
                        url=url,
                        status=resp.status_code,
                        ms=elapsed_ms,
                        bytes=len(resp.content or b""),
                    )
                    if resp.status_code == 401 or resp.status_code == 403:
                        raise AuthExpired(
                            f"swiggy returned {resp.status_code} — cookies dead"
                        )
                    if resp.status_code == 429:
                        raise RateLimited("swiggy returned 429")
                    if resp.status_code >= 500:
                        resp.raise_for_status()
                    if resp.status_code != 200:
                        raise SwiggyShapeError(
                            f"unexpected status {resp.status_code} for {url}"
                        )
                    try:
                        return resp.json()
                    except ValueError as exc:
                        raise SwiggyShapeError(
                            f"non-json body from {url}"
                        ) from exc
            raise SwiggyShapeError("unreachable")
