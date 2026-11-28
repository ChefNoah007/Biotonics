"""Taxonomic name normalisation.

GBIF backbone is the primary resolver (it carries stable keys used for grouping and occurrence
queries). World Flora Online and POWO/WCVP are consulted as independent authorities; disagreements
are reported, never silently resolved.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from botanical_mcp.core.exceptions import ProviderError
from botanical_mcp.core.models import AuthorityName, Classification, NameResolution, TaxonomicStatus
from botanical_mcp.providers.gbif import GBIFProvider
from botanical_mcp.providers.powo import POWOProvider
from botanical_mcp.providers.worldflora import WorldFloraProvider

_GBIF_STATUS = {
    "ACCEPTED": TaxonomicStatus.ACCEPTED,
    "SYNONYM": TaxonomicStatus.SYNONYM,
    "HETEROTYPIC_SYNONYM": TaxonomicStatus.SYNONYM,
    "HOMOTYPIC_SYNONYM": TaxonomicStatus.SYNONYM,
    "PROPARTE_SYNONYM": TaxonomicStatus.SYNONYM,
    "MISAPPLIED": TaxonomicStatus.SYNONYM,
    "DOUBTFUL": TaxonomicStatus.DOUBTFUL,
}
_HYBRID = re.compile(r"\s+[x×]\s+", re.IGNORECASE)


def clean_name(name: str) -> str:
    """Normalise whitespace / hybrid signs / stray quotes without changing the name itself."""
    name = name.strip().strip("\"'")
    name = _HYBRID.sub(" × ", name)
    return re.sub(r"\s+", " ", name)


def gbif_classification(rec: dict[str, Any]) -> Classification:
    return Classification(
        kingdom=rec.get("kingdom"),
        phylum=rec.get("phylum"),
        **{"class": rec.get("class")},
        order=rec.get("order"),
        family=rec.get("family"),
        genus=rec.get("genus"),
        species=rec.get("species"),
        source="gbif",
        url=GBIFProvider.species_url(rec.get("usageKey") or rec.get("key")),
    )


class TaxonNormalizer:
    def __init__(
        self, gbif: GBIFProvider, worldflora: WorldFloraProvider | None = None, powo: POWOProvider | None = None
    ) -> None:
        self.gbif = gbif
        self.worldflora = worldflora
        self.powo = powo

    async def resolve(self, name: str, *, cross_check: bool = False) -> NameResolution:
        name = clean_name(name)
        if not name:
            return NameResolution(input_name=name, resolved=False, notes=["empty name"])
        try:
            match = await self.gbif.match(name)
        except ProviderError as exc:
            res = NameResolution(
                input_name=name,
                resolved=False,
                status=TaxonomicStatus.UNRESOLVED,
                notes=[f"GBIF name matching failed: {exc.message}"],
            )
        else:
            res = await self._from_gbif(name, match)
        if cross_check:
            extra = await asyncio.gather(self._wfo(name), self._powo(name), return_exceptions=False)
            for authority in extra:
                if authority:
                    res.authorities.append(authority)
            self._compare_authorities(res)
        return res

    async def _from_gbif(self, name: str, m: dict[str, Any]) -> NameResolution:
        match_type = m.get("matchType", "NONE")
        status = _GBIF_STATUS.get(m.get("status", ""), TaxonomicStatus.UNKNOWN)
        gbif_auth = AuthorityName(
            authority="gbif",
            input_name=name,
            matched_name=m.get("scientificName"),
            status=status,
            match_type=match_type,
            confidence=m.get("confidence"),
            url=GBIFProvider.species_url(m.get("usageKey")),
        )
        if match_type == "NONE" or not m.get("usageKey"):
            return NameResolution(
                input_name=name,
                resolved=False,
                status=TaxonomicStatus.UNRESOLVED,
                match_type=match_type,
                authorities=[gbif_auth],
                notes=[f"GBIF backbone has no match for '{name}'"] + ([m["note"]] if m.get("note") else []),
            )
        notes: list[str] = []
        accepted_key = m.get("acceptedUsageKey") or m.get("usageKey")
        accepted_name = m.get("scientificName")
        accepted_canonical = m.get("canonicalName")
        classification_src: dict[str, Any] = m
        if status == TaxonomicStatus.SYNONYM and m.get("acceptedUsageKey"):
            accepted = await self._safe(self.gbif.species(m["acceptedUsageKey"]))
            if accepted:
                accepted_name = accepted.get("scientificName")
                accepted_canonical = accepted.get("canonicalName")
                classification_src = {**accepted, "usageKey": accepted.get("key")}
            notes.append(f"'{m.get('scientificName')}' is treated as a synonym of '{accepted_name}' by GBIF")
        if match_type == "FUZZY":
            notes.append(f"Fuzzy match: '{name}' was interpreted as '{m.get('canonicalName')}' – check spelling")
        if match_type == "HIGHERRANK":
            notes.append(f"Only matched at rank {m.get('rank')}: '{m.get('canonicalName')}' (species not found)")
        gbif_auth.accepted_name = accepted_name
        gbif_auth.accepted_id = str(accepted_key) if accepted_key else None
        return NameResolution(
            input_name=name,
            resolved=match_type in {"EXACT", "FUZZY"},
            canonical_name=m.get("canonicalName"),
            scientific_name=m.get("scientificName"),
            accepted_name=accepted_name,
            accepted_canonical_name=accepted_canonical,
            gbif_key=m.get("usageKey"),
            accepted_gbif_key=accepted_key,
            rank=m.get("rank"),
            status=status,
            match_type=match_type,
            match_confidence=m.get("confidence"),
            classification=gbif_classification(classification_src),
            authorities=[gbif_auth],
            notes=notes,
        )

    @staticmethod
    async def _safe(coro: Any) -> Any:
        try:
            return await coro
        except ProviderError:
            return None

    async def _wfo(self, name: str) -> AuthorityName | None:
        if not self.worldflora:
            return None
        try:
            data = await self.worldflora.match(name)
            m = data.get("match") if data else None
            if not m:
                cands = (data or {}).get("candidates") or []
                return AuthorityName(
                    authority="worldflora",
                    input_name=name,
                    status=TaxonomicStatus.UNRESOLVED,
                    note=f"no unambiguous WFO match ({len(cands)} candidates)",
                )
            taxon = await self.worldflora.taxon(m["wfo_id"])
        except ProviderError as exc:
            return AuthorityName(authority="worldflora", input_name=name, note=f"unavailable: {exc.message}")
        role = (taxon or {}).get("role", "")
        preferred = ((taxon or {}).get("currentPreferredUsage") or {}).get("hasName") or {}
        status = {"accepted": TaxonomicStatus.ACCEPTED, "synonym": TaxonomicStatus.SYNONYM}.get(
            role, TaxonomicStatus.UNRESOLVED if role in {"unplaced", "deprecated"} else TaxonomicStatus.UNKNOWN
        )
        return AuthorityName(
            authority="worldflora",
            input_name=name,
            matched_name=m.get("full_name_plain"),
            status=status,
            accepted_name=preferred.get("fullNameStringPlain"),
            accepted_id=preferred.get("id"),
            url=WorldFloraProvider.taxon_url(m.get("wfo_id")),
            note=f"WFO role: {role}" if role else None,
        )

    async def _powo(self, name: str) -> AuthorityName | None:
        if not self.powo:
            return None
        try:
            hit = await self.powo.best_match(name)
        except ProviderError as exc:
            return AuthorityName(authority="powo", input_name=name, note=f"unavailable: {exc.message}")
        if not hit:
            return AuthorityName(authority="powo", input_name=name, status=TaxonomicStatus.UNRESOLVED, note="no exact POWO match")
        accepted = bool(hit.get("accepted"))
        syn_of = hit.get("synonymOf") or {}
        return AuthorityName(
            authority="powo",
            input_name=name,
            matched_name=f"{hit.get('name')} {hit.get('author') or ''}".strip(),
            status=TaxonomicStatus.ACCEPTED if accepted else TaxonomicStatus.SYNONYM,
            accepted_name=hit.get("name") if accepted else syn_of.get("name"),
            accepted_id=hit.get("fqId") if accepted else syn_of.get("fqId"),
            url=POWOProvider.taxon_url(hit.get("fqId")),
        )

    @staticmethod
    def _canonical(name: str | None) -> str | None:
        if not name:
            return None
        parts = [p for p in name.replace("×", "").split() if p and p[0].isalpha()]
        # genus + epithet (+ infraspecific epithet after rank marker)
        out = parts[:2]
        for i, p in enumerate(parts[2:], start=2):
            if p in {"subsp.", "var.", "f.", "subvar."} and i + 1 < len(parts):
                out += [p, parts[i + 1]]
                break
        return " ".join(out).lower()

    def _compare_authorities(self, res: NameResolution) -> None:
        accepted = {a.authority: self._canonical(a.accepted_name) for a in res.authorities if a.accepted_name}
        if len(set(accepted.values())) > 1:
            details = "; ".join(f"{k}: {v}" for k, v in accepted.items())
            res.notes.append(
                f"Taxonomic authorities disagree on the accepted name ({details}). "
                "All treatments are reported; none was discarded."
            )
