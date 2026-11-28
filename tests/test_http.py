import httpx
import pytest
import respx

from botanical_mcp.core.cache import Cache
from botanical_mcp.core.exceptions import ProviderAuthError, ProviderRateLimited, ProviderUnavailable
from botanical_mcp.core.http import HttpClient


def client(cache=None, retries=2):
    return HttpClient(user_agent="test", max_retries=retries, cache=cache, backoff_base=0.001)


@respx.mock
async def test_retry_then_success():
    route = respx.get("https://x.test/a").mock(side_effect=[httpx.Response(503), httpx.Response(200, json={"ok": 1})])
    assert await client().get_json("p", "https://x.test/a", cache_ttl=None) == {"ok": 1}
    assert route.call_count == 2


@respx.mock
async def test_retries_exhausted():
    respx.get("https://x.test/a").mock(return_value=httpx.Response(503))
    with pytest.raises(ProviderUnavailable):
        await client().get_json("p", "https://x.test/a", cache_ttl=None)


@respx.mock
async def test_rate_limit_after_retries():
    respx.get("https://x.test/a").mock(return_value=httpx.Response(429, headers={"Retry-After": "0"}))
    with pytest.raises(ProviderRateLimited):
        await client(retries=1).get_json("p", "https://x.test/a", cache_ttl=None)


@respx.mock
async def test_auth_and_bot_protection_messages():
    respx.get("https://x.test/a").mock(return_value=httpx.Response(401))
    respx.get("https://x.test/b").mock(return_value=httpx.Response(403, text="Attention Required! | Cloudflare"))
    with pytest.raises(ProviderAuthError, match="API key"):
        await client().get_json("p", "https://x.test/a", cache_ttl=None)
    with pytest.raises(ProviderAuthError, match="bot protection"):
        await client().get_json("p", "https://x.test/b", cache_ttl=None)


@respx.mock
async def test_network_error_maps_to_unavailable():
    respx.get("https://x.test/a").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(ProviderUnavailable):
        await client(retries=0).get_json("p", "https://x.test/a", cache_ttl=None)


@respx.mock
async def test_cache_and_404(tmp_path):
    cache = Cache(tmp_path / "c.sqlite3")
    route = respx.get("https://x.test/a").mock(return_value=httpx.Response(200, json={"v": 1}))
    respx.get("https://x.test/missing").mock(return_value=httpx.Response(404))
    c = client(cache)
    assert await c.get_json("p", "https://x.test/a") == {"v": 1}
    assert await c.get_json("p", "https://x.test/a") == {"v": 1}
    assert route.call_count == 1
    assert await c.get_json("p", "https://x.test/missing", allow_404=True) is None


@respx.mock
async def test_inflight_deduplication():
    import asyncio

    async def slow(request):
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"v": 1})

    route = respx.get("https://x.test/a").mock(side_effect=slow)
    c = client()
    results = await asyncio.gather(*(c.get_json("p", "https://x.test/a", cache_ttl=60) for _ in range(5)))
    assert all(r == {"v": 1} for r in results)
    assert route.call_count == 1


def test_cache_expiry(tmp_path):
    cache = Cache(tmp_path / "c.sqlite3")
    cache.set("k", {"a": 1}, ttl_seconds=-1)
    assert cache.get("k") is None
    cache.set("k", {"a": 1}, ttl_seconds=60)
    assert cache.get("k") == {"a": 1}


@respx.mock
async def test_timeouts_retried_only_once():
    route = respx.get("https://x.test/slow").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderUnavailable, match="timed out"):
        await client(retries=3).get_json("p", "https://x.test/slow", cache_ttl=None)
    assert route.call_count == 2


@respx.mock
async def test_circuit_breaker_skips_dead_host():
    route = respx.get("https://dead.test/a").mock(side_effect=httpx.ConnectError("down"))
    c = client(retries=0)
    with pytest.raises(ProviderUnavailable):
        await c.get_json("p", "https://dead.test/a", cache_ttl=None)
    with pytest.raises(ProviderUnavailable, match="temporarily skipped"):
        await c.get_json("p", "https://dead.test/a", cache_ttl=None)
    assert route.call_count == 1
