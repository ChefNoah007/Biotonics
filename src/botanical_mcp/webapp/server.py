"""Mobile web app (PWA) backend: photo → identification engines → species page → herbarium (synced to GitHub).

The scan itself uses no AI: identification engines + data sources build the page. Claude is only called when
the user asks a question in a find's question field.

Run locally:   uv run botanical-app            (http://127.0.0.1:8080)
Environment:   APP_PASSWORD, PLANTNET_API_KEY, optional ANTHROPIC_API_KEY (questions), HERBARIUM_GIT_URL + GITHUB_TOKEN
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from botanical_mcp.app import BotanicalApp
from botanical_mcp.config import Settings
from botanical_mcp.core.exceptions import BotanicalError
from botanical_mcp.core.logging import configure_logging, get_logger, log_event
from botanical_mcp.services.image_processing import IMAGE_EXTENSIONS, prepare_image
from botanical_mcp.webapp.auth import Auth
from botanical_mcp.webapp.finds import Asker, FindStore, compact_identification, missing_organs
from botanical_mcp.webapp.gitsync import GitSync
from botanical_mcp.webapp.species_card import PARTS, SpeciesCards, facts_from_card, story_for_herbarium

STATIC = Path(__file__).parent / "static"
ORGANS = {"flower", "leaf", "fruit", "bark", "habit", "auto", "other"}
ENGINE_DE = {"plantnet": "Pl@ntNet", "plantid": "Plant.id"}
VERDICT_DE = {"confident": "sicher", "probable": "wahrscheinlich", "possible": "möglich", "uncertain": "unsicher"}
logger = get_logger("app")


class LoginBody(BaseModel):
    password: str


class ChooseBody(BaseModel):
    scientific_name: str


class AskBody(BaseModel):
    question: str


class State:
    """Everything the routes need; created once at startup (or injected in tests)."""

    def __init__(
        self,
        *,
        data_dir: Path,
        client: Any = None,
        auth: Auth | None = None,
        git: GitSync | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.git = git or GitSync.from_env(data_dir / "repo")
        if self.git.enabled:
            self.git.ensure_clone()
            os.environ["BOTANICAL_HERBARIUM_DIR"] = str(self.git.workdir / "herbarium")
        else:
            os.environ.setdefault("BOTANICAL_HERBARIUM_DIR", str(data_dir / "herbarium"))
        os.environ.setdefault("BOTANICAL_CACHE_PATH", str(data_dir / "cache" / "botanical.sqlite3"))
        os.environ.setdefault("BOTANICAL_REPORTS_DIR", str(data_dir / "reports"))
        self.settings = settings or Settings.from_env(project_root=data_dir)
        self.botanical = BotanicalApp(self.settings)
        self.botanical.herbarium.ensure()
        self.cards = SpeciesCards(self.botanical)
        self.finds = FindStore(data_dir / "finds")
        self.uploads = data_dir / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True)
        if client is None and os.environ.get("ANTHROPIC_API_KEY"):
            import anthropic

            client = anthropic.AsyncAnthropic()
        self.asker = Asker(client)
        self.auth = auth or Auth(os.environ.get("APP_PASSWORD"))
        self.tasks: set[asyncio.Task[Any]] = set()
        self.locks: dict[str, asyncio.Lock] = {}

    def lock(self, find_id: str) -> asyncio.Lock:
        return self.locks.setdefault(find_id, asyncio.Lock())

    async def push(self, what: str) -> None:
        try:
            if await self.git.commit_and_push(f"🌿 App: {what}"[:120]):
                log_event(logger, "herbarium pushed", what=what)
        except Exception as exc:  # sync failures must never break the app
            log_event(logger, "sync failed", error=str(exc))

    def spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


def create_app(state: State | None = None) -> FastAPI:
    holder: dict[str, State] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        holder["s"] = state or State(data_dir=Path(os.environ.get("BOTANICAL_DATA_DIR", "./app-data")).resolve())
        yield
        await holder["s"].botanical.aclose()

    app = FastAPI(title="Botanical App", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def st() -> State:
        return holder["s"]

    def authed(authorization: str | None = Header(default=None), t: str | None = Query(default=None)) -> State:
        s = st()
        token = (authorization or "").removeprefix("Bearer ").strip() or t
        if not s.auth.verify(token):
            raise HTTPException(401, "login required")
        return s

    # ------------------------------------------------------------------ auth & status
    @app.post("/api/login")
    async def login(body: LoginBody) -> dict[str, Any]:
        s = st()
        if not s.auth.enabled:
            return {"token": "open", "warning": "APP_PASSWORD is not set – the app is unprotected"}
        token = s.auth.login(body.password)
        if not token:
            raise HTTPException(401, "wrong password")
        return {"token": token}

    @app.get("/api/status")
    async def status(s: State = Depends(authed)) -> dict[str, Any]:
        d = s.botanical.describe()
        return {
            "engines": d["identification_engines_available"],
            "language": d["language"],
            "git_sync": s.git.enabled,
            "questions": s.asker.enabled,
            "model": s.asker.model if s.asker.enabled else None,
        }

    # ------------------------------------------------------------------ finds (scan → result)
    def load_find(s: State, find_id: str) -> dict[str, Any]:
        try:
            return s.finds.load(find_id)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(404, "unknown find") from exc

    def view(find: dict[str, Any]) -> dict[str, Any]:
        return {**find, "missing_organs": missing_organs(find.get("photos", []))}

    async def store_photos(s: State, files: list[UploadFile], organs: str, prefix: str) -> list[dict[str, Any]]:
        organ_list = [o.strip() for o in organs.split(",")] if organs else []
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        saved = []
        for i, f in enumerate(files[:5], start=1):
            data = await f.read(s.settings.max_image_bytes + 1)
            suffix = Path(f.filename or "x.jpg").suffix.lower()
            if suffix not in IMAGE_EXTENSIONS:
                suffix = ".jpg"
            try:
                prepare_image(
                    data,
                    source="upload",
                    max_bytes=s.settings.max_image_bytes,
                    max_pixels=s.settings.max_image_pixels,
                    max_side=64,
                )
            except BotanicalError as exc:
                raise HTTPException(400, f"Foto {i}: {exc}") from exc
            name = f"{prefix}_{stamp}_{i}{suffix}"
            (s.uploads / name).write_bytes(data)
            organ = organ_list[i - 1] if i - 1 < len(organ_list) and organ_list[i - 1] in ORGANS else "auto"
            saved.append({"name": name, "organ": organ})
        return saved

    async def identify(s: State, find: dict[str, Any]) -> None:
        photos = find["photos"][-5:]  # the engines take up to 5 photos of one plant
        loc = find.get("location") or {}
        images = await s.botanical.load_images(
            paths=[str(s.uploads / p["name"]) for p in photos], organs=[p["organ"] for p in photos]
        )
        result = await s.botanical.orchestrator.identify(
            images,
            latitude=loc.get("latitude"),
            longitude=loc.get("longitude"),
            language=s.settings.language,
            max_candidates=5,
        )
        find["identification"] = compact_identification(result.model_dump(mode="json"))
        find["chosen"] = None

    @app.post("/api/finds")
    async def new_find(
        photos: list[UploadFile] = File(...),
        organs: str = Form(""),
        latitude: float | None = Form(None),
        longitude: float | None = Form(None),
        accuracy_m: float | None = Form(None),
        note: str = Form(""),
        s: State = Depends(authed),
    ) -> dict[str, Any]:
        if not photos:
            raise HTTPException(400, "mindestens ein Foto")
        location = (
            {"latitude": latitude, "longitude": longitude, "accuracy_m": accuracy_m}
            if latitude is not None and longitude is not None
            else None
        )
        find = s.finds.create(location=location, note=note.strip() or None)
        find["photos"] = await store_photos(s, photos, organs, f"f{find['id'][:6]}")
        await identify(s, find)
        s.finds.save(find)
        return view(find)

    @app.post("/api/finds/{find_id}/photos")
    async def add_photos(
        find_id: str,
        photos: list[UploadFile] = File(...),
        organs: str = Form(""),
        s: State = Depends(authed),
    ) -> dict[str, Any]:
        async with s.lock(find_id):
            find = load_find(s, find_id)
            find["photos"] += await store_photos(s, photos, organs, f"f{find_id[:6]}")
            await identify(s, find)
            s.finds.save(find)
            return view(find)

    @app.post("/api/finds/{find_id}/choose")
    async def choose(find_id: str, body: ChooseBody, s: State = Depends(authed)) -> dict[str, Any]:
        find = load_find(s, find_id)
        cands = (find.get("identification") or {}).get("candidates", [])
        match = next((c for c in cands if c["scientific_name"] == body.scientific_name), None)
        if not match:
            raise HTTPException(400, "unbekannter Kandidat")
        find["chosen"] = {
            "scientific_name": match["scientific_name"],
            "common_name": (match.get("common_names") or [None])[0],
            "verdict": match["verdict"],
            "by_user": True,
        }
        s.finds.save(find)
        return view(find)

    @app.get("/api/finds")
    async def finds(s: State = Depends(authed)) -> dict[str, Any]:
        return {"finds": s.finds.list()}

    @app.get("/api/finds/{find_id}")
    async def find(find_id: str, s: State = Depends(authed)) -> dict[str, Any]:
        return view(load_find(s, find_id))

    def current_name(find: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        cands = (find.get("identification") or {}).get("candidates") or []
        if not cands:
            raise HTTPException(400, "Keine Bestimmung vorhanden – mit einem weiteren Foto nochmal versuchen")
        name = (find.get("chosen") or {}).get("scientific_name") or cands[0]["scientific_name"]
        cand = next((c for c in cands if c["scientific_name"] == name), cands[0])
        return name, cand

    @app.post("/api/finds/{find_id}/save")
    async def save(find_id: str, s: State = Depends(authed)) -> dict[str, Any]:
        async with s.lock(find_id):
            find = load_find(s, find_id)
            if find.get("saved"):
                return view(find)
            name, cand = current_name(find)
            loc = find.get("location") or {}
            lat, lon = loc.get("latitude"), loc.get("longitude")
            overview, stories, phen, dist, looks = await asyncio.gather(
                *(s.cards.part(p, name, lat, lon) for p in ("overview", "stories", "phenology", "distribution", "lookalikes"))
            )
            ident = find["identification"]
            engines = [e["provider"] for e in ident.get("engines", []) if e["status"] == "ok"]
            sources = [
                {"title": f"Wikipedia: {sec['title']}", "url": sec["url"]}
                for sec in stories.get("sections", [])
                if sec.get("url")
            ]
            for key, title in (("inaturalist_url", "iNaturalist"), ("gbif_url", "GBIF")):
                if overview.get(key):
                    sources.append({"title": title, "url": overview[key]})
            story = story_for_herbarium(stories)
            story["fun_facts"] = facts_from_card(overview, phen, looks, dist)
            native = dist.get("native") or []
            engine_names = ", ".join(ENGINE_DE.get(e, e) for e in engines) or "keinem Erkennungsdienst"
            summary = (
                f"Bestimmt per App mit {engine_names}: {VERDICT_DE.get(cand['verdict'], cand['verdict'])} "
                f"(Evidenz {round(cand['evidence_score'] * 100)} %)."
            )
            if (find.get("chosen") or {}).get("by_user") and name != ident["candidates"][0]["scientific_name"]:
                summary += f" Vom Nutzer per Vergleich gewählt (Top-Vorschlag war {ident['candidates'][0]['scientific_name']})."
            result = s.botanical.herbarium.save(
                scientific_name=name,
                accepted_name=overview.get("accepted_name") or cand.get("accepted_name"),
                photos=[str(s.uploads / p["name"]) for p in find["photos"]],
                common_names={
                    "de": overview.get("common_names") or cand.get("common_names") or [],
                    "en": overview.get("common_names_en") or [],
                },
                family=overview.get("family") or cand.get("family"),
                genus=overview.get("genus"),
                gbif_key=overview.get("gbif_key") or cand.get("gbif_key"),
                status=cand["verdict"],
                native_range=("Heimat (WCVP): " + ", ".join(native[:12])) if native else None,
                flowering_months=((phen.get("flowering") or {}).get("months")) or None,
                story=story,
                found_on=(find.get("created_at") or date.today().isoformat())[:10],
                latitude=lat,
                longitude=lon,
                identification={
                    "verdict": cand["verdict"],
                    "evidence_score": cand["evidence_score"],
                    "engines": engines,
                    "summary": summary,
                },
                note=find.get("note"),
                sources=sources,
                keep_photo_in_inbox=True,
            )
            for qa in find.get("qa", []):
                s.botanical.herbarium.add_question(result["slug"], qa["question"], qa["answer"])
            find["saved"] = {"slug": result["slug"], "new_species": result["new_species"], "milestone": result.get("milestone")}
            s.finds.save(find)
        s.spawn(s.push(f"Neuer Fund: {name}"))
        return view(find)

    def check_question(s: State, text: str) -> str:
        question = text.strip()
        if not question:
            raise HTTPException(400, "leere Frage")
        if not s.asker.enabled:
            raise HTTPException(503, "Rückfragen brauchen einen ANTHROPIC_API_KEY auf dem Server")
        return question

    async def answer(s: State, question: str, *, find: dict[str, Any], name: str, photos: list[bytes]) -> str:
        """One Claude call with the photos and sourced card excerpts as context (shared by finds and herbarium)."""
        loc = find.get("location") or {}
        lat, lon = loc.get("latitude"), loc.get("longitude")
        stories, phen = await asyncio.gather(s.cards.part("stories", name, lat, lon), s.cards.part("phenology", name, lat, lon))
        card = {
            "art": name,
            "steckbrief": [
                {"titel": x["title"], "text": x["text"][:1500], "quelle": x["source"]} for x in stories.get("sections", [])
            ],
            "bluete": (phen.get("flowering") or {}).get("month_names"),
        }
        try:
            return await s.asker.ask(question, find=find, photos=photos, card=card)
        except Exception as exc:
            log_event(logger, "ask failed", error=repr(exc))
            raise HTTPException(502, f"Claude ist gerade nicht erreichbar ({type(exc).__name__})") from exc

    @app.post("/api/finds/{find_id}/ask")
    async def ask(find_id: str, body: AskBody, s: State = Depends(authed)) -> dict[str, Any]:
        question = check_question(s, body.question)
        async with s.lock(find_id):
            find = load_find(s, find_id)
            name, _ = current_name(find)
            photos = [(s.uploads / p["name"]).read_bytes() for p in find["photos"][:3] if (s.uploads / p["name"]).is_file()]
            reply = await answer(s, question, find=find, name=name, photos=photos)
            find.setdefault("qa", []).append({"question": question, "answer": reply, "at": datetime.now(UTC).isoformat()})
            s.finds.save(find)
            saved = find.get("saved")
        if saved:
            s.botanical.herbarium.add_question(saved["slug"], question, reply)
            s.spawn(s.push(f"Frage zu {name}"))
        return view(find)

    # ------------------------------------------------------------------ species page (no AI)
    @app.get("/api/species/{part}")
    async def species_part(
        part: str,
        name: str,
        lat: float | None = None,
        lon: float | None = None,
        s: State = Depends(authed),
    ) -> dict[str, Any]:
        if part not in PARTS:
            raise HTTPException(404, "unknown part")
        return await s.cards.part(part, name, lat, lon)

    # ------------------------------------------------------------------ herbarium
    @app.get("/api/herbarium")
    async def herbarium(s: State = Depends(authed)) -> dict[str, Any]:
        h = s.botanical.herbarium
        stats = h.stats()
        entries = []
        for e in sorted(h.all(), key=lambda e: max((x.date for x in e.sightings), default=""), reverse=True):
            photos = [f"entries/{e.slug}/{p}" for x in e.sightings for p in x.photos]
            entries.append(
                {
                    "slug": e.slug,
                    "scientific_name": e.accepted_name or e.scientific_name,
                    "common_name": (e.common_names.get(h.lang) or e.common_names.get("en") or [None])[0],
                    "family": e.family,
                    "finds": len(e.sightings),
                    "status": e.status,
                    "thumb": photos[0] if photos else None,
                }
            )
        return {
            "stats": {
                k: stats[k]
                for k in ("species", "sightings", "photos", "milestones_reached", "next_milestone", "in_bloom_this_month")
            },
            "families": len(stats["families"]),
            "entries": entries,
        }

    @app.get("/api/herbarium/{slug}")
    async def herbarium_entry(slug: str, s: State = Depends(authed)) -> dict[str, Any]:
        try:
            e = s.botanical.herbarium.find(slug)
        except BotanicalError as exc:
            raise HTTPException(404, str(exc)) from exc
        data = e.model_dump()
        for x in data["sightings"]:
            x["photos"] = [f"entries/{e.slug}/{p}" for p in x["photos"]]
        return data

    @app.post("/api/herbarium/{slug}/ask")
    async def herbarium_ask(slug: str, body: AskBody, s: State = Depends(authed)) -> dict[str, Any]:
        """'Frag Claude' on a herbarium page – same single call as for a fresh find, answer stored on the page."""
        question = check_question(s, body.question)
        h = s.botanical.herbarium
        try:
            e = h.find(slug)
        except BotanicalError as exc:
            raise HTTPException(404, str(exc)) from exc
        async with s.lock(f"herbarium:{e.slug}"):
            last = e.sightings[-1] if e.sightings else None
            ident = (last.identification if last else None) or {}
            pseudo_find = {
                "created_at": last.date if last else "",
                "location": {"latitude": last.latitude, "longitude": last.longitude}
                if last and last.latitude is not None and last.longitude is not None
                else None,
                "identification": {
                    "verdict": e.status,
                    "candidates": [
                        {
                            "scientific_name": e.scientific_name,
                            "common_names": e.common_names.get("de", [])[:3],
                            "verdict": e.status,
                            "evidence_score": ident.get("evidence_score", "–"),
                            "supporting_providers": ident.get("engines", []),
                        }
                    ],
                },
                "photos": [],
                "qa": [{"question": q.question, "answer": q.answer} for q in e.questions],
            }
            photos = [p.read_bytes() for p in reversed(h.photo_paths(e))][:3]
            reply = await answer(s, question, find=pseudo_find, name=e.scientific_name, photos=photos)
            h.add_question(e.slug, question, reply)
        s.spawn(s.push(f"Frage zu {e.scientific_name}"))
        return await herbarium_entry(e.slug, s)

    @app.get("/api/photo")
    async def photo(path: str, s: State = Depends(authed)) -> FileResponse:
        root = s.botanical.herbarium.root.resolve()
        target = (root / path).resolve()
        if root not in target.parents or not target.is_file() or target.suffix.lower() not in IMAGE_EXTENSIONS:
            raise HTTPException(404, "not found")
        return FileResponse(target, headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/upload/{name}")
    async def upload(name: str, s: State = Depends(authed)) -> FileResponse:
        target = (s.uploads / name).resolve()
        if target.parent != s.uploads.resolve() or not target.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(target, headers={"Cache-Control": "private, max-age=604800"})

    @app.post("/api/sync")
    async def sync(s: State = Depends(authed)) -> dict[str, Any]:
        await s.git.pull()
        return {"ok": True, "git_sync": s.git.enabled}

    # ------------------------------------------------------------------ static PWA
    @app.exception_handler(BotanicalError)
    async def botanical_error(_: Any, exc: BotanicalError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    for name in ("sw.js", "manifest.webmanifest"):

        def _make(n: str = name):
            async def serve() -> FileResponse:
                media = "application/javascript" if n.endswith(".js") else "application/manifest+json"
                return FileResponse(STATIC / n, media_type=media, headers={"Cache-Control": "no-cache"})

            return serve

        app.get(f"/{name}", include_in_schema=False)(_make())

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def security_headers(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob: data: https://inaturalist-open-data.s3.amazonaws.com "
            "https://static.inaturalist.org; style-src 'self' 'unsafe-inline'; script-src 'self'",
        )
        return response

    return app


def main() -> None:
    import uvicorn

    configure_logging(os.environ.get("BOTANICAL_LOG_LEVEL", "INFO"))
    host = os.environ.get("BOTANICAL_APP_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("BOTANICAL_APP_PORT", "8080")))
    uvicorn.run(create_app(), host=host, port=port, proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
