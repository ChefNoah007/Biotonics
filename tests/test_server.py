import json

import pytest

from botanical_mcp.server import build_server
from tests.conftest import make_jpeg

EXPECTED_TOOLS = {
    "identify_plant",
    "compare_identifications",
    "view_photo",
    "search_species",
    "resolve_scientific_name",
    "find_synonyms",
    "get_species_distribution",
    "get_species_occurrences",
    "get_species_phenology",
    "get_species_ecology",
    "get_species_conservation_status",
    "get_species_profile",
    "get_plant_stories",
    "compare_species",
    "find_similar_species",
    "get_morphology_reference",
    "search_botanical_literature",
    "export_species_report",
    "search_local_flora",
    "lookup_place",
    "generate_field_observation",
    "herbarium_inbox",
    "save_to_herbarium",
    "herbarium_add_question",
    "herbarium_add_note",
    "herbarium_update_entry",
    "get_herbarium_entry",
    "herbarium_overview",
    "provider_status",
    "start_determination",
    "answer_determination_question",
    "add_determination_candidate",
    "close_determination",
    "get_determination",
    "field_trait_catalogue",
}


@pytest.fixture
def server(app):
    mcp, _ = build_server(app)
    return mcp


def text(result) -> str:
    return result.content[0].text


async def test_tools_resources_prompts_registered(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == EXPECTED_TOOLS
    assert all(len(t.description or "") > 40 for t in tools.values())
    templates = {t.uri_template for t in await server.list_resource_templates()}
    assert {
        "botanical://species/{scientific_name}",
        "botanical://taxonomy/{scientific_name}",
        "botanical://distribution/{scientific_name}",
    } <= templates
    uris = {str(r.uri) for r in await server.list_resources()}
    assert {"botanical://providers", "botanical://data-sources", "herbarium://index"} <= uris
    prompts = {p.name for p in await server.list_prompts()}
    assert {
        "new_plant_find",
        "expert_identification",
        "species_comparison",
        "regional_flora",
        "species_research",
        "field_observation",
        "uncertainty_assessment",
        "interactive_key",
    } == prompts


async def test_identify_tool_end_to_end(server, app, mock_apis):
    (app.herbarium.inbox).mkdir(parents=True, exist_ok=True)
    (app.herbarium.inbox / "daisy.jpg").write_bytes(make_jpeg())
    r = await server.call_tool(
        "identify_plant",
        {
            "image_paths": ["daisy.jpg"],
            "organs": ["flower"],
            "claude_visual_assessment": [{"scientific_name": "Bellis perennis", "confidence": 0.8}],
            "other_app_suggestions": {"flora_incognita_app": [{"scientific_name": "Bellis perennis", "confidence": 0.9}]},
            "latitude": 48.15,
            "longitude": 11.58,
        },
    )
    data = json.loads(text(r))
    top = data["candidates"][0]
    assert top["gbif_key"] == 3117424
    assert set(top["supporting_providers"]) == {"claude_visual", "flora_incognita_app"}
    assert "disclaimer" in data


async def test_tool_errors_are_readable(server, mock_apis):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="Could not resolve"):
        await server.call_tool("get_species_profile", {"name": "Nonexistentia fantastica"})


async def test_view_photo_returns_image(server, app):
    app.herbarium.ensure()
    (app.herbarium.inbox / "p.jpg").write_bytes(make_jpeg(exif_gps=(1.0, 2.0)))
    r = await server.call_tool("view_photo", {"path": "p.jpg"})
    kinds = [c.type for c in r.content]
    assert kinds == ["text", "image"]


async def test_save_and_read_herbarium_via_tools(server, app, mock_apis):
    app.herbarium.ensure()
    (app.herbarium.inbox / "p.jpg").write_bytes(make_jpeg())
    r = await server.call_tool(
        "save_to_herbarium",
        {
            "scientific_name": "Bellis perennis",
            "photos": ["p.jpg"],
            "status": "probable",
            "fun_facts": ["Blüten schließen sich nachts."],
            "common_names": {"de": ["Gänseblümchen"]},
        },
    )
    assert not r.is_error, text(r)
    r = await server.call_tool(
        "herbarium_add_question", {"species": "Gänseblümchen", "question": "Giftig?", "answer": "Nein, aber …"}
    )
    assert not r.is_error
    r = await server.call_tool("get_herbarium_entry", {"species": "bellis-perennis", "include_photos": True})
    assert [c.type for c in r.content] == ["text", "image"]
    overview = json.loads(text(await server.call_tool("herbarium_overview", {})))
    assert overview["species"] == 1


async def test_resources(server, app, mock_apis):
    from botanical_mcp.config import Secret

    app.settings.plant_id_api_key = Secret("sk-very-secret-value")
    contents = list(await server.read_resource("botanical://data-sources"))
    assert "Flora Incognita" in contents[0].content
    providers = json.loads(list(await server.read_resource("botanical://providers"))[0].content)
    assert "PLANT_ID_API_KEY" in json.dumps(providers)
    assert "sk-very-secret-value" not in json.dumps(providers)
    assert "plantid" in providers["identification_engines_available"]


async def test_export_report(server, app, mock_apis):
    r = await server.call_tool("export_species_report", {"name": "Bellis perennis"})
    data = json.loads(text(r))
    assert data["path"].startswith("reports/")
    assert (app.settings.project_root / data["path"]).read_text().startswith("# *Bellis perennis L.*")


async def test_field_observation(server, mock_apis):
    r = await server.call_tool(
        "generate_field_observation", {"scientific_name": "Bellis hortensis", "latitude": 48.1, "longitude": 11.5}
    )
    data = json.loads(text(r))
    assert data["dwc:acceptedNameUsage"] == "Bellis perennis L."
    assert data["dwc:taxonID"].endswith("3117424")
