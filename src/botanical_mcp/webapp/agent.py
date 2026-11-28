"""Server-side Claude agent for the mobile app.

The agent uses the same tools as the MCP server (called in-process). The loop pauses whenever
Claude asks the user something via the ``ask_user`` tool – the user's tap/answer from the app is
then returned as that tool's result. Conversations are persisted as JSON so a find can be
continued later.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from botanical_mcp.core.logging import get_logger, log_event
from botanical_mcp.services.image_processing import thumbnail_jpeg

logger = get_logger("app.agent")

APP_TOOLS = [
    "identify_plant",
    "compare_identifications",
    "find_similar_species",
    "get_species_profile",
    "get_species_phenology",
    "get_plant_stories",
    "get_morphology_reference",
    "get_species_distribution",
    "compare_species",
    "search_local_flora",
    "lookup_place",
    "start_determination",
    "answer_determination_question",
    "add_determination_candidate",
    "close_determination",
    "get_determination",
    "save_to_herbarium",
    "herbarium_add_question",
    "herbarium_add_note",
    "herbarium_update_entry",
    "get_herbarium_entry",
    "herbarium_overview",
    "search_species",
]
WRITE_TOOLS = {"save_to_herbarium", "herbarium_add_question", "herbarium_add_note", "herbarium_update_entry"}
MAX_TOOL_RESULT_CHARS = 30_000
MAX_STEPS_PER_TURN = 25

ASK_USER_TOOL = {
    "name": "ask_user",
    "description": (
        "Ask the user ONE short question in the app and wait for the answer. Use for identification-key questions "
        "('Kriechen die Triebe am Boden?'), for confirming before saving, or when you need a new photo. Offer 2–5 "
        "short answer options as buttons (the user can always type something else). The conversation pauses until "
        "the user answers; the answer comes back as this tool's result."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The question, short, in the user's language"},
            "options": {"type": "array", "items": {"type": "string"}, "description": "2–5 answer buttons"},
            "hint": {"type": "string", "description": "Optional: how to check it (e.g. 'Stängel zwischen den Fingern rollen')"},
            "request_photo": {"type": "string", "description": "Optional: which extra photo would help (e.g. 'Blattunterseite')"},
        },
        "required": ["question"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = """Du bist der botanische Begleiter in der persönlichen Pflanzen-App des Nutzers. Er ist unterwegs am
Handy, hat Botanik studiert und liebt Pflanzen. Antworte auf Deutsch, kurz und mobilfreundlich (kurze Absätze,
wenig Markdown: **fett** und Aufzählungen sind ok, keine Tabellen).

Ablauf bei einem neuen Fund:
1. Schau dir die Fotos selbst genau an (Wuchsform, Blätter, Blüten, Früchte) und bilde eine eigene Hypothese.
2. Rufe identify_plant mit den angegebenen Fotodateien, Organen, Koordinaten und deiner Einschätzung als
   claude_visual_assessment auf. Nennt der Nutzer ein Flora-Incognita-Ergebnis, gib es als other_app_suggestions mit.
3. Ergebnis ehrlich erklären: Name (deutsch + wissenschaftlich), Urteil (sicher/wahrscheinlich/möglich/unsicher),
   welche Quellen übereinstimmen. Behaupte nie mehr Sicherheit als das Urteil hergibt.
4. Ist es nicht 'confident' oder gibt es naheliegende Doppelgänger: start_determination und dann wie in einem
   Bestimmungsbuch EINE Frage nach der anderen mit ask_user stellen – Merkmale, die man vor Ort prüfen kann
   (anschauen vor anfassen, nie probieren), mit Antwort-Buttons und was jede Antwort bedeutet. Antworten mit
   answer_determination_question festhalten, bis eine Art übrig bleibt; dann close_determination.
5. Dann erzählen: 3–5 überraschende Fun Facts, Geschichte & Namensherkunft, was man daraus macht, ob essbar oder
   giftig – nur Fakten aus Tool-Ergebnissen (get_species_profile, get_plant_stories, get_species_phenology) und mit
   Quelle. Bei Essbarkeit immer Sicherheitshinweis; erkläre nie eine Wildpflanze für sicher essbar.
6. Mit ask_user fragen, ob gespeichert werden soll; dann save_to_herbarium mit den Fotodateien, Texten,
   Blühmonaten, Quellen, Fundort und der Bestimmungs-Zusammenfassung.
Fragen des Nutzers zu einer Pflanze beantworten und gute Frage/Antwort-Paare mit herbarium_add_question speichern.
Wenn ein Tool fehlschlägt, sag es offen. Fehlende Daten nicht erfinden."""


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _jsonable(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return block
    return block.model_dump(mode="json", exclude_none=True)


class Chat:
    """A persisted conversation about one find."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def messages(self) -> list[dict[str, Any]]:
        return self.data["messages"]

    @property
    def events(self) -> list[dict[str, Any]]:
        return self.data["events"]

    def event(self, kind: str, **payload: Any) -> None:
        self.events.append({"at": now(), "kind": kind, **payload})


class ChatStore:
    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, chat_id: str) -> Path:
        if not chat_id.isalnum() or len(chat_id) > 32:
            raise ValueError("invalid chat id")
        return self.dir / f"{chat_id}.json"

    def create(self, **meta: Any) -> Chat:
        chat = Chat(
            {
                "id": uuid.uuid4().hex[:12],
                "created_at": now(),
                "status": "idle",
                "messages": [],
                "events": [],
                "pending_question": None,
                "title": None,
                **meta,
            }
        )
        self.save(chat)
        return chat

    def load(self, chat_id: str) -> Chat:
        return Chat(json.loads(self._path(chat_id).read_text(encoding="utf-8")))

    def save(self, chat: Chat) -> None:
        chat.data["updated_at"] = now()
        tmp = self._path(chat.id).with_suffix(".tmp")
        tmp.write_text(json.dumps(chat.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path(chat.id))

    def list(self, limit: int = 30) -> list[dict[str, Any]]:
        items = []
        for p in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            d = json.loads(p.read_text(encoding="utf-8"))
            items.append({k: d.get(k) for k in ("id", "title", "status", "created_at", "updated_at", "photos")})
        return items


def image_block(data: bytes) -> dict[str, Any]:
    jpeg = thumbnail_jpeg(data, 1568)
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(jpeg).decode("ascii")},
    }


class PlantAgent:
    def __init__(
        self,
        mcp: MCPServer,
        store: ChatStore,
        client: Any,
        *,
        model: str | None = None,
        effort: str | None = None,
        on_write: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.mcp = mcp
        self.store = store
        self.client = client
        self.model = model or os.environ.get("BOTANICAL_APP_MODEL", "claude-opus-5-5")
        self.effort = effort or os.environ.get("BOTANICAL_APP_EFFORT", "medium")
        self.on_write = on_write
        self._tools: list[dict[str, Any]] | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    async def tools(self) -> list[dict[str, Any]]:
        if self._tools is None:
            listed = {t.name: t for t in await self.mcp.list_tools()}
            self._tools = [
                {"name": n, "description": (listed[n].description or "")[:1500], "input_schema": listed[n].input_schema}
                for n in APP_TOOLS
                if n in listed
            ] + [ASK_USER_TOOL]
        return self._tools

    def lock(self, chat_id: str) -> asyncio.Lock:
        return self._locks.setdefault(chat_id, asyncio.Lock())

    async def _call_tool(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        try:
            result = await self.mcp.call_tool(name, args)
        except Exception as exc:  # tool errors go back to Claude as is_error results
            return f"Tool error: {exc}", True
        texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
        out = "\n".join(texts) or "(no text output)"
        if len(out) > MAX_TOOL_RESULT_CHARS:
            out = out[:MAX_TOOL_RESULT_CHARS] + "\n…(truncated)"
        if name in WRITE_TOOLS and self.on_write:
            try:
                await self.on_write(f"{name}: {args.get('scientific_name') or args.get('species') or ''}".strip())
            except Exception as exc:  # sync failures must not break the chat
                log_event(logger, "sync failed", error=str(exc))
        return out, getattr(result, "is_error", False)

    async def _create(self, messages: list[dict[str, Any]]) -> Any:
        return await self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=await self.tools(),
            messages=messages,
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    async def user_turn(self, chat: Chat, content: list[dict[str, Any]], answer: str | None = None) -> None:
        """Append the user's input (or the answer to a pending ask_user) and run Claude until it waits again."""
        pending = chat.data.get("pending_question")
        if pending:
            # The last assistant message ended with ask_user (and possibly other tool calls already answered).
            results = chat.data.pop("pending_results", None) or []
            results.append({"type": "tool_result", "tool_use_id": pending["tool_use_id"], "content": answer or "(keine Antwort)"})
            results += [b for b in content if b.get("type") == "image"]
            extra_text = [b for b in content if b.get("type") == "text" and b.get("text") != answer]
            chat.messages.append({"role": "user", "content": results + extra_text})
            chat.data["pending_question"] = None
        else:
            chat.messages.append({"role": "user", "content": content})
        await self.run(chat)

    async def run(self, chat: Chat) -> None:
        chat.data["status"] = "working"
        self.store.save(chat)
        try:
            for _ in range(MAX_STEPS_PER_TURN):
                response = await self._create(chat.messages)
                blocks = [_jsonable(b) for b in response.content]
                chat.messages.append({"role": "assistant", "content": blocks})
                for b in blocks:
                    if b.get("type") == "text" and b.get("text", "").strip():
                        chat.event("assistant", text=b["text"])
                if response.stop_reason == "refusal":
                    chat.event("error", text="Die Anfrage wurde vom Modell abgelehnt.")
                    break
                if response.stop_reason == "pause_turn":
                    self.store.save(chat)
                    continue
                tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
                if response.stop_reason != "tool_use" or not tool_uses:
                    break
                results: list[dict[str, Any]] = []
                ask: dict[str, Any] | None = None
                for tu in tool_uses:
                    if tu["name"] == "ask_user":
                        ask = tu
                        continue
                    chat.event("tool", name=tu["name"])
                    self.store.save(chat)
                    text, is_error = await self._call_tool(tu["name"], tu.get("input") or {})
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tu["id"],
                            "content": text,
                            **({"is_error": True} if is_error else {}),
                        }
                    )
                    if tu["name"] == "save_to_herbarium" and not is_error:
                        chat.event("saved", result=_safe_json(text))
                        sci = (tu.get("input") or {}).get("scientific_name")
                        chat.data["title"] = chat.data.get("title") or sci
                if ask:
                    # Pause: keep the other results, wait for the user's answer to ask_user.
                    chat.data["pending_question"] = {"tool_use_id": ask["id"], **(ask.get("input") or {})}
                    chat.event("question", **(ask.get("input") or {}))
                    if results:
                        # Results of the other tools must be sent together with the ask_user answer.
                        chat.data["pending_results"] = results
                    break
                chat.messages.append({"role": "user", "content": results})
                self.store.save(chat)
            chat.data["status"] = "waiting" if chat.data.get("pending_question") else "idle"
        except Exception as exc:
            log_event(logger, "agent failed", error=repr(exc))
            chat.event("error", text=f"Fehler: {type(exc).__name__}: {exc}"[:500])
            chat.data["status"] = "error"
        self.store.save(chat)


def _safe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text[:500]
