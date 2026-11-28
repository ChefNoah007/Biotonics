"""Shared asynchronous HTTP client.

Features: per-host concurrency limits, retry with exponential backoff (honouring ``Retry-After``),
GET caching, in-flight request de-duplication and error mapping to provider exceptions.
API keys are never logged (URLs are redacted).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import random
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from botanical_mcp.core.cache import Cache
from botanical_mcp.core.exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderResponseError,
    ProviderUnavailable,
)
from botanical_mcp.core.logging import get_logger, log_event, redact

logger = get_logger("http")

RETRY_STATUS = {429, 500, 502, 503, 504}
DEFAULT_HOST_CONCURRENCY = 4
# Hosts with stricter usage policies (e.g. Nominatim: max 1 request/second).
HOST_CONCURRENCY = {"nominatim.openstreetmap.org": 1}
# Secondary sources get shorter timeouts so one slow service cannot stall a whole workflow.
HOST_TIMEOUTS = {
    "list.worldfloraonline.org": 10.0,
    "powo.science.kew.org": 12.0,
    "nominatim.openstreetmap.org": 8.0,
    "api.openalex.org": 15.0,
    "api.crossref.org": 15.0,
    "www.biodiversitylibrary.org": 15.0,
}
MAX_TIMEOUT_RETRIES = 1
CIRCUIT_OPEN_SECONDS = 120.0  # skip a host that just failed with timeouts/network errors


def host_timeout(url: str) -> float | None:
    host = urlsplit(url).hostname or ""
    if host.endswith(".wikipedia.org"):
        return 12.0
    return HOST_TIMEOUTS.get(host)


class HttpClient:
    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 20.0,
        max_retries: int = 3,
        cache: Cache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        backoff_base: float = 0.5,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            follow_redirects=True,
            transport=transport,
        )
        self.max_retries = max_retries
        self.cache = cache
        self.backoff_base = backoff_base
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._host_down_until: dict[str, float] = {}

    @property
    def raw(self) -> httpx.AsyncClient:
        return self._client

    async def aclose(self) -> None:
        await self._client.aclose()

    def _semaphore(self, url: str) -> asyncio.Semaphore:
        host = urlsplit(url).hostname or ""
        if host not in self._semaphores:
            self._semaphores[host] = asyncio.Semaphore(HOST_CONCURRENCY.get(host, DEFAULT_HOST_CONCURRENCY))
        return self._semaphores[host]

    @staticmethod
    def _cache_key(provider: str, method: str, url: str, params: Any, body: Any) -> str:
        raw = json.dumps([provider, method, url, params, body], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    async def get_json(
        self,
        provider: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: float | None = 86400,
        allow_404: bool = False,
    ) -> Any:
        return await self.request_json(
            provider, "GET", url, params=params, headers=headers, cache_ttl=cache_ttl, allow_404=allow_404
        )

    async def post_json(
        self,
        provider: str,
        url: str,
        *,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        files: Any = None,
        data: Any = None,
        cache_ttl: float | None = None,
        timeout: float | None = None,
    ) -> Any:
        return await self.request_json(
            provider,
            "POST",
            url,
            json_body=json_body,
            params=params,
            headers=headers,
            files=files,
            data=data,
            cache_ttl=cache_ttl,
            timeout=timeout,
        )

    async def request_json(
        self,
        provider: str,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        files: Any = None,
        data: Any = None,
        cache_ttl: float | None = None,
        allow_404: bool = False,
        timeout: float | None = None,
    ) -> Any:
        cacheable = cache_ttl is not None and files is None and data is None
        key = self._cache_key(provider, method, url, params, json_body) if cacheable else None
        if key and self.cache:
            hit = self.cache.get(key)
            if hit is not None:
                return hit["v"]
        if key and key in self._inflight:
            return await asyncio.shield(self._inflight[key])

        future: asyncio.Future[Any] | None = None
        if key:
            future = asyncio.get_running_loop().create_future()
            self._inflight[key] = future
        try:
            result = await self._do(
                provider,
                method,
                url,
                params=params,
                headers=headers,
                json_body=json_body,
                files=files,
                data=data,
                allow_404=allow_404,
                timeout=timeout,
            )
            if key and self.cache and result is not None and cache_ttl:
                self.cache.set(key, {"v": result}, cache_ttl)
            if future:
                future.set_result(result)
            return result
        except BaseException as exc:
            if future:
                future.set_exception(exc)
                future.exception()  # mark retrieved – callers that awaited it already got it
            raise
        finally:
            if key:
                self._inflight.pop(key, None)

    async def _do(
        self,
        provider: str,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None,
        headers: dict[str, str] | None,
        json_body: Any,
        files: Any,
        data: Any,
        allow_404: bool,
        timeout: float | None,
    ) -> Any:
        host = urlsplit(url).hostname or ""
        if self._host_down_until.get(host, 0) > time.monotonic():
            raise ProviderUnavailable(provider, "temporarily skipped – the service timed out moments ago")
        attempt = 0
        timeouts = 0
        if timeout is None:
            timeout = host_timeout(url)
        while True:
            attempt += 1
            started = time.monotonic()
            try:
                async with self._semaphore(url):
                    response = await self._client.request(
                        method,
                        url,
                        params=params,
                        headers=headers,
                        json=json_body,
                        files=files,
                        data=data,
                        timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
                    )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                is_timeout = isinstance(exc, httpx.TimeoutException)
                timeouts += is_timeout
                if attempt <= self.max_retries and (not is_timeout or timeouts <= MAX_TIMEOUT_RETRIES):
                    await self._sleep(attempt, None)
                    continue
                kind = "timed out" if is_timeout else f"network error: {type(exc).__name__}"
                self._host_down_until[host] = time.monotonic() + CIRCUIT_OPEN_SECONDS
                raise ProviderUnavailable(provider, kind) from exc

            elapsed = int((time.monotonic() - started) * 1000)
            log_event(
                logger,
                "http",
                logging.DEBUG,
                provider=provider,
                method=method,
                url=redact(str(response.request.url)),
                status=response.status_code,
                ms=elapsed,
                attempt=attempt,
            )
            status = response.status_code
            if status in RETRY_STATUS and attempt <= self.max_retries:
                await self._sleep(attempt, response.headers.get("Retry-After"))
                continue
            if status == 404:
                if allow_404:
                    return None
                raise ProviderNotFound(provider, "not found (HTTP 404)", status_code=404)
            if status in (401, 403):
                hint = (
                    "check the API key"
                    if "cloudflare" not in response.text[:2000].lower()
                    else ("request blocked by the provider's bot protection; try again later or from another network")
                )
                raise ProviderAuthError(provider, f"access denied (HTTP {status}) – {hint}", status_code=status)
            if status == 429:
                raise ProviderRateLimited(provider, "rate limit exceeded (HTTP 429)", status_code=429)
            if status >= 500:
                raise ProviderUnavailable(provider, f"server error (HTTP {status})", status_code=status)
            if status >= 400:
                detail = response.text[:300].replace("\n", " ")
                raise ProviderError(provider, f"request rejected (HTTP {status}): {redact(detail)}", status_code=status)
            try:
                return response.json()
            except ValueError as exc:
                raise ProviderResponseError(provider, "response was not valid JSON") from exc

    async def _sleep(self, attempt: int, retry_after: str | None) -> None:
        delay = self.backoff_base * (2 ** (attempt - 1)) + random.uniform(0, self.backoff_base)
        if retry_after:
            with contextlib.suppress(ValueError):
                delay = max(delay, float(retry_after))
        await asyncio.sleep(min(delay, 30.0))
