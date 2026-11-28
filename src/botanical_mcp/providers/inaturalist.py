"""iNaturalist (https://www.inaturalist.org) – community observations, taxa, phenology.

Read endpoints are public. The iNaturalist computer-vision API is NOT publicly available,
so iNaturalist is used for taxonomy, observations and phenology, not as an image engine.
"""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

API = "https://api.inaturalist.org/v1"
PLANTAE_ID = 47126
PHENOLOGY_TERM = 12  # "Flowers and Fruits"
PHENOLOGY_VALUES = {"flowers": 13, "fruits": 14, "flower_buds": 15, "no_flowers_or_fruits": 21}
DAY = 86400


class INaturalistProvider(BaseProvider):
    info = ProviderInfo(
        name="inaturalist",
        title="iNaturalist",
        homepage="https://www.inaturalist.org",
        capabilities=(
            Capability.TAXONOMY,
            Capability.OCCURRENCES,
            Capability.PHENOLOGY,
            Capability.COMMON_NAMES,
            Capability.CONSERVATION,
        ),
        license="Observation data and photos under the licences chosen by each observer (often CC BY-NC).",
        terms_url="https://www.inaturalist.org/pages/api+recommended+practices",
        attribution="iNaturalist community, https://www.inaturalist.org",
        notes="Rate limit ~60 requests/min (recommended ≤1 req/s). Computer-vision identification is not a "
        "public API and is therefore not used. Research-grade observations are community-verified.",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, f"{API}/taxa/autocomplete", params={"q": "Bellis", "per_page": 1}, cache_ttl=None)

    async def autocomplete(self, query: str, *, locale: str = "en", limit: int = 10) -> list[dict[str, Any]]:
        data = await self.http.get_json(
            self.name,
            f"{API}/taxa/autocomplete",
            params={"q": query, "per_page": limit, "locale": locale, "taxon_id": PLANTAE_ID},
            cache_ttl=DAY,
        )
        return data.get("results", []) if data else []

    async def find_taxon(self, scientific_name: str, *, locale: str = "en") -> dict[str, Any] | None:
        data = await self.http.get_json(
            self.name,
            f"{API}/taxa",
            params={"q": scientific_name, "per_page": 10, "locale": locale, "taxon_id": PLANTAE_ID},
            cache_ttl=DAY,
        )
        results = data.get("results", []) if data else []
        target = scientific_name.strip().lower()
        for taxon in results:
            if taxon.get("name", "").lower() == target:
                return taxon
        return None

    async def taxon(self, taxon_id: int, *, locale: str = "en") -> dict[str, Any] | None:
        data = await self.http.get_json(
            self.name, f"{API}/taxa/{taxon_id}", params={"locale": locale}, cache_ttl=DAY, allow_404=True
        )
        results = (data or {}).get("results") or []
        return results[0] if results else None

    async def phenology_histogram(
        self,
        taxon_id: int,
        *,
        stage: str = "flowers",
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
    ) -> dict[str, int]:
        params: dict[str, Any] = {
            "taxon_id": taxon_id,
            "interval": "month_of_year",
            "quality_grade": "research",
            "term_id": PHENOLOGY_TERM,
            "term_value_id": PHENOLOGY_VALUES[stage],
        }
        if lat is not None and lng is not None:
            params.update(lat=lat, lng=lng, radius=radius_km or 500)
        data = await self.http.get_json(self.name, f"{API}/observations/histogram", params=params, cache_ttl=7 * DAY)
        months = ((data or {}).get("results") or {}).get("month_of_year") or {}
        return {str(k): int(v) for k, v in months.items()}

    async def species_counts(
        self,
        *,
        lat: float,
        lng: float,
        radius_km: float,
        month: int | None = None,
        flowering: bool = False,
        limit: int = 50,
        locale: str = "en",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "lat": lat,
            "lng": lng,
            "radius": radius_km,
            "quality_grade": "research",
            "iconic_taxa": "Plantae",
            "per_page": limit,
            "locale": locale,
        }
        if month:
            params["month"] = month
        if flowering:
            params.update(term_id=PHENOLOGY_TERM, term_value_id=PHENOLOGY_VALUES["flowers"])
        return await self.http.get_json(self.name, f"{API}/observations/species_counts", params=params, cache_ttl=DAY)

    async def observations(
        self,
        *,
        taxon_id: int,
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "taxon_id": taxon_id,
            "quality_grade": "research",
            "per_page": limit,
            "order_by": "observed_on",
            "photos": "true",
        }
        if lat is not None and lng is not None:
            params.update(lat=lat, lng=lng, radius=radius_km or 50)
        return await self.http.get_json(self.name, f"{API}/observations", params=params, cache_ttl=DAY)

    @staticmethod
    def taxon_url(taxon_id: int | None) -> str | None:
        return f"https://www.inaturalist.org/taxa/{taxon_id}" if taxon_id else None

    async def similar_species(self, taxon_id: int, *, limit: int = 10, locale: str = "en") -> list[dict[str, Any]]:
        """Taxa most often confused with this one (derived from community identification disagreements)."""
        data = await self.http.get_json(
            self.name,
            f"{API}/identifications/similar_species",
            params={"taxon_id": taxon_id, "quality_grade": "research", "locale": locale},
            cache_ttl=7 * DAY,
        )
        return ((data or {}).get("results") or [])[:limit]
