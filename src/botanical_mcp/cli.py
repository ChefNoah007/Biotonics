"""Command-line access to every MCP tool – handy for scripts, debugging and Claude Code sessions
where the MCP server is not registered.

    botanical-cli tools
    botanical-cli call get_species_profile '{"name": "Bellis perennis", "language": "de"}'
    botanical-cli health
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from botanical_mcp.core.logging import configure_logging
from botanical_mcp.server import build_server


async def _run(args: argparse.Namespace) -> int:
    mcp, app = build_server()
    app.herbarium.ensure()
    try:
        if args.command == "tools":
            for tool in await mcp.list_tools():
                first = (tool.description or "").strip().splitlines()[0]
                print(f"{tool.name:34s} {first}")
            return 0
        if args.command == "health":
            print(json.dumps(await app.providers.health(), indent=2))
            return 0
        arguments = json.loads(args.arguments) if args.arguments else {}
        try:
            result = await mcp.call_tool(args.tool, arguments)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        for block in result.content:
            if block.type == "text":
                print(block.text)
            else:
                print(f"[{block.type} content omitted]")
        return 0
    finally:
        await app.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="botanical-cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tools", help="list tools")
    sub.add_parser("health", help="check all providers")
    call = sub.add_parser("call", help="call a tool with JSON arguments")
    call.add_argument("tool")
    call.add_argument("arguments", nargs="?", default="{}")
    configure_logging("WARNING")
    sys.exit(asyncio.run(_run(parser.parse_args())))


if __name__ == "__main__":
    main()
