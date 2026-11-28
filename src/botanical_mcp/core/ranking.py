"""Evidence-based ranking of identification candidates.

Provider confidence values are *not* statistically comparable (different models, training sets,
calibration). We therefore never average them. Instead:

1. each provider's raw score is mapped to a qualitative support level with provider-specific thresholds;
2. this is combined with independent lines of evidence (agreement, geography, taxonomy, image quality)
   using configurable weights;
3. verdict rules cap the result – e.g. a single engine can never yield "confident".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from botanical_mcp.core.models import (
    EvidenceBreakdown,
    GeoEvidence,
    NameResolution,
    ProviderCandidate,
    RankedCandidate,
    TaxonomicStatus,
    Verdict,
)


@dataclass
class CandidateGroup:
    key: str
    resolution: NameResolution | None
    candidates: list[ProviderCandidate] = field(default_factory=list)

    @property
    def providers(self) -> list[str]:
        return sorted({c.provider for c in self.candidates})

    def best_per_provider(self) -> dict[str, ProviderCandidate]:
        best: dict[str, ProviderCandidate] = {}
        for c in self.candidates:
            if c.provider not in best or c.provider_rank < best[c.provider].provider_rank:
                best[c.provider] = c
        return best


def calibrate(provider: str, score: float | None, cfg: dict[str, Any]) -> float:
    cal = cfg["calibration"].get(provider) or cfg["calibration"]["default"]
    weight = float(cal.get("weight", 1.0))
    if score is None:
        level = 0.3
    elif score >= cal["strong"]:
        level = 1.0
    elif score >= cal["moderate"]:
        level = 0.6
    elif score >= cal["weak"]:
        level = 0.3
    else:
        level = 0.1
    return level * weight


def support_label(provider: str, score: float | None, cfg: dict[str, Any]) -> str:
    cal = cfg["calibration"].get(provider) or cfg["calibration"]["default"]
    if score is None:
        return "unscored"
    if score >= cal["strong"]:
        return "strong"
    if score >= cal["moderate"]:
        return "moderate"
    if score >= cal["weak"]:
        return "weak"
    return "very weak"


def taxonomy_score(res: NameResolution | None) -> tuple[float, str]:
    if res is None or not res.resolved:
        return 0.3, "name could not be resolved against the GBIF backbone"
    if res.rank and res.rank.upper() not in {"SPECIES", "SUBSPECIES", "VARIETY", "FORM"}:
        return 0.4, f"name resolved only at rank {res.rank}"
    if res.match_type == "FUZZY":
        return 0.6, "name matched only fuzzily"
    if res.status == TaxonomicStatus.SYNONYM:
        return 0.85, f"provider used a synonym; accepted name is {res.accepted_name}"
    if res.status == TaxonomicStatus.DOUBTFUL:
        return 0.5, "GBIF marks the name as doubtful"
    return 1.0, "exact match to an accepted name"


def geo_evidence(local: int | None, regional: int | None, cfg: dict[str, Any]) -> GeoEvidence:
    g = cfg["geography"]
    lr, rr = float(g["local_radius_km"]), float(g["regional_radius_km"])
    if local is None and regional is None:
        return GeoEvidence(
            local_radius_km=lr, regional_radius_km=rr, score=None, note="geographic check unavailable (occurrence query failed)"
        )
    if local is not None and local >= int(g["well_documented_local_records"]):
        score, note = 1.0, f"{local} GBIF records within {lr:g} km – well documented locally"
    elif local:
        score, note = 0.75, f"{local} GBIF record(s) within {lr:g} km"
    elif regional:
        score, note = 0.6, f"no records within {lr:g} km, but {regional} within {rr:g} km"
    else:
        score = 0.35
        note = (
            f"no GBIF records within {rr:g} km. This is NOT proof of absence (under-recording, cultivated "
            "plants or recent introductions are possible), but it lowers plausibility."
        )
    return GeoEvidence(
        local_records=local, regional_records=regional, local_radius_km=lr, regional_radius_km=rr, score=score, note=note
    )


def _combine(evidence: EvidenceBreakdown, cfg: dict[str, Any]) -> float:
    """Weighted mean of the available discriminating components, scaled by quality modifiers."""
    total = 0.0
    weight_sum = 0.0
    for name, w in cfg["weights"].items():
        value = getattr(evidence, name)
        if value is not None:
            total += float(w) * value
            weight_sum += float(w)
    base = total / weight_sum if weight_sum else 0.0
    mods = cfg.get("modifiers", {})
    for name, floor_key in (("taxonomy", "taxonomy_floor"), ("image_quality", "image_quality_floor")):
        value = getattr(evidence, name)
        if value is not None:
            floor = float(mods.get(floor_key, 1.0))
            base *= floor + (1 - floor) * value
    return base


def rank_groups(
    groups: Iterable[CandidateGroup],
    *,
    responding_providers: list[str],
    cfg: dict[str, Any],
    image_quality: float | None = None,
    geo: dict[str, GeoEvidence] | None = None,
) -> list[RankedCandidate]:
    geo = geo or {}
    top_k = int(cfg.get("agreement_top_k", 3))
    non_independent = set(cfg.get("non_independent_sources", []))
    independent_responders = [p for p in responding_providers if p not in non_independent]

    scored: list[tuple[float, CandidateGroup, EvidenceBreakdown, list[str]]] = []
    for group in groups:
        best = group.best_per_provider()
        explanation: list[str] = []
        supports = {p: calibrate(p, c.provider_score, cfg) for p, c in best.items()}
        engine_support = max(supports.values()) if supports else 0.0
        for p, c in sorted(best.items()):
            score_txt = f"{c.provider_score:.2f}" if c.provider_score is not None else "n/a"
            explanation.append(
                f"{p}: rank {c.provider_rank}, provider-reported score {score_txt} "
                f"({support_label(p, c.provider_score, cfg)} support by {p}'s own scale)"
            )
        agreement: float | None = None
        if len(responding_providers) >= 2:
            in_top = [p for p, c in best.items() if c.provider_rank <= top_k]
            # Support-weighted agreement: a taxon that every engine lists only weakly does not "agree".
            agreement = min(1.0, sum(supports[p] for p in in_top) / len(responding_providers))
            explanation.append(
                f"listed in the top {top_k} of {len(in_top)}/{len(responding_providers)} "
                f"responding sources (support-weighted agreement {agreement:.2f})"
            )
        tax, tax_note = taxonomy_score(group.resolution)
        explanation.append(f"taxonomy: {tax_note}")
        g = geo.get(group.key)
        if g is not None:
            explanation.append(f"geography: {g.note}")
        evidence = EvidenceBreakdown(
            engine_support=round(engine_support, 3),
            agreement=round(agreement, 3) if agreement is not None else None,
            geography=g.score if g else None,
            taxonomy=tax,
            image_quality=image_quality,
        )
        scored.append((_combine(evidence, cfg), group, evidence, explanation))

    scored.sort(key=lambda t: t[0], reverse=True)
    vcfg = cfg["verdicts"]
    ranked: list[RankedCandidate] = []
    for idx, (score, group, evidence, explanation) in enumerate(scored, start=1):
        best = group.best_per_provider()
        min_support = float(vcfg["confident"].get("min_engine_support", 0.6))
        independent_support = [
            p
            for p, c in best.items()
            if p not in non_independent and c.provider_rank <= top_k and calibrate(p, c.provider_score, cfg) >= min_support
        ]
        runner_up = scored[idx][0] if idx < len(scored) else 0.0
        margin = score - runner_up if idx == 1 else 0.0
        verdict = Verdict.UNCERTAIN
        if (
            idx == 1
            and score >= vcfg["confident"]["min_score"]
            and len(independent_support) >= vcfg["confident"]["min_independent_engines"]
            and margin >= vcfg["confident"]["min_margin"]
        ):
            verdict = Verdict.CONFIDENT
        elif score >= vcfg["probable"]["min_score"]:
            verdict = Verdict.PROBABLE
        elif score >= vcfg["possible"]["min_score"]:
            verdict = Verdict.POSSIBLE
        if verdict == Verdict.PROBABLE and idx == 1 and len(independent_responders) < 2:
            explanation.append("only one independent identification engine responded – 'confident' is not possible")
        if idx == 1 and 0 < margin < vcfg["confident"]["min_margin"] and len(scored) > 1:
            explanation.append(f"close call: the next candidate scores only {margin:.2f} lower")
        res = group.resolution
        first = min(group.candidates, key=lambda c: c.provider_rank)
        common: list[str] = []
        for c in group.candidates:
            common += [n for n in c.common_names if n not in common]
        ranked.append(
            RankedCandidate(
                rank=idx,
                scientific_name=(res.scientific_name if res and res.resolved else None) or first.scientific_name,
                accepted_name=res.accepted_name if res else None,
                common_names=common[:8],
                family=(res.classification.family if res and res.classification else None) or first.family,
                gbif_key=res.accepted_gbif_key if res else None,
                supporting_providers=group.providers,
                provider_scores={p: c.provider_score for p, c in best.items()},
                provider_ranks={p: c.provider_rank for p, c in best.items()},
                reported_names={p: c.scientific_name for p, c in best.items()},
                evidence=evidence,
                evidence_score=round(score, 3),
                verdict=verdict,
                geography=geo.get(group.key),
                name_resolution=res,
                explanation=explanation,
            )
        )
    return ranked
