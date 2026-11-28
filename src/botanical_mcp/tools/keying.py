"""Interactive determination tools (dichotomous-key style follow-up questions)."""

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.services.keying import load_traits
from botanical_mcp.tools._common import guard, sync_guard

WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    k = app.keying

    @mcp.tool(annotations=WRITE)
    async def start_determination(
        candidates: Annotated[
            list[dict[str, Any]] | list[str],
            Field(description="Candidate species – e.g. the `candidates` from identify_plant, or plain scientific names"),
        ],
        photos: list[str] | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        observations: Annotated[
            dict[str, str] | None, Field(description="Traits already known, e.g. {'growth_form': 'kriechend', 'colour': 'weiß'}")
        ] = None,
        add_lookalikes: Annotated[bool, Field(description="Add species often confused with the top candidate")] = True,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Start an interactive determination like a classical identification key ("Bestimmungsschlüssel").

        Use whenever identify_plant is not 'confident' or the user wants to determine a plant step by step
        (e.g. which clover species). Returns the remaining candidates, sourced differential sheets (morphology
        texts, local flowering months, nearby records) and a catalogue of field-checkable traits. Then ask the
        user ONE question at a time that best separates the candidates and that they can check on the spot,
        stating what each answer would mean. Record each answer with answer_determination_question.
        """
        return await guard(
            k.start(
                candidates,
                photos=photos,
                latitude=latitude,
                longitude=longitude,
                observations=observations,
                language=language or app.settings.language,
                add_lookalikes=add_lookalikes,
            )
        )

    @mcp.tool(annotations=WRITE)
    async def answer_determination_question(
        session_id: str,
        question: Annotated[str, Field(description="The question as asked")],
        answer: Annotated[str, Field(description="The user's answer, in their words")],
        trait: Annotated[str | None, Field(description="Trait id from the catalogue, e.g. 'growth_form'")] = None,
        eliminated: Annotated[
            list[str] | None, Field(description="Candidates this answer rules out (exact names from remaining_candidates)")
        ] = None,
        favoured: Annotated[list[str] | None, Field(description="Candidates this answer supports")] = None,
        reasoning: Annotated[str | None, Field(description="Why – which source/feature")] = None,
    ) -> dict[str, Any]:
        """Record the user's answer to a determination question and which candidates it eliminates or favours.

        Only eliminate a candidate when the answer clearly contradicts a documented feature; if unsure, keep it.
        Returns the updated state and what to ask next.
        """
        return await guard(
            k.answer(
                session_id,
                question=question,
                answer=answer,
                trait=trait,
                eliminated=eliminated,
                favoured=favoured,
                reasoning=reasoning,
            )
        )

    @mcp.tool(annotations=WRITE)
    def add_determination_candidate(session_id: str, scientific_name: str, reason: str) -> dict[str, Any]:
        """Add a species to an open determination (e.g. when the answers point to something not yet considered)."""
        return sync_guard(k.add_candidate, session_id, scientific_name, reason)

    @mcp.tool(annotations=WRITE)
    def close_determination(
        session_id: str,
        result: Annotated[str | None, Field(description="Determined scientific name, or null if abandoned")] = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Close a determination with its result. Then save the find with save_to_herbarium."""
        return sync_guard(k.close, session_id, result=result, note=note)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def get_determination(session_id: str | None = None) -> dict[str, Any]:
        """Show an ongoing determination (or list open ones if no id) – to continue later, e.g. back at the plant."""
        if not session_id:
            return {"open_sessions": k.list_open()}
        s = sync_guard(k.load, session_id)
        return await guard(k._brief(s, with_sheets=False))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def field_trait_catalogue(language: str | None = None) -> dict[str, Any]:
        """Catalogue of traits a person can check in the field (growth form, stem, leaves, flowers, fruits, site)."""
        return load_traits(language or app.settings.language)
