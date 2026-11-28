"""Personal herbarium tools – your collection of found plants with photos, stories and questions."""

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.services.image_processing import thumbnail_jpeg
from botanical_mcp.tools._common import sync_guard

WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
RO = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
Status = Literal["confirmed", "confident", "probable", "possible", "uncertain"]
Species = Annotated[str, Field(description="Entry id (e.g. 'bellis-perennis'), scientific or common name")]


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    h = app.herbarium

    @mcp.tool(annotations=RO)
    def herbarium_inbox() -> dict[str, Any]:
        """List new photos waiting in herbarium/inbox/ with EXIF date, GPS and quality.

        Start here when the user says they have new plant photos. Then: view_photo → identify_plant →
        get_species_profile / get_plant_stories → save_to_herbarium.
        """
        return {
            "inbox": str(h.inbox),
            "photos": h.list_inbox(),
            "hint": "Group photos of the same plant together; pass their file names to identify_plant.",
        }

    @mcp.tool(annotations=WRITE)
    def save_to_herbarium(
        scientific_name: Annotated[str, Field(description="Name as identified (genus-only like 'Bellis sp.' is ok)")],
        photos: Annotated[list[str] | None, Field(description="Inbox file names or paths; moved into the entry")] = None,
        status: Annotated[
            Status, Field(description="Identification certainty; 'confirmed' only if the user/expert confirmed it")
        ] = "uncertain",
        accepted_name: str | None = None,
        common_names: Annotated[dict[str, list[str]] | None, Field(description="{'de': [...], 'en': [...]}")] = None,
        family: str | None = None,
        gbif_key: int | None = None,
        native_range: Annotated[str | None, Field(description="Short human summary of the native range")] = None,
        flowering_months: Annotated[list[int] | None, Field(description="1–12, from get_species_phenology")] = None,
        fun_facts: Annotated[list[str] | None, Field(description="3–6 surprising, SOURCED facts, in the user's language")] = None,
        history: Annotated[str | None, Field(description="Cultural history / folklore (sourced)")] = None,
        etymology: Annotated[str | None, Field(description="Origin of the scientific and common names")] = None,
        uses: Annotated[str | None, Field(description="Culinary, medicinal, craft, garden uses (sourced)")] = None,
        edibility: Annotated[
            str | None, Field(description="Edibility/toxicity WITH safety warning; say clearly when unknown")
        ] = None,
        ecology: Annotated[str | None, Field(description="Pollinators, habitat, interactions")] = None,
        description: Annotated[str | None, Field(description="How to recognise it / key features vs lookalikes")] = None,
        found_on: Annotated[str | None, Field(description="ISO date; default photo EXIF date or today")] = None,
        place: str | None = None,
        country: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        habitat_note: Annotated[str | None, Field(description="Where exactly, e.g. 'Wiesenrand am Bach'")] = None,
        identification: Annotated[
            dict[str, Any] | None, Field(description="{verdict, evidence_score, engines, summary} from identify_plant")
        ] = None,
        note: Annotated[str | None, Field(description="Personal note for this find")] = None,
        sources: Annotated[list[dict[str, str]] | None, Field(description="[{title, url}] used for the texts")] = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Save a find to the personal herbarium: creates or extends the species page (README.md) with photos,
        fun facts, history, uses, edibility, the find's date/place and sources, and updates INDEX.md.

        Calling it again for a species already in the herbarium adds a new sighting and merges new texts.
        Write texts in the user's language, only with facts from cited sources.
        """
        story = {
            "fun_facts": fun_facts or [],
            "history": history,
            "etymology": etymology,
            "uses": uses,
            "edibility": edibility,
            "ecology": ecology,
            "description": description,
        }
        return sync_guard(
            h.save,
            scientific_name=scientific_name,
            photos=photos,
            status=status,
            accepted_name=accepted_name,
            common_names=common_names,
            family=family,
            gbif_key=gbif_key,
            native_range=native_range,
            flowering_months=flowering_months,
            story=story,
            found_on=found_on,
            place=place,
            country=country,
            latitude=latitude,
            longitude=longitude,
            habitat_note=habitat_note,
            identification=identification,
            note=note,
            sources=sources,
            tags=tags,
        )

    @mcp.tool(annotations=WRITE)
    def herbarium_add_question(
        species: Species,
        question: str,
        answer: Annotated[str, Field(description="Your answer, concise, with sources where relevant")],
        sources: Annotated[list[str] | None, Field(description="Source URLs")] = None,
    ) -> dict[str, Any]:
        """Store a question the user asked about a plant in their herbarium, together with your answer."""
        return sync_guard(h.add_question, species, question, answer, sources)

    @mcp.tool(annotations=WRITE)
    def herbarium_add_note(species: Species, text: str) -> dict[str, Any]:
        """Add a personal note to a herbarium entry (observations, garden plans, recipes tried …)."""
        return sync_guard(h.add_note, species, text)

    @mcp.tool(annotations=WRITE)
    def herbarium_update_entry(
        species: Species,
        status: Status | None = None,
        corrected_scientific_name: Annotated[
            str | None, Field(description="Rename the entry after a corrected identification")
        ] = None,
    ) -> dict[str, Any]:
        """Change identification status (e.g. to 'confirmed' after expert review) or correct the species name."""
        out: dict[str, Any] = {}
        target = species
        if corrected_scientific_name:
            target = sync_guard(h.move_entry, species, corrected_scientific_name)
            out["renamed_to"] = target
        if status:
            out.update(sync_guard(h.set_status, target, status))
        return out or {"note": "nothing to change"}

    @mcp.tool(annotations=RO, structured_output=False)
    def get_herbarium_entry(
        species: Species,
        include_photos: Annotated[bool, Field(description="Also return up to 3 photo thumbnails")] = False,
    ) -> list[Any]:
        """Read a species page from the herbarium (all finds, stories, questions, notes) – optionally with photos."""
        entry = sync_guard(h.find, species)
        out: list[Any] = [entry.model_dump_json(indent=1, exclude_none=True)]
        if include_photos:
            for p in h.photo_paths(entry)[:3]:
                out.append(Image(data=thumbnail_jpeg(p.read_bytes(), 768), format="jpeg"))
        return out

    @mcp.tool(annotations=RO)
    def herbarium_overview(
        month: Annotated[int | None, Field(description="Month for 'in bloom now' (default current)")] = None,
    ) -> dict[str, Any]:
        """Collection statistics: species, families, finds, milestones, species in bloom this month, recent finds."""
        stats = h.stats(month)
        stats["entries"] = [
            {
                "slug": e.slug,
                "name": e.accepted_name or e.scientific_name,
                "common": (e.common_names.get(h.lang) or [None])[0],
                "family": e.family,
                "finds": len(e.sightings),
                "status": e.status,
            }
            for e in h.all()
        ]
        return stats
