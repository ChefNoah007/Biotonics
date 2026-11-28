"""Distribution, occurrence, phenology, ecology and conservation tools."""

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.tools._common import guard

RO = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
Name = Annotated[str, Field(description="Scientific plant name")]


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=RO)
    async def get_species_distribution(name: Name) -> dict[str, Any]:
        """Native and introduced range (POWO/WCVP, TDWG regions) plus countries with GBIF occurrence records.

        Native/introduced status comes from WCVP; occurrence countries include cultivated/introduced plants and
        reflect sampling effort. Missing records never prove absence.
        """
        return await guard(app.species.distribution(name))

    @mcp.tool(annotations=RO)
    async def get_species_occurrences(
        name: Name,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: Annotated[float, Field(description="Search radius around the coordinates")] = 25,
        country: Annotated[str | None, Field(description="ISO 3166-1 alpha-2 code, e.g. 'DE'")] = None,
        year_from: int | None = None,
        specimens_only: Annotated[bool, Field(description="Only herbarium/museum specimens")] = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        """GBIF occurrence records (observations and herbarium specimens), optionally near coordinates or in a country."""
        return await guard(
            app.species.occurrences(
                name,
                latitude=latitude,
                longitude=longitude,
                radius_km=radius_km,
                country=country,
                year_from=year_from,
                specimens_only=specimens_only,
                limit=limit,
            )
        )

    @mcp.tool(annotations=RO)
    async def get_species_phenology(
        name: Name,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: float = 500,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Flowering and fruiting months from phenology-annotated iNaturalist observations.

        Pass coordinates for a local calendar – worldwide data mixes hemispheres.
        """
        return await guard(
            app.species.phenology(name, latitude=latitude, longitude=longitude, radius_km=radius_km, language=language)
        )

    @mcp.tool(annotations=RO)
    async def get_species_ecology(name: Name, language: str | None = None) -> dict[str, Any]:
        """Habitat and ecological information (GBIF checklist descriptions, species profiles, Wikipedia sections)."""
        return await guard(app.species.ecology(name, language=language))

    @mcp.tool(annotations=RO)
    async def get_species_conservation_status(name: Name) -> dict[str, Any]:
        """Global IUCN Red List category (via GBIF) and regional/national statuses (via iNaturalist)."""
        return await guard(app.species.conservation(name))
