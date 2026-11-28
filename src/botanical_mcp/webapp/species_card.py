"""Species card for the app: the "fertige Seite" after a scan – built from the data sources, no AI.

Each part is fetched separately (and bounded by a timeout) so the app can show the page progressively:
a slow source only delays its own section.
"""

from __future__ import annotations

import asyncio
from typing import Any

from botanical_mcp.app import BotanicalApp
from botanical_mcp.core.exceptions import BotanicalError
from botanical_mcp.providers.inaturalist import INaturalistProvider

PARTS = ("overview", "stories", "phenology", "distribution", "lookalikes")
PART_TIMEOUT = 25.0
STORY_ORDER = ("summary", "morphology", "history_and_culture", "etymology", "uses", "toxicity", "habitat", "ecology")
STORY_TITLES = {
    "summary": "Kurz gesagt",
    "morphology": "So erkennst du sie",
    "history_and_culture": "Geschichte & Kultur",
    "etymology": "Name",
    "uses": "Verwendung",
    "toxicity": "Giftig?",
    "habitat": "Lebensraum",
    "ecology": "Ökologie",
}
EDIBILITY_WARNING = (
    "Automatische Bestimmungen können falsch sein, und es gibt giftige Doppelgänger. "
    "Nichts essen, was nur per App bestimmt wurde."
)


def photo_of(taxon: dict[str, Any] | None) -> dict[str, Any] | None:
    p = (taxon or {}).get("default_photo") or {}
    url = p.get("medium_url") or p.get("url")
    if not url:
        return None
    return {
        "url": url,
        "square": p.get("square_url") or url,
        "attribution": p.get("attribution"),
        "license": p.get("license_code"),
    }


class SpeciesCards:
    def __init__(self, app: BotanicalApp) -> None:
        self.app = app
        self.sp = app.species
        self.lang = app.settings.language

    async def part(self, part: str, name: str, latitude: float | None = None, longitude: float | None = None) -> dict[str, Any]:
        if part not in PARTS:
            raise ValueError(f"unknown part '{part}'")
        fn = getattr(self, f"_{part}")
        try:
            return await asyncio.wait_for(fn(name, latitude, longitude), PART_TIMEOUT)
        except TimeoutError:
            return {"error": "Die Datenquelle hat zu lange gebraucht – später nochmal versuchen."}
        except BotanicalError as exc:
            return {"error": str(exc)}

    # ------------------------------------------------------------------ parts
    async def _overview(self, name: str, lat: float | None, lon: float | None) -> dict[str, Any]:
        res = await self.sp.require(name)
        errors: list[str] = []
        taxon, names, cons = await asyncio.gather(
            self.sp._inat_taxon(res, errors, self.lang),
            self.sp._common_names(res, self.lang, errors),
            self.sp._safe_dict(self.sp.conservation(name), errors),
        )
        cls = res.classification
        common = []
        if taxon and taxon.get("preferred_common_name"):
            common.append(taxon["preferred_common_name"])
        common += [n for n in names.get(self.lang, []) if n not in common]
        iucn = ((cons or {}).get("iucn_global") or {}).get("category")
        return {
            "scientific_name": res.accepted_canonical_name or res.canonical_name,
            "accepted_name": res.accepted_name,
            "gbif_key": res.accepted_gbif_key,
            "common_names": common[:5],
            "common_names_en": names.get("en", [])[:3],
            "family": cls.family if cls else None,
            "order": cls.order if cls else None,
            "genus": cls.genus if cls else None,
            "photo": photo_of(taxon),
            "observations_worldwide": (taxon or {}).get("observations_count"),
            "inaturalist_url": INaturalistProvider.taxon_url(taxon["id"]) if taxon else None,
            "gbif_url": f"https://www.gbif.org/species/{res.accepted_gbif_key}" if res.accepted_gbif_key else None,
            "iucn": iucn if iucn and iucn not in ("NOT_EVALUATED", "NE") else None,
            "regional_statuses": [
                {"status": s["status"], "place": s.get("place")} for s in (cons or {}).get("regional_statuses", [])[:4]
            ],
            "errors": errors,
        }

    async def _stories(self, name: str, lat: float | None, lon: float | None) -> dict[str, Any]:
        k = await self.sp.knowledge(name, language=self.lang)
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for s in k["sections"]:
            by_cat.setdefault(s["category"], []).append(s)
        sections = []
        for cat in STORY_ORDER:
            items = by_cat.get(cat) or []
            # prefer the user's language; fall back to English only if nothing else exists
            own = [s for s in items if s["source"].endswith(f"({self.lang})")] or items
            if not own:
                continue
            first = own[0]
            text = "\n\n".join(s["text"] for s in own[:2])
            sections.append(
                {
                    "category": cat,
                    "title": STORY_TITLES[cat],
                    "text": text[:3500],
                    "source": first["source"],
                    "url": first["url"],
                    "license": first.get("license"),
                }
            )
        has_tox = any(s["category"] == "toxicity" for s in sections)
        return {
            "sections": sections,
            "toxicity_note": None
            if has_tox
            else "Keine Quelle zur Giftigkeit gefunden – das heißt NICHT, dass sie ungiftig ist.",
            "warning": EDIBILITY_WARNING,
            "errors": k.get("provider_errors", []),
        }

    async def _phenology(self, name: str, lat: float | None, lon: float | None) -> dict[str, Any]:
        p = await self.sp.phenology(name, latitude=lat, longitude=lon, language=self.lang)
        local = lat is not None
        if local and not (p.get("flowering") or {}).get("observations"):
            # nothing annotated near the find (e.g. a planted exotic) – fall back to worldwide data
            p, local = await self.sp.phenology(name, language=self.lang), False

        def hist(block: dict[str, Any] | None) -> dict[str, Any] | None:
            if not block or not block.get("observations"):
                return None
            return {
                "months": block.get("months", []),
                "month_names": block.get("month_names", []),
                "peak": block.get("peak_month_name"),
                "histogram": list((block.get("histogram") or {}).values()),
                "observations": block.get("observations"),
            }

        return {
            "flowering": hist(p.get("flowering")),
            "fruiting": hist(p.get("fruiting")),
            "scope": "im Umkreis von 500 km" if local else "weltweit",
            "source": "iNaturalist",
            "url": (p.get("flowering") or {}).get("url"),
            "errors": p.get("provider_errors", []),
        }

    async def _distribution(self, name: str, lat: float | None, lon: float | None) -> dict[str, Any]:
        errors: list[str] = []
        dist, local = await asyncio.gather(
            self.sp._safe_dict(self.sp.distribution(name), errors),
            self.sp._safe_dict(self.sp.occurrences(name, latitude=lat, longitude=lon, radius_km=25, limit=0), errors)
            if lat is not None and lon is not None
            else asyncio.sleep(0, result=None),
        )
        dist = dist or {}
        native = (dist.get("native_regions_wcvp") or {}).get("value") or []
        introduced = (dist.get("introduced_regions_wcvp") or {}).get("value") or []
        countries = ((dist.get("occurrence_countries_gbif") or {}).get("value") or [])[:8]
        return {
            "native": native[:20],
            "introduced": introduced[:20],
            "top_countries": countries,
            "records_within_25km": (local or {}).get("total_records"),
            "note": "Fehlende Nachweise heißen nicht, dass die Art dort fehlt.",
            "errors": errors + dist.get("provider_errors", []),
        }

    async def _lookalikes(self, name: str, lat: float | None, lon: float | None) -> dict[str, Any]:
        res = await self.sp.require(name)
        errors: list[str] = []
        taxon = await self.sp._inat_taxon(res, errors, self.lang)
        items: list[dict[str, Any]] = []
        if taxon:
            sims = await self.sp._try(
                "inaturalist", self.sp.p.inaturalist.similar_species(taxon["id"], limit=6, locale=self.lang), errors
            )
            for s in sims or []:
                t = s.get("taxon") or {}
                if not t.get("name"):
                    continue
                items.append(
                    {
                        "scientific_name": t.get("name"),
                        "common_name": t.get("preferred_common_name"),
                        "times_confused": s.get("count"),
                        "photo": photo_of(t),
                        "url": INaturalistProvider.taxon_url(t.get("id")),
                    }
                )
        return {"lookalikes": items, "source": "iNaturalist (häufigste Verwechslungen)", "errors": errors}


def story_for_herbarium(stories: dict[str, Any]) -> dict[str, Any]:
    """Map the card's encyclopedia sections onto the herbarium story fields (sourced text, no AI)."""
    by = {s["category"]: s for s in stories.get("sections", [])}

    def txt(*cats: str, limit: int = 1500) -> str | None:
        for c in cats:
            if c in by:
                t = by[c]["text"]
                return t[:limit] + ("…" if len(t) > limit else "")
        return None

    tox = txt("toxicity", limit=900)
    edibility = (tox + "\n\n" if tox else (stories.get("toxicity_note") or "") + "\n\n") + EDIBILITY_WARNING
    return {
        "description": txt("morphology"),
        "history": txt("history_and_culture"),
        "etymology": txt("etymology", limit=900),
        "uses": txt("uses"),
        "edibility": edibility.strip(),
        "ecology": txt("ecology", "habitat", limit=900),
    }


def facts_from_card(overview: dict[str, Any], phen: dict[str, Any], looks: dict[str, Any], dist: dict[str, Any]) -> list[str]:
    """A few data-driven 'fun facts' – every number comes from a named source."""
    facts = []
    if overview.get("observations_worldwide"):
        facts.append(
            f"Auf iNaturalist gibt es weltweit {overview['observations_worldwide']:,} Beobachtungen dieser Art.".replace(",", ".")
        )
    names = overview.get("common_names") or []
    if len(names) > 1:
        facts.append("Weitere deutsche Namen: " + ", ".join(names[1:4]) + " (GBIF/iNaturalist).")
    fl = phen.get("flowering") or {}
    if fl.get("months"):
        months = ", ".join(fl.get("month_names") or map(str, fl["months"]))
        facts.append(f"Blüht {phen.get('scope', '')} vor allem in den Monaten {months} (iNaturalist).")
    top = (looks.get("lookalikes") or [])[:1]
    if top:
        t = top[0]
        label = t.get("common_name") or t["scientific_name"]
        facts.append(f"Wird am häufigsten mit {label} (*{t['scientific_name']}*) verwechselt (iNaturalist).")
    if dist.get("records_within_25km"):
        facts.append(f"Im Umkreis von 25 km um deinen Fund gibt es {dist['records_within_25km']} GBIF-Nachweise.")
    return facts
