"""Finds (one scan = one find) and the optional AI follow-up questions.

A find is plain JSON: photos, location, the identification result and the user's choice. Claude is only
called when the user asks a question in the find's question field – everything else is deterministic.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from botanical_mcp.core.logging import get_logger
from botanical_mcp.services.image_processing import thumbnail_jpeg

logger = get_logger("app.finds")

ORGAN_DE = {
    "flower": "Blüte",
    "leaf": "Blatt",
    "fruit": "Frucht",
    "bark": "Rinde/Stängel",
    "habit": "ganze Pflanze",
    "auto": "unbekannt",
    "other": "Sonstiges",
}

ASK_SYSTEM = """Du bist der botanische Begleiter in der persönlichen Pflanzen-App des Nutzers. Er hat Botanik studiert,
ist gerade unterwegs und stellt eine Rückfrage zu einem Fund. Antworte auf Deutsch, kurz und handyfreundlich
(höchstens ~150 Wörter, kurze Absätze, **fett** und Aufzählungen ok, keine Tabellen, keine Überschriften).

Du bekommst die Fotos, das Bestimmungsergebnis der Erkennungsdienste (mit Urteil sicher/wahrscheinlich/möglich/unsicher)
und Steckbrief-Auszüge mit Quellen. Stütze dich darauf und nenne die Quelle, wenn du daraus zitierst. Allgemeines
botanisches Wissen ist ok, kennzeichne aber Unsicherheit. Behaupte nie mehr Sicherheit, als das Urteil hergibt.
Geht es um die Bestimmung, nenne konkrete Merkmale, die man vor Ort prüfen kann, oder welches Foto weiterhilft.
Erkläre nie eine Wildpflanze für sicher essbar; weise bei Essbarkeit/Giftigkeit immer auf Doppelgänger hin."""


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class FindStore:
    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, find_id: str) -> Path:
        if not find_id.isalnum() or len(find_id) > 32:
            raise ValueError("invalid find id")
        return self.dir / f"{find_id}.json"

    def create(self, **data: Any) -> dict[str, Any]:
        find = {
            "id": uuid.uuid4().hex[:12],
            "created_at": now(),
            "photos": [],
            "identification": None,
            "chosen": None,
            "saved": None,
            "qa": [],
            **data,
        }
        self.save(find)
        return find

    def load(self, find_id: str) -> dict[str, Any]:
        return json.loads(self._path(find_id).read_text(encoding="utf-8"))

    def save(self, find: dict[str, Any]) -> None:
        find["updated_at"] = now()
        tmp = self._path(find["id"]).with_suffix(".tmp")
        tmp.write_text(json.dumps(find, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path(find["id"]))

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        items = []
        for p in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            d = json.loads(p.read_text(encoding="utf-8"))
            top = ((d.get("identification") or {}).get("candidates") or [{}])[0]
            items.append(
                {
                    "id": d["id"],
                    "created_at": d.get("created_at"),
                    "photo": (d.get("photos") or [{}])[0].get("name"),
                    "title": (d.get("chosen") or {}).get("scientific_name") or top.get("scientific_name"),
                    "common_name": (d.get("chosen") or {}).get("common_name") or (top.get("common_names") or [None])[0],
                    "verdict": (d.get("chosen") or {}).get("verdict") or top.get("verdict"),
                    "saved": bool(d.get("saved")),
                    "questions": len(d.get("qa") or []),
                }
            )
        return items


def compact_identification(result: dict[str, Any]) -> dict[str, Any]:
    """Only what the app shows (the full result is large)."""
    cands = []
    for c in result.get("candidates", []):
        geo = c.get("geography") or {}
        cands.append(
            {
                "scientific_name": (c.get("name_resolution") or {}).get("accepted_canonical_name") or c["scientific_name"],
                "accepted_name": c.get("accepted_name"),
                "common_names": c.get("common_names", [])[:3],
                "family": c.get("family"),
                "gbif_key": c.get("gbif_key"),
                "verdict": c["verdict"],
                "evidence_score": round(c["evidence_score"], 2),
                "supporting_providers": c.get("supporting_providers", []),
                "provider_scores": c.get("provider_scores", {}),
                "local_records": geo.get("local_records"),
                "explanation": c.get("explanation", [])[:4],
            }
        )
    runs = [
        {"provider": r["provider"], "status": r["status"], "error": r.get("error")}
        for r in result.get("provider_runs", [])
        if r.get("provider") != "user_hint"
    ]
    return {
        "verdict": result.get("overall_verdict"),
        "summary": result.get("summary"),
        "candidates": cands,
        "engines": runs,
        "image_issues": [w for w in result.get("warnings", []) if w.startswith("image ")],
        "at": now(),
    }


def missing_organs(photos: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Which detail photos would still help (like Flora Incognita asking for a leaf photo)."""
    have = {p.get("organ") for p in photos}
    out = []
    for organ, label in (
        ("flower", "Blüte"),
        ("leaf", "Blatt"),
        ("fruit", "Frucht"),
        ("habit", "ganze Pflanze"),
        ("bark", "Stängel/Rinde"),
    ):
        if organ not in have:
            out.append({"organ": organ, "label": label})
    return out


class Asker:
    """One Claude call per question – no tool loop, no long chat history."""

    def __init__(self, client: Any = None, model: str | None = None) -> None:
        self.client = client
        self.model = model or os.environ.get("BOTANICAL_ASK_MODEL") or os.environ.get("BOTANICAL_APP_MODEL", "claude-opus-5-5")

    @property
    def enabled(self) -> bool:
        return self.client is not None

    async def ask(
        self,
        question: str,
        *,
        find: dict[str, Any],
        photos: list[bytes],
        card: dict[str, Any],
    ) -> str:
        ident = find.get("identification") or {}
        chosen = find.get("chosen")
        lines = [
            f"Fund vom {find.get('created_at', '')[:10]}"
            + (
                f", Standort {find['location']['latitude']:.3f}, {find['location']['longitude']:.3f}"
                if find.get("location")
                else ""
            ),
            f"Gesamturteil der Bestimmung: {ident.get('verdict')}",
            "Kandidaten (Evidenz-Score des Servers, nicht Wahrscheinlichkeit):",
        ]
        for c in ident.get("candidates", [])[:5]:
            names = ", ".join(c.get("common_names") or [])
            by = ", ".join(c["supporting_providers"])
            lines.append(f"- {c['scientific_name']} ({names}) – {c['verdict']}, Score {c['evidence_score']}, Quellen: {by}")
        if chosen:
            lines.append(f"Der Nutzer hat gewählt: {chosen['scientific_name']}")
        for p in find.get("photos", []):
            lines.append(f"Foto: Organ {ORGAN_DE.get(p.get('organ') or 'auto', p.get('organ'))}")
        lines.append("\nSteckbrief-Auszüge:\n" + json.dumps(card, ensure_ascii=False)[:9000])
        if find.get("qa"):
            lines.append("\nFrühere Fragen zu diesem Fund:")
            for qa in find["qa"][-4:]:
                lines.append(f"F: {qa['question']}\nA: {qa['answer'][:600]}")
        content: list[dict[str, Any]] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(thumbnail_jpeg(data, 1024)).decode("ascii"),
                },
            }
            for data in photos[:3]
        ]
        content.append({"type": "text", "text": "\n".join(lines) + f"\n\nFrage des Nutzers: {question}"})
        response = await self.client.beta.messages.create(
            model=self.model,
            max_tokens=1500,
            system=ASK_SYSTEM,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        text = "\n".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        if getattr(response, "stop_reason", None) == "refusal" or not text:
            return "Darauf konnte ich keine Antwort geben."
        return text
