"""Provider registry with availability detection."""

from __future__ import annotations

import asyncio
from typing import Any

from botanical_mcp.config import Settings
from botanical_mcp.core.http import HttpClient
from botanical_mcp.providers.base import BaseProvider, IdentificationProvider
from botanical_mcp.providers.gbif import GBIFProvider
from botanical_mcp.providers.inaturalist import INaturalistProvider
from botanical_mcp.providers.literature import BHLProvider, CrossrefProvider, OpenAlexProvider
from botanical_mcp.providers.nominatim import NominatimProvider
from botanical_mcp.providers.plantid import PlantIdProvider
from botanical_mcp.providers.plantnet import PlantNetProvider
from botanical_mcp.providers.powo import POWOProvider
from botanical_mcp.providers.wikipedia import WikipediaProvider
from botanical_mcp.providers.worldflora import WorldFloraProvider

# Sources that were investigated but cannot be integrated legitimately (documented, not implemented).
NOT_INTEGRATED: list[dict[str, str]] = [
    {
        "name": "Flora Incognita",
        "reason": "No officially supported public API. Private app APIs are not "
        "reverse-engineered. Use the app and pass its suggestion in as a 'visual_assessment'/manual candidate.",
    },
    {"name": "iNaturalist computer vision", "reason": "The vision model endpoint is not a public API."},
    {
        "name": "iDigBio",
        "reason": "Legacy search API retired; specimen data is served through GBIF "
        "(basisOfRecord=PRESERVED_SPECIMEN), which this server uses.",
    },
    {
        "name": "TRY Plant Trait Database",
        "reason": "No open API; data access requires a project-specific "
        "data request and agreement (https://www.try-db.org). Can be added as a local dataset adapter.",
    },
    {
        "name": "NASA Earth observation",
        "reason": "Optional environmental context only; not implemented in "
        "v0.1 to keep the scientific core focused (candidate: NASA POWER climatology API).",
    },
]


class ProviderRegistry:
    def __init__(self, http: HttpClient, settings: Settings) -> None:
        self.gbif = GBIFProvider(http, settings)
        self.inaturalist = INaturalistProvider(http, settings)
        self.plantid = PlantIdProvider(http, settings)
        self.plantnet = PlantNetProvider(http, settings)
        self.powo = POWOProvider(http, settings)
        self.worldflora = WorldFloraProvider(http, settings)
        self.wikipedia = WikipediaProvider(http, settings)
        self.openalex = OpenAlexProvider(http, settings)
        self.crossref = CrossrefProvider(http, settings)
        self.bhl = BHLProvider(http, settings)
        self.nominatim = NominatimProvider(http, settings)

    def all(self) -> list[BaseProvider]:
        return [
            self.plantid,
            self.plantnet,
            self.gbif,
            self.inaturalist,
            self.powo,
            self.worldflora,
            self.wikipedia,
            self.openalex,
            self.crossref,
            self.bhl,
            self.nominatim,
        ]

    def identification_engines(self) -> list[IdentificationProvider]:
        return [self.plantid, self.plantnet]

    def get(self, name: str) -> BaseProvider | None:
        return next((p for p in self.all() if p.name == name), None)

    def describe(self) -> dict[str, Any]:
        return {
            "providers": [p.describe() for p in self.all()],
            "identification_engines_available": [p.name for p in self.identification_engines() if p.is_available()],
            "not_integrated": NOT_INTEGRATED,
        }

    async def health(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        targets = [p for p in self.all() if not names or p.name in names]
        return list(await asyncio.gather(*(p.health_check() for p in targets)))
