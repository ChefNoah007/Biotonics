"""GBIF – Global Biodiversity Information Facility (https://www.gbif.org).

Public API, no key needed for read access. Used for the taxonomic backbone, synonyms,
vernacular names, distributions, IUCN categories and occurrence records.
"""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

API = "https://api.gbif.org/v1"
BACKBONE = "d7dddbf4-2cf0-4f39-9b2a-bb099caae36c"
DAY = 86400


class GBIFProvider(BaseProvider):
    info = ProviderInfo(
        name="gbif",
        title="GBIF – Global Biodiversity Information Facility",
        homepage="https://www.gbif.org",
        capabilities=(
            Capability.TAXONOMY,
            Capability.OCCURRENCES,
            Capability.DISTRIBUTION,
            Capability.COMMON_NAMES,
            Capability.CONSERVATION,
        ),
        license="Occurrence data under CC0 / CC BY / CC BY-NC per dataset; cite the GBIF download DOI for research.",
        terms_url="https://www.gbif.org/terms",
        attribution="GBIF.org – data from the GBIF network of publishers",
        notes="Occurrence records reflect sampling effort; missing records are not proof of absence. "
        "Specimen records (formerly searched via iDigBio) are available via basisOfRecord=PRESERVED_SPECIMEN.",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, f"{API}/species/match", params={"name": "Bellis perennis"}, cache_ttl=None)

    async def match(self, name: str, *, kingdom: str | None = "Plantae", verbose: bool = False) -> dict[str, Any]:
        params: dict[str, Any] = {"name": name, "verbose": str(verbose).lower()}
        if kingdom:
            params["kingdom"] = kingdom
        return await self.http.get_json(self.name, f"{API}/species/match", params=params, cache_ttl=7 * DAY)

    async def species(self, key: int) -> dict[str, Any] | None:
        return await self.http.get_json(self.name, f"{API}/species/{key}", cache_ttl=7 * DAY, allow_404=True)

    async def search(self, query: str, *, limit: int = 10, rank: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"q": query, "datasetKey": BACKBONE, "limit": limit, "highertaxonKey": 6}
        if rank:
            params["rank"] = rank.upper()
        data = await self.http.get_json(self.name, f"{API}/species/search", params=params, cache_ttl=DAY)
        return data.get("results", []) if data else []

    async def _list(self, key: int, sub: str, limit: int = 100) -> list[dict[str, Any]]:
        data = await self.http.get_json(
            self.name, f"{API}/species/{key}/{sub}", params={"limit": limit}, cache_ttl=7 * DAY, allow_404=True
        )
        if not data:
            return []
        return data.get("results", data if isinstance(data, list) else [])

    async def synonyms(self, key: int) -> list[dict[str, Any]]:
        return await self._list(key, "synonyms", 200)

    async def vernacular_names(self, key: int) -> list[dict[str, Any]]:
        return await self._list(key, "vernacularNames", 300)

    async def descriptions(self, key: int) -> list[dict[str, Any]]:
        return await self._list(key, "descriptions", 50)

    async def distributions(self, key: int) -> list[dict[str, Any]]:
        return await self._list(key, "distributions", 200)

    async def species_profiles(self, key: int) -> list[dict[str, Any]]:
        return await self._list(key, "speciesProfiles", 50)

    async def children(self, key: int, limit: int = 100) -> list[dict[str, Any]]:
        return await self._list(key, "children", limit)

    async def iucn(self, key: int) -> dict[str, Any] | None:
        return await self.http.get_json(self.name, f"{API}/species/{key}/iucnRedListCategory", cache_ttl=7 * DAY, allow_404=True)

    async def occurrence_search(self, **params: Any) -> dict[str, Any]:
        clean = {k: v for k, v in params.items() if v is not None}
        return await self.http.get_json(self.name, f"{API}/occurrence/search", params=clean, cache_ttl=DAY)

    async def occurrence_count_near(self, taxon_key: int, lat: float, lon: float, radius_km: float) -> int:
        data = await self.occurrence_search(
            taxonKey=taxon_key, geoDistance=f"{lat},{lon},{radius_km:g}km", limit=0, occurrenceStatus="PRESENT"
        )
        return int(data.get("count", 0))

    async def country_facets(self, taxon_key: int, limit: int = 300) -> list[dict[str, Any]]:
        data = await self.occurrence_search(
            taxonKey=taxon_key, limit=0, facet="country", **{"country.facetLimit": limit}, occurrenceStatus="PRESENT"
        )
        return _facet(data, "COUNTRY")

    async def month_facets(self, taxon_key: int, **filters: Any) -> list[dict[str, Any]]:
        data = await self.occurrence_search(taxonKey=taxon_key, limit=0, facet="month", **filters)
        return _facet(data, "MONTH")

    @staticmethod
    def species_url(key: int | None) -> str | None:
        return f"https://www.gbif.org/species/{key}" if key else None


def _facet(data: dict[str, Any], field: str) -> list[dict[str, Any]]:
    for facet in data.get("facets") or []:
        if str(facet.get("field", "")).upper() == field:
            return facet.get("counts", [])
    return []
