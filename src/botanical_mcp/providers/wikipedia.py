"""Wikipedia (MediaWiki Action API) – encyclopaedic background: history, etymology, uses, toxicity.

Text is licensed CC BY-SA 4.0 and must be attributed. Wikipedia is a secondary source: it is used for
stories, cultural history and uses, but never as the authority for taxonomy or distribution.
"""

from __future__ import annotations

import re
from typing import Any

from botanical_mcp.providers.base import BaseProvider, Capability, ProviderInfo

DAY = 86400
HEADING = re.compile(r"^(={2,4})\s*(.+?)\s*\1\s*$", re.MULTILINE)

# Section headings (de/en/fr/es) mapped to profile categories.
SECTION_CATEGORIES: dict[str, tuple[str, ...]] = {
    "etymology": ("etymolog", "name", "namens", "benennung", "trivialname", "étymologie", "etimolog"),
    "history_and_culture": (
        "geschichte",
        "history",
        "kultur",
        "culture",
        "mytholog",
        "folklore",
        "symbol",
        "brauchtum",
        "volksglaube",
        "religion",
        "literatur",
        "in art",
        "kunst",
        "heraldik",
        "tradition",
        "histoire",
    ),
    "uses": (
        "nutzung",
        "verwendung",
        "uses",
        "use",
        "culinary",
        "küche",
        "lebensmittel",
        "heilpflanze",
        "medizin",
        "medicin",
        "volksmedizin",
        "anbau",
        "cultivation",
        "gartenbau",
        "zierpflanze",
        "food",
        "usages",
    ),
    "toxicity": ("gift", "toxi", "inhaltsstoff", "phytochem", "chemi", "allerg", "safety"),
    "morphology": ("beschreibung", "description", "merkmal", "morpholog", "erscheinungsbild", "aussehen"),
    "ecology": ("ökolog", "ecology", "bestäub", "pollinat", "symbio", "schädling", "pests"),
    "habitat": ("vorkommen", "habitat", "standort", "verbreitung", "distribution", "range"),
    "taxonomy": ("systematik", "taxonom", "taxonomy", "classification", "arten", "species"),
}
SKIP_SECTIONS = (
    "einzelnachweise",
    "literatur",
    "weblinks",
    "references",
    "external links",
    "further reading",
    "see also",
    "siehe auch",
    "notes",
    "quellen",
    "bibliography",
)


def categorize(heading: str) -> str:
    h = heading.lower()
    for category, keys in SECTION_CATEGORIES.items():
        if any(k in h for k in keys):
            return category
    return "other"


def split_sections(extract: str) -> list[dict[str, str]]:
    """Split a plaintext extract (exsectionformat=wiki) into sections with categories."""
    sections: list[dict[str, str]] = []
    positions = [(m.start(), m.end(), m.group(2)) for m in HEADING.finditer(extract)]
    intro = extract[: positions[0][0]] if positions else extract
    if intro.strip():
        sections.append({"heading": "Introduction", "category": "summary", "text": intro.strip()})
    for i, (_, end, heading) in enumerate(positions):
        stop = positions[i + 1][0] if i + 1 < len(positions) else len(extract)
        text = extract[end:stop].strip()
        if not text or any(s in heading.lower() for s in SKIP_SECTIONS):
            continue
        sections.append({"heading": heading, "category": categorize(heading), "text": text})
    return sections


class WikipediaProvider(BaseProvider):
    info = ProviderInfo(
        name="wikipedia",
        title="Wikipedia",
        homepage="https://www.wikipedia.org",
        capabilities=(Capability.ENCYCLOPEDIA,),
        license="Text CC BY-SA 4.0 – attribution and share-alike required.",
        terms_url="https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use",
        attribution="Wikipedia contributors",
        notes="Secondary source for history, etymology, uses and cultural facts. Not authoritative for "
        "taxonomy or toxicity – always cross-check safety-relevant statements.",
    )

    @staticmethod
    def api(lang: str) -> str:
        if not re.fullmatch(r"[a-z]{2,3}", lang):
            lang = "en"
        return f"https://{lang}.wikipedia.org/w/api.php"

    async def _health_probe(self) -> None:
        await self.http.get_json(
            self.name, self.api("en"), params={"action": "query", "meta": "siteinfo", "format": "json"}, cache_ttl=None
        )

    async def article(self, title: str, *, lang: str = "en", max_chars: int = 40000) -> dict[str, Any] | None:
        """Fetch an article (following redirects, e.g. scientific name -> German common name)."""
        params = {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
            "prop": "extracts|info|pageprops",
            "explaintext": "1",
            "exsectionformat": "wiki",
            "inprop": "url",
            "titles": title,
        }
        data = await self.http.get_json(self.name, self.api(lang), params=params, cache_ttl=7 * DAY)
        pages = ((data or {}).get("query") or {}).get("pages") or []
        if not pages or pages[0].get("missing") or "extract" not in pages[0]:
            return None
        page = pages[0]
        extract = page.get("extract", "")[:max_chars]
        return {
            "title": page.get("title"),
            "url": page.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{page.get('title', '').replace(' ', '_')}",
            "lang": lang,
            "wikidata_id": (page.get("pageprops") or {}).get("wikibase_item"),
            "last_modified": page.get("touched"),
            "sections": split_sections(extract),
            "license": "CC BY-SA 4.0",
        }

    async def search_title(self, query: str, *, lang: str = "en") -> str | None:
        params = {"action": "query", "format": "json", "list": "search", "srsearch": query, "srlimit": 1}
        data = await self.http.get_json(self.name, self.api(lang), params=params, cache_ttl=7 * DAY)
        hits = ((data or {}).get("query") or {}).get("search") or []
        return hits[0]["title"] if hits else None
