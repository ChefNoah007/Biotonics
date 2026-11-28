# Example workflows

## 1. New find → herbarium page
```
User: Neue Pflanze in der Inbox, Flora Incognita sagt Salvia pratensis (93 %).
Claude: herbarium_inbox → view_photo(IMG_2041.jpg) → identify_plant(
          image_paths=["IMG_2041.jpg","IMG_2042.jpg"], organs=["flower","leaf"],
          claude_visual_assessment=[{"scientific_name":"Salvia pratensis","confidence":0.7}],
          other_app_suggestions={"flora_incognita_app":[{"scientific_name":"Salvia pratensis","confidence":0.93}]})
        → get_species_profile("Salvia pratensis", language="de", latitude=…, longitude=…)
        → get_plant_stories("Salvia pratensis", language="de")
        → save_to_herbarium(…fun_facts, history, uses, edibility, flowering_months, sources…)
```

## 2. Uncertain result
`identify_plant` returns `possible` with *Leucanthemum vulgare* vs *L. ircutianum* close together →
`find_similar_species` + `get_morphology_reference(organ="leaf")` → ask for a photo of the basal leaves.

## 3. Regional flora
`lookup_place("Table Mountain")` → `search_local_flora(lat, lon, radius_km=10, month=9, flowering_only=true)`
→ `get_species_distribution` for the most observed species to separate native fynbos from introduced plants.

## 4. Research dossier
`species_research` prompt for *Eucalyptus globulus* → profile, distribution (native: Tasmania/Victoria;
introduced: many), conservation, phenology, literature → `export_species_report`.

## 5. CLI (no MCP client needed)
```bash
uv run botanical-cli call search_species '{"query": "Jacaranda", "language": "de"}'
uv run botanical-cli call get_species_phenology '{"name": "Bellis perennis", "latitude": 48.14, "longitude": 11.58}'
```
