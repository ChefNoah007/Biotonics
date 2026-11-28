"""Identification tools."""

from typing import Annotated, Any

from mcp.server.mcpserver import Image, MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from botanical_mcp.app import BotanicalApp
from botanical_mcp.services.image_processing import thumbnail_jpeg
from botanical_mcp.tools._common import dump, guard, sync_guard

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)


SuggestionList = Annotated[
    list[dict[str, Any]] | None,
    Field(description="List of {scientific_name, confidence (0..1, optional), common_name?, reasoning?}"),
]


def register(mcp: MCPServer, app: BotanicalApp) -> None:
    @mcp.tool(annotations=READ_ONLY)
    async def identify_plant(
        image_paths: Annotated[
            list[str] | None,
            Field(description="Local photo paths or file names in the herbarium inbox (max 5 photos of ONE plant)"),
        ] = None,
        image_urls: Annotated[list[str] | None, Field(description="Public http(s) image URLs (SSRF-checked)")] = None,
        images_base64: Annotated[list[str] | None, Field(description="Base64 images (for programmatic clients)")] = None,
        organs: Annotated[
            list[str] | None, Field(description="Organ per image, same order: leaf, flower, fruit, bark, habit, other, auto")
        ] = None,
        latitude: float | None = None,
        longitude: float | None = None,
        claude_visual_assessment: Annotated[
            SuggestionList,
            Field(
                description="YOUR OWN visual identification if you can see the photo, e.g. "
                "[{'scientific_name': 'Bellis perennis', 'confidence': 0.7, 'reasoning': '...'}]. "
                "Counted as a non-independent opinion; it can never alone make a result 'confident'."
            ),
        ] = None,
        other_app_suggestions: Annotated[
            dict[str, list[dict[str, Any]]] | None,
            Field(
                description="Results the user got elsewhere, keyed by source, e.g. "
                "{'flora_incognita_app': [{'scientific_name': 'Bellis perennis', 'confidence': 0.95}]}"
            ),
        ] = None,
        engines: Annotated[list[str] | None, Field(description="Restrict to engines: plantid, plantnet")] = None,
        include_health: Annotated[bool, Field(description="Plant.id health/disease check (extra credits)")] = False,
        max_candidates: int = 5,
        language: Annotated[str | None, Field(description="Language for common names, e.g. 'de'")] = None,
    ) -> dict[str, Any]:
        """Identify a plant from 1–5 photos of the same individual using all available engines concurrently.

        Workflow: validate photos (size, quality, EXIF) → query Plant.id and Pl@ntNet in parallel → normalise
        all names against the GBIF backbone (synonyms merged) → check geographic plausibility with GBIF records
        (coordinates from arguments or the photo's GPS) → evidence-based ranking.

        Read the result carefully: `provider_scores` are raw and NOT comparable between engines;
        `evidence_score` and `verdict` (confident/probable/possible/uncertain) are this server's own assessment.
        `provider_runs` shows engines that failed or are not configured. Never present an 'uncertain' or
        'possible' result as a definitive identification; suggest which extra photo (flower, leaf underside,
        fruit…) would resolve the ambiguity. Without API keys you can still rank your own visual assessment
        and other app suggestions.
        """
        images = await guard(app.load_images(paths=image_paths, urls=image_urls, base64_images=images_base64, organs=organs))
        external: dict[str, list[dict[str, Any]]] = dict(other_app_suggestions or {})
        if claude_visual_assessment:
            external["claude_visual"] = claude_visual_assessment
        result = await guard(
            app.orchestrator.identify(
                images,
                latitude=latitude,
                longitude=longitude,
                engines=engines,
                external_suggestions=external,
                language=language or app.settings.language,
                include_health=include_health,
                max_candidates=max(1, min(max_candidates, 15)),
            )
        )
        return dump(result)

    @mcp.tool(annotations=READ_ONLY)
    async def compare_identifications(
        suggestions_by_source: Annotated[
            dict[str, list[dict[str, Any]]],
            Field(
                description="Candidate lists keyed by source, e.g. {'flora_incognita_app': [...], 'claude_visual': [...],"
                " 'friend': [...]}; each item {scientific_name, confidence?}"
            ),
        ],
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> dict[str, Any]:
        """Compare and rank identification suggestions from several sources WITHOUT sending images anywhere.

        Use when the user already has results (e.g. from the Flora Incognita app, a field guide or a friend) and
        wants to know which is most plausible: names are normalised (synonyms detected), agreement is measured
        and geographic plausibility checked against GBIF records.
        """
        result = await guard(
            app.orchestrator.identify(
                [], latitude=latitude, longitude=longitude, engines=[], external_suggestions=suggestions_by_source
            )
        )
        return dump(result)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False), structured_output=False)
    def view_photo(
        path: Annotated[str, Field(description="Inbox file name, herbarium-relative or absolute path")],
        max_side: Annotated[int, Field(description="Thumbnail size in px (256–1536)")] = 1024,
    ) -> list[Any]:
        """Show a local plant photo to you (Claude) together with its metadata (EXIF date, GPS, quality).

        Use this to look at photos in the herbarium inbox before identifying them, so you can add your own
        `claude_visual_assessment` and describe leaves, flowers and fruits you see.
        """
        src = sync_guard(app.herbarium.resolve_photo, path)
        data = src.read_bytes()
        from botanical_mcp.services.image_processing import prepare_image

        meta = sync_guard(
            prepare_image,
            data,
            source=f"file:{src.name}",
            max_bytes=app.settings.max_image_bytes,
            max_pixels=app.settings.max_image_pixels,
            max_side=256,
        ).metadata
        thumb = thumbnail_jpeg(data, max(256, min(max_side, 1536)))
        info = meta.model_dump(exclude_none=True, exclude={"sha256"})
        return [str(info), Image(data=thumb, format="jpeg")]
