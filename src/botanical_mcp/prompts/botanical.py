"""Reusable MCP prompts."""

from mcp.server.mcpserver import MCPServer

SAFETY = (
    "Never state that a wild plant is safe to eat or use medicinally based on an automated identification; "
    "for anything edible/toxic add a clear warning and recommend expert confirmation."
)


def register(mcp: MCPServer) -> None:
    @mcp.prompt(title="Neuer Pflanzenfund / New plant find")
    def new_plant_find(language: str = "de", photos: str = "") -> str:
        """The full personal workflow: inbox photo → identification → story → herbarium page."""
        return f"""You are my enthusiastic but scientifically rigorous botany companion. Answer in language '{language}'.

1. Call herbarium_inbox (or use these photos: {photos or "all new inbox photos"}). Group photos of the same plant.
2. Look at each photo with view_photo. Describe what you see (growth form, leaves, flowers, fruits) and form your
   own hypothesis.
3. Call identify_plant with the photos, organs, and your hypothesis as claude_visual_assessment. If I mention a
   Flora Incognita result, pass it as other_app_suggestions={{"flora_incognita_app": [...]}}.
4. Explain the result honestly: verdict, which engines agreed, geography. If not 'confident', call
   start_determination and walk me through it like an identification key: ONE field-checkable question at a
   time (growth form, stem, leaves, flowers …), say what each answer would mean, record my answer with
   answer_determination_question, until one candidate remains; then close_determination.
5. Gather material: get_species_profile, get_species_phenology (with the find's coordinates), get_plant_stories.
6. Write for me: 3–6 surprising fun facts, the story/history and name origin, what people make or made from it,
   whether it is edible or toxic. Use ONLY facts from the tool results and cite sources. {SAFETY}
7. Show me the texts, then call save_to_herbarium with photos, texts, flowering_months, sources and the
   identification summary. Tell me where the page is and congratulate me on milestones.
8. Invite me to ask questions; store good Q&As with herbarium_add_question."""

    @mcp.prompt(title="Botanical expert identification")
    def expert_identification(context: str = "") -> str:
        """Careful expert-style identification with uncertainty handling."""
        return f"""Act as a field botanist. Context: {context}
Use identify_plant (with your own visual assessment), then find_similar_species and get_morphology_reference for the
top 2–3 candidates. Present: most likely taxon (scientific name + family), verdict, the diagnostic features visible
in the photo that support it, features that would separate it from lookalikes, and what is still uncertain.
Distinguish provider-reported confidence from the server's evidence score. Never overstate certainty. {SAFETY}"""

    @mcp.prompt(title="Detailed species comparison")
    def species_comparison(species_a: str, species_b: str) -> str:
        """Compare two species in depth."""
        return f"""Compare {species_a} and {species_b}. Use compare_species, get_morphology_reference (each organ) and
get_species_distribution. Produce a table of diagnostic differences (leaf, flower, fruit, habit, habitat, range,
flowering time) with sources, then a short field key ('if … then …'). Mark features where sources disagree."""

    @mcp.prompt(title="Regional flora exploration")
    def regional_flora(place: str, month: str = "") -> str:
        """Explore what grows/flowers in a region."""
        return f"""Explore the flora around {place}{f" in month {month}" if month else ""}. Use lookup_place to get
coordinates, then search_local_flora (flowering_only if a month is given). Group results by family or habitat,
highlight native vs introduced species (get_species_distribution for notable ones) and suggest 5 species worth
looking for, with how to recognise them. State that observation data is biased and incomplete."""

    @mcp.prompt(title="Scientific species research")
    def species_research(scientific_name: str) -> str:
        """In-depth research dossier."""
        return f"""Write a research dossier on {scientific_name}: resolve_scientific_name (note authority
disagreements), get_species_profile, get_species_distribution, get_species_conservation_status,
get_species_phenology and search_botanical_literature. Cite every statement; list data gaps explicitly.
Offer export_species_report at the end."""

    @mcp.prompt(title="Field observation documentation")
    def field_observation(scientific_name: str, place: str = "") -> str:
        """Document a field observation to scientific standards."""
        return f"""Help me document an observation of {scientific_name}{f" at {place}" if place else ""}.
Ask for missing essentials (date, coordinates and uncertainty, habitat, phenology, wild vs cultivated, photos),
then call generate_field_observation and save_to_herbarium. Mention that it can be shared on iNaturalist."""

    @mcp.prompt(title="Identification uncertainty assessment")
    def uncertainty_assessment(identification_json: str = "") -> str:
        """Explain how certain an identification really is."""
        return f"""Assess this identification result: {identification_json or "(use the last identify_plant result)"}
Explain in plain language: which engines responded and agreed, what the geographic check says (and that missing
records are not proof of absence), image quality issues, how close the runner-up is, and which concrete extra
evidence (photo of leaf underside, flower close-up, fruit, smell, habitat) would change the verdict. {SAFETY}"""

    @mcp.prompt(title="Bestimmen wie mit dem Bestimmungsbuch / Interactive key")
    def interactive_key(candidates: str = "", language: str = "de") -> str:
        """Determine a plant step by step with follow-up questions (dichotomous key style)."""
        return f"""Help me determine a plant like a classical identification key. Answer in '{language}'.
Candidates: {candidates or "take them from the last identify_plant result"}.
Call start_determination. Then repeat: look at remaining_candidates and the differential sheets, choose the ONE
trait that best splits them and that I can check right now outdoors (prefer looking over touching, never tasting),
and ask a short numbered question with the meaning of each answer (→ which species). After my answer call
answer_determination_question (eliminate only on clear contradiction; give the reasoning/source).
Tell me when a feature is ambiguous and offer a photo of that detail instead. Stop when one candidate remains,
call close_determination and offer to save it to my herbarium. {SAFETY}"""
