"""SSRF protection for user-supplied image URLs."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from botanical_mcp.core.exceptions import UnsafeURLError, ValidationError

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {None, 80, 443}
MAX_REDIRECTS = 3


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or (isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("100.64.0.0/10"))
    )


async def assert_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"URL scheme '{parts.scheme}' is not allowed (only http/https)")
    if parts.username or parts.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    if parts.port not in ALLOWED_PORTS:
        raise UnsafeURLError("only the default ports 80/443 are allowed")
    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no host")
    if host.lower() in {"localhost", "metadata.google.internal"} or host.endswith(".internal"):
        raise UnsafeURLError("internal host names are not allowed")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValidationError(f"could not resolve host '{host}'") from exc
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_is_public_ip(a) for a in addresses):
        raise UnsafeURLError(f"host '{host}' resolves to a non-public address")


async def fetch_image_bytes(client: httpx.AsyncClient, url: str, max_bytes: int) -> tuple[bytes, str]:
    """Download an image with SSRF checks on every redirect hop and a hard size limit."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        await assert_public_url(current)
        async with client.stream("GET", current, follow_redirects=False, headers={"Accept": "image/*"}) as resp:
            if resp.is_redirect:
                location = resp.headers.get("location")
                if not location:
                    raise ValidationError("redirect without location")
                current = urljoin(current, location)
                continue
            if resp.status_code != 200:
                raise ValidationError(f"image download failed with HTTP {resp.status_code}")
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype and not ctype.startswith("image/"):
                raise ValidationError(f"URL did not return an image (content-type {ctype})")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise ValidationError("image is larger than the configured maximum")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValidationError("image is larger than the configured maximum")
                chunks.append(chunk)
            return b"".join(chunks), urlsplit(current).hostname or "unknown"
    raise ValidationError("too many redirects")
