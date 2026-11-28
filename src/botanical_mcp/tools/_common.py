"""Shared helpers for tool modules."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from botanical_mcp.core.exceptions import BotanicalError, ProviderError


async def guard[R](awaitable: Awaitable[R]) -> R:
    """Turn anticipated errors into readable tool errors (never stack traces, never secrets)."""
    try:
        return await awaitable
    except ProviderError as exc:
        raise ToolError(f"Data source '{exc.provider}' failed: {exc.message}") from exc
    except BotanicalError as exc:
        raise ToolError(str(exc)) from exc


def sync_guard(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except BotanicalError as exc:
        raise ToolError(str(exc)) from exc


def dump(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json", exclude_none=True, by_alias=True)
    return obj
