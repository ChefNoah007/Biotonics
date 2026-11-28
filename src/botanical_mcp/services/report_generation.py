"""Markdown reports and Darwin-Core-style field observation records."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from botanical_mcp.core.models import SourcedValue, SpeciesProfile


def _vals(items: list[SourcedValue], max_chars: int = 1200) -> list[str]:
    out = []
    for v in items:
        value = v.value
        if isinstance(value, list):
            value = ", ".join(str(x if not isinstance(x, dict) else x.get("country") or x) for x in value[:40])
        elif isinstance(value, dict):
            value = "; ".join(f"{k}: {', '.join(map(str, x)) if isinstance(x, list) else x}" for k, x in value.items())
        text = str(value)
        if len(text) > max_chars:
            text = text[:max_chars] + "…"
        src = f"[{v.source}]({v.url})" if v.url else v.source
        out.append(f"{text} — *{src}*" + (f" ({v.note})" if v.note else ""))
    return out


def profile_to_markdown(p: SpeciesProfile) -> str:
    cls = p.classification[0] if p.classification else None
    lines = [f"# *{p.accepted_name or p.scientific_name}*", ""]
    if p.accepted_name and p.scientific_name and p.accepted_name != p.scientific_name:
        lines += [f"Queried as *{p.scientific_name}*.", ""]
    if cls:
        lines += (
            ["| Rank | Taxon |", "|---|---|"]
            + [
                f"| {r} | {getattr(cls, a)} |"
                for r, a in (
                    ("Kingdom", "kingdom"),
                    ("Phylum", "phylum"),
                    ("Class", "class_"),
                    ("Order", "order"),
                    ("Family", "family"),
                    ("Genus", "genus"),
                    ("Species", "species"),
                )
                if getattr(cls, a)
            ]
            + [f"\n*Classification source: {cls.source}*", ""]
        )
    sections = [
        ("Common names", [sv for vs in p.common_names.values() for sv in vs]),
        ("Taxonomic status by authority", p.taxonomic_status),
        ("Synonyms", p.synonyms),
        ("Native distribution", p.native_distribution),
        ("Introduced distribution", p.introduced_distribution),
        ("Countries with records", p.occurrence_countries),
        ("Habitat", p.habitat),
        ("Morphology", p.morphology),
        ("Leaves", p.leaf),
        ("Flowers", p.flower),
        ("Fruits", p.fruit),
        ("Flowering period", p.flowering_period),
        ("Fruiting period", p.fruiting_period),
        ("Ecology", p.ecology),
        ("Conservation status", p.conservation_status),
        ("Toxicity", p.toxicity),
        ("Uses", p.uses),
        ("History & culture", p.history_and_culture),
        ("Etymology", p.etymology),
    ]
    for title, items in sections:
        if items:
            lines += [f"## {title}", ""] + [f"- {x}" for x in _vals(items)] + [""]
    if p.missing_data:
        lines += ["## Missing data", ""] + [f"- {m}" for m in p.missing_data] + [""]
    if p.provider_errors:
        lines += ["## Source errors", ""] + [f"- {e}" for e in p.provider_errors] + [""]
    lines += ["## References", ""] + [f"- {x}" for x in _vals(p.references)] + [""]
    lines += [
        f"*Generated {p.last_updated:%Y-%m-%d %H:%M} UTC by World Botanical Intelligence MCP. "
        "Wikipedia text CC BY-SA 4.0; see each source for licensing.*",
        "",
    ]
    return "\n".join(lines)


def write_report(directory: Path, name: str, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "report"
    path = directory / f"{datetime.now(UTC):%Y%m%d-%H%M%S}_{slug}.md"
    path.write_text(content, encoding="utf-8")
    return path


def field_observation(
    *,
    scientific_name: str,
    observed_on: str,
    latitude: float | None,
    longitude: float | None,
    coordinate_uncertainty_m: float | None,
    recorded_by: str | None,
    locality: str | None,
    country_code: str | None,
    habitat: str | None,
    notes: str | None,
    identification: dict[str, Any] | None,
    gbif_key: int | None,
    accepted_name: str | None,
    family: str | None,
    phenology: str | None,
    establishment: str | None,
) -> dict[str, Any]:
    """Darwin Core terms so the record can be uploaded to iNaturalist/GBIF-compatible systems."""
    verdict = (identification or {}).get("verdict")
    return {
        "dwc:basisOfRecord": "HumanObservation",
        "dwc:scientificName": scientific_name,
        "dwc:acceptedNameUsage": accepted_name,
        "dwc:taxonID": f"https://www.gbif.org/species/{gbif_key}" if gbif_key else None,
        "dwc:family": family,
        "dwc:kingdom": "Plantae",
        "dwc:eventDate": observed_on,
        "dwc:decimalLatitude": latitude,
        "dwc:decimalLongitude": longitude,
        "dwc:geodeticDatum": "WGS84" if latitude is not None else None,
        "dwc:coordinateUncertaintyInMeters": coordinate_uncertainty_m,
        "dwc:locality": locality,
        "dwc:countryCode": country_code,
        "dwc:habitat": habitat,
        "dwc:recordedBy": recorded_by,
        "dwc:reproductiveCondition": phenology,
        "dwc:establishmentMeans": establishment,
        "dwc:identificationVerificationStatus": verdict,
        "dwc:identificationRemarks": (identification or {}).get("summary"),
        "dwc:occurrenceRemarks": notes,
        "_note": "Fields follow Darwin Core (https://dwc.tdwg.org/terms/). Null fields were not provided.",
    }
