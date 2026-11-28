# CLAUDE.md – working in this repository

This repo is two things:
1. **World Botanical Intelligence MCP** – the Python MCP server in `src/botanical_mcp/` (open source).
2. **The owner's personal herbarium** in `herbarium/` – plant photos, species pages, fun facts and questions.

## When the user talks about plants (German is their default language)

The MCP tools are available either as MCP tools (server `botanical` from `.mcp.json`) or via the CLI:

```bash
uv run botanical-cli tools
uv run botanical-cli call <tool_name> '<json arguments>'
```

### New find workflow ("Ich hab eine neue Pflanze", photos in `herbarium/inbox/`)
1. `git pull` (photos are often uploaded via GitHub mobile/web into `herbarium/inbox/`).
2. `herbarium_inbox` → list photos with EXIF date/GPS. Look at each photo yourself (Read tool or `view_photo`).
3. Form your own visual hypothesis, then `identify_plant` with `image_paths`, `organs`, your
   `claude_visual_assessment`, and – if the user mentions it – the Flora Incognita result as
   `other_app_suggestions={"flora_incognita_app": [...]}`.
4. Be honest about the verdict. If not `confident`, run an **interactive determination** like a
   Bestimmungsbuch: `start_determination` → ask ONE field-checkable question at a time (growth form, stem,
   leaves, flowers …) with what each answer means → `answer_determination_question` → … → `close_determination`.
5. `get_species_profile` (language "de", coordinates of the find), `get_species_phenology`, `get_plant_stories`.
6. Write in German: 3–6 surprising **fun facts**, **history/culture & name origin**, **uses** (what people make
   from it), **edible/toxic** with a safety warning. Only facts from tool results; cite sources.
7. `save_to_herbarium` (photos, texts, flowering_months, sources, identification summary, place).
8. Commit with a message like `🌿 Neuer Fund: Gänseblümchen (Bellis perennis)` and push.

### Questions about a plant
Answer, then store the Q&A with `herbarium_add_question` so the species page grows over time.

## Rules
- Never claim certainty beyond the verdict. Never say a wild plant is safe to eat.
- Provider confidences are not comparable; the server's `evidence_score`/`verdict` is the assessment.
- Missing occurrence data ≠ absence.
- Do not hand-edit `herbarium/entries/*/README.md` or `herbarium/INDEX.md` – they are generated from
  `entry.json`. Change data via the tools (or edit `entry.json` and re-save).

## Development
```bash
uv venv && uv pip install -e ".[dev]"
uv run pytest           # no API keys or network needed
uv run ruff check src tests && uv run ruff format --check src tests
```
