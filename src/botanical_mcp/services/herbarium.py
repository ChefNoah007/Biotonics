"""Personal herbarium: a git-friendly collection of the plants you found.

Layout (everything is plain files, so it versions nicely in git and renders on GitHub):

    herbarium/
      INDEX.md                    ← overview of your collection (auto-generated)
      inbox/                      ← drop new photos here
      entries/<genus-species>/
        README.md                 ← the species page (auto-generated from entry.json)
        entry.json                ← structured data (source of truth)
        photos/2026-05-14_01.jpg

One entry per species; every find is a *sighting* with date, place and photos.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from botanical_mcp.config import Settings
from botanical_mcp.core.exceptions import HerbariumError, ValidationError
from botanical_mcp.services.image_processing import (
    IMAGE_EXTENSIONS,
    prepare_image,
    read_image_file,
    strip_metadata,
)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
SPECIES_MILESTONES = [1, 5, 10, 25, 50, 100, 250, 500, 1000]
FAMILY_MILESTONES = [3, 10, 25, 50, 100]

LABELS: dict[str, dict[str, str]] = {
    "de": {
        "family": "Familie",
        "status": "Bestimmung",
        "first": "Erstfund",
        "finds": "Funde",
        "profile": "Steckbrief",
        "scientific": "Wissenschaftlicher Name",
        "common": "Deutsche Namen",
        "common_en": "Englische Namen",
        "native": "Heimat",
        "flowering": "Blütezeit",
        "fun": "🤓 Fun Facts",
        "history": "📜 Geschichte & Kultur",
        "etymology": "🏷️ Woher kommt der Name?",
        "uses": "🍵 Verwendung",
        "edibility": "⚠️ Essbar oder giftig?",
        "ecology": "🐝 Ökologie",
        "description": "🔎 So erkennst du sie",
        "my_finds": "📍 Meine Funde",
        "questions": "❓ Meine Fragen",
        "notes": "📝 Notizen",
        "sources": "📚 Quellen",
        "identification": "🧪 Bestimmung",
        "date": "Datum",
        "place": "Ort",
        "habitat": "Standort",
        "photos": "Fotos",
        "answer": "Antwort",
        "index_title": "🌿 Mein Herbarium",
        "species": "Arten",
        "families": "Familien",
        "countries": "Länder",
        "name": "Name",
        "last": "Zuletzt",
        "in_bloom": "🌸 Gerade in Blüte (laut Blütezeit deiner Arten)",
        "milestones": "🏆 Meilensteine",
        "updated": "Zuletzt aktualisiert",
        "disclaimer": "Automatische Bestimmungen können falsch sein. Pflanzen nie allein auf Basis einer App essen oder "
        "medizinisch verwenden.",
    },
    "en": {
        "family": "Family",
        "status": "Identification",
        "first": "First found",
        "finds": "Finds",
        "profile": "Profile",
        "scientific": "Scientific name",
        "common": "Common names",
        "common_en": "English names",
        "native": "Native range",
        "flowering": "Flowering",
        "fun": "🤓 Fun facts",
        "history": "📜 History & culture",
        "etymology": "🏷️ Where the name comes from",
        "uses": "🍵 Uses",
        "edibility": "⚠️ Edible or toxic?",
        "ecology": "🐝 Ecology",
        "description": "🔎 How to recognise it",
        "my_finds": "📍 My finds",
        "questions": "❓ My questions",
        "notes": "📝 Notes",
        "sources": "📚 Sources",
        "identification": "🧪 Identification",
        "date": "Date",
        "place": "Place",
        "habitat": "Habitat",
        "photos": "Photos",
        "answer": "Answer",
        "index_title": "🌿 My herbarium",
        "species": "Species",
        "families": "Families",
        "countries": "Countries",
        "name": "Name",
        "last": "Last seen",
        "in_bloom": "🌸 In bloom now (based on your species' flowering times)",
        "milestones": "🏆 Milestones",
        "updated": "Last updated",
        "disclaimer": "Automated identifications can be wrong. Never eat or use a plant medicinally based on an app.",
    },
}
STATUS_BADGES = {
    "confirmed": "✅ bestätigt / confirmed",
    "confident": "✅ sicher / confident",
    "probable": "🟢 wahrscheinlich / probable",
    "possible": "🟡 möglich / possible",
    "uncertain": "🟠 unsicher / uncertain",
}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("×", " x ")).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    words = text.split("-")
    return "-".join(words[:4])[:80] or "unknown"


class Sighting(BaseModel):
    id: str
    date: str
    place: str | None = None
    country: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    habitat_note: str | None = None
    photos: list[str] = Field(default_factory=list)
    identification: dict[str, Any] | None = None
    note: str | None = None


class QA(BaseModel):
    asked_at: str
    question: str
    answer: str
    sources: list[str] = Field(default_factory=list)


class Story(BaseModel):
    fun_facts: list[str] = Field(default_factory=list)
    history: str | None = None
    etymology: str | None = None
    uses: str | None = None
    edibility: str | None = None
    ecology: str | None = None
    description: str | None = None


class HerbariumEntry(BaseModel):
    slug: str
    scientific_name: str
    accepted_name: str | None = None
    common_names: dict[str, list[str]] = Field(default_factory=dict)
    family: str | None = None
    genus: str | None = None
    gbif_key: int | None = None
    status: str = "uncertain"
    native_range: str | None = None
    flowering_months: list[int] = Field(default_factory=list)
    story: Story = Field(default_factory=Story)
    sightings: list[Sighting] = Field(default_factory=list)
    questions: list[QA] = Field(default_factory=list)
    notes: list[dict[str, str]] = Field(default_factory=list)
    sources: list[dict[str, str]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)


class Herbarium:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.herbarium_dir
        self.inbox = self.root / "inbox"
        self.entries = self.root / "entries"
        self.lang = "de" if settings.language.startswith("de") else "en"

    # -------------------------------------------------------------- paths
    def ensure(self) -> None:
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.entries.mkdir(parents=True, exist_ok=True)

    def _entry_dir(self, slug: str) -> Path:
        if not SLUG_RE.match(slug):
            raise ValidationError(f"invalid herbarium entry id '{slug}'")
        return self.entries / slug

    def resolve_photo(self, ref: str) -> Path:
        """Resolve a photo reference: inbox file name, path relative to the herbarium/project, or absolute path."""
        ref = ref.strip()
        candidates = [self.inbox / ref, self.root / ref, self.settings.project_root / ref, Path(ref).expanduser()]
        for c in candidates:
            if c.is_file():
                if c.suffix.lower() not in IMAGE_EXTENSIONS:
                    raise ValidationError(f"'{ref}' is not an image file")
                return c.resolve()
        raise ValidationError(f"photo '{ref}' not found (looked in the inbox, herbarium and project folder)")

    # -------------------------------------------------------------- inbox
    def list_inbox(self) -> list[dict[str, Any]]:
        self.ensure()
        out = []
        for path in sorted(self.inbox.iterdir()):
            if path.suffix.lower() not in IMAGE_EXTENSIONS or not path.is_file():
                continue
            item: dict[str, Any] = {"file": path.name, "path": str(path), "bytes": path.stat().st_size}
            try:
                prepared = prepare_image(
                    read_image_file(path, self.settings.max_image_bytes),
                    source=f"file:{path.name}",
                    max_bytes=self.settings.max_image_bytes,
                    max_pixels=self.settings.max_image_pixels,
                    max_side=256,
                )
                m = prepared.metadata
                item.update(
                    taken_at=m.taken_at,
                    latitude=m.latitude,
                    longitude=m.longitude,
                    quality=m.quality.score,
                    issues=m.quality.issues,
                    size=f"{m.quality.width}x{m.quality.height}",
                )
            except ValidationError as exc:
                item["error"] = str(exc)
            out.append(item)
        return out

    # -------------------------------------------------------------- persistence
    def load(self, slug: str) -> HerbariumEntry:
        path = self._entry_dir(slug) / "entry.json"
        if not path.is_file():
            raise HerbariumError(f"no herbarium entry '{slug}'")
        return HerbariumEntry.model_validate_json(path.read_text(encoding="utf-8"))

    def find(self, query: str) -> HerbariumEntry:
        """Find an entry by slug, scientific or common name."""
        slug = slugify(query)
        if SLUG_RE.match(slug) and (self.entries / slug / "entry.json").is_file():
            return self.load(slug)
        q = query.strip().lower()
        for entry in self.all():
            names = [entry.scientific_name, entry.accepted_name or ""] + [n for ns in entry.common_names.values() for n in ns]
            if any(q == n.lower() for n in names if n):
                return entry
        raise HerbariumError(f"'{query}' is not in your herbarium yet")

    def all(self) -> list[HerbariumEntry]:
        if not self.entries.is_dir():
            return []
        out = []
        for path in sorted(self.entries.glob("*/entry.json")):
            try:
                out.append(HerbariumEntry.model_validate_json(path.read_text(encoding="utf-8")))
            except ValueError:
                continue
        return out

    def _write(self, entry: HerbariumEntry) -> Path:
        d = self._entry_dir(entry.slug)
        d.mkdir(parents=True, exist_ok=True)
        entry.updated_at = now_iso()
        (d / "entry.json").write_text(entry.model_dump_json(indent=2), encoding="utf-8")
        (d / "README.md").write_text(self.render_entry(entry), encoding="utf-8")
        self.write_index()
        return d

    # -------------------------------------------------------------- main operations
    def save(
        self,
        *,
        scientific_name: str,
        photos: list[str] | None = None,
        accepted_name: str | None = None,
        common_names: dict[str, list[str]] | None = None,
        family: str | None = None,
        genus: str | None = None,
        gbif_key: int | None = None,
        status: str = "uncertain",
        native_range: str | None = None,
        flowering_months: list[int] | None = None,
        story: dict[str, Any] | None = None,
        found_on: str | None = None,
        place: str | None = None,
        country: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        habitat_note: str | None = None,
        identification: dict[str, Any] | None = None,
        note: str | None = None,
        sources: list[dict[str, str]] | None = None,
        tags: list[str] | None = None,
        keep_photo_in_inbox: bool = False,
    ) -> dict[str, Any]:
        self.ensure()
        if status not in STATUS_BADGES:
            raise ValidationError(f"status must be one of {sorted(STATUS_BADGES)}")
        slug = slugify(accepted_name or scientific_name)
        d = self._entry_dir(slug)
        is_new = not (d / "entry.json").is_file()
        entry = self.load(slug) if not is_new else HerbariumEntry(slug=slug, scientific_name=scientific_name)

        # Merge species-level information (new values win, existing lists are extended).
        entry.scientific_name = scientific_name or entry.scientific_name
        entry.accepted_name = accepted_name or entry.accepted_name
        entry.family = family or entry.family
        entry.genus = genus or entry.genus or scientific_name.split()[0]
        entry.gbif_key = gbif_key or entry.gbif_key
        entry.native_range = native_range or entry.native_range
        if flowering_months:
            entry.flowering_months = sorted({int(m) for m in flowering_months if 1 <= int(m) <= 12})
        rank = list(STATUS_BADGES)
        if is_new or rank.index(status) < rank.index(entry.status):
            entry.status = status
        for lang, names in (common_names or {}).items():
            bucket = entry.common_names.setdefault(lang, [])
            bucket += [n for n in names if n and n not in bucket]
        if story:
            merged = entry.story.model_dump()
            for k, v in story.items():
                if k == "fun_facts" and v:
                    merged["fun_facts"] += [f for f in v if f not in merged["fun_facts"]]
                elif v and k in merged:
                    merged[k] = v
            entry.story = Story.model_validate(merged)
        for s in sources or []:
            if s.get("url") and all(s["url"] != x.get("url") for x in entry.sources):
                entry.sources.append({"title": s.get("title") or s["url"], "url": s["url"]})
        entry.tags = sorted(set(entry.tags) | set(tags or []))

        # Sighting with photos
        saved_photos: list[str] = []
        exif_date: str | None = None
        exif_coords: tuple[float, float] | None = None
        if photos:
            (d / "photos").mkdir(parents=True, exist_ok=True)
        for ref in photos or []:
            src = self.resolve_photo(ref)
            data = read_image_file(src, self.settings.max_image_bytes)
            meta = prepare_image(
                data,
                source=f"file:{src.name}",
                max_bytes=self.settings.max_image_bytes,
                max_pixels=self.settings.max_image_pixels,
                max_side=64,
            ).metadata
            exif_date = exif_date or (meta.taken_at or "")[:10] or None
            if exif_coords is None and meta.latitude is not None and meta.longitude is not None:
                exif_coords = (meta.latitude, meta.longitude)
            day = found_on or exif_date or date.today().isoformat()
            n = len(list((d / "photos").glob(f"{day}_*"))) + 1
            if self.settings.strip_exif_in_herbarium:
                out_bytes, suffix = strip_metadata(data, max_side=2400)
            else:
                out_bytes, suffix = data, src.suffix.lower()
            target = d / "photos" / f"{day}_{n:02d}{suffix}"
            target.write_bytes(out_bytes)
            saved_photos.append(f"photos/{target.name}")
            if src.parent.resolve() == self.inbox.resolve() and not keep_photo_in_inbox:
                src.unlink()

        if latitude is None and exif_coords:
            latitude, longitude = exif_coords
        prec = self.settings.location_precision
        sighting = Sighting(
            id=f"s{len(entry.sightings) + 1}",
            date=found_on or exif_date or date.today().isoformat(),
            place=place,
            country=country,
            latitude=round(latitude, prec) if latitude is not None else None,
            longitude=round(longitude, prec) if longitude is not None else None,
            habitat_note=habitat_note,
            photos=saved_photos,
            identification=identification,
            note=note,
        )
        if photos or place or found_on or latitude is not None or identification or note or is_new:
            entry.sightings.append(sighting)
        path = self._write(entry)
        return {
            "slug": entry.slug,
            "new_species": is_new,
            "entry_dir": str(path),
            "page": str(path / "README.md"),
            "photos_saved": saved_photos,
            "sightings": len(entry.sightings),
            "collection_size": len(self.all()),
            "milestone": self._milestone_reached(len(self.all())) if is_new else None,
        }

    def add_question(self, query: str, question: str, answer: str, sources: list[str] | None = None) -> dict[str, Any]:
        entry = self.find(query)
        entry.questions.append(QA(asked_at=now_iso(), question=question.strip(), answer=answer.strip(), sources=sources or []))
        self._write(entry)
        return {"slug": entry.slug, "questions": len(entry.questions)}

    def add_note(self, query: str, text: str) -> dict[str, Any]:
        entry = self.find(query)
        entry.notes.append({"date": now_iso(), "text": text.strip()})
        self._write(entry)
        return {"slug": entry.slug, "notes": len(entry.notes)}

    def set_status(self, query: str, status: str) -> dict[str, Any]:
        if status not in STATUS_BADGES:
            raise ValidationError(f"status must be one of {sorted(STATUS_BADGES)}")
        entry = self.find(query)
        entry.status = status
        self._write(entry)
        return {"slug": entry.slug, "status": status}

    def photo_paths(self, entry: HerbariumEntry) -> list[Path]:
        d = self._entry_dir(entry.slug)
        return [d / p for s in entry.sightings for p in s.photos if (d / p).is_file()]

    # -------------------------------------------------------------- stats
    def _milestone_reached(self, count: int) -> str | None:
        if count in SPECIES_MILESTONES:
            return f"🏆 {count} {'Arten' if self.lang == 'de' else 'species'}!"
        return None

    def stats(self, month: int | None = None) -> dict[str, Any]:
        entries = self.all()
        month = month or date.today().month
        families: dict[str, int] = {}
        countries: set[str] = set()
        sightings = 0
        for e in entries:
            if e.family:
                families[e.family] = families.get(e.family, 0) + 1
            for s in e.sightings:
                sightings += 1
                if s.country:
                    countries.add(s.country)
        n = len(entries)
        next_species = next((m for m in SPECIES_MILESTONES if m > n), None)
        next_family = next((m for m in FAMILY_MILESTONES if m > len(families)), None)
        return {
            "species": n,
            "sightings": sightings,
            "families": dict(sorted(families.items(), key=lambda kv: (-kv[1], kv[0]))),
            "countries": sorted(countries),
            "photos": sum(len(s.photos) for e in entries for s in e.sightings),
            "questions_asked": sum(len(e.questions) for e in entries),
            "milestones_reached": [m for m in SPECIES_MILESTONES if m <= n],
            "next_milestone": {
                "species": next_species,
                "to_go": (next_species - n) if next_species else None,
                "families": next_family,
            },
            "in_bloom_this_month": [
                {"slug": e.slug, "name": self._display_name(e)} for e in entries if month in e.flowering_months
            ],
            "recently_added": [
                {"slug": e.slug, "name": self._display_name(e), "created_at": e.created_at}
                for e in sorted(entries, key=lambda e: e.created_at, reverse=True)[:5]
            ],
            "status_counts": {s: sum(1 for e in entries if e.status == s) for s in STATUS_BADGES},
        }

    # -------------------------------------------------------------- rendering
    def _display_name(self, e: HerbariumEntry) -> str:
        common = (e.common_names.get(self.lang) or e.common_names.get("en") or [None])[0]
        sci = e.accepted_name or e.scientific_name
        return f"{common} ({sci})" if common else sci

    def render_entry(self, e: HerbariumEntry) -> str:
        L = LABELS[self.lang]
        common = (e.common_names.get(self.lang) or e.common_names.get("en") or [None])[0]
        sci = e.accepted_name or e.scientific_name
        title = f"# 🌿 {common} — *{sci}*" if common else f"# 🌿 *{sci}*"
        dates = sorted(s.date for s in e.sightings)
        lines = [title, ""]
        meta = [f"**{L['family']}:** {e.family or '–'}", f"**{L['status']}:** {STATUS_BADGES.get(e.status, e.status)}"]
        if dates:
            meta.append(f"**{L['first']}:** {dates[0]}")
        meta.append(f"**{L['finds']}:** {len(e.sightings)}")
        lines += ["> " + " · ".join(meta), ""]
        photos = [p for s in e.sightings for p in s.photos]
        if photos:
            lines += [" ".join(f'<img src="{p}" width="260" alt="{sci}">' for p in photos[:6]), ""]

        lines += [f"## {L['profile']}", "", "| | |", "|---|---|", f"| {L['scientific']} | *{sci}* |"]
        if e.accepted_name and e.accepted_name != e.scientific_name:
            lines.append(f"| Original | *{e.scientific_name}* |")
        if e.common_names.get(self.lang):
            lines.append(f"| {L['common']} | {', '.join(e.common_names[self.lang][:5])} |")
        if self.lang != "en" and e.common_names.get("en"):
            lines.append(f"| {L['common_en']} | {', '.join(e.common_names['en'][:5])} |")
        if e.family:
            lines.append(f"| {L['family']} | {e.family} |")
        if e.native_range:
            lines.append(f"| {L['native']} | {e.native_range} |")
        if e.flowering_months:
            months = [
                "Jan",
                "Feb",
                "Mär" if self.lang == "de" else "Mar",
                "Apr",
                "Mai" if self.lang == "de" else "May",
                "Jun",
                "Jul",
                "Aug",
                "Sep",
                "Okt" if self.lang == "de" else "Oct",
                "Nov",
                "Dez" if self.lang == "de" else "Dec",
            ]
            bar = " ".join(f"**{m}**" if i + 1 in e.flowering_months else f"<sub>{m}</sub>" for i, m in enumerate(months))
            lines.append(f"| {L['flowering']} | {bar} |")
        if e.gbif_key:
            lines.append(f"| GBIF | [{e.gbif_key}](https://www.gbif.org/species/{e.gbif_key}) |")
        lines.append("")

        st = e.story
        if st.fun_facts:
            lines += [f"## {L['fun']}", ""] + [f"- {f}" for f in st.fun_facts] + [""]
        for key, label in (
            ("description", "description"),
            ("history", "history"),
            ("etymology", "etymology"),
            ("uses", "uses"),
            ("edibility", "edibility"),
            ("ecology", "ecology"),
        ):
            value = getattr(st, key)
            if value:
                lines += [f"## {L[label]}", "", value.strip(), ""]

        if e.sightings:
            lines += [
                f"## {L['my_finds']}",
                "",
                f"| {L['date']} | {L['place']} | {L['habitat']} | {L['photos']} | {L['identification']} |",
                "|---|---|---|---|---|",
            ]
            for s in sorted(e.sightings, key=lambda s: s.date, reverse=True):
                where = s.place or ""
                if s.latitude is not None and s.longitude is not None:
                    osm = f"https://www.openstreetmap.org/?mlat={s.latitude}&mlon={s.longitude}#map=15/{s.latitude}/{s.longitude}"
                    where = f"[{where or f'{s.latitude}, {s.longitude}'}]({osm})"
                ident = ""
                if s.identification:
                    i = s.identification
                    ident = f"{i.get('verdict', '')} {i.get('evidence_score', '')}".strip()
                    if i.get("engines"):
                        ident += f" ({', '.join(i['engines'])})"
                pics = " ".join(f"[{Path(p).stem[-2:]}]({p})" for p in s.photos)
                lines.append(f"| {s.date} | {where or '–'} | {s.habitat_note or '–'} | {pics or '–'} | {ident or '–'} |")
            lines.append("")
            notes = [s for s in e.sightings if s.note]
            for s in notes:
                lines.append(f"- *{s.date}:* {s.note}")
            if notes:
                lines.append("")

        if e.questions:
            lines += [f"## {L['questions']}", ""]
            for q in e.questions:
                lines += [f"<details><summary><b>{q.question}</b> <sub>({q.asked_at[:10]})</sub></summary>", "", q.answer, ""]
                if q.sources:
                    lines += ["", " · ".join(q.sources), ""]
                lines += ["</details>", ""]
        if e.notes:
            lines += [f"## {L['notes']}", ""] + [f"- *{n['date'][:10]}:* {n['text']}" for n in e.notes] + [""]
        if e.sources:
            lines += [f"## {L['sources']}", ""] + [f"- [{s['title']}]({s['url']})" for s in e.sources] + [""]
        lines += ["---", f"<sub>{L['disclaimer']} · {L['updated']}: {e.updated_at[:10]}</sub>", ""]
        return "\n".join(lines)

    def write_index(self) -> Path:
        L = LABELS[self.lang]
        entries = sorted(self.all(), key=lambda e: (e.family or "", e.accepted_name or e.scientific_name))
        st = self.stats()
        lines = [
            f"# {L['index_title']}",
            "",
            f"**{st['species']}** {L['species']} · **{len(st['families'])}** {L['families']} · "
            f"**{st['sightings']}** {L['finds']} · **{len(st['countries'])}** {L['countries']}",
            "",
        ]
        if st["milestones_reached"]:
            lines += [f"{L['milestones']}: " + " ".join(f"`{m}`" for m in st["milestones_reached"]), ""]
        if st["in_bloom_this_month"]:
            lines += (
                [f"### {L['in_bloom']}", ""]
                + [f"- [{b['name']}](entries/{b['slug']}/README.md)" for b in st["in_bloom_this_month"]]
                + [""]
            )
        lines += [
            "",
            f"| | {L['name']} | {L['family']} | {L['finds']} | {L['last']} | {L['status']} |",
            "|---|---|---|---|---|---|",
        ]
        for e in entries:
            photos = [p for s in e.sightings for p in s.photos]
            thumb = f'<img src="entries/{e.slug}/{photos[0]}" width="90">' if photos else "🌱"
            last = max((s.date for s in e.sightings), default="–")
            lines.append(
                f"| {thumb} | [{self._display_name(e)}](entries/{e.slug}/README.md) | {e.family or '–'} | "
                f"{len(e.sightings)} | {last} | {STATUS_BADGES.get(e.status, e.status).split(' /')[0]} |"
            )
        lines.append("")
        path = self.root / "INDEX.md"
        self.root.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    def export_json(self) -> str:
        return json.dumps([e.model_dump() for e in self.all()], ensure_ascii=False, indent=2)

    def delete_photo_from_inbox(self, name: str) -> None:
        path = (self.inbox / name).resolve()
        if path.parent != self.inbox.resolve() or not path.is_file():
            raise ValidationError("not an inbox file")
        path.unlink()

    def move_entry(self, old: str, new_scientific_name: str) -> str:
        """Rename an entry after a corrected identification (keeps photos, sightings and questions)."""
        entry = self.find(old)
        new_slug = slugify(new_scientific_name)
        if new_slug == entry.slug:
            return entry.slug
        if (self.entries / new_slug).exists():
            raise HerbariumError(f"an entry '{new_slug}' already exists – merge manually")
        shutil.move(str(self._entry_dir(entry.slug)), str(self._entry_dir(new_slug)))
        entry.slug, entry.scientific_name, entry.accepted_name = new_slug, new_scientific_name, None
        self._write(entry)
        return new_slug
