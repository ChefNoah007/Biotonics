"""Scientific literature: OpenAlex, Crossref and (optionally) Biodiversity Heritage Library."""

from __future__ import annotations

from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

DAY = 86400


def _openalex_abstract(inverted: dict[str, list[int]] | None, limit: int = 600) -> str | None:
    if not inverted:
        return None
    positions: dict[int, str] = {}
    for word, idxs in inverted.items():
        for i in idxs:
            positions[i] = word
    text = " ".join(positions[i] for i in sorted(positions))
    return text[:limit] + ("…" if len(text) > limit else "")


class OpenAlexProvider(BaseProvider):
    info = ProviderInfo(
        name="openalex",
        title="OpenAlex",
        homepage="https://openalex.org",
        capabilities=(Capability.LITERATURE,),
        license="Metadata CC0.",
        terms_url="https://openalex.org/about",
        attribution="OpenAlex (Priem et al. 2022)",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(
            self.name, "https://api.openalex.org/works", params={"search": "botany", "per-page": 1}, cache_ttl=None
        )

    async def search(self, query: str, *, limit: int = 10, from_year: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"search": query, "per-page": limit, "sort": "relevance_score:desc"}
        if from_year:
            params["filter"] = f"from_publication_date:{from_year}-01-01"
        if self.settings.contact_email:
            params["mailto"] = self.settings.contact_email
        data = await self.http.get_json(self.name, "https://api.openalex.org/works", params=params, cache_ttl=DAY)
        out = []
        for w in (data or {}).get("results") or []:
            out.append(
                {
                    "title": w.get("display_name"),
                    "year": w.get("publication_year"),
                    "doi": w.get("doi"),
                    "url": w.get("doi") or w.get("id"),
                    "authors": [a.get("author", {}).get("display_name") for a in (w.get("authorships") or [])[:6]],
                    "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                    "cited_by": w.get("cited_by_count"),
                    "open_access": (w.get("open_access") or {}).get("is_oa"),
                    "abstract": _openalex_abstract(w.get("abstract_inverted_index")),
                    "source": "openalex",
                }
            )
        return out


class CrossrefProvider(BaseProvider):
    info = ProviderInfo(
        name="crossref",
        title="Crossref",
        homepage="https://www.crossref.org",
        capabilities=(Capability.LITERATURE,),
        license="Metadata is free to use (facts are not copyrightable); abstracts may carry publisher rights.",
        terms_url="https://www.crossref.org/documentation/retrieve-metadata/rest-api/",
        attribution="Crossref",
    )

    async def _health_probe(self) -> None:
        await self.http.get_json(self.name, "https://api.crossref.org/works", params={"rows": 1}, cache_ttl=None)

    async def search(self, query: str, *, limit: int = 10, from_year: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "query.bibliographic": query,
            "rows": limit,
            "select": "DOI,title,author,issued,container-title,is-referenced-by-count,URL",
        }
        if from_year:
            params["filter"] = f"from-pub-date:{from_year}"
        if self.settings.contact_email:
            params["mailto"] = self.settings.contact_email
        data = await self.http.get_json(self.name, "https://api.crossref.org/works", params=params, cache_ttl=DAY)
        out = []
        for w in ((data or {}).get("message") or {}).get("items") or []:
            year = (((w.get("issued") or {}).get("date-parts") or [[None]])[0] or [None])[0]
            out.append(
                {
                    "title": (w.get("title") or [None])[0],
                    "year": year,
                    "doi": f"https://doi.org/{w['DOI']}" if w.get("DOI") else None,
                    "url": w.get("URL"),
                    "authors": [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in (w.get("author") or [])[:6]],
                    "venue": (w.get("container-title") or [None])[0],
                    "cited_by": w.get("is-referenced-by-count"),
                    "source": "crossref",
                }
            )
        return out


class BHLProvider(BaseProvider):
    info = ProviderInfo(
        name="bhl",
        title="Biodiversity Heritage Library",
        homepage="https://www.biodiversitylibrary.org",
        capabilities=(Capability.LITERATURE,),
        license="Most content public domain or CC BY-NC-SA; check each item.",
        terms_url="https://about.biodiversitylibrary.org/help/copyright-and-reuse/",
        requires_key=True,
        key_env="BHL_API_KEY",
        attribution="Biodiversity Heritage Library",
        notes="Free API key: https://www.biodiversitylibrary.org/getapikey. Great for historical protologues.",
    )

    def api_key(self) -> str | None:
        return self.settings.bhl_api_key.get()

    async def _health_probe(self) -> None:
        await self.search("Bellis perennis", limit=1)

    async def search(self, query: str, *, limit: int = 10, from_year: int | None = None) -> list[dict[str, Any]]:
        params = {
            "op": "PublicationSearch",
            "searchterm": query,
            "searchtype": "F",
            "page": 1,
            "apikey": self.api_key() or "",
            "format": "json",
        }
        data = await self.http.get_json(self.name, "https://www.biodiversitylibrary.org/api3", params=params, cache_ttl=DAY)
        out = []
        for item in ((data or {}).get("Result") or [])[:limit]:
            out.append(
                {
                    "title": item.get("Title"),
                    "year": item.get("PublicationDate") or item.get("Date"),
                    "url": item.get("ItemUrl") or item.get("TitleUrl") or item.get("PartUrl"),
                    "authors": [a.get("Name") for a in (item.get("Authors") or [])[:6]],
                    "venue": item.get("ContainerTitle"),
                    "source": "bhl",
                }
            )
        return out
