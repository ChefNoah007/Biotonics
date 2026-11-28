import pytest
from PIL import Image

from botanical_mcp.core.exceptions import HerbariumError, ValidationError
from botanical_mcp.services.herbarium import slugify
from tests.conftest import make_jpeg


@pytest.fixture
def herb(app):
    app.herbarium.ensure()
    return app.herbarium


def test_slugify():
    assert slugify("Bellis perennis L.") == "bellis-perennis-l"
    assert slugify("Mentha × piperita") == "mentha-x-piperita"
    assert slugify("../../etc/passwd") == "etc-passwd"


def test_save_new_species_with_inbox_photo(herb):
    (herb.inbox / "IMG_1.jpg").write_bytes(make_jpeg(exif_gps=(48.1512, 11.5832)))
    assert herb.list_inbox()[0]["latitude"] == pytest.approx(48.1512, abs=1e-3)
    out = herb.save(
        scientific_name="Bellis perennis",
        accepted_name="Bellis perennis",
        photos=["IMG_1.jpg"],
        status="confident",
        common_names={"de": ["Gänseblümchen"], "en": ["Daisy"]},
        family="Asteraceae",
        flowering_months=[3, 4, 5],
        story={
            "fun_facts": ["Der Name kommt von lat. bellus = hübsch."],
            "edibility": "Junge Blätter essbar – nur bei sicherer Bestimmung.",
        },
        place="Englischer Garten",
        sources=[{"title": "Wikipedia", "url": "https://de.wikipedia.org/wiki/G"}],
    )
    assert out["new_species"] and out["photos_saved"] == ["photos/2026-05-14_01.jpg"]
    assert out["milestone"]
    assert not (herb.inbox / "IMG_1.jpg").exists()  # moved out of the inbox
    entry_dir = herb.entries / "bellis-perennis"
    saved = Image.open(entry_dir / "photos" / "2026-05-14_01.jpg")
    assert not saved.getexif()  # EXIF (incl. GPS) stripped from archived photo
    page = (entry_dir / "README.md").read_text()
    assert "Gänseblümchen" in page and "*Bellis perennis*" in page and "Fun Facts" in page
    assert "Englischer Garten" in page and "48.151" in page
    index = (herb.root / "INDEX.md").read_text()
    assert "entries/bellis-perennis/README.md" in index


def test_second_sighting_and_questions(herb):
    herb.save(scientific_name="Bellis perennis", status="possible", found_on="2026-04-01")
    out = herb.save(scientific_name="Bellis perennis", status="confident", found_on="2026-05-01", story={"fun_facts": ["Fact B"]})
    assert not out["new_species"] and out["sightings"] == 2
    herb.add_question("Gänseblümchen" if False else "bellis-perennis", "Kann man es essen?", "Ja, junge Blätter …")
    herb.add_note("Bellis perennis", "Wächst im Rasen hinterm Haus")
    e = herb.find("Bellis perennis")
    assert e.status == "confident"
    assert len(e.questions) == 1 and len(e.notes) == 1
    assert e.story.fun_facts == ["Fact B"]


def test_status_never_silently_downgraded(herb):
    herb.save(scientific_name="Bellis perennis", status="confirmed")
    herb.save(scientific_name="Bellis perennis", status="possible")
    assert herb.find("bellis-perennis").status == "confirmed"


def test_find_by_common_name_and_rename(herb):
    herb.save(scientific_name="Leucanthemum vulgare", common_names={"de": ["Wiesen-Margerite"]})
    assert herb.find("Wiesen-Margerite").slug == "leucanthemum-vulgare"
    new = herb.move_entry("Wiesen-Margerite", "Leucanthemum ircutianum")
    assert new == "leucanthemum-ircutianum"
    with pytest.raises(HerbariumError):
        herb.find("leucanthemum-vulgare")


def test_stats(herb):
    herb.save(scientific_name="Bellis perennis", family="Asteraceae", flowering_months=[5], country="DE")
    herb.save(scientific_name="Acer palmatum", family="Sapindaceae", flowering_months=[4], country="JP")
    s = herb.stats(month=5)
    assert s["species"] == 2 and set(s["countries"]) == {"DE", "JP"}
    assert [b["slug"] for b in s["in_bloom_this_month"]] == ["bellis-perennis"]
    assert s["next_milestone"]["species"] == 5


def test_invalid_inputs(herb):
    with pytest.raises(ValidationError):
        herb.save(scientific_name="Bellis perennis", status="definitely")
    with pytest.raises(ValidationError):
        herb.save(scientific_name="Bellis perennis", photos=["does-not-exist.jpg"])
    with pytest.raises(ValidationError):
        herb.load("../secret")
