"""Application container wiring settings, HTTP, cache, providers and services together."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from botanical_mcp.config import Settings
from botanical_mcp.core.cache import Cache
from botanical_mcp.core.exceptions import ValidationError
from botanical_mcp.core.http import HttpClient
from botanical_mcp.core.normalization import TaxonNormalizer
from botanical_mcp.core.orchestrator import IdentificationOrchestrator
from botanical_mcp.providers.registry import ProviderRegistry
from botanical_mcp.services.herbarium import Herbarium
from botanical_mcp.services.image_processing import (
    PreparedImage,
    decode_base64_image,
    prepare_image,
    read_image_file,
)
from botanical_mcp.services.keying import KeyingService
from botanical_mcp.services.species import SpeciesService
from botanical_mcp.services.url_safety import fetch_image_bytes

MAX_IMAGES = 5


class BotanicalApp:
    def __init__(
        self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None, backoff_base: float = 0.5
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.cache = Cache(self.settings.cache_path, self.settings.cache_enabled)
        self.http = HttpClient(
            user_agent=self.settings.user_agent,
            timeout=self.settings.http_timeout,
            max_retries=self.settings.max_retries,
            cache=self.cache,
            transport=transport,
            backoff_base=backoff_base,
        )
        self.providers = ProviderRegistry(self.http, self.settings)
        self.normalizer = TaxonNormalizer(self.providers.gbif, self.providers.worldflora, self.providers.powo)
        self.orchestrator = IdentificationOrchestrator(self.providers, self.normalizer, self.settings)
        self.species = SpeciesService(self.providers, self.normalizer, self.settings)
        self.herbarium = Herbarium(self.settings)
        self.keying = KeyingService(self.species, self.settings.herbarium_dir / "sessions")

    async def aclose(self) -> None:
        await self.http.aclose()
        self.cache.close()

    async def load_images(
        self,
        *,
        paths: list[str] | None = None,
        urls: list[str] | None = None,
        base64_images: list[str] | None = None,
        organs: list[str] | None = None,
    ) -> list[PreparedImage]:
        paths, urls, base64_images = paths or [], urls or [], base64_images or []
        total = len(paths) + len(urls) + len(base64_images)
        if total == 0:
            return []
        if total > MAX_IMAGES:
            raise ValidationError(f"at most {MAX_IMAGES} images per identification")
        if urls and not self.settings.allow_remote_images:
            raise ValidationError("remote image URLs are disabled (BOTANICAL_ALLOW_REMOTE_IMAGES=false)")
        organs = list(organs or [])
        s = self.settings
        raw: list[tuple[bytes, str, str]] = []
        for p in paths:
            path = self.herbarium.resolve_photo(p)
            raw.append((read_image_file(path, s.max_image_bytes), f"file:{path.name}", path.suffix))
        downloads = await asyncio.gather(*(fetch_image_bytes(self.http.raw, u, s.max_image_bytes) for u in urls))
        raw += [(data, f"url:{host}", ".jpg") for data, host in downloads]
        raw += [(decode_base64_image(b, s.max_image_bytes), "base64", ".jpg") for b in base64_images]
        out = []
        for i, (data, source, suffix) in enumerate(raw):
            organ = organs[i] if i < len(organs) else "auto"
            out.append(
                prepare_image(
                    data,
                    source=source,
                    organ=organ,
                    max_bytes=s.max_image_bytes,
                    max_pixels=s.max_image_pixels,
                    max_side=s.provider_image_max_side,
                    suffix=suffix,
                )
            )
        return out

    def describe(self) -> dict[str, Any]:
        return {
            "language": self.settings.language,
            "herbarium_dir": str(self.settings.herbarium_dir),
            "reports_dir": str(self.settings.reports_dir),
            "cache": str(self.settings.cache_path) if self.cache.enabled else "disabled",
            **self.providers.describe(),
        }

    def project_relative(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.settings.project_root))
        except ValueError:
            return str(path)
