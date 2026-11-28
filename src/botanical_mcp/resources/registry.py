"""MCP resources."""

import json
from urllib.parse import unquote

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError

from botanical_mcp.app import BotanicalApp
from botanical_mcp.core.exceptions import BotanicalError
from botanical_mcp.providers.registry import NOT_INTEGRATED

DATA_SOURCES = """# Data sources and how they are used

| Source | Role | Authority level | Access |
|---|---|---|---|
| Plant.id (Kindwise) | Image identification, plant health | Model output (commercial) | API key |
| Pl@ntNet | Image identification by organ, regional floras | Model output | API key (free tier) |
| GBIF | Taxonomic backbone, synonyms, vernacular names, occurrences, specimens, IUCN | Aggregator | Public |
| World Flora Online | Accepted names, synonyms | Taxonomic authority | Public |
| POWO / WCVP (Kew) | Accepted names, native/introduced distribution | Taxonomic authority | Public website API |
| iNaturalist | Phenology, local flora, lookalikes, regional statuses | Community-verified observations | Public |
| Wikipedia | History, etymology, uses, toxicity text | Secondary source (CC BY-SA) | Public |
| OpenAlex / Crossref | Scientific literature metadata | Bibliographic | Public |
| Biodiversity Heritage Library | Historical literature | Bibliographic | API key (free) |
| OpenStreetMap Nominatim | Place names | Geographic context only | Public (1 req/s) |

Rules: taxonomy follows GBIF keys, with WFO/POWO disagreements shown; distribution status follows WCVP;
occurrence data never proves absence; Wikipedia never overrides taxonomic authorities; identification engines'
confidences are not comparable and are never averaged.
"""


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.resource(
        "botanical://providers",
        mime_type="application/json",
        description="Configured providers, capabilities, licences and sources not integrated",
    )
    def providers() -> str:
        return json.dumps(app.describe(), indent=2)

    @mcp.resource("botanical://data-sources", mime_type="text/markdown", description="Which source is authoritative for what")
    def data_sources() -> str:
        extra = "\n## Investigated but not integrated\n\n" + "\n".join(
            f"- **{n['name']}** – {n['reason']}" for n in NOT_INTEGRATED
        )
        return DATA_SOURCES + extra

    @mcp.resource(
        "botanical://species/{scientific_name}", mime_type="application/json", description="Full sourced species profile"
    )
    async def species(scientific_name: str) -> str:
        try:
            p = await app.species.profile(unquote(scientific_name))
        except BotanicalError as exc:
            raise ResourceError(str(exc)) from exc
        return p.model_dump_json(indent=1, exclude_none=True)

    @mcp.resource(
        "botanical://taxonomy/{scientific_name}",
        mime_type="application/json",
        description="Name resolution across GBIF, WFO and POWO",
    )
    async def taxonomy(scientific_name: str) -> str:
        try:
            return json.dumps(await app.species.taxonomy(unquote(scientific_name)), indent=1, default=str)
        except BotanicalError as exc:
            raise ResourceError(str(exc)) from exc

    @mcp.resource(
        "botanical://distribution/{scientific_name}",
        mime_type="application/json",
        description="Native/introduced range and occurrence countries",
    )
    async def distribution(scientific_name: str) -> str:
        try:
            return json.dumps(await app.species.distribution(unquote(scientific_name)), indent=1, default=str)
        except BotanicalError as exc:
            raise ResourceError(str(exc)) from exc

    @mcp.resource("herbarium://index", mime_type="text/markdown", description="Your herbarium overview (INDEX.md)")
    def herbarium_index() -> str:
        return app.herbarium.write_index().read_text(encoding="utf-8")

    @mcp.resource("herbarium://entry/{slug}", mime_type="text/markdown", description="A species page of your herbarium")
    def herbarium_entry(slug: str) -> str:
        try:
            return app.herbarium.render_entry(app.herbarium.find(unquote(slug)))
        except BotanicalError as exc:
            raise ResourceError(str(exc)) from exc
