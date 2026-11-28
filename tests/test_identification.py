import httpx
import pytest

from botanical_mcp.config import Secret
from botanical_mcp.core.exceptions import ValidationError
from botanical_mcp.core.models import ProviderStatus, Verdict
from tests.conftest import make_jpeg


@pytest.fixture
def keyed(app):
    app.settings.plant_id_api_key = Secret("test-plantid")
    app.settings.plantnet_api_key = Secret("test-plantnet")
    return app


async def _images(app, n=1, gps=None):
    import base64

    return await app.load_images(base64_images=[base64.b64encode(make_jpeg(exif_gps=gps)).decode()] * n, organs=["flower"] * n)


async def test_multi_engine_agreement_with_synonym(keyed, mock_apis):
    images = await _images(keyed)
    result = await keyed.orchestrator.identify(images, latitude=48.15, longitude=11.58)
    top = result.candidates[0]
    # Plant.id reported the synonym 'Bellis hortensis', Pl@ntNet the accepted name – both grouped together.
    assert top.gbif_key == 3117424
    assert set(top.supporting_providers) == {"plantid", "plantnet"}
    assert top.reported_names["plantid"] == "Bellis hortensis"
    assert top.verdict == Verdict.CONFIDENT
    assert top.geography and top.geography.local_records == 42
    assert {r.provider: r.status for r in result.provider_runs} == {"plantid": ProviderStatus.OK, "plantnet": ProviderStatus.OK}


async def test_missing_keys_degrade_gracefully(app, mock_apis):
    images = await _images(app)
    result = await app.orchestrator.identify(
        images, external_suggestions={"claude_visual": [{"scientific_name": "Bellis perennis", "confidence": 0.8}]}
    )
    statuses = {r.provider: r.status for r in result.provider_runs}
    assert statuses["plantid"] == ProviderStatus.NOT_CONFIGURED
    assert statuses["plantnet"] == ProviderStatus.NOT_CONFIGURED
    assert result.candidates[0].scientific_name == "Bellis perennis L."
    assert result.overall_verdict != Verdict.CONFIDENT
    assert any("No external image-identification engine" in w for w in result.warnings)


async def test_one_engine_failing_does_not_break(keyed, mock_apis):
    mock_apis.post("https://plant.id/api/v3/identification").mock(return_value=httpx.Response(500))
    images = await _images(keyed)
    result = await keyed.orchestrator.identify(images)
    statuses = {r.provider: r for r in result.provider_runs}
    assert statuses["plantid"].status == ProviderStatus.ERROR
    assert "server error" in statuses["plantid"].error
    assert statuses["plantnet"].status == ProviderStatus.OK
    assert result.candidates and result.candidates[0].verdict != Verdict.CONFIDENT
    assert "plantid (error)" in result.summary


async def test_auth_error_is_reported(keyed, mock_apis):
    mock_apis.post("https://plant.id/api/v3/identification").mock(return_value=httpx.Response(401))
    result = await keyed.orchestrator.identify(await _images(keyed))
    run = next(r for r in result.provider_runs if r.provider == "plantid")
    assert run.status == ProviderStatus.ERROR and "API key" in run.error


async def test_plantnet_404_means_no_results(keyed, mock_apis):
    import re

    mock_apis.post(re.compile(r"https://my-api\.plantnet\.org/v2/identify/.*")).mock(
        return_value=httpx.Response(404, json={"message": "Species not found"})
    )
    result = await keyed.orchestrator.identify(await _images(keyed))
    run = next(r for r in result.provider_runs if r.provider == "plantnet")
    assert run.status == ProviderStatus.NO_RESULTS


async def test_exif_location_used_for_geo_but_not_shared(keyed, mock_apis):
    images = await _images(keyed, gps=(48.15, 11.58))
    assert images[0].metadata.latitude == pytest.approx(48.15, abs=1e-3)
    result = await keyed.orchestrator.identify(images)
    assert result.location["source"] == "photo_exif"
    sent = [c.request for c in mock_apis.calls if "plant.id" in str(c.request.url)][0]
    assert b"latitude" not in sent.content


async def test_geo_implausibility_lowers_score(keyed, mock_apis):
    mock_apis.get("https://api.gbif.org/v1/occurrence/search").mock(
        return_value=httpx.Response(200, json={"count": 0, "results": []})
    )
    near = await keyed.orchestrator.identify(await _images(keyed))
    far = await keyed.orchestrator.identify(await _images(keyed), latitude=-75.0, longitude=0.0)
    assert far.candidates[0].evidence.geography == 0.35
    assert far.candidates[0].evidence_score < near.candidates[0].evidence_score + 1e-9
    assert "NOT proof of absence" in far.candidates[0].geography.note


async def test_compare_without_images(app, mock_apis):
    result = await app.orchestrator.identify(
        [],
        external_suggestions={
            "flora_incognita_app": [{"scientific_name": "Bellis perennis", "confidence": 0.95}],
            "field_guide": [{"scientific_name": "Bellis hortensis"}],
        },
    )
    assert len(result.candidates) == 1
    assert set(result.candidates[0].supporting_providers) == {"flora_incognita_app", "field_guide"}


async def test_requires_input(app):
    with pytest.raises(ValidationError):
        await app.orchestrator.identify([])


async def test_too_many_images(app):
    with pytest.raises(ValidationError):
        await app.load_images(base64_images=["x"] * 6)
