# 🌍🌿 World Botanical Intelligence MCP

**An MCP server that turns Claude into a worldwide botanical research assistant – and the keeper of your
personal herbarium.**

Photograph a plant, and Claude identifies it with several independent engines, checks the name against
taxonomic authorities, tests whether the species is plausible where you found it, explains how sure it really
is, tells you its story (history, name origin, uses, edible or toxic?) with sources – and files it in your
herbarium as a beautiful species page with your photos and your questions.

> 🇩🇪 **Deutsche Kurzanleitung:** [docs/ANLEITUNG.md](docs/ANLEITUNG.md) · 📱 **Handy-App:** [docs/APP.md](docs/APP.md)

---

## Features

- **Multi-engine identification** – Plant.id and Pl@ntNet in parallel, plus Claude's own visual assessment and
  results from other apps (e.g. Flora Incognita) as clearly labelled evidence.
- **Honest uncertainty** – provider confidences are shown raw and *never averaged*; a separate, configurable
  evidence ranking (engine support, agreement, geography, taxonomy, image quality) yields a verdict:
  `confident` / `probable` / `possible` / `uncertain`. One engine alone can never be "confident".
- **Taxonomy** – GBIF backbone with cross-checks against World Flora Online and POWO/WCVP; synonyms are grouped,
  disagreements between authorities are reported, not hidden.
- **Geography** – native vs introduced range (WCVP), GBIF occurrence records near your find, local flora and
  "what flowers here in May?" (iNaturalist). Missing records are never treated as absence.
- **Species profiles with provenance** – every field carries its source and URL; missing data is listed.
- **Stories** – history, folklore, etymology, culinary/medicinal uses and toxicity (Wikipedia, CC BY-SA) as raw
  material for fun facts – with a hard rule never to declare a wild plant safe to eat.
- **Interactive determination ("Bestimmungsschlüssel")** – when a result isn't confident, Claude asks
  field-checkable follow-up questions one at a time (creeping or upright? square stem? leaf markings?),
  grounded in sourced differential sheets and a trait catalogue, until one candidate remains.
- **Lookalikes** – species most often confused with yours (iNaturalist community data) + congeners nearby.
- **Phenology** – flowering & fruiting months from annotated observations, locally if coordinates are given.
- **Research** – literature (OpenAlex, Crossref, Biodiversity Heritage Library), herbarium specimens (GBIF),
  Darwin Core field records, Markdown reports.
- **Personal herbarium** – photos, species pages, finds with date/place, Q&A log, statistics, milestones and
  "in bloom now" – plain files that live in git and render on GitHub.
- **Mobile app (PWA)** – open it and you're at a big camera button: photo → multi-engine identification → a
  species page built from the data sources (no AI): verdict, reference photo, flowering/fruiting chart, stories,
  distribution, lookalikes. Not sure? Compare candidates or add a detail photo. Claude is only used when you ask a
  question. Finds go to your herbarium, synced to your (private) GitHub repo. See [docs/APP.md](docs/APP.md).
- **Production basics** – async/concurrent, retries with backoff, per-host timeouts & concurrency, SQLite cache,
  request de-duplication, structured logs, SSRF protection, privacy-preserving image handling, Docker, CI, and
  an offline test suite (no API keys needed).

## Architecture

```mermaid
flowchart LR
    C[Claude Desktop / Claude Code] -- MCP stdio/HTTP --> S[server.py<br/>35 tools · 7 resources · 8 prompts]
    S --> T[tools/*]
    T --> O[core/orchestrator<br/>multi-engine identification]
    T --> SP[services/species<br/>profiles · distribution · phenology · stories]
    T --> H[services/herbarium<br/>photos · pages · stats]
    O --> IMG[services/image_processing<br/>validate · quality · EXIF · strip]
    O --> N[core/normalization<br/>GBIF + WFO + POWO]
    O --> R[core/ranking<br/>evidence verdicts]
    SP --> N
    O & SP & N --> P[providers/*]
    P --> HTTP[core/http<br/>retry · backoff · cache · dedupe]
    HTTP --> EXT[(Plant.id · Pl@ntNet · GBIF · iNaturalist · WFO · POWO<br/>Wikipedia · OpenAlex · Crossref · BHL · OSM)]
    H --> FS[(herbarium/ in git)]
```

```
src/botanical_mcp/
  server.py  app.py  config.py  cli.py  __main__.py
  core/       models · exceptions · http · cache · logging · normalization · ranking · orchestrator
  providers/  base · registry · plantid · plantnet · gbif · inaturalist · powo · worldflora · wikipedia · literature · nominatim
  services/   image_processing · url_safety · geolocation · species · herbarium · report_generation
  tools/      identification · taxonomy · distribution · research · fieldwork · herbarium · system
  resources/  registry          prompts/  botanical
  data/       ranking.yaml
```

## Supported providers

| Provider | Used for | Key | Licence / terms |
|---|---|---|---|
| [Plant.id](https://plant.id) (Kindwise) | image identification, plant health | `PLANT_ID_API_KEY` (paid, trial credits) | Kindwise ToS |
| [Pl@ntNet](https://my.plantnet.org) | image identification by organ, regional floras | `PLANTNET_API_KEY` (free 500/day) | non-commercial free tier |
| [GBIF](https://www.gbif.org) | backbone, synonyms, vernacular names, occurrences, specimens, IUCN category | – | CC0/CC BY/CC BY-NC per dataset |
| [World Flora Online](https://www.worldfloraonline.org) | accepted names, synonyms | – | CC0 / CC BY |
| [POWO / WCVP](https://powo.science.kew.org) (Kew) | accepted names, native/introduced distribution | – | WCVP CC BY 4.0 |
| [iNaturalist](https://www.inaturalist.org) | phenology, local flora, lookalikes, regional statuses | – | observers' licences |
| [Wikipedia](https://www.wikipedia.org) | history, etymology, uses, toxicity text | – | CC BY-SA 4.0 |
| [OpenAlex](https://openalex.org), [Crossref](https://www.crossref.org) | literature | – | CC0 metadata |
| [Biodiversity Heritage Library](https://www.biodiversitylibrary.org) | historical literature | `BHL_API_KEY` (free) | per item |
| [OpenStreetMap Nominatim](https://nominatim.openstreetmap.org) | place names only | – | ODbL, max 1 req/s |

**Investigated but not integrated** (see `botanical://data-sources`):
**Flora Incognita** – no official public API; private app APIs are *not* reverse-engineered. Pass the app's
result to `identify_plant(other_app_suggestions=…)` or `compare_identifications` instead.
**iNaturalist computer vision** – not a public API. **iDigBio** – legacy API retired; specimens come via GBIF.
**TRY** – data only via formal request. **NASA Earth observation** – planned as optional context.

## Installation

Requires Python ≥ 3.12. With [uv](https://docs.astral.sh/uv/) (recommended):

```bash
git clone https://github.com/ChefNoah007/Biotonics.git
cd Biotonics
uv venv && uv pip install -e ".[dev]"
cp .env.example .env        # add the API keys you have
uv run botanical-cli health # check which sources respond
```

Or with pip: `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"`.
Optional iPhone HEIC support: `pip install pillow-heif`.

## API key configuration

The server is useful **without any keys** (taxonomy, distribution, phenology, stories, literature, herbarium,
and ranking of Claude's own / other apps' suggestions). Photo identification by external engines needs at least
one of `PLANTNET_API_KEY` (free) or `PLANT_ID_API_KEY`. Keys are read from the environment or `.env`; they never
appear in tool output or logs. `provider_status` shows what is configured.

## Claude Desktop setup

`claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`):

```json
{
  "mcpServers": {
    "botanical": {
      "command": "uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/world-botanical-intelligence-mcp", "botanical-mcp"],
      "env": { "PLANTNET_API_KEY": "…", "BOTANICAL_LANGUAGE": "de" }
    }
  }
}
```

Photos you attach in the chat are visible to Claude but cannot be forwarded to a tool as files. Save them into
`herbarium/inbox/` and say "new photos in the inbox" – Claude then uses `herbarium_inbox`, `view_photo` and
`identify_plant`.

## Claude Code setup

The repo ships a project-scoped [`.mcp.json`](.mcp.json): open the folder in Claude Code and approve the
`botanical` server. Or register it manually:

```bash
claude mcp add botanical -- uv run --directory /ABSOLUTE/PATH/world-botanical-intelligence-mcp botanical-mcp
```

[`CLAUDE.md`](CLAUDE.md) teaches Claude Code the herbarium workflow. Without MCP, every tool is reachable via
`uv run botanical-cli call <tool> '<json>'`.

## MCP configuration examples

More in [`examples/`](examples/): Claude Desktop config, Docker (stdio) config, streamable-HTTP.

```bash
uv run botanical-mcp                                    # stdio (default)
uv run botanical-mcp --transport streamable-http --port 8000   # HTTP at http://127.0.0.1:8000/mcp
```

## Tool reference

| Area | Tool | Purpose |
|---|---|---|
| Identification | `identify_plant` | 1–5 photos → all engines in parallel → normalised, geo-checked, evidence-ranked verdict |
| | `compare_identifications` | rank suggestions from other sources (Flora Incognita app, field guide…) without images |
| | `view_photo` | show a local photo + EXIF/quality to Claude |
| Taxonomy | `search_species` | scientific/common name search (GBIF + iNaturalist) |
| | `resolve_scientific_name` | accepted name, status, classification, per-authority treatment (GBIF/WFO/POWO) |
| | `find_synonyms` | synonyms listed per authority |
| Distribution & ecology | `get_species_distribution` | native/introduced (WCVP) + occurrence countries (GBIF) |
| | `get_species_occurrences` | GBIF records near coordinates / in a country / specimens only |
| | `get_species_phenology` | flowering & fruiting months, optionally local |
| | `get_species_ecology` | habitat & ecology descriptions with sources |
| | `get_species_conservation_status` | IUCN global + regional statuses |
| Research | `get_species_profile` | everything above in one sourced profile |
| | `get_plant_stories` | history, etymology, uses, toxicity sections → fun-fact material |
| | `compare_species` | side-by-side comparison of 2–5 species |
| | `find_similar_species` | lookalikes and congeners nearby |
| | `get_morphology_reference` | leaf/flower/fruit/bark/habit descriptions = diagnostic features |
| | `search_botanical_literature` | OpenAlex, Crossref, BHL |
| | `export_species_report` | Markdown report into `reports/` |
| Field botany | `search_local_flora` | species recorded (and flowering) around a location |
| | `lookup_place` | geocode / reverse-geocode (OSM) |
| | `generate_field_observation` | Darwin Core record |
| Herbarium | `herbarium_inbox`, `save_to_herbarium`, `herbarium_add_question`, `herbarium_add_note`, `herbarium_update_entry`, `get_herbarium_entry`, `herbarium_overview` | your collection |
| Determination | `start_determination`, `answer_determination_question`, `add_determination_candidate`, `close_determination`, `get_determination`, `field_trait_catalogue` | step-by-step key with follow-up questions |
| System | `provider_status` | configured sources, licences, health |

*Mapping to the original spec:* `identify_plant_multi_engine` and `identify_from_multiple_images` are
`identify_plant` (always multi-engine, 1–5 images); `get_species_taxonomy`/`compare_taxonomic_classifications`
→ `resolve_scientific_name`; `get_species_habitat` → `get_species_ecology`; `identify_similar_species` →
`find_similar_species`; `get_species_references` → `references` in the profile; `identify_by_location` /
`get_flowering_species` → `search_local_flora`; `analyze_plant_morphology`/`describe_leaf`/`describe_flower`/
`describe_fruit`/`extract_diagnostic_features` → `view_photo` (Claude looks) + `get_morphology_reference`
(sourced reference text). The server deliberately does **not** pretend to do its own image analysis.

**Resources:** `botanical://species/{name}`, `botanical://taxonomy/{name}`, `botanical://distribution/{name}`,
`botanical://providers`, `botanical://data-sources`, `herbarium://index`, `herbarium://entry/{slug}`.
**Prompts:** `new_plant_find`, `expert_identification`, `species_comparison`, `regional_flora`,
`species_research`, `field_observation`, `uncertainty_assessment`.

## How the evidence ranking works

1. Each engine's raw score is mapped to a support level using **that engine's own thresholds**
   (`data/ranking.yaml`), e.g. Pl@ntNet 0.6 = strong, Plant.id 0.8 = strong.
2. Taxon score = weighted mean of *engine support* (best), *support-weighted agreement* (top-k across engines)
   and *geography* (GBIF records within 50/250 km) – only components that are available count.
3. Multiplied by *taxonomy* (exact accepted name vs fuzzy/unresolved) and *image quality* modifiers.
4. Verdicts: `confident` requires score ≥ 0.75, ≥ 2 **independent** engines with at least moderate support,
   and a 0.15 margin to the runner-up. Claude's own opinion is labelled `claude_visual` and is not independent.

Override any value with `BOTANICAL_RANKING_CONFIG=path/to/ranking.yaml`.

## Example botanical workflows

- *"Ich hab neue Fotos in der Inbox"* → inbox → view → identify → profile & stories → herbarium page.
- *"Flora Incognita sagt Wiesen-Margerite, du?"* → `compare_identifications` + `find_similar_species`.
- *"Was blüht im Mai rund um den Englischen Garten?"* → `lookup_place` → `search_local_flora(month=5, flowering_only=true)`.
- *"Ist der Jacaranda in Lissabon heimisch?"* → `get_species_distribution("Jacaranda mimosifolia")`.
- *"Wie unterscheide ich Bärlauch von Maiglöckchen?"* → `compare_species` + `get_morphology_reference` (+ safety!).
- *"Dossier zu Protea cynaroides"* → `species_research` prompt → `export_species_report`.

See [examples/workflows.md](examples/workflows.md).

## Docker

```bash
docker build -t world-botanical-intelligence-mcp .
# stdio for Claude Desktop:
docker run -i --rm --env-file .env -v "$PWD/herbarium:/data/herbarium" world-botanical-intelligence-mcp
# HTTP:
docker compose up -d     # http://127.0.0.1:8000/mcp (no auth – keep it local or behind a proxy)
```

## Development & testing

```bash
uv run pytest                                   # ~90 tests, offline, no keys
uv run ruff check src tests && uv run ruff format --check src tests
uv run python scripts/live_smoke_test.py        # optional: hits the real public APIs
```

Tests use realistic fixtures for species from Europe, South America, Australia, Africa and Asia and cover
providers, normalisation, synonyms, multi-provider ranking, geographic plausibility, error handling, SSRF,
image handling, the herbarium and MCP integration. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licensing and data attribution

Code: MIT. Data stays under its providers' terms – cite them when you publish:
GBIF.org (cite download DOIs for research use) · WFO (2026): World Flora Online · POWO (2026), RBG Kew ·
iNaturalist contributors · Wikipedia contributors (CC BY-SA 4.0 – share-alike applies to copied text) ·
OpenAlex · Crossref · Biodiversity Heritage Library · © OpenStreetMap contributors (ODbL) ·
Identification results: Plant.id (Kindwise), Pl@ntNet. Respect each API's rate limits and terms.

## Known limitations

- Photo identification needs at least one engine key; without keys, ranking relies on Claude's and other apps'
  suggestions (and says so).
- POWO's API is the public website API (as used by Kew's `pykew`); it is sometimes blocked for cloud IPs.
  Failures are reported, not papered over.
- Toxicity/edibility has no reliable open structured database; text comes from Wikipedia and is flagged.
- Phenology and local flora reflect where people photograph plants (path bias, seasonal bias).
- Native/introduced status uses WCVP regions; "invasive" is a regional, legal assessment not provided here.
- No authentication for the HTTP transport (use stdio or put it behind a proxy).
