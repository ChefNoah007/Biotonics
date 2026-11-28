"""Field botany tools."""

from datetime import date
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.services.geolocation import validate_coordinates
from botanical_mcp.services.report_generation import field_observation
from botanical_mcp.tools._common import guard

RO = ToolAnnotations(readOnlyHint=True, openWorldHint=True)


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=RO)
    async def search_local_flora(
        latitude: float,
        longitude: float,
        radius_km: Annotated[float, Field(description="1–50 km")] = 10,
        month: Annotated[int | None, Field(description="1–12, only observations from that month")] = None,
        flowering_only: Annotated[bool, Field(description="Only observations annotated as flowering")] = False,
        limit: int = 50,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Plants recorded around a location (research-grade iNaturalist), optionally only those flowering in a month.

        Use for 'what grows/flowers here?', for narrowing an identification by location, and for planning
        excursions. A biased sample of what people photograph – not a complete flora.
        """
        return await guard(
            app.species.local_flora(
                latitude,
                longitude,
                radius_km=max(0.5, min(radius_km, 50)),
                month=month,
                flowering_only=flowering_only,
                limit=limit,
                language=language,
            )
        )

    @mcp.tool(annotations=RO)
    async def lookup_place(
        query: Annotated[str | None, Field(description="Place name to geocode, e.g. 'Englischer Garten München'")] = None,
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> dict[str, Any]:
        """Geocode a place name or reverse-geocode coordinates via OpenStreetMap (context only, not distribution data)."""
        lang = app.settings.language
        if query:
            hit = await guard(app.providers.nominatim.search(query, lang=lang))
            return {"result": hit, "attribution": "© OpenStreetMap contributors"}
        coords = validate_coordinates(latitude, longitude)
        if not coords:
            return {"error": "give either query or latitude+longitude"}
        hit = await guard(app.providers.nominatim.reverse(coords[0], coords[1], lang=lang))
        return {"result": hit, "attribution": "© OpenStreetMap contributors"}

    @mcp.tool(annotations=RO)
    async def generate_field_observation(
        scientific_name: str,
        observed_on: Annotated[str | None, Field(description="ISO date; default today")] = None,
        latitude: float | None = None,
        longitude: float | None = None,
        coordinate_uncertainty_m: float | None = None,
        locality: str | None = None,
        country_code: str | None = None,
        habitat: str | None = None,
        recorded_by: str | None = None,
        phenology: Annotated[str | None, Field(description="e.g. 'flowering', 'fruiting', 'vegetative'")] = None,
        establishment: Annotated[str | None, Field(description="'wild', 'cultivated', 'introduced' …")] = None,
        notes: str | None = None,
        identification: Annotated[
            dict[str, Any] | None, Field(description="Optional {verdict, summary} from identify_plant")
        ] = None,
    ) -> dict[str, Any]:
        """Create a standardised Darwin Core field observation record (ready for iNaturalist/GBIF-style upload)."""
        validate_coordinates(latitude, longitude)
        res = await app.normalizer.resolve(scientific_name)
        return field_observation(
            scientific_name=res.scientific_name or scientific_name,
            observed_on=observed_on or date.today().isoformat(),
            latitude=latitude,
            longitude=longitude,
            coordinate_uncertainty_m=coordinate_uncertainty_m,
            recorded_by=recorded_by,
            locality=locality,
            country_code=country_code,
            habitat=habitat,
            notes=notes,
            identification=identification,
            gbif_key=res.accepted_gbif_key,
            accepted_name=res.accepted_name,
            family=res.classification.family if res.classification else None,
            phenology=phenology,
            establishment=establishment,
        )
