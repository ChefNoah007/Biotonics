"""Plants of the World Online (POWO, Royal Botanic Gardens, Kew).

POWO exposes the JSON API used by its website (also used by Kew's own ``pykew`` client).
There is no API key and no formal SLA; Kew asks for reasonable use. Data are based on the
World Checklist of Vascular Plants (WCVP), the authority used here for native/introduced status.
"""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

API = "https://powo.science.kew.org/api/2"
DAY = 86400


class POWOProvider(BaseProvider):
    info = ProviderInfo(
        name="powo",
        title="Plants of the World Online / WCVP (Royal Botanic Gardens, Kew)",
        homepage="https://powo.science.kew.org",
        capabilities=(Capability.TAXONOMY, Capability.DISTRIBUTION),
        license="POWO content © RBG Kew; WCVP data CC BY 4.0. Cite: POWO (year). Published on the Internet.",
        terms_url="https://powo.science.kew.org/terms-and-conditions",
        attribution="POWO (2026). Plants of the World Online. Facilitated by the Royal Botanic Gardens, Kew.",
        notes="Unofficial-but-public website API (same as Kew's pykew). Occasionally blocked by bot protection "
        "for cloud IPs; failures are reported, never silently replaced.",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, f"{API}/search", params={"q": "Bellis perennis"}, cache_ttl=None)

    async def search(self, name: str) -> list[dict[str, Any]]:
        data = await self.http.get_json(self.name, f"{API}/search", params={"q": name, "perPage": 10}, cache_ttl=7 * DAY)
        return (data or {}).get("results") or []

    async def best_match(self, name: str) -> dict[str, Any] | None:
        target = name.strip().lower()
        results = await self.search(name)
        for r in results:
            if r.get("name", "").lower() == target:
                return r
        return None

    async def taxon(self, fq_id: str, *, fields: str = "distribution,descriptions") -> dict[str, Any] | None:
        return await self.http.get_json(
            self.name, f"{API}/taxon/{fq_id}", params={"fields": fields}, cache_ttl=7 * DAY, allow_404=True
        )

    @staticmethod
    def taxon_url(fq_id: str | None) -> str | None:
        return f"https://powo.science.kew.org/taxon/{fq_id}" if fq_id else None
