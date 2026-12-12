"""Bound the number of concurrent requests crossing the gateway."""

from __future__ import annotations

import asyncio
from typing import Any

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext


class ConcurrencyMiddleware(Middleware):
    """Apply one process-wide concurrency limit to MCP messages."""

    def __init__(self, maximum: int) -> None:
        self._semaphore = asyncio.Semaphore(maximum)

    async def on_message(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        async with self._semaphore:
            return await call_next(context)
