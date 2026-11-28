"""Unified data model.

Design rules:
* Every factual value carries its source (``SourcedValue``).
* Conflicting values from different sources are kept side by side, never merged.
* Provider-reported confidence and our own evidence assessment are separate fields.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(UTC)


class SourcedValue(BaseModel):
    value: Any
    source: str = Field(description="Provider / database that supplied the value")
    url: str | None = None
    note: str | None = None
    retrieved_at: datetime = Field(default_factory=utcnow)


class Classification(BaseModel):
    kingdom: str | None = None
    phylum: str | None = None
    class_: str | None = Field(default=None, alias="class")
    order: str | None = None
    family: str | None = None
    genus: str | None = None
    species: str | None = None
    source: str
    url: str | None = None

    model_config = {"populate_by_name": True}


class TaxonomicStatus(StrEnum):
    ACCEPTED = "accepted"
    SYNONYM = "synonym"
    DOUBTFUL = "doubtful"
    UNRESOLVED = "unresolved"
    UNKNOWN = "unknown"


class AuthorityName(BaseModel):
    """How one taxonomic authority treats a name."""

    authority: str
    input_name: str
    matched_name: str | None = None
    status: TaxonomicStatus = TaxonomicStatus.UNKNOWN
    accepted_name: str | None = None
    accepted_id: str | None = None
    match_type: str | None = None
    confidence: float | None = None
    url: str | None = None
    note: str | None = None


class NameResolution(BaseModel):
    """Result of normalising a name against the GBIF backbone (primary) and other authorities."""

    input_name: str
    resolved: bool
    canonical_name: str | None = None
    scientific_name: str | None = None
    accepted_name: str | None = None
    accepted_canonical_name: str | None = None
    gbif_key: int | None = None
    accepted_gbif_key: int | None = None
    rank: str | None = None
    status: TaxonomicStatus = TaxonomicStatus.UNKNOWN
    match_type: str | None = None
    match_confidence: float | None = None
    classification: Classification | None = None
    authorities: list[AuthorityName] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @property
    def group_key(self) -> str:
        if self.accepted_gbif_key:
            return f"gbif:{self.accepted_gbif_key}"
        return f"name:{(self.accepted_canonical_name or self.canonical_name or self.input_name).lower()}"


class ProviderStatus(StrEnum):
    OK = "ok"
    NO_RESULTS = "no_results"
    ERROR = "error"
    NOT_CONFIGURED = "not_configured"
    SKIPPED = "skipped"


class ProviderCandidate(BaseModel):
    provider: str
    scientific_name: str
    author: str | None = None
    common_names: list[str] = Field(default_factory=list)
    family: str | None = None
    genus: str | None = None
    provider_score: float | None = Field(
        default=None, description="Confidence exactly as reported by the provider (not comparable across providers)"
    )
    provider_rank: int
    external_ids: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ProviderRun(BaseModel):
    provider: str
    status: ProviderStatus
    candidates: list[ProviderCandidate] = Field(default_factory=list)
    error: str | None = None
    duration_ms: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ImageQuality(BaseModel):
    width: int
    height: int
    megapixels: float
    sharpness: float = Field(description="Edge-variance sharpness estimate, higher = sharper")
    brightness: float = Field(description="Mean luminance 0-255")
    score: float = Field(description="Heuristic 0..1 technical quality score")
    issues: list[str] = Field(default_factory=list)


class ImageMetadata(BaseModel):
    sha256: str
    format: str
    bytes: int
    quality: ImageQuality
    taken_at: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    camera: str | None = None
    organ: str | None = None
    source: str = Field(description="'file:<name>', 'url:<host>' or 'base64'")


class Verdict(StrEnum):
    CONFIDENT = "confident"
    PROBABLE = "probable"
    POSSIBLE = "possible"
    UNCERTAIN = "uncertain"


class GeoEvidence(BaseModel):
    local_records: int | None = None
    regional_records: int | None = None
    local_radius_km: float
    regional_radius_km: float
    score: float | None = None
    note: str


class EvidenceBreakdown(BaseModel):
    engine_support: float | None = None
    agreement: float | None = None
    geography: float | None = None
    taxonomy: float | None = None
    image_quality: float | None = None


class RankedCandidate(BaseModel):
    rank: int
    scientific_name: str
    accepted_name: str | None
    common_names: list[str] = Field(default_factory=list)
    family: str | None = None
    gbif_key: int | None = None
    supporting_providers: list[str]
    provider_scores: dict[str, float | None] = Field(
        description="Raw provider-reported confidence per provider. NOT comparable between providers."
    )
    provider_ranks: dict[str, int]
    reported_names: dict[str, str] = Field(description="Name exactly as each provider reported it")
    evidence: EvidenceBreakdown
    evidence_score: float = Field(description="This server's own evidence-based assessment 0..1")
    verdict: Verdict
    geography: GeoEvidence | None = None
    name_resolution: NameResolution | None = None
    explanation: list[str] = Field(default_factory=list)


class IdentificationResult(BaseModel):
    request_id: str
    created_at: datetime = Field(default_factory=utcnow)
    images: list[ImageMetadata]
    location: dict[str, float | str] | None = None
    provider_runs: list[ProviderRun]
    candidates: list[RankedCandidate]
    overall_verdict: Verdict
    summary: str
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Automated identifications can be wrong. Never eat, use medicinally or handle a plant based on "
        "an app identification. Provider confidences are reported as-is and are not comparable."
    )


class SpeciesProfile(BaseModel):
    """Aggregated species profile with per-field provenance."""

    query: str
    scientific_name: str | None = None
    accepted_name: str | None = None
    author: str | None = None
    common_names: dict[str, list[SourcedValue]] = Field(default_factory=dict, description="language -> names")
    synonyms: list[SourcedValue] = Field(default_factory=list)
    classification: list[Classification] = Field(default_factory=list)
    taxonomic_status: list[SourcedValue] = Field(default_factory=list)
    native_distribution: list[SourcedValue] = Field(default_factory=list)
    introduced_distribution: list[SourcedValue] = Field(default_factory=list)
    occurrence_countries: list[SourcedValue] = Field(default_factory=list)
    habitat: list[SourcedValue] = Field(default_factory=list)
    morphology: list[SourcedValue] = Field(default_factory=list)
    leaf: list[SourcedValue] = Field(default_factory=list)
    flower: list[SourcedValue] = Field(default_factory=list)
    fruit: list[SourcedValue] = Field(default_factory=list)
    flowering_period: list[SourcedValue] = Field(default_factory=list)
    fruiting_period: list[SourcedValue] = Field(default_factory=list)
    ecology: list[SourcedValue] = Field(default_factory=list)
    conservation_status: list[SourcedValue] = Field(default_factory=list)
    toxicity: list[SourcedValue] = Field(default_factory=list)
    uses: list[SourcedValue] = Field(default_factory=list)
    history_and_culture: list[SourcedValue] = Field(default_factory=list)
    etymology: list[SourcedValue] = Field(default_factory=list)
    images: list[SourcedValue] = Field(default_factory=list)
    references: list[SourcedValue] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    provider_errors: list[str] = Field(default_factory=list)
    last_updated: datetime = Field(default_factory=utcnow)
