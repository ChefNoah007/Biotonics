"""Mobile web app (PWA) backend: photo → Claude + botanical tools → herbarium (synced to GitHub).

Run locally:   uv run botanical-app            (http://127.0.0.1:8080)
Environment:   ANTHROPIC_API_KEY, APP_PASSWORD, optional HERBARIUM_GIT_URL + GITHUB_TOKEN, PLANTNET_API_KEY …
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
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
from botanical_mcp.server import build_server
from botanical_mcp.services.image_processing import IMAGE_EXTENSIONS, prepare_image
from botanical_mcp.webapp.agent import Chat, ChatStore, PlantAgent, image_block
from botanical_mcp.webapp.auth import Auth
from botanical_mcp.webapp.gitsync import GitSync

STATIC = Path(__file__).parent / "static"
ORGAN_DE = {
    "flower": "Blüte",
    "leaf": "Blatt",
    "fruit": "Frucht",
    "bark": "Rinde",
    "habit": "ganze Pflanze",
    "auto": "unbekannt",
    "other": "Sonstiges",
}
logger = get_logger("app")


class LoginBody(BaseModel):
    password: str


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
        self.mcp, _ = build_server(self.botanical)
        self.store = ChatStore(data_dir / "chats")
        self.uploads = data_dir / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True)
        if client is None:
            import anthropic

            client = anthropic.AsyncAnthropic()
        self.agent = PlantAgent(self.mcp, self.store, client, on_write=self._on_write)
        self.auth = auth or Auth(os.environ.get("APP_PASSWORD"))
        self.tasks: set[asyncio.Task[Any]] = set()

    async def _on_write(self, what: str) -> None:
        pushed = await self.git.commit_and_push(f"🌿 App: {what}"[:120])
        if pushed:
            log_event(logger, "herbarium pushed", what=what)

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
            "model": s.agent.model,
        }

    # ------------------------------------------------------------------ finds (chats)
    def _chat_view(chat: Chat, s: State, since: int = 0) -> dict[str, Any]:
        return {
            "id": chat.id,
            "title": chat.data.get("title"),
            "status": chat.data.get("status"),
            "photos": chat.data.get("photos", []),
            "pending_question": chat.data.get("pending_question"),
            "events": chat.events[since:],
            "event_count": len(chat.events),
            "created_at": chat.data.get("created_at"),
        }

    async def _store_photos(s: State, files: list[UploadFile], prefix: str) -> list[tuple[str, bytes]]:
        saved: list[tuple[str, bytes]] = []
        inbox = s.botanical.herbarium.inbox
        inbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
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
            (inbox / name).write_bytes(data)
            (s.uploads / name).write_bytes(data)  # kept for the chat view after the photo moves into an entry
            saved.append((name, data))
        return saved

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
        chat = s.store.create(photos=[], location={"latitude": latitude, "longitude": longitude, "accuracy_m": accuracy_m})
        saved = await _store_photos(s, photos, f"app{chat.id[:6]}")
        organ_list = [o.strip() or "auto" for o in organs.split(",")] if organs else []
        chat.data["photos"] = [n for n, _ in saved]
        lines = ["Neuer Fund aus der App."]
        for i, (name, _) in enumerate(saved):
            organ = organ_list[i] if i < len(organ_list) else "auto"
            lines.append(f"- Foto-Datei `{name}` (Organ: {organ} / {ORGAN_DE.get(organ, organ)})")
        if latitude is not None and longitude is not None:
            acc = f" (±{accuracy_m:.0f} m)" if accuracy_m else ""
            lines.append(f"Standort: {latitude:.5f}, {longitude:.5f}{acc}")
        else:
            lines.append("Standort: unbekannt (evtl. GPS im Foto)")
        lines.append(f"Datum: {datetime.now(UTC).date().isoformat()}")
        if note.strip():
            lines.append(f"Notiz des Nutzers: {note.strip()}")
        content = [image_block(data) for _, data in saved] + [{"type": "text", "text": "\n".join(lines)}]
        chat.event("user", text=note.strip() or "📷 Neuer Fund", photos=chat.data["photos"])
        chat.data["status"] = "working"
        s.store.save(chat)

        async def go() -> None:
            async with s.agent.lock(chat.id):
                await s.agent.user_turn(chat, content)

        s.spawn(go())
        return _chat_view(chat, s)

    @app.post("/api/finds/{chat_id}/messages")
    async def message(
        chat_id: str,
        text: str = Form(""),
        photos: list[UploadFile] | None = File(None),
        organs: str = Form(""),
        s: State = Depends(authed),
    ) -> dict[str, Any]:
        try:
            chat = s.store.load(chat_id)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(404, "unknown find") from exc
        if chat.data.get("status") == "working":
            raise HTTPException(409, "Claude arbeitet noch – kurz warten")
        saved = await _store_photos(s, photos or [], f"app{chat.id[:6]}") if photos else []
        organ_list = [o.strip() for o in organs.split(",")] if organs else []
        chat.data["photos"] = chat.data.get("photos", []) + [n for n, _ in saved]
        content: list[dict[str, Any]] = [image_block(d) for _, d in saved]
        msg = text.strip()
        if saved:
            msg += "\n" + "\n".join(
                f"Neues Foto `{n}` (Organ: {organ_list[i] if i < len(organ_list) else 'auto'})" for i, (n, _) in enumerate(saved)
            )
        if not msg.strip() and not content:
            raise HTTPException(400, "leere Nachricht")
        content.append({"type": "text", "text": msg.strip() or "(Foto)"})
        chat.event("user", text=text.strip(), photos=[n for n, _ in saved])
        chat.data["status"] = "working"
        s.store.save(chat)

        async def go() -> None:
            async with s.agent.lock(chat.id):
                await s.agent.user_turn(chat, content, answer=msg.strip() or "(siehe Foto)")

        s.spawn(go())
        return _chat_view(chat, s)

    @app.get("/api/finds")
    async def finds(s: State = Depends(authed)) -> dict[str, Any]:
        return {"finds": s.store.list()}

    @app.get("/api/finds/{chat_id}")
    async def find(chat_id: str, since: int = 0, s: State = Depends(authed)) -> dict[str, Any]:
        try:
            chat = s.store.load(chat_id)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(404, "unknown find") from exc
        return _chat_view(chat, s, since=max(0, since))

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
            "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'",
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
