"""MCP server assembly."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from botanical_mcp import __version__
from botanical_mcp.app import BotanicalApp
from botanical_mcp.prompts import botanical as prompts
from botanical_mcp.resources import registry as resources
from botanical_mcp.tools import (
    distribution,
    fieldwork,
    herbarium,
    identification,
    keying,
    research,
    system,
    taxonomy,
)

INSTRUCTIONS = """World Botanical Intelligence: worldwide plant identification, taxonomy, distribution, phenology,
ecology, literature – and the user's personal herbarium (photos + species pages stored as files).

Principles: always give scientific names; distinguish provider confidence from the server's evidence verdict;
never claim certainty the verdict does not support; cite sources; say when data is missing; treat missing
occurrence records as 'unknown', not 'absent'; never declare a wild plant safe to eat.
If an identification is not 'confident', run an interactive determination (start_determination) and ask the user
field-checkable questions one at a time, like a dichotomous key.
New photos usually wait in the herbarium inbox – see the 'new_plant_find' prompt for the full workflow."""


def build_server(app: BotanicalApp | None = None) -> tuple[MCPServer, BotanicalApp]:
    app = app or BotanicalApp()

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[None]:
        app.herbarium.ensure()
        try:
            yield
        finally:
            await app.aclose()

    mcp = MCPServer(
        name="world-botanical-intelligence",
        title="World Botanical Intelligence",
        version=__version__,
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
    )
    for module in (identification, keying, taxonomy, distribution, research, fieldwork, herbarium, system):
        module.register(mcp, app)
    resources.register(mcp, app)
    prompts.register(mcp)
    return mcp, app
