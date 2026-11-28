from botanical_mcp.core.models import TaxonomicStatus
from botanical_mcp.core.normalization import TaxonNormalizer, clean_name


def test_clean_name():
    assert clean_name("  Mentha x piperita ") == "Mentha × piperita"
    assert clean_name('"Bellis   perennis"') == "Bellis perennis"


async def test_exact_accepted(app, mock_apis):
    r = await app.normalizer.resolve("Bellis perennis")
    assert r.resolved and r.status == TaxonomicStatus.ACCEPTED
    assert r.accepted_gbif_key == 3117424
    assert r.classification.family == "Asteraceae"
    assert r.classification.class_ == "Magnoliopsida"


async def test_synonym_resolves_to_accepted(app, mock_apis):
    r = await app.normalizer.resolve("Bellis hortensis")
    assert r.status == TaxonomicStatus.SYNONYM
    assert r.accepted_gbif_key == 3117424
    assert r.accepted_name == "Bellis perennis L."
    assert any("synonym" in n for n in r.notes)
    assert r.group_key == "gbif:3117424"


async def test_fuzzy_is_flagged(app, mock_apis):
    r = await app.normalizer.resolve("Belis perenis")
    assert r.match_type == "FUZZY"
    assert any("Fuzzy" in n for n in r.notes)


async def test_unknown_name(app, mock_apis):
    r = await app.normalizer.resolve("Nonexistentia fantastica")
    assert not r.resolved and r.status == TaxonomicStatus.UNRESOLVED


async def test_cross_check_authorities(app, mock_apis):
    r = await app.normalizer.resolve("Bellis perennis", cross_check=True)
    names = {a.authority for a in r.authorities}
    assert names == {"gbif", "worldflora", "powo"}
    assert not any("disagree" in n for n in r.notes)


async def test_authority_disagreement_is_reported(app, mock_apis):
    import httpx

    mock_apis.get("https://powo.science.kew.org/api/2/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"accepted": False, "name": "Bellis perennis", "synonymOf": {"name": "Bellis alternativa", "fqId": "x"}}
                ]
            },
        )
    )
    r = await app.normalizer.resolve("Bellis perennis", cross_check=True)
    assert any("disagree" in n for n in r.notes)


async def test_provider_failure_is_visible(app, mock_apis):
    import httpx

    mock_apis.get("https://api.gbif.org/v1/species/match").mock(return_value=httpx.Response(503))
    r = await app.normalizer.resolve("Bellis perennis")
    assert not r.resolved
    assert any("GBIF name matching failed" in n for n in r.notes)


def test_canonical_helper():
    assert TaxonNormalizer._canonical("Bellis perennis L.") == "bellis perennis"
    assert TaxonNormalizer._canonical("Rosa canina var. dumalis Baker") == "rosa canina var. dumalis"
