"""Interactive determination ("Bestimmungsschlüssel"): narrow down candidates by asking the user
field-checkable questions, like a classical dichotomous key.

The server supplies (a) the remaining candidates with sourced morphology/phenology/local-record
evidence and (b) a catalogue of field-checkable traits. Claude phrases the question that best
splits the remaining candidates and records the answer together with which candidates it
rules out and why. Sessions are stored as JSON so a determination can continue later (e.g.
after walking back to the plant).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from botanical_mcp.core.exceptions import HerbariumError, ProviderError, ValidationError
from botanical_mcp.services.species import SpeciesService

TRAITS_FILE = Path(__file__).resolve().parent.parent / "data" / "field_traits.yaml"
MAX_CANDIDATES = 8


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def load_traits(language: str = "de") -> dict[str, Any]:
    data = yaml.safe_load(TRAITS_FILE.read_text(encoding="utf-8"))
    lang = "de" if language.startswith("de") else "en"
    out: dict[str, Any] = {}
    for gid, group in data["groups"].items():
        out[gid] = {
            "label": group["label"][lang],
            "traits": {
                tid: {"question": t[lang], **({"safety": True} if t.get("safety") else {})} for tid, t in group["traits"].items()
            },
        }
    return out


class KeyCandidate(BaseModel):
    name: str
    accepted_name: str | None = None
    status: str = "active"  # active | eliminated | favoured
    reason: str | None = None
    evidence_score: float | None = None


class KeyStep(BaseModel):
    asked_at: str
    question: str
    trait: str | None = None
    answer: str
    eliminated: list[str] = Field(default_factory=list)
    favoured: list[str] = Field(default_factory=list)
    reasoning: str | None = None


class KeySession(BaseModel):
    id: str
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)
    status: str = "open"  # open | resolved | abandoned
    language: str = "de"
    photos: list[str] = Field(default_factory=list)
    latitude: float | None = None
    longitude: float | None = None
    observations: dict[str, str] = Field(default_factory=dict)
    candidates: list[KeyCandidate]
    steps: list[KeyStep] = Field(default_factory=list)
    result: str | None = None
    result_note: str | None = None

    def active(self) -> list[KeyCandidate]:
        return [c for c in self.candidates if c.status != "eliminated"]


class KeyingService:
    def __init__(self, species: SpeciesService, directory: Path) -> None:
        self.species = species
        self.dir = directory

    # ---------------------------------------------------------------- storage
    def _path(self, session_id: str) -> Path:
        if not session_id.isalnum() or len(session_id) > 32:
            raise ValidationError("invalid session id")
        return self.dir / f"{session_id}.json"

    def save(self, s: KeySession) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        s.updated_at = now()
        self._path(s.id).write_text(s.model_dump_json(indent=2), encoding="utf-8")

    def load(self, session_id: str) -> KeySession:
        p = self._path(session_id)
        if not p.is_file():
            raise HerbariumError(f"no determination session '{session_id}'")
        return KeySession.model_validate_json(p.read_text(encoding="utf-8"))

    def list_open(self) -> list[dict[str, Any]]:
        if not self.dir.is_dir():
            return []
        out = []
        for p in sorted(self.dir.glob("*.json"), reverse=True):
            s = KeySession.model_validate_json(p.read_text(encoding="utf-8"))
            if s.status == "open":
                out.append(
                    {"id": s.id, "created_at": s.created_at, "remaining": [c.name for c in s.active()], "steps": len(s.steps)}
                )
        return out

    # ---------------------------------------------------------------- evidence
    async def _candidate_sheet(self, s: KeySession, name: str) -> dict[str, Any]:
        """Sourced differential information for one candidate (errors are reported, not hidden)."""
        errors: list[str] = []

        async def safe(label: str, coro: Any) -> Any:
            try:
                return await coro
            except (ProviderError, ValidationError) as exc:
                errors.append(f"{label}: {exc}")
                return None

        morph, phen = await asyncio.gather(
            safe("morphology", self.species.morphology_reference(name, language=s.language)),
            safe("phenology", self.species.phenology(name, latitude=s.latitude, longitude=s.longitude, language=s.language)),
        )
        local = None
        if s.latitude is not None and s.longitude is not None:
            occ = await safe(
                "occurrences", self.species.occurrences(name, latitude=s.latitude, longitude=s.longitude, radius_km=50, limit=0)
            )
            local = (occ or {}).get("total_records")
        return {
            "name": name,
            "descriptions": [
                {"text": d["text"][:1500], "source": d.get("source"), "url": d.get("url")}
                for d in (morph or {}).get("descriptions", [])[:4]
            ],
            "flowering_months": ((phen or {}).get("flowering") or {}).get("month_names"),
            "gbif_records_within_50km": local,
            "errors": errors,
        }

    async def _brief(self, s: KeySession, with_sheets: bool = True) -> dict[str, Any]:
        active = s.active()
        sheets = []
        if with_sheets and len(active) > 1:
            sheets = list(await asyncio.gather(*(self._candidate_sheet(s, c.name) for c in active)))
        asked = {st.trait for st in s.steps if st.trait}
        done = len(active) <= 1
        return {
            "session_id": s.id,
            "status": s.status,
            "remaining_candidates": [c.model_dump(exclude_none=True) for c in active],
            "eliminated": [c.model_dump(exclude_none=True) for c in s.candidates if c.status == "eliminated"],
            "observations_so_far": s.observations,
            "steps_so_far": [st.model_dump(exclude_none=True) for st in s.steps],
            "differential_sheets": sheets,
            "field_trait_catalogue": load_traits(s.language) if not done else None,
            "traits_already_asked": sorted(asked),
            "next_step": (
                "Only one candidate left – confirm with the user, then close_determination and save_to_herbarium."
                if done
                else "Pick ONE trait whose answer splits the remaining candidates best and that the user can check on "
                "the spot (prefer looking over touching; never ask to taste; mark safety notes). Base the expected "
                "answer per candidate on the differential sheets or well-established botany, and say so. Ask the "
                "question in the user's language with the expected outcome per candidate, e.g. 'Kriechen die "
                "Triebe und wurzeln an den Knoten? → ja: Trifolium repens; nein: T. pratense'. After the answer "
                "call answer_determination_question."
            ),
        }

    # ---------------------------------------------------------------- operations
    async def start(
        self,
        candidates: list[dict[str, Any]] | list[str],
        *,
        photos: list[str] | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        observations: dict[str, str] | None = None,
        language: str = "de",
        add_lookalikes: bool = True,
    ) -> dict[str, Any]:
        cands: list[KeyCandidate] = []
        for c in candidates:
            if isinstance(c, str):
                cands.append(KeyCandidate(name=c))
            else:
                cands.append(
                    KeyCandidate(
                        name=str(c.get("scientific_name") or c.get("name")),
                        accepted_name=c.get("accepted_name"),
                        evidence_score=c.get("evidence_score"),
                    )
                )
        cands = [c for c in cands if c.name and c.name != "None"]
        if not cands:
            raise ValidationError("give at least one candidate species")
        if add_lookalikes and len(cands) < 3:
            try:
                sim = await self.species.similar_species(
                    cands[0].name, latitude=latitude, longitude=longitude, limit=4, language=language
                )
                for item in sim.get("commonly_confused_with", [])[:4]:
                    if item.get("scientific_name") and all(item["scientific_name"] != c.name for c in cands):
                        cands.append(
                            KeyCandidate(
                                name=item["scientific_name"], reason="added: often confused with the top candidate (iNaturalist)"
                            )
                        )
            except (ProviderError, ValidationError):
                pass
        s = KeySession(
            id=uuid.uuid4().hex[:10],
            language=language,
            photos=photos or [],
            latitude=latitude,
            longitude=longitude,
            observations=observations or {},
            candidates=cands[:MAX_CANDIDATES],
        )
        self.save(s)
        return await self._brief(s)

    async def answer(
        self,
        session_id: str,
        *,
        question: str,
        answer: str,
        trait: str | None = None,
        eliminated: list[str] | None = None,
        favoured: list[str] | None = None,
        reasoning: str | None = None,
    ) -> dict[str, Any]:
        s = self.load(session_id)
        if s.status != "open":
            raise ValidationError("session is already closed")
        names = {c.name for c in s.candidates}
        unknown = [n for n in (eliminated or []) + (favoured or []) if n not in names]
        if unknown:
            raise ValidationError(f"unknown candidates {unknown}; use the names in remaining_candidates")
        for c in s.candidates:
            if c.name in (eliminated or []):
                c.status, c.reason = "eliminated", f"{question} → {answer}" + (f" ({reasoning})" if reasoning else "")
            elif c.name in (favoured or []) and c.status != "eliminated":
                c.status = "favoured"
        if not s.active():
            raise ValidationError("this would eliminate every candidate – re-check the answer or add a candidate")
        s.steps.append(
            KeyStep(
                asked_at=now(),
                question=question,
                trait=trait,
                answer=answer,
                eliminated=eliminated or [],
                favoured=favoured or [],
                reasoning=reasoning,
            )
        )
        if trait:
            s.observations[trait] = answer
        self.save(s)
        return await self._brief(s, with_sheets=len(s.steps) % 3 == 0)  # refresh sheets occasionally

    def add_candidate(self, session_id: str, name: str, reason: str) -> dict[str, Any]:
        s = self.load(session_id)
        if all(c.name != name for c in s.candidates):
            s.candidates.append(KeyCandidate(name=name, reason=reason))
            self.save(s)
        return {"session_id": s.id, "remaining": [c.name for c in s.active()]}

    def close(self, session_id: str, *, result: str | None, note: str | None = None) -> dict[str, Any]:
        s = self.load(session_id)
        s.status = "resolved" if result else "abandoned"
        s.result, s.result_note = result, note
        self.save(s)
        return {
            "session_id": s.id,
            "status": s.status,
            "result": result,
            "summary": f"Determined via {len(s.steps)} key question(s): "
            + "; ".join(f"{st.question} → {st.answer}" for st in s.steps),
            "hint": "Pass this summary as identification.note/summary to save_to_herbarium.",
        }
