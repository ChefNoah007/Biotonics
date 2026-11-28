"""World Flora Online (https://www.worldfloraonline.org) – name matching REST + GraphQL API.

Both endpoints are public and documented at https://list.worldfloraonline.org.
"""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

MATCH = "https://list.worldfloraonline.org/matching_rest.php"
GQL = "https://list.worldfloraonline.org/gql.php"
DAY = 86400

TAXON_QUERY = """
query ($id: String!) {
  taxonNameById(nameId: $id) {
    id fullNameStringPlain role
    currentPreferredUsage {
      id
      hasName { id fullNameStringPlain }
      hasSynonym { id fullNameStringPlain }
    }
  }
}
"""


class WorldFloraProvider(BaseProvider):
    info = ProviderInfo(
        name="worldflora",
        title="World Flora Online (WFO Plant List)",
        homepage="https://www.worldfloraonline.org",
        capabilities=(Capability.TAXONOMY,),
        license="WFO Plant List data CC0 / CC BY per contributing Taxonomic Expert Networks.",
        terms_url="https://www.worldfloraonline.org/about",
        attribution="WFO (2026): World Flora Online. http://www.worldfloraonline.org",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, MATCH, params={"input_string": "Bellis perennis"}, cache_ttl=None)

    async def match(self, name: str) -> dict[str, Any]:
        return await self.http.get_json(self.name, MATCH, params={"input_string": name}, cache_ttl=7 * DAY)

    async def taxon(self, wfo_id: str) -> dict[str, Any] | None:
        data = await self.http.post_json(
            self.name, GQL, json_body={"query": TAXON_QUERY, "variables": {"id": wfo_id}}, cache_ttl=7 * DAY
        )
        return ((data or {}).get("data") or {}).get("taxonNameById")

    @staticmethod
    def taxon_url(wfo_id: str | None) -> str | None:
        return f"https://list.worldfloraonline.org/{wfo_id}" if wfo_id else None
