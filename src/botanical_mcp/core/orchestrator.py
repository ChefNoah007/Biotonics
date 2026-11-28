"""Multi-engine identification workflow.

validate images → query engines concurrently → normalise names (GBIF) → group synonyms →
geographic plausibility → evidence ranking → transparent explanation.
A failing engine is reported in ``provider_runs`` and never breaks the workflow.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from botanical_mcp.config import Settings
from botanical_mcp.core.exceptions import ProviderError, ProviderNotConfigured, ValidationError
from botanical_mcp.core.logging import get_logger, log_event
from botanical_mcp.core.models import (
    GeoEvidence,
    IdentificationResult,
    ProviderCandidate,
    ProviderRun,
    ProviderStatus,
    Verdict,
)
from botanical_mcp.core.normalization import TaxonNormalizer, clean_name
from botanical_mcp.core.ranking import CandidateGroup, geo_evidence, rank_groups
from botanical_mcp.providers.base import IdentificationProvider
from botanical_mcp.providers.registry import ProviderRegistry
from botanical_mcp.services.image_processing import PreparedImage

logger = get_logger("orchestrator")
GEO_CHECK_TOP_N = 6


def suggestions_to_run(source: str, suggestions: list[dict[str, Any]]) -> ProviderRun:
    """Turn externally supplied suggestions (Claude's own visual assessment, the Flora Incognita app …)
    into a provider run so they take part in ranking – clearly labelled with their source."""
    candidates = []
    for idx, s in enumerate(suggestions, start=1):
        name = clean_name(str(s.get("scientific_name", "")))
        if not name:
            continue
        conf = s.get("confidence")
        try:
            conf = None if conf is None else max(0.0, min(1.0, float(conf)))
        except (TypeError, ValueError):
            conf = None
        candidates.append(
            ProviderCandidate(
                provider=source,
                scientific_name=name,
                provider_score=conf,
                provider_rank=idx,
                common_names=[str(s["common_name"])] if s.get("common_name") else [],
                extra={"reasoning": s.get("reasoning")} if s.get("reasoning") else {},
            )
        )
    return ProviderRun(
        provider=source, status=ProviderStatus.OK if candidates else ProviderStatus.NO_RESULTS, candidates=candidates
    )


class IdentificationOrchestrator:
    def __init__(self, registry: ProviderRegistry, normalizer: TaxonNormalizer, settings: Settings) -> None:
        self.registry = registry
        self.normalizer = normalizer
        self.settings = settings

    async def _run_engine(self, engine: IdentificationProvider, images: list[PreparedImage], **kwargs: Any) -> ProviderRun:
        if not engine.is_available():
            return ProviderRun(
                provider=engine.name,
                status=ProviderStatus.NOT_CONFIGURED,
                error=f"{engine.info.key_env} not set – engine skipped",
            )
        started = time.monotonic()
        try:
            candidates, extra = await asyncio.wait_for(
                engine.identify(images, **kwargs), timeout=self.settings.identification_timeout + 5
            )
        except ProviderNotConfigured as exc:
            return ProviderRun(provider=engine.name, status=ProviderStatus.NOT_CONFIGURED, error=exc.message)
        except ProviderError as exc:
            log_event(logger, "engine failed", provider=engine.name, error=exc.message)
            return ProviderRun(
                provider=engine.name,
                status=ProviderStatus.ERROR,
                error=exc.message,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except TimeoutError:
            return ProviderRun(
                provider=engine.name,
                status=ProviderStatus.ERROR,
                error="timed out",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        return ProviderRun(
            provider=engine.name,
            status=ProviderStatus.OK if candidates else ProviderStatus.NO_RESULTS,
            candidates=candidates,
            extra=extra,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    async def _geo(self, taxon_key: int, lat: float, lon: float) -> GeoEvidence:
        g = self.settings.ranking["geography"]
        gbif = self.registry.gbif
        lat_r, lon_r = round(lat, 2), round(lon, 2)  # ~1 km – enough for plausibility, kinder to privacy
        results = await asyncio.gather(
            gbif.occurrence_count_near(taxon_key, lat_r, lon_r, float(g["local_radius_km"])),
            gbif.occurrence_count_near(taxon_key, lat_r, lon_r, float(g["regional_radius_km"])),
            return_exceptions=True,
        )
        local, regional = (r if isinstance(r, int) else None for r in results)
        return geo_evidence(local, regional, self.settings.ranking)

    async def identify(
        self,
        images: list[PreparedImage],
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        share_location_with_engines: bool = True,
        engines: list[str] | None = None,
        external_suggestions: dict[str, list[dict[str, Any]]] | None = None,
        language: str = "en",
        include_health: bool = False,
        max_candidates: int = 5,
    ) -> IdentificationResult:
        if not images and not external_suggestions:
            raise ValidationError("provide at least one image or external suggestion")
        warnings: list[str] = []
        for i, img in enumerate(images, start=1):
            warnings += [f"image {i}: {issue}" for issue in img.metadata.quality.issues]

        # Location: explicit coordinates win; otherwise fall back to photo GPS (used only for GBIF checks).
        location_source = "explicit"
        if latitude is None or longitude is None:
            gps = next((i.metadata for i in images if i.metadata.latitude is not None), None)
            if gps:
                latitude, longitude, location_source = gps.latitude, gps.longitude, "photo_exif"
                share_location_with_engines = False
                warnings.append(
                    "Using GPS coordinates from photo EXIF for the geographic check (not sent to identification engines)."
                )
        if latitude is not None and not (-90 <= latitude <= 90 and -180 <= (longitude or 0) <= 180):
            raise ValidationError("latitude/longitude out of range")

        selected = [e for e in self.registry.identification_engines() if not engines or e.name in engines]
        kwargs = {
            "latitude": latitude if share_location_with_engines else None,
            "longitude": longitude if share_location_with_engines else None,
            "language": language,
            "include_health": include_health,
        }
        runs: list[ProviderRun] = []
        if images:
            runs = list(await asyncio.gather(*(self._run_engine(e, images, **kwargs) for e in selected)))
        for source, suggestions in (external_suggestions or {}).items():
            runs.append(suggestions_to_run(source, suggestions))

        all_candidates = [c for r in runs for c in r.candidates]
        engine_names = {e.name for e in selected}
        engine_runs = [r for r in runs if r.provider in engine_names]
        if not any(r.status == ProviderStatus.OK for r in engine_runs):
            states = ", ".join(f"{r.provider}: {r.status.value}" for r in engine_runs) or "none selected"
            warnings.append(
                f"No external image-identification engine returned results ({states}). "
                "Any ranking below relies solely on externally supplied suggestions."
            )

        # Normalise each distinct name once (concurrently) and group by accepted taxon.
        names = sorted({c.scientific_name for c in all_candidates})
        resolutions = dict(zip(names, await asyncio.gather(*(self.normalizer.resolve(n) for n in names)), strict=True))
        groups: dict[str, CandidateGroup] = {}
        for c in all_candidates:
            res = resolutions[c.scientific_name]
            key = res.group_key
            groups.setdefault(key, CandidateGroup(key=key, resolution=res)).candidates.append(c)

        responding = [r.provider for r in runs if r.status == ProviderStatus.OK]
        quality = (sum(i.metadata.quality.score for i in images) / len(images)) if images else None
        prelim = rank_groups(groups.values(), responding_providers=responding, cfg=self.settings.ranking, image_quality=quality)

        geo: dict[str, GeoEvidence] = {}
        if latitude is not None and longitude is not None:
            top_keys = []
            for cand in prelim[:GEO_CHECK_TOP_N]:
                for key, g in groups.items():
                    if g.resolution and g.resolution.accepted_gbif_key == cand.gbif_key and cand.gbif_key:
                        top_keys.append((key, cand.gbif_key))
            evidences = await asyncio.gather(*(self._geo(k, latitude, longitude) for _, k in top_keys))
            geo = {key: ev for (key, _), ev in zip(top_keys, evidences, strict=True)}

        ranked = rank_groups(
            groups.values(), responding_providers=responding, cfg=self.settings.ranking, image_quality=quality, geo=geo
        )[:max_candidates]
        overall = ranked[0].verdict if ranked else Verdict.UNCERTAIN
        summary = self._summary(ranked, runs)
        if ranked and overall != Verdict.CONFIDENT:
            warnings.append(
                "Not confident yet: start an interactive determination with start_determination (candidates from "
                "this result) and ask the user field-checkable questions to separate the remaining candidates."
            )
        return IdentificationResult(
            request_id=uuid.uuid4().hex[:12],
            images=[i.metadata for i in images],
            location={"latitude": latitude, "longitude": longitude, "source": location_source} if latitude is not None else None,
            provider_runs=runs,
            candidates=ranked,
            overall_verdict=overall,
            summary=summary,
            warnings=warnings,
        )

    @staticmethod
    def _summary(ranked: list[Any], runs: list[ProviderRun]) -> str:
        ok = [r.provider for r in runs if r.status == ProviderStatus.OK]
        failed = [f"{r.provider} ({r.status.value})" for r in runs if r.status not in (ProviderStatus.OK,)]
        if not ranked:
            return "No candidates. " + (f"Unavailable sources: {', '.join(failed)}." if failed else "")
        top = ranked[0]
        name = top.accepted_name or top.scientific_name
        txt = (
            f"Top candidate: {name} – verdict '{top.verdict.value}' (evidence score {top.evidence_score:.2f}), "
            f"supported by {', '.join(top.supporting_providers)}. Sources that answered: {', '.join(ok) or 'none'}."
        )
        if failed:
            txt += f" Not used: {', '.join(failed)}."
        return txt
