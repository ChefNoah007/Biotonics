"""Common provider interface and metadata."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from botanical_mcp.core.exceptions import ProviderError
from botanical_mcp.core.http import HttpClient

if TYPE_CHECKING:
    from botanical_mcp.config import Settings
    from botanical_mcp.core.models import ProviderCandidate
    from botanical_mcp.services.image_processing import PreparedImage


class Capability(StrEnum):
    IDENTIFICATION = "image_identification"
    TAXONOMY = "taxonomy"
    OCCURRENCES = "occurrences"
    DISTRIBUTION = "distribution"
    PHENOLOGY = "phenology"
    CONSERVATION = "conservation"
    ENCYCLOPEDIA = "encyclopedia"
    LITERATURE = "literature"
    GEOCODING = "geocoding"
    COMMON_NAMES = "common_names"
    HEALTH = "plant_health"


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    title: str
    homepage: str
    capabilities: tuple[Capability, ...]
    license: str
    terms_url: str | None = None
    requires_key: bool = False
    key_env: str | None = None
    notes: str = ""
    attribution: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class BaseProvider:
    info: ClassVar[ProviderInfo]

    def __init__(self, http: HttpClient, settings: Settings) -> None:
        self.http = http
        self.settings = settings

    @property
    def name(self) -> str:
        return self.info.name

    def api_key(self) -> str | None:
        return None

    def is_available(self) -> bool:
        return not self.info.requires_key or bool(self.api_key())

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.info.name,
            "title": self.info.title,
            "homepage": self.info.homepage,
            "capabilities": [c.value for c in self.info.capabilities],
            "requires_api_key": self.info.requires_key,
            "api_key_env": self.info.key_env,
            "configured": self.is_available(),
            "license": self.info.license,
            "terms_url": self.info.terms_url,
            "attribution": self.info.attribution,
            "notes": self.info.notes,
        }

    async def _health_probe(self) -> None:  # pragma: no cover - overridden
        return None

    async def health_check(self) -> dict[str, Any]:
        if not self.is_available():
            return {"provider": self.name, "status": "not_configured", "detail": f"set {self.info.key_env}"}
        started = time.monotonic()
        try:
            await self._health_probe()
        except ProviderError as exc:
            return {"provider": self.name, "status": "error", "detail": exc.message}
        return {"provider": self.name, "status": "ok", "latency_ms": int((time.monotonic() - started) * 1000)}


class IdentificationProvider(BaseProvider):
    async def identify(
        self,
        images: list[PreparedImage],
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        language: str = "en",
        include_health: bool = False,
    ) -> tuple[list[ProviderCandidate], dict[str, Any]]:
        raise NotImplementedError
