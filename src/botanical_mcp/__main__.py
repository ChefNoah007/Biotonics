"""Entry point: ``botanical-mcp`` / ``python -m botanical_mcp``."""

from __future__ import annotations

import argparse
import os

from botanical_mcp.core.logging import configure_logging
from botanical_mcp.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(description="World Botanical Intelligence MCP server")
    parser.add_argument(
        "--transport", choices=["stdio", "streamable-http"], default=os.environ.get("BOTANICAL_TRANSPORT", "stdio")
    )
    parser.add_argument("--host", default=os.environ.get("BOTANICAL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BOTANICAL_PORT", "8000")))
    args = parser.parse_args()
    configure_logging(os.environ.get("BOTANICAL_LOG_LEVEL", "INFO"))
    mcp, _ = build_server()
    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
