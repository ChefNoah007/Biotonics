"""Species research service: aggregates all non-image sources with per-field provenance."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any, TypeVar

from botanical_mcp.config import Settings
from botanical_mcp.core.exceptions import ProviderError, ValidationError
from botanical_mcp.core.models import NameResolution, SourcedValue, SpeciesProfile, TaxonomicStatus
from botanical_mcp.core.normalization import TaxonNormalizer
from botanical_mcp.providers.gbif import GBIFProvider
from botanical_mcp.providers.inaturalist import INaturalistProvider
from botanical_mcp.providers.powo import POWOProvider
from botanical_mcp.providers.registry import ProviderRegistry
from botanical_mcp.services.geolocation import validate_coordinates, validate_country

T = TypeVar("T")

LANG3 = {
    "de": "deu",
    "en": "eng",
    "fr": "fra",
    "es": "spa",
    "it": "ita",
    "nl": "nld",
    "pt": "por",
    "pl": "pol",
    "sv": "swe",
    "da": "dan",
    "cs": "ces",
    "ja": "jpn",
    "zh": "zho",
    "ru": "rus",
}
MONTHS = {
    "de": ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"],
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}
ORGAN_KEYWORDS = {
    "leaf": ("blatt", "blätter", "leaf", "leaves", "foliage", "hoja", "feuille", "blattrosette"),
    "flower": ("blüte", "blüten", "flower", "inflorescence", "petal", "körbchen", "dolde", "flor", "fleur"),
    "fruit": ("frucht", "früchte", "fruit", "seed", "samen", "achäne", "beere", "berry", "capsule", "kapsel"),
    "bark": ("rinde", "borke", "bark", "stamm", "stem", "trunk", "stängel"),
    "habit": ("wuchs", "habit", "höhe", "height", "herb", "shrub", "tree", "strauch", "baum", "staude"),
}


def month_summary(hist: dict[str, int], *, threshold: float = 0.25, lang: str = "en") -> dict[str, Any]:
    counts = {int(k): int(v) for k, v in hist.items()}
    total = sum(counts.values())
    if not total:
        return {"months": [], "peak_month": None, "observations": 0}
    peak_value = max(counts.values())
    months = sorted(m for m, v in counts.items() if v >= threshold * peak_value and v > 0)
    peak = max(counts, key=lambda m: counts[m])
    names = MONTHS.get(lang, MONTHS["en"])
    return {
        "months": months,
        "month_names": [names[m - 1] for m in months],
        "peak_month": peak,
        "peak_month_name": names[peak - 1],
        "observations": total,
        "histogram": {names[m - 1]: counts.get(m, 0) for m in range(1, 13)},
        "method": f"months with ≥{int(threshold * 100)}% of the peak month's count",
    }


class SpeciesService:
    def __init__(self, registry: ProviderRegistry, normalizer: TaxonNormalizer, settings: Settings) -> None:
        self.p = registry
        self.normalizer = normalizer
        self.settings = settings

    # ------------------------------------------------------------------ helpers
    @staticmethod
    async def _try(label: str, coro: Awaitable[T], errors: list[str]) -> T | None:
        try:
            return await coro
        except ProviderError as exc:
            errors.append(f"{label}: {exc.message}")
            return None

    async def require(self, name: str, *, cross_check: bool = False) -> NameResolution:
        res = await self.normalizer.resolve(name, cross_check=cross_check)
        if not res.resolved or not res.accepted_gbif_key:
            hint = "; ".join(res.notes) or "no match"
            raise ValidationError(
                f"Could not resolve '{name}' to a plant taxon ({hint}). Try search_species with a common or partial name."
            )
        return res

    def _lang(self, language: str | None) -> str:
        return (language or self.settings.language or "en").lower()[:2]

    async def _inat_taxon(self, res: NameResolution, errors: list[str], locale: str) -> dict[str, Any] | None:
        name = res.accepted_canonical_name or res.canonical_name
        if not name:
            return None
        return await self._try("inaturalist", self.p.inaturalist.find_taxon(name, locale=locale), errors)

    # ------------------------------------------------------------------ search & taxonomy
    async def search(self, query: str, *, limit: int = 10, language: str | None = None) -> dict[str, Any]:
        lang = self._lang(language)
        errors: list[str] = []
        gbif, inat = await asyncio.gather(
            self._try("gbif", self.p.gbif.search(query, limit=limit), errors),
            self._try("inaturalist", self.p.inaturalist.autocomplete(query, locale=lang, limit=limit), errors),
        )
        return {
            "query": query,
            "gbif_backbone": [
                {
                    "scientific_name": r.get("scientificName"),
                    "canonical_name": r.get("canonicalName"),
                    "rank": r.get("rank"),
                    "status": r.get("taxonomicStatus"),
                    "family": r.get("family"),
                    "gbif_key": r.get("key"),
                    "url": GBIFProvider.species_url(r.get("key")),
                }
                for r in (gbif or [])
                if r.get("kingdom") == "Plantae"
            ],
            "inaturalist": [
                {
                    "scientific_name": t.get("name"),
                    "common_name": t.get("preferred_common_name"),
                    "matched_term": t.get("matched_term"),
                    "rank": t.get("rank"),
                    "observations": t.get("observations_count"),
                    "url": INaturalistProvider.taxon_url(t.get("id")),
                }
                for t in (inat or [])
            ],
            "provider_errors": errors,
            "hint": "Common names are matched via iNaturalist; pass the scientific name to other tools.",
        }

    async def taxonomy(self, name: str) -> dict[str, Any]:
        res = await self.normalizer.resolve(name, cross_check=True)
        out: dict[str, Any] = {"resolution": res.model_dump(by_alias=True, exclude_none=True)}
        errors: list[str] = []
        if res.accepted_gbif_key:
            inat = await self._inat_taxon(res, errors, "en")
            if inat:
                out["inaturalist"] = {
                    "taxon_id": inat.get("id"),
                    "name": inat.get("name"),
                    "rank": inat.get("rank"),
                    "url": INaturalistProvider.taxon_url(inat.get("id")),
                }
        out["provider_errors"] = errors
        out["interpretation"] = (
            "GBIF is used as the primary backbone for keys; World Flora Online and POWO/WCVP are independent "
            "authorities. If they disagree, all treatments are listed in 'authorities'."
        )
        return out

    async def synonyms(self, name: str) -> dict[str, Any]:
        res = await self.require(name)
        errors: list[str] = []
        key = res.accepted_gbif_key
        assert key is not None
        gbif_syn, wfo_match, powo_hit = await asyncio.gather(
            self._try("gbif", self.p.gbif.synonyms(key), errors),
            self._try("worldflora", self.p.worldflora.match(res.accepted_canonical_name or name), errors),
            self._try("powo", self.p.powo.best_match(res.accepted_canonical_name or name), errors),
        )
        wfo_syn: list[str] = []
        if wfo_match and wfo_match.get("match"):
            taxon = await self._try("worldflora", self.p.worldflora.taxon(wfo_match["match"]["wfo_id"]), errors)
            usage = (taxon or {}).get("currentPreferredUsage") or {}
            wfo_syn = [s.get("fullNameStringPlain") for s in usage.get("hasSynonym") or []]
        powo_syn: list[str] = []
        if powo_hit and powo_hit.get("fqId"):
            taxon = await self._try("powo", self.p.powo.taxon(powo_hit["fqId"], fields="synonyms"), errors)
            powo_syn = [f"{s.get('name')} {s.get('author') or ''}".strip() for s in (taxon or {}).get("synonyms") or []]
        return {
            "input_name": name,
            "accepted_name": res.accepted_name,
            "input_status": res.status.value,
            "notes": res.notes,
            "synonyms_by_authority": {
                "gbif": sorted({s.get("scientificName") for s in gbif_syn or [] if s.get("scientificName")}),
                "worldflora": sorted(set(wfo_syn)),
                "powo": sorted(set(powo_syn)),
            },
            "provider_errors": errors,
            "note": "Synonym lists differ between authorities; they are listed separately and not merged.",
        }

    # ------------------------------------------------------------------ distribution & occurrences
    async def _powo_taxon(self, res: NameResolution, errors: list[str], fields: str) -> dict[str, Any] | None:
        hit = await self._try("powo", self.p.powo.best_match(res.accepted_canonical_name or res.input_name), errors)
        if not hit:
            return None
        fq = hit.get("fqId")
        if not hit.get("accepted") and (hit.get("synonymOf") or {}).get("fqId"):
            fq = hit["synonymOf"]["fqId"]
        if not fq:
            return None
        taxon = await self._try("powo", self.p.powo.taxon(fq, fields=fields), errors)
        if taxon is not None:
            taxon["_url"] = POWOProvider.taxon_url(fq)
        return taxon

    async def distribution(self, name: str) -> dict[str, Any]:
        res = await self.require(name)
        key = res.accepted_gbif_key
        assert key is not None
        errors: list[str] = []
        powo, gbif_dist, countries = await asyncio.gather(
            self._powo_taxon(res, errors, "distribution"),
            self._try("gbif", self.p.gbif.distributions(key), errors),
            self._try("gbif", self.p.gbif.country_facets(key), errors),
        )
        dist = (powo or {}).get("distribution") or {}

        def regions(items: list[dict[str, Any]] | None) -> list[str]:
            return sorted({i.get("name") for i in items or [] if i.get("name")})

        gbif_status = [
            {
                "area": d.get("locality") or d.get("country"),
                "establishment": d.get("establishmentMeans"),
                "status": d.get("status"),
                "threat": d.get("threatStatus"),
                "source": d.get("source"),
            }
            for d in (gbif_dist or [])[:60]
        ]
        return {
            "scientific_name": res.accepted_name,
            "native_regions_wcvp": {
                "value": regions(dist.get("natives")),
                "source": "powo/wcvp",
                "url": (powo or {}).get("_url"),
                "note": "TDWG botanical regions (WGSRPD level 3)",
            },
            "introduced_regions_wcvp": {
                "value": regions(dist.get("introduced")),
                "source": "powo/wcvp",
                "url": (powo or {}).get("_url"),
            },
            "extinct_regions_wcvp": regions(dist.get("extinct")),
            "doubtful_regions_wcvp": regions(dist.get("doubtful")),
            "gbif_checklist_distributions": gbif_status,
            "occurrence_countries_gbif": {
                "value": [{"country": c.get("name"), "records": c.get("count")} for c in countries or []],
                "source": "gbif",
                "url": f"https://www.gbif.org/occurrence/search?taxon_key={key}",
                "note": "Countries with occurrence records (includes cultivated and introduced plants). "
                "Record counts reflect sampling effort, not abundance; no records ≠ absent.",
            },
            "invasive_status_note": "Native/introduced status follows WCVP. Whether an introduced plant is "
            "*invasive* is a regional legal/ecological assessment – check regional lists.",
            "provider_errors": errors,
        }

    async def occurrences(
        self,
        name: str,
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: float = 25,
        country: str | None = None,
        year_from: int | None = None,
        specimens_only: bool = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        res = await self.require(name)
        coords = validate_coordinates(latitude, longitude)
        country = validate_country(country)
        params: dict[str, Any] = {
            "taxonKey": res.accepted_gbif_key,
            "limit": min(max(limit, 0), 100),
            "occurrenceStatus": "PRESENT",
            "country": country,
            "basisOfRecord": "PRESERVED_SPECIMEN" if specimens_only else None,
            "facet": "basisOfRecord",
        }
        if coords:
            params["geoDistance"] = f"{coords[0]},{coords[1]},{radius_km:g}km"
        if year_from:
            params["year"] = f"{year_from},*"
        data = await self.p.gbif.occurrence_search(**params)
        records = [
            {
                "date": r.get("eventDate"),
                "country": r.get("countryCode"),
                "locality": r.get("locality"),
                "lat": r.get("decimalLatitude"),
                "lon": r.get("decimalLongitude"),
                "uncertainty_m": r.get("coordinateUncertaintyInMeters"),
                "basis": r.get("basisOfRecord"),
                "institution": r.get("institutionCode"),
                "dataset": r.get("datasetName"),
                "recorded_by": r.get("recordedBy"),
                "url": f"https://www.gbif.org/occurrence/{r.get('key')}",
            }
            for r in data.get("results", [])
        ]
        facets = (data.get("facets") or [{}])[0].get("counts", []) if data.get("facets") else []
        return {
            "scientific_name": res.accepted_name,
            "total_records": data.get("count"),
            "by_basis_of_record": {f["name"]: f["count"] for f in facets},
            "records": records,
            "query": {k: v for k, v in params.items() if v is not None and k not in {"facet"}},
            "source": "gbif",
            "caveat": "A single nearby record does not establish that the species is present or established there; "
            "zero records do not prove absence.",
        }

    # ------------------------------------------------------------------ phenology, conservation, ecology
    async def phenology(
        self,
        name: str,
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: float = 500,
        language: str | None = None,
    ) -> dict[str, Any]:
        res = await self.require(name)
        coords = validate_coordinates(latitude, longitude)
        lang = self._lang(language)
        errors: list[str] = []
        taxon = await self._inat_taxon(res, errors, "en")
        out: dict[str, Any] = {"scientific_name": res.accepted_name, "provider_errors": errors}
        if taxon:
            lat, lon = coords if coords else (None, None)
            flowers, fruits = await asyncio.gather(
                self._try(
                    "inaturalist",
                    self.p.inaturalist.phenology_histogram(taxon["id"], stage="flowers", lat=lat, lng=lon, radius_km=radius_km),
                    errors,
                ),
                self._try(
                    "inaturalist",
                    self.p.inaturalist.phenology_histogram(taxon["id"], stage="fruits", lat=lat, lng=lon, radius_km=radius_km),
                    errors,
                ),
            )
            out["flowering"] = {
                **month_summary(flowers or {}, lang=lang),
                "source": "inaturalist",
                "url": INaturalistProvider.taxon_url(taxon["id"]),
            }
            out["fruiting"] = {**month_summary(fruits or {}, lang=lang), "source": "inaturalist"}
        if not taxon or not (out.get("flowering") or {}).get("observations"):
            months = await self._try("gbif", self.p.gbif.month_facets(res.accepted_gbif_key or 0), errors)
            hist = {str(m.get("name")): m.get("count", 0) for m in months or []}
            out["all_records_by_month_gbif"] = {
                **month_summary(hist, lang=lang),
                "source": "gbif",
                "note": "Months of ANY record (not specifically flowering).",
            }
        scope = f"within {radius_km:g} km of the given location" if coords else "worldwide"
        out["scope"] = scope
        out["method_note"] = "Derived from research-grade iNaturalist observations annotated 'Flowers' / 'Fruits or Seeds'. " + (
            "Worldwide data mixes northern and southern hemisphere seasons – pass coordinates for a local calendar."
            if not coords
            else ""
        )
        return out

    async def conservation(self, name: str) -> dict[str, Any]:
        res = await self.require(name)
        errors: list[str] = []
        iucn, taxon = await asyncio.gather(
            self._try("gbif", self.p.gbif.iucn(res.accepted_gbif_key or 0), errors),
            self._inat_taxon(res, errors, "en"),
        )
        statuses: list[dict[str, Any]] = []
        if taxon and taxon.get("id"):
            full = await self._try("inaturalist", self.p.inaturalist.taxon(taxon["id"]), errors)
            for s in (full or {}).get("conservation_statuses") or []:
                statuses.append(
                    {
                        "authority": s.get("authority"),
                        "status": s.get("status_name") or s.get("status"),
                        "iucn_code": s.get("iucn"),
                        "place": (s.get("place") or {}).get("display_name"),
                        "url": s.get("url"),
                        "source": "inaturalist",
                    }
                )
        return {
            "scientific_name": res.accepted_name,
            "iucn_global": {
                **(iucn or {}),
                "source": "gbif (IUCN Red List)",
                "url": f"https://www.iucnredlist.org/search?query={(res.accepted_canonical_name or '').replace(' ', '%20')}",
            }
            if iucn
            else None,
            "regional_statuses": statuses,
            "note": "'NOT_EVALUATED' means the IUCN has not assessed the species, not that it is safe. "
            "National/regional red lists may differ from the global category.",
            "provider_errors": errors,
        }

    async def ecology(self, name: str, *, language: str | None = None) -> dict[str, Any]:
        res = await self.require(name)
        lang = self._lang(language)
        errors: list[str] = []
        key = res.accepted_gbif_key or 0
        descriptions, profiles, wiki = await asyncio.gather(
            self._try("gbif", self.p.gbif.descriptions(key), errors),
            self._try("gbif", self.p.gbif.species_profiles(key), errors),
            self._wiki_sections(res, lang, errors),
        )
        habitat, ecology = [], []
        for d in descriptions or []:
            t = (d.get("type") or "").lower()
            item = {
                "text": (d.get("description") or "")[:800],
                "language": d.get("language") or "unknown",
                "source": f"gbif: {d.get('source')}",
            }
            if t in {"habitat", "distribution"}:
                habitat.append(item)
            elif t in {"biology_ecology", "ecology", "biology", "conservation", "life_history"}:
                ecology.append(item)
        flags = {}
        for prof in profiles or []:
            for k in ("habitat", "isTerrestrial", "isFreshwater", "isMarine", "isInvasive", "lifeForm"):
                if prof.get(k) not in (None, ""):
                    flags.setdefault(k, []).append({"value": prof[k], "source": prof.get("source")})
        return {
            "scientific_name": res.accepted_name,
            "habitat_descriptions": habitat[:8],
            "ecology_descriptions": ecology[:8],
            "species_profile_flags_gbif": flags,
            "encyclopedia": [s for s in wiki if s["category"] in {"habitat", "ecology"}],
            "provider_errors": errors,
            "note": "GBIF descriptions come from many checklists and languages; each keeps its source.",
        }

    # ------------------------------------------------------------------ encyclopedia / knowledge
    async def _wiki_sections(
        self, res: NameResolution, lang: str, errors: list[str], max_section_chars: int = 2500
    ) -> list[dict[str, Any]]:
        name = res.accepted_canonical_name or res.canonical_name or res.input_name
        langs = [lang] if lang == "en" else [lang, "en"]
        articles = await asyncio.gather(
            *(self._try(f"wikipedia-{lg}", self.p.wikipedia.article(name, lang=lg), errors) for lg in langs)
        )
        sections: list[dict[str, Any]] = []
        for art in articles:
            if not art:
                continue
            for s in art["sections"]:
                sections.append(
                    {
                        "category": s["category"],
                        "heading": s["heading"],
                        "text": s["text"][:max_section_chars] + ("…" if len(s["text"]) > max_section_chars else ""),
                        "source": f"wikipedia ({art['lang']})",
                        "url": art["url"],
                        "article": art["title"],
                        "license": art["license"],
                    }
                )
        return sections

    async def knowledge(self, name: str, *, language: str | None = None, categories: list[str] | None = None) -> dict[str, Any]:
        res = await self.require(name)
        lang = self._lang(language)
        errors: list[str] = []
        sections, names = await asyncio.gather(
            self._wiki_sections(res, lang, errors, max_section_chars=4000),
            self._common_names(res, lang, errors),
        )
        if categories:
            sections = [s for s in sections if s["category"] in categories or s["category"] == "summary"]
        found = {s["category"] for s in sections}
        return {
            "scientific_name": res.accepted_name,
            "common_names": names,
            "sections": sections,
            "categories_found": sorted(found),
            "missing": [c for c in ("history_and_culture", "etymology", "uses", "toxicity") if c not in found],
            "provider_errors": errors,
            "guidance": (
                "Raw material for fun facts, history and uses. Only state facts that appear in these sections or "
                "other cited sources, and cite them. Wikipedia is a secondary source: for edibility/toxicity never "
                "give 'safe to eat' advice – recommend authoritative references and expert confirmation."
            ),
        }

    async def _common_names(self, res: NameResolution, lang: str, errors: list[str]) -> dict[str, list[str]]:
        vern = await self._try("gbif", self.p.gbif.vernacular_names(res.accepted_gbif_key or 0), errors)
        wanted = {LANG3.get(lang, lang), "eng"}
        out: dict[str, list[str]] = {}
        for v in vern or []:
            code = v.get("language")
            if code in wanted and v.get("vernacularName"):
                bucket = out.setdefault("en" if code == "eng" else lang, [])
                if v["vernacularName"] not in bucket:
                    bucket.append(v["vernacularName"])
        return {k: v[:10] for k, v in out.items()}

    # ------------------------------------------------------------------ profile
    async def profile(
        self,
        name: str,
        *,
        language: str | None = None,
        include_encyclopedia: bool = True,
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> SpeciesProfile:
        res = await self.require(name, cross_check=True)
        lang = self._lang(language)
        key = res.accepted_gbif_key or 0
        errors: list[str] = []
        prof = SpeciesProfile(query=name, scientific_name=res.scientific_name, accepted_name=res.accepted_name)
        gbif_url = GBIFProvider.species_url(key)

        (species, names, syn, dist, eco, cons, phen, wiki) = await asyncio.gather(
            self._try("gbif", self.p.gbif.species(key), errors),
            self._common_names(res, lang, errors),
            self.synonyms(name),
            self._safe_dict(self.distribution(name), errors),
            self._safe_dict(self.ecology(name, language=lang), errors),
            self._safe_dict(self.conservation(name), errors),
            self._safe_dict(self.phenology(name, latitude=latitude, longitude=longitude, language=lang), errors),
            self._wiki_sections(res, lang, errors) if include_encyclopedia else asyncio.sleep(0, result=[]),
        )
        if species:
            prof.author = species.get("authorship") or None
        for lg, ns in names.items():
            prof.common_names[lg] = [SourcedValue(value=n, source="gbif", url=gbif_url) for n in ns]
        for authority, items in syn["synonyms_by_authority"].items():
            if items:
                prof.synonyms.append(SourcedValue(value=items, source=authority))
        errors += syn.get("provider_errors", [])
        if res.classification:
            prof.classification.append(res.classification)
        for a in res.authorities:
            prof.taxonomic_status.append(
                SourcedValue(
                    value={"status": a.status.value, "accepted_name": a.accepted_name, "matched": a.matched_name},
                    source=a.authority,
                    url=a.url,
                    note=a.note,
                )
            )

        if dist:
            errors += dist.get("provider_errors", [])
            n, i = dist["native_regions_wcvp"], dist["introduced_regions_wcvp"]
            if n["value"]:
                prof.native_distribution.append(SourcedValue(value=n["value"], source=n["source"], url=n["url"], note=n["note"]))
            if i["value"]:
                prof.introduced_distribution.append(SourcedValue(value=i["value"], source=i["source"], url=i["url"]))
            occ = dist["occurrence_countries_gbif"]
            if occ["value"]:
                prof.occurrence_countries.append(
                    SourcedValue(value=occ["value"][:40], source="gbif", url=occ["url"], note=occ["note"])
                )
        if eco:
            errors += eco.get("provider_errors", [])
            for h in eco["habitat_descriptions"]:
                prof.habitat.append(SourcedValue(value=h["text"], source=h["source"], note=f"language: {h['language']}"))
            for e in eco["ecology_descriptions"]:
                prof.ecology.append(SourcedValue(value=e["text"], source=e["source"], note=f"language: {e['language']}"))
        if cons:
            errors += cons.get("provider_errors", [])
            if cons.get("iucn_global"):
                g = cons["iucn_global"]
                prof.conservation_status.append(
                    SourcedValue(value=g.get("category"), source=g["source"], url=g.get("url"), note="global IUCN category")
                )
            for s in cons["regional_statuses"]:
                prof.conservation_status.append(
                    SourcedValue(value=s["status"], source=f"inaturalist/{s['authority']}", url=s.get("url"), note=s.get("place"))
                )
        if phen:
            errors += phen.get("provider_errors", [])
            if (phen.get("flowering") or {}).get("months"):
                f = phen["flowering"]
                prof.flowering_period.append(
                    SourcedValue(
                        value={"months": f["month_names"], "peak": f["peak_month_name"]},
                        source="inaturalist",
                        url=f.get("url"),
                        note=f"{f['observations']} annotated observations, {phen['scope']}",
                    )
                )
            if (phen.get("fruiting") or {}).get("months"):
                f = phen["fruiting"]
                prof.fruiting_period.append(
                    SourcedValue(
                        value={"months": f["month_names"], "peak": f["peak_month_name"]},
                        source="inaturalist",
                        note=f"{f['observations']} annotated observations, {phen['scope']}",
                    )
                )

        target = {
            "morphology": prof.morphology,
            "uses": prof.uses,
            "toxicity": prof.toxicity,
            "history_and_culture": prof.history_and_culture,
            "etymology": prof.etymology,
            "habitat": prof.habitat,
            "ecology": prof.ecology,
        }
        for s in wiki:
            bucket = target.get(s["category"])
            if bucket is not None:
                bucket.append(
                    SourcedValue(
                        value=s["text"], source=s["source"], url=s["url"], note=f"section '{s['heading']}' – {s['license']}"
                    )
                )
            text = s["text"].lower()
            if s["category"] == "morphology":
                for organ, field_name in (("leaf", "leaf"), ("flower", "flower"), ("fruit", "fruit")):
                    if any(k in text for k in ORGAN_KEYWORDS[organ]):
                        getattr(prof, field_name).append(
                            SourcedValue(
                                value=_organ_excerpt(s["text"], organ),
                                source=s["source"],
                                url=s["url"],
                                note="excerpt from description section",
                            )
                        )
        for s in wiki:
            if s["category"] == "summary":
                prof.references.append(SourcedValue(value=s["article"], source=s["source"], url=s["url"]))
        prof.references.append(SourcedValue(value="GBIF species page", source="gbif", url=gbif_url))
        for a in res.authorities:
            if a.url:
                prof.references.append(SourcedValue(value=f"{a.authority} record", source=a.authority, url=a.url))

        for field_name in (
            "native_distribution",
            "habitat",
            "flowering_period",
            "conservation_status",
            "toxicity",
            "uses",
            "history_and_culture",
            "morphology",
        ):
            if not getattr(prof, field_name):
                prof.missing_data.append(field_name)
        if "toxicity" in prof.missing_data:
            prof.missing_data.append("toxicity: no source found – absence of information does NOT mean non-toxic")
        prof.provider_errors = sorted(set(errors))
        return prof

    @staticmethod
    async def _safe_dict(coro: Awaitable[dict[str, Any]], errors: list[str]) -> dict[str, Any] | None:
        try:
            return await coro
        except (ProviderError, ValidationError) as exc:
            errors.append(str(exc))
            return None

    # ------------------------------------------------------------------ similar species & comparison
    async def similar_species(
        self,
        name: str,
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        limit: int = 10,
        language: str | None = None,
    ) -> dict[str, Any]:
        res = await self.require(name)
        coords = validate_coordinates(latitude, longitude)
        lang = self._lang(language)
        errors: list[str] = []
        taxon = await self._inat_taxon(res, errors, lang)
        confused: list[dict[str, Any]] = []
        if taxon:
            sims = await self._try(
                "inaturalist", self.p.inaturalist.similar_species(taxon["id"], limit=limit, locale=lang), errors
            )
            confused = [
                {
                    "scientific_name": s["taxon"].get("name"),
                    "common_name": s["taxon"].get("preferred_common_name"),
                    "times_confused": s.get("count"),
                    "url": INaturalistProvider.taxon_url(s["taxon"].get("id")),
                }
                for s in sims or []
            ]
        genus_key = (await self._try("gbif", self.p.gbif.species(res.accepted_gbif_key or 0), errors) or {}).get("genusKey")
        siblings: list[dict[str, Any]] = []
        if genus_key:
            kids = await self._try("gbif", self.p.gbif.children(genus_key, limit=200), errors)
            siblings = [
                {"scientific_name": k.get("scientificName"), "gbif_key": k.get("key")}
                for k in kids or []
                if k.get("rank") == "SPECIES" and k.get("taxonomicStatus") == "ACCEPTED" and k.get("key") != res.accepted_gbif_key
            ]
            if coords and siblings:
                counts = await asyncio.gather(
                    *(
                        self._try("gbif", self.p.gbif.occurrence_count_near(s["gbif_key"], coords[0], coords[1], 100), errors)
                        for s in siblings[:25]
                    )
                )
                for s, c in zip(siblings[:25], counts, strict=False):
                    s["records_within_100km"] = c
                siblings = sorted(siblings[:25], key=lambda s: s.get("records_within_100km") or 0, reverse=True)
        return {
            "scientific_name": res.accepted_name,
            "commonly_confused_with": confused,
            "confusion_source": "iNaturalist identifications: taxa most often suggested for observations of this "
            "species (community disagreements) – a practical lookalike list.",
            "same_genus": siblings[:limit],
            "provider_errors": errors,
            "next_step": "Use get_morphology_reference on the top lookalikes to extract distinguishing features.",
        }

    async def compare(self, names: list[str], *, language: str | None = None) -> dict[str, Any]:
        if not 2 <= len(names) <= 5:
            raise ValidationError("compare between 2 and 5 species")
        profiles = await asyncio.gather(
            *(self.profile(n, language=language, include_encyclopedia=True) for n in names), return_exceptions=True
        )
        out = []
        for n, p in zip(names, profiles, strict=True):
            if isinstance(p, BaseException):
                out.append({"query": n, "error": str(p)})
                continue
            cls = p.classification[0] if p.classification else None
            out.append(
                {
                    "query": n,
                    "accepted_name": p.accepted_name,
                    "family": cls.family if cls else None,
                    "genus": cls.genus if cls else None,
                    "common_names": {k: [v.value for v in vs][:3] for k, vs in p.common_names.items()},
                    "native_regions": [v.value for v in p.native_distribution],
                    "flowering": [v.value for v in p.flowering_period],
                    "conservation": [v.value for v in p.conservation_status][:3],
                    "morphology_excerpt": [str(v.value)[:700] for v in p.morphology][:2],
                    "leaf": [str(v.value)[:300] for v in p.leaf][:1],
                    "flower": [str(v.value)[:300] for v in p.flower][:1],
                    "fruit": [str(v.value)[:300] for v in p.fruit][:1],
                    "missing_data": p.missing_data,
                }
            )
        return {"species": out, "note": "Each value comes from the cited source in get_species_profile."}

    async def morphology_reference(self, name: str, *, organ: str | None = None, language: str | None = None) -> dict[str, Any]:
        res = await self.require(name)
        lang = self._lang(language)
        errors: list[str] = []
        descriptions, wiki = await asyncio.gather(
            self._try("gbif", self.p.gbif.descriptions(res.accepted_gbif_key or 0), errors),
            self._wiki_sections(res, lang, errors, max_section_chars=6000),
        )
        texts = [
            {"text": s["text"], "source": s["source"], "url": s["url"]}
            for s in wiki
            if s["category"] in {"morphology", "summary"}
        ]
        texts += [
            {"text": d.get("description", ""), "source": f"gbif: {d.get('source')}", "language": d.get("language")}
            for d in descriptions or []
            if (d.get("type") or "").lower() in {"morphology", "description", "general", "habit", "diagnostic_description"}
        ]
        if organ:
            if organ not in ORGAN_KEYWORDS:
                raise ValidationError(f"organ must be one of {sorted(ORGAN_KEYWORDS)}")
            texts = [
                {**t, "text": _organ_excerpt(t["text"], organ)}
                for t in texts
                if any(k in t["text"].lower() for k in ORGAN_KEYWORDS[organ])
            ]
        return {
            "scientific_name": res.accepted_name,
            "organ": organ or "all",
            "descriptions": texts[:10],
            "provider_errors": errors,
            "note": "Text descriptions from cited sources. This server does not run its own image analysis – "
            "compare these features with what you can see in the photo.",
        }

    # ------------------------------------------------------------------ literature & local flora
    async def literature(
        self, query: str, *, limit: int = 10, sources: list[str] | None = None, from_year: int | None = None
    ) -> dict[str, Any]:
        providers = [self.p.openalex, self.p.crossref, self.p.bhl]
        chosen = [p for p in providers if (not sources or p.name in sources) and p.is_available()]
        errors: list[str] = []
        results = await asyncio.gather(
            *(self._try(p.name, p.search(query, limit=limit, from_year=from_year), errors) for p in chosen)
        )
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for batch in results:
            for item in batch or []:
                key = (item.get("doi") or item.get("title") or "").lower()
                if key and key in seen:
                    continue
                seen.add(key)
                merged.append(item)
        skipped = [p.name for p in providers if p not in chosen and (not sources or p.name in sources)]
        return {
            "query": query,
            "results": merged,
            "sources_queried": [p.name for p in chosen],
            "sources_skipped": skipped,
            "provider_errors": errors,
        }

    async def local_flora(
        self,
        latitude: float,
        longitude: float,
        *,
        radius_km: float = 10,
        month: int | None = None,
        flowering_only: bool = False,
        limit: int = 50,
        language: str | None = None,
    ) -> dict[str, Any]:
        coords = validate_coordinates(latitude, longitude)
        assert coords
        if month is not None and not 1 <= month <= 12:
            raise ValidationError("month must be 1–12")
        lang = self._lang(language)
        errors: list[str] = []
        data, place = await asyncio.gather(
            self.p.inaturalist.species_counts(
                lat=coords[0],
                lng=coords[1],
                radius_km=radius_km,
                month=month,
                flowering=flowering_only,
                limit=min(limit, 200),
                locale=lang,
            ),
            self._try("openstreetmap", self.p.nominatim.reverse(coords[0], coords[1], lang=lang), errors),
        )
        species = []
        for r in data.get("results", []):
            t = r.get("taxon") or {}
            species.append(
                {
                    "scientific_name": t.get("name"),
                    "common_name": t.get("preferred_common_name"),
                    "rank": t.get("rank"),
                    "observations": r.get("count"),
                    "url": INaturalistProvider.taxon_url(t.get("id")),
                }
            )
        return {
            "location": {"latitude": coords[0], "longitude": coords[1], "radius_km": radius_km, "place": place},
            "filters": {"month": month, "flowering_only": flowering_only, "quality": "research grade"},
            "total_species": data.get("total_results"),
            "species": species,
            "source": "inaturalist",
            "caveat": "Reflects what people have photographed and verified, biased toward conspicuous and "
            "common plants near paths. Not a complete flora; absence from this list ≠ absence.",
            "provider_errors": errors,
        }


def _organ_excerpt(text: str, organ: str, max_chars: int = 900) -> str:
    sentences = [s.strip() for s in text.replace("\n", " ").split(". ") if s.strip()]
    hits = [s for s in sentences if any(k in s.lower() for k in ORGAN_KEYWORDS[organ])]
    out = ". ".join(hits)
    return (out[:max_chars] + "…") if len(out) > max_chars else out


def status_is_accepted(res: NameResolution) -> bool:
    return res.status == TaxonomicStatus.ACCEPTED
