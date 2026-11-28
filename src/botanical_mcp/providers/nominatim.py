"""OpenStreetMap Nominatim reverse geocoding – place names for field notes.

Usage policy: max 1 request/second, valid User-Agent, results cached. OSM gives geographic
context only and is never used as evidence of species distribution.
"""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo


class NominatimProvider(BaseProvider):
    info = ProviderInfo(
        name="openstreetmap",
        title="OpenStreetMap Nominatim",
        homepage="https://nominatim.openstreetmap.org",
        capabilities=(Capability.GEOCODING,),
        license="ODbL 1.0 – © OpenStreetMap contributors",
        terms_url="https://operations.osmfoundation.org/policies/nominatim/",
        attribution="© OpenStreetMap contributors",
        notes="Geographic context only (place names, country). Not a source of species distribution.",
    )

    async def _health_probe(self) -> None:
        await self.reverse(52.52, 13.405)

    async def reverse(self, lat: float, lon: float, *, lang: str = "en") -> dict[str, Any] | None:
        data = await self.http.get_json(
            self.name,
            "https://nominatim.openstreetmap.org/reverse",
            params={"lat": round(lat, 4), "lon": round(lon, 4), "format": "jsonv2", "zoom": 14, "accept-language": lang},
            cache_ttl=30 * 86400,
        )
        if not data or "error" in data:
            return None
        addr = data.get("address") or {}
        return {
            "display_name": data.get("display_name"),
            "locality": addr.get("village") or addr.get("town") or addr.get("city") or addr.get("municipality"),
            "region": addr.get("state") or addr.get("region"),
            "country": addr.get("country"),
            "country_code": (addr.get("country_code") or "").upper() or None,
        }

    async def search(self, query: str, *, lang: str = "en") -> dict[str, Any] | None:
        data = await self.http.get_json(
            self.name,
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "jsonv2", "limit": 1, "accept-language": lang},
            cache_ttl=30 * 86400,
        )
        if not data:
            return None
        hit = data[0]
        return {"lat": float(hit["lat"]), "lon": float(hit["lon"]), "display_name": hit.get("display_name")}
