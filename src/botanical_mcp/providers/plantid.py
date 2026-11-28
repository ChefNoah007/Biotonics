"""Plant.id v3 by Kindwise (https://plant.id) – commercial image identification (API key required).

Docs: https://documenter.getpostman.com/view/24599534/2s93z5A4v2
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from botanical_mcp.core.exceptions import ProviderNotConfigured, ProviderResponseError
from botanical_mcp.core.models import ProviderCandidate
from botanical_mcp.providers.base import Capability, IdentificationProvider, ProviderInfo

if TYPE_CHECKING:
    from botanical_mcp.services.image_processing import PreparedImage

API = "https://plant.id/api/v3"
DETAILS = "common_names,url,taxonomy,synonyms,gbif_id,inaturalist_id,rank,edible_parts,description"


class PlantIdProvider(IdentificationProvider):
    info = ProviderInfo(
        name="plantid",
        title="Plant.id (Kindwise)",
        homepage="https://plant.id",
        capabilities=(Capability.IDENTIFICATION, Capability.HEALTH, Capability.COMMON_NAMES),
        license="Commercial API – results subject to Kindwise terms. Credits are consumed per identification.",
        terms_url="https://www.kindwise.com/terms-of-service",
        requires_key=True,
        key_env="PLANT_ID_API_KEY",
        attribution="Identification by Plant.id (Kindwise)",
        notes="Supports multiple images per request, optional coordinates, and plant-health assessment "
        "(health assessment consumes additional credits).",
    )

    def api_key(self) -> str | None:
        return self.settings.plant_id_api_key.get()

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, f"{API}/usage_info", headers={"Api-Key": self.api_key() or ""}, cache_ttl=None)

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
            raise ProviderNotConfigured(self.name, "PLANT_ID_API_KEY is not set")
        body: dict[str, Any] = {"images": [img.b64 for img in images[:5]], "similar_images": True}
        if latitude is not None and longitude is not None:
            body["latitude"], body["longitude"] = latitude, longitude
        if include_health:
            body["health"] = "all"
        data = await self.http.post_json(
            self.name,
            f"{API}/identification",
            params={"details": DETAILS, "language": language},
            headers={"Api-Key": key},
            json_body=body,
            timeout=self.settings.identification_timeout,
        )
        return self.parse(data)

    def parse(self, data: dict[str, Any]) -> tuple[list[ProviderCandidate], dict[str, Any]]:
        result = (data or {}).get("result")
        if not isinstance(result, dict):
            raise ProviderResponseError(self.name, "missing 'result' in response")
        suggestions = ((result.get("classification") or {}).get("suggestions")) or []
        candidates: list[ProviderCandidate] = []
        for idx, s in enumerate(suggestions, start=1):
            details = s.get("details") or {}
            tax = details.get("taxonomy") or {}
            ids: dict[str, str] = {}
            if details.get("gbif_id"):
                ids["gbif"] = str(details["gbif_id"])
            if details.get("inaturalist_id"):
                ids["inaturalist"] = str(details["inaturalist_id"])
            candidates.append(
                ProviderCandidate(
                    provider=self.name,
                    scientific_name=s.get("name", ""),
                    common_names=list(details.get("common_names") or [])[:8],
                    family=tax.get("family"),
                    genus=tax.get("genus"),
                    provider_score=s.get("probability"),
                    provider_rank=idx,
                    external_ids=ids,
                    url=details.get("url"),
                    extra={
                        k: v
                        for k, v in {
                            "edible_parts": details.get("edible_parts"),
                            "synonyms": (details.get("synonyms") or [])[:10],
                        }.items()
                        if v
                    },
                )
            )
        extra: dict[str, Any] = {}
        is_plant = result.get("is_plant") or {}
        if is_plant:
            extra["is_plant_probability"] = is_plant.get("probability")
        if "is_healthy" in result:
            extra["is_healthy"] = result.get("is_healthy")
            extra["diseases"] = [
                {
                    "name": d.get("name"),
                    "probability": d.get("probability"),
                    "common_names": (d.get("details") or {}).get("common_names"),
                }
                for d in ((result.get("disease") or {}).get("suggestions") or [])[:5]
            ]
        return candidates, extra
