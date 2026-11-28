"""Botanical research tools: profiles, stories, comparisons, lookalikes, literature."""

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.services.report_generation import profile_to_markdown, write_report
from botanical_mcp.tools._common import dump, guard

RO = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
Name = Annotated[str, Field(description="Scientific plant name")]
Category = Literal[
    "history_and_culture", "etymology", "uses", "toxicity", "morphology", "ecology", "habitat", "taxonomy", "other"
]


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=RO)
    async def get_species_profile(
        name: Name,
        language: Annotated[str | None, Field(description="Language for names and encyclopedia text, e.g. 'de'")] = None,
        include_encyclopedia: bool = True,
        latitude: Annotated[float | None, Field(description="Optional – gives a local flowering calendar")] = None,
        longitude: float | None = None,
    ) -> dict[str, Any]:
        """Complete species profile with source attribution on every field.

        Combines taxonomy (GBIF/WFO/POWO), common names, synonyms, native/introduced range, habitat, morphology,
        flowering/fruiting months, ecology, conservation, toxicity, uses, history and etymology. Fields list
        their source and URL; `missing_data` says what no source provided – say so instead of guessing.
        """
        return dump(
            await guard(
                app.species.profile(
                    name, language=language, include_encyclopedia=include_encyclopedia, latitude=latitude, longitude=longitude
                )
            )
        )

    @mcp.tool(annotations=RO)
    async def get_plant_stories(
        name: Name,
        language: Annotated[str | None, Field(description="Preferred language, English is added as fallback")] = None,
        categories: Annotated[list[Category] | None, Field(description="Filter sections")] = None,
    ) -> dict[str, Any]:
        """Source material for fun facts, cultural history, name origin, culinary/medicinal uses and toxicity.

        Returns categorised encyclopedia sections (Wikipedia, CC BY-SA) plus common names. Build fun facts ONLY
        from statements in these sections and cite the article. For edibility/toxicity always add a safety
        warning and never declare a wild plant safe to eat.
        """
        return await guard(app.species.knowledge(name, language=language, categories=list(categories or []) or None))

    @mcp.tool(annotations=RO)
    async def compare_species(
        names: Annotated[list[str], Field(description="2–5 scientific names")],
        language: str | None = None,
    ) -> dict[str, Any]:
        """Side-by-side comparison of 2–5 species (family, range, flowering, morphology excerpts, conservation)."""
        return await guard(app.species.compare(names, language=language))

    @mcp.tool(annotations=RO)
    async def find_similar_species(
        name: Name,
        latitude: float | None = None,
        longitude: float | None = None,
        limit: int = 10,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Lookalikes: species most often confused with this one (iNaturalist community data) plus congeners,
        ranked by nearby records when coordinates are given. Use to explain how to rule out alternatives."""
        return await guard(
            app.species.similar_species(
                name, latitude=latitude, longitude=longitude, limit=max(1, min(limit, 30)), language=language
            )
        )

    @mcp.tool(annotations=RO)
    async def get_morphology_reference(
        name: Name,
        organ: Annotated[
            Literal["leaf", "flower", "fruit", "bark", "habit"] | None, Field(description="Restrict to one organ")
        ] = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Reference descriptions of morphology / diagnostic features (leaf, flower, fruit, bark, habit) from cited
        sources. This server does not analyse images itself – compare these texts with what you see in the photo
        (use view_photo) to describe leaves/flowers/fruits and extract diagnostic features."""
        return await guard(app.species.morphology_reference(name, organ=organ, language=language))

    @mcp.tool(annotations=RO)
    async def search_botanical_literature(
        query: Annotated[str, Field(description="Topic or scientific name, e.g. 'Bellis perennis pollination'")],
        limit: int = 10,
        sources: Annotated[
            list[Literal["openalex", "crossref", "bhl"]] | None,
            Field(description="Default: all configured (BHL needs BHL_API_KEY)"),
        ] = None,
        from_year: int | None = None,
    ) -> dict[str, Any]:
        """Scientific and historical literature from OpenAlex, Crossref and the Biodiversity Heritage Library."""
        return await guard(
            app.species.literature(query, limit=max(1, min(limit, 50)), sources=list(sources or []) or None, from_year=from_year)
        )

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True, destructiveHint=False))
    async def export_species_report(name: Name, language: str | None = None) -> dict[str, Any]:
        """Write a Markdown species report with all sources to the reports/ folder and return its path."""
        profile = await guard(app.species.profile(name, language=language))
        md = profile_to_markdown(profile)
        path = write_report(app.settings.reports_dir, profile.accepted_name or name, md)
        return {"path": app.project_relative(path), "characters": len(md), "preview": md[:1500]}
