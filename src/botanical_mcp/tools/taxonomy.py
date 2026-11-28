"""Taxonomy tools."""

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.tools._common import guard

RO = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
Name = Annotated[str, Field(description="Scientific plant name, e.g. 'Quercus robur' (authors optional)")]


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=RO)
    async def search_species(
        query: Annotated[str, Field(description="Scientific, partial or common name in any language")],
        limit: int = 10,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Find plant taxa by scientific or common name (GBIF backbone + iNaturalist autocomplete).

        Use this first when the user gives a common name ('Gänseblümchen', 'jacaranda') to obtain the scientific name.
        """
        return await guard(app.species.search(query, limit=max(1, min(limit, 50)), language=language))

    @mcp.tool(annotations=RO)
    async def resolve_scientific_name(name: Name) -> dict[str, Any]:
        """Resolve a name across taxonomic authorities: GBIF backbone, World Flora Online and POWO/WCVP.

        Returns accepted name, status (accepted/synonym/doubtful), full classification (kingdom → species),
        match type (exact/fuzzy) and how each authority treats the name. Disagreements are listed, not hidden.
        Covers taxonomy lookup and comparison of taxonomic classifications.
        """
        return await guard(app.species.taxonomy(name))

    @mcp.tool(annotations=RO)
    async def find_synonyms(name: Name) -> dict[str, Any]:
        """List synonyms of a plant name separately per authority (GBIF, World Flora Online, POWO)."""
        return await guard(app.species.synonyms(name))
