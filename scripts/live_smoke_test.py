"""Optional live check against the real public APIs (no keys needed). Not part of the test suite.

uv run python scripts/live_smoke_test.py [Scientific name]
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time

os.environ.setdefault("BOTANICAL_PROJECT_ROOT", tempfile.mkdtemp())
os.environ.setdefault("BOTANICAL_CACHE_ENABLED", "false")

from botanical_mcp.app import BotanicalApp


async def step(label: str, coro) -> object:
    started = time.monotonic()
    try:
        result = await coro
        status = "ok"
    except Exception as exc:
        result, status = None, f"FAILED: {exc}"
    print(f"{label:28s} {time.monotonic() - started:5.1f}s  {status}")
    return result


async def main(name: str) -> None:
    app = BotanicalApp()
    try:
        print("health:", [(h["provider"], h["status"]) for h in await app.providers.health()])
        res = await step("resolve (cross-check)", app.normalizer.resolve(name, cross_check=True))
        if res:
            print("   ", res.accepted_name, res.status.value, [(a.authority, a.status.value) for a in res.authorities])
        prof = await step("profile", app.species.profile(name, language="de"))
        if prof:
            print("    missing:", prof.missing_data, "\n    errors:", prof.provider_errors)
        await step("phenology", app.species.phenology(name, latitude=48.14, longitude=11.58))
        await step("similar species", app.species.similar_species(name))
        await step("literature", app.species.literature(name, limit=3))
        ranked = await step(
            "compare suggestions",
            app.orchestrator.identify(
                [], external_suggestions={"app": [{"scientific_name": name, "confidence": 0.9}]}, latitude=48.14, longitude=11.58
            ),
        )
        if ranked:
            print("   ", ranked.summary)
    finally:
        await app.aclose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "Bellis perennis"))
