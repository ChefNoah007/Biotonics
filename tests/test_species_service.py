import httpx
import pytest

from botanical_mcp.core.exceptions import ValidationError
from botanical_mcp.providers.wikipedia import categorize, split_sections
from botanical_mcp.services.species import month_summary


def test_month_summary():
    s = month_summary({"1": 10, "4": 100, "5": 80, "6": 30, "9": 5}, lang="de")
    assert s["months"] == [4, 5, 6]
    assert s["peak_month_name"] == "Apr"
    assert month_summary({})["months"] == []


def test_wikipedia_sections():
    secs = split_sections("Intro text.\n\n== Etymologie ==\nName.\n\n== Nutzung ==\nSalat.\n\n== Weblinks ==\nx")
    assert [s["category"] for s in secs] == ["summary", "etymology", "uses"]
    assert categorize("Giftigkeit") == "toxicity"
    assert categorize("Kulturgeschichte") == "history_and_culture"


async def test_profile_has_provenance(app, mock_apis):
    p = await app.species.profile("Bellis perennis", language="de")
    assert p.accepted_name == "Bellis perennis L."
    assert p.common_names["de"][0].value == "Gänseblümchen"
    assert p.native_distribution[0].source == "powo/wcvp"
    assert "Germany" in p.native_distribution[0].value
    assert p.flowering_period and p.flowering_period[0].source == "inaturalist"
    assert any("Freya" in v.value for v in p.history_and_culture)
    assert any(v.source.startswith("wikipedia") for v in p.uses)
    assert p.etymology
    assert p.conservation_status[0].value == "LEAST_CONCERN"
    assert any("toxicity" in m for m in p.missing_data)  # absence of data is explicit
    for field in (p.native_distribution, p.uses, p.flowering_period):
        assert all(v.source for v in field)


async def test_profile_survives_powo_outage(app, mock_apis):
    mock_apis.get("https://powo.science.kew.org/api/2/search").mock(
        return_value=httpx.Response(403, text="Attention Required! | Cloudflare")
    )
    p = await app.species.profile("Bellis perennis")
    assert not p.native_distribution
    assert "native_distribution" in p.missing_data
    assert any("powo" in e for e in p.provider_errors)


async def test_unknown_species_raises(app, mock_apis):
    with pytest.raises(ValidationError):
        await app.species.profile("Nonexistentia fantastica")


async def test_synonyms_kept_per_authority(app, mock_apis):
    out = await app.species.synonyms("Bellis perennis")
    by = out["synonyms_by_authority"]
    assert by["gbif"] == ["Bellis hortensis Mill."]
    assert by["worldflora"] == ["Bellis hortensis Mill."]
    assert by["powo"] == ["Bellis hortensis Mill."]


async def test_distribution(app, mock_apis):
    d = await app.species.distribution("Bellis perennis")
    assert d["introduced_regions_wcvp"]["value"] == ["New Zealand North"]
    assert d["occurrence_countries_gbif"]["value"][0] == {"country": "DE", "records": 40}
    assert "no records" in d["occurrence_countries_gbif"]["note"]


async def test_phenology_local(app, mock_apis):
    ph = await app.species.phenology("Bellis perennis", latitude=48.1, longitude=11.5, language="de")
    assert ph["flowering"]["peak_month_name"] == "Jun"
    assert 4 in ph["flowering"]["months"]
    req = [c.request for c in mock_apis.calls if "histogram" in str(c.request.url)][0]
    assert "lat=48.1" in str(req.url)


async def test_similar_species(app, mock_apis):
    s = await app.species.similar_species("Bellis perennis", latitude=48.1, longitude=11.5)
    assert s["commonly_confused_with"][0]["scientific_name"] == "Leucanthemum vulgare"
    assert s["same_genus"][0]["scientific_name"] == "Bellis annua L."


async def test_local_flora_and_validation(app, mock_apis):
    f = await app.species.local_flora(48.15, 11.58, radius_km=5, month=5, flowering_only=True)
    assert f["species"][0]["scientific_name"] == "Bellis perennis"
    assert f["location"]["place"]["locality"] == "München"
    with pytest.raises(ValidationError):
        await app.species.local_flora(123, 0)


async def test_literature_dedup(app, mock_apis):
    lit = await app.species.literature("Bellis perennis pollination")
    assert len(lit["results"]) == 1  # same DOI from OpenAlex and Crossref
    assert "bhl" in lit["sources_skipped"]


async def test_occurrences_country_validation(app, mock_apis):
    with pytest.raises(ValidationError):
        await app.species.occurrences("Bellis perennis", country="Germany")


@pytest.mark.parametrize("name", ["Jacaranda mimosifolia", "Eucalyptus globulus", "Protea cynaroides", "Acer palmatum"])
async def test_worldwide_names_resolve(app, mock_apis, name):
    r = await app.normalizer.resolve(name)
    assert r.resolved and r.classification.kingdom == "Plantae"
