"""Server/provider status tools."""

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def provider_status(
        check_health: Annotated[bool, Field(description="Actively ping each configured provider")] = False,
    ) -> dict[str, Any]:
        """Which data sources and identification engines are configured, their licences, and (optionally) health.

        Call this when results look thin or a provider error appears, and to tell the user which API keys would
        unlock more engines.
        """
        out = app.describe()
        if check_health:
            out["health"] = await app.providers.health()
        return out
