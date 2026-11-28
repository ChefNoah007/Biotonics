import io
import re
from pathlib import Path

import pytest
import respx
from httpx import Response
from PIL import Image

from botanical_mcp.app import BotanicalApp
from botanical_mcp.config import Settings, load_ranking_config
from tests.fixtures import species as fx


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        herbarium_dir=tmp_path / "herbarium",
        reports_dir=tmp_path / "reports",
        cache_path=None,
        cache_enabled=False,
        max_retries=1,
        language="de",
        ranking=load_ranking_config(),
    )


@pytest.fixture
async def app(settings: Settings):
    a = BotanicalApp(settings, backoff_base=0.001)
    yield a
    await a.aclose()


def make_jpeg(size=(800, 600), color=(60, 140, 60), exif_gps: tuple[float, float] | None = None, pattern: bool = True) -> bytes:
    img = Image.new("RGB", size, color)
    if pattern:  # draw stripes so the sharpness estimate is realistic
        px = img.load()
        for x in range(0, size[0], 8):
            for y in range(size[1]):
                px[x, y] = (240, 240, 80)
    buf = io.BytesIO()
    if exif_gps:
        exif = Image.Exif()
        lat, lon = exif_gps

        def dms(v: float):
            v = abs(v)
            d = int(v)
            m = int((v - d) * 60)
            s = round(((v - d) * 60 - m) * 60, 2)
            return (float(d), float(m), float(s))

        exif[0x0132] = "2026:05:14 10:30:00"
        gps = {1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)}
        exif[0x8825] = gps
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def jpeg_bytes() -> bytes:
    return make_jpeg()


def _gbif_match(request):
    name = request.url.params.get("name", "")
    return Response(200, json=fx.GBIF_MATCH.get(name, fx.GBIF_NO_MATCH))


@pytest.fixture
def mock_apis():
    """Mock every external API with fixture data. Individual tests can override routes."""
    with respx.mock(assert_all_called=False) as router:
        router.get("https://api.gbif.org/v1/species/match").mock(side_effect=_gbif_match)
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/3117424$")).mock(
            return_value=Response(200, json=fx.GBIF_SPECIES[3117424])
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+/vernacularNames")).mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        {"vernacularName": "Gänseblümchen", "language": "deu"},
                        {"vernacularName": "Daisy", "language": "eng"},
                    ]
                },
            )
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+/synonyms")).mock(
            return_value=Response(200, json={"results": [{"scientificName": "Bellis hortensis Mill."}]})
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+/(descriptions|speciesProfiles|distributions)")).mock(
            return_value=Response(
                200,
                json={
                    "results": [{"type": "habitat", "description": "Lawns and meadows", "language": "eng", "source": "VASCAN"}]
                },
            )
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+/children")).mock(
            return_value=Response(
                200,
                json={
                    "results": [{"key": 7, "scientificName": "Bellis annua L.", "rank": "SPECIES", "taxonomicStatus": "ACCEPTED"}]
                },
            )
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+/iucnRedListCategory")).mock(
            return_value=Response(200, json={"category": "LEAST_CONCERN", "code": "LC"})
        )
        router.get(re.compile(r"https://api\.gbif\.org/v1/species/\d+$")).mock(return_value=Response(404))
        router.get("https://api.gbif.org/v1/occurrence/search").mock(
            return_value=Response(
                200,
                json={
                    "count": 42,
                    "results": [],
                    "facets": [{"field": "COUNTRY", "counts": [{"name": "DE", "count": 40}, {"name": "AT", "count": 2}]}],
                },
            )
        )
        router.get("https://api.gbif.org/v1/species/search").mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        {
                            "key": 3117424,
                            "scientificName": "Bellis perennis L.",
                            "kingdom": "Plantae",
                            "canonicalName": "Bellis perennis",
                            "rank": "SPECIES",
                        }
                    ]
                },
            )
        )
        router.post(re.compile(r"https://my-api\.plantnet\.org/v2/identify/.*")).mock(
            return_value=Response(200, json=fx.PLANTNET_RESPONSE)
        )
        router.post("https://plant.id/api/v3/identification").mock(return_value=Response(201, json=fx.PLANTID_RESPONSE))
        router.get("https://list.worldfloraonline.org/matching_rest.php").mock(return_value=Response(200, json=fx.WFO_MATCH))
        router.post("https://list.worldfloraonline.org/gql.php").mock(return_value=Response(200, json=fx.WFO_TAXON))
        router.get("https://powo.science.kew.org/api/2/search").mock(return_value=Response(200, json=fx.POWO_SEARCH))
        router.get(re.compile(r"https://powo\.science\.kew\.org/api/2/taxon/.*")).mock(
            return_value=Response(200, json=fx.POWO_TAXON)
        )
        router.get("https://api.inaturalist.org/v1/taxa").mock(return_value=Response(200, json=fx.INAT_TAXA))
        router.get("https://api.inaturalist.org/v1/taxa/autocomplete").mock(return_value=Response(200, json=fx.INAT_TAXA))
        router.get(re.compile(r"https://api\.inaturalist\.org/v1/taxa/\d+")).mock(
            return_value=Response(200, json={"results": [{"id": 55563, "conservation_statuses": []}]})
        )
        router.get("https://api.inaturalist.org/v1/observations/histogram").mock(
            return_value=Response(200, json=fx.INAT_HISTOGRAM)
        )
        router.get("https://api.inaturalist.org/v1/identifications/similar_species").mock(
            return_value=Response(200, json=fx.INAT_SIMILAR)
        )
        router.get("https://api.inaturalist.org/v1/observations/species_counts").mock(
            return_value=Response(200, json=fx.INAT_SPECIES_COUNTS)
        )
        router.get("https://de.wikipedia.org/w/api.php").mock(return_value=Response(200, json=fx.WIKI_DE))
        router.get("https://en.wikipedia.org/w/api.php").mock(return_value=Response(200, json=fx.WIKI_EN))
        router.get("https://nominatim.openstreetmap.org/reverse").mock(
            return_value=Response(
                200,
                json={
                    "display_name": "Englischer Garten, München",
                    "address": {"city": "München", "state": "Bayern", "country": "Deutschland", "country_code": "de"},
                },
            )
        )
        router.get("https://api.openalex.org/works").mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        {
                            "display_name": "Pollination of Bellis perennis",
                            "publication_year": 2019,
                            "doi": "https://doi.org/10.1/x",
                            "authorships": [],
                            "cited_by_count": 3,
                        }
                    ]
                },
            )
        )
        router.get("https://api.crossref.org/works").mock(
            return_value=Response(
                200,
                json={
                    "message": {
                        "items": [
                            {"DOI": "10.1/x", "title": ["Pollination of Bellis perennis"], "issued": {"date-parts": [[2019]]}}
                        ]
                    }
                },
            )
        )
        yield router
