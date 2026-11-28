"""Pl@ntNet identification API (https://my.plantnet.org) – free tier with API key.

Supports up to 5 images, each tagged with an organ (leaf, flower, fruit, bark, habit, other, auto)
and regional floras via the ``project`` parameter (e.g. ``all``, ``k-world-flora``, ``weurope``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from botanical_mcp.core.exceptions import ProviderNotConfigured, ProviderNotFound
from botanical_mcp.core.models import ProviderCandidate
from botanical_mcp.providers.base import Capability, IdentificationProvider, ProviderInfo

if TYPE_CHECKING:
    from botanical_mcp.services.image_processing import PreparedImage

API = "https://my-api.plantnet.org/v2"


class PlantNetProvider(IdentificationProvider):
    info = ProviderInfo(
        name="plantnet",
        title="Pl@ntNet",
        homepage="https://plantnet.org",
        capabilities=(Capability.IDENTIFICATION, Capability.COMMON_NAMES),
        license="Free tier (500 identifications/day) for non-commercial use; see Pl@ntNet API terms.",
        terms_url="https://my.plantnet.org/terms",
        requires_key=True,
        key_env="PLANTNET_API_KEY",
        attribution="Identification by Pl@ntNet (Cirad, INRAE, Inria, IRD)",
        notes="Set PLANTNET_PROJECT to a regional flora (e.g. 'weurope') to restrict candidates. "
        "Coordinates are not used by this API.",
    )

    def api_key(self) -> str | None:
        return self.settings.plantnet_api_key.get()

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, f"{API}/projects", params={"api-key": self.api_key() or ""}, cache_ttl=None)

    async def identify(
        self,
        images: list[PreparedImage],
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        language: str = "en",
        include_health: bool = False,
    ) -> tuple[list[ProviderCandidate], dict[str, Any]]:
        key = self.api_key()
        if not key:
            raise ProviderNotConfigured(self.name, "PLANTNET_API_KEY is not set")
        files = [("images", (f"image{i}.jpg", img.jpeg_bytes, "image/jpeg")) for i, img in enumerate(images[:5])]
        allowed = {"leaf", "flower", "fruit", "bark", "habit", "other"}
        data = {"organs": [img.organ if img.organ in allowed else "auto" for img in images[:5]]}
        try:
            response = await self.http.post_json(
                self.name,
                f"{API}/identify/{self.settings.plantnet_project}",
                params={"api-key": key, "lang": language, "include-related-images": "false", "nb-results": 10},
                files=files,
                data=data,
                timeout=self.settings.identification_timeout,
            )
        except ProviderNotFound:
            return [], {"note": "Pl@ntNet found no matching species"}
        return self.parse(response)

    def parse(self, data: dict[str, Any]) -> tuple[list[ProviderCandidate], dict[str, Any]]:
        candidates: list[ProviderCandidate] = []
        for idx, r in enumerate((data or {}).get("results") or [], start=1):
            sp = r.get("species") or {}
            ids: dict[str, str] = {}
            if (r.get("gbif") or {}).get("id"):
                ids["gbif"] = str(r["gbif"]["id"])
            if (r.get("powo") or {}).get("id"):
                ids["powo"] = str(r["powo"]["id"])
            candidates.append(
                ProviderCandidate(
                    provider=self.name,
                    scientific_name=sp.get("scientificNameWithoutAuthor") or sp.get("scientificName", ""),
                    author=sp.get("scientificNameAuthorship"),
                    common_names=list(sp.get("commonNames") or [])[:8],
                    family=(sp.get("family") or {}).get("scientificNameWithoutAuthor"),
                    genus=(sp.get("genus") or {}).get("scientificNameWithoutAuthor"),
                    provider_score=r.get("score"),
                    provider_rank=idx,
                    external_ids=ids,
                )
            )
        extra = {
            k: data.get(k)
            for k in ("bestMatch", "remainingIdentificationRequests", "predictedOrgans", "version")
            if data and data.get(k) is not None
        }
        return candidates, extra
