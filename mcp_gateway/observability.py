"""Structured, non-sensitive MCP request logging."""

from __future__ import annotations

import asyncio
import json
import logging
from time import perf_counter
from typing import Any

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

from mcp_gateway.request_context import (
    incoming_headers,
    new_request_id,
    reset_request_id,
    set_request_id,
)

LOGGER = logging.getLogger("mcp_gateway.audit")
KNOWN_DOMAINS = (
    "recipe_creator",
    "planning",
    "shopping",
    "recipe",
    "media",
    "platform",
)


class AuditMiddleware(Middleware):
    """Log routing metadata without arguments, results or credentials."""

    async def on_message(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        headers = incoming_headers()
        request_id = headers.get("x-request-id") or new_request_id()
        token = set_request_id(request_id)
        component = _component_name(context)
        started = perf_counter()
        outcome = "success"
        try:
            result = await call_next(context)
            if getattr(result, "is_error", False):
                outcome = "error"
            return result
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except Exception:
            outcome = "error"
            raise
        finally:
            elapsed_ms = round((perf_counter() - started) * 1000, 3)
            LOGGER.info(
                json.dumps(
                    {
                        "component": component,
                        "domain": _domain(component),
                        "duration_ms": elapsed_ms,
                        "event": "mcp_gateway_request",
                        "method": context.method,
                        "outcome": outcome,
                        "request_id": request_id,
                    },
                    separators=(",", ":"),
                    sort_keys=True,
                )
            )
            reset_request_id(token)


def _component_name(context: MiddlewareContext[Any]) -> str | None:
    message = context.message
    params = getattr(message, "params", None) or message
    name = getattr(params, "name", None)
    if isinstance(name, str):
        domain = _component_domain(name)
        if domain is not None:
            return f"{domain}_component"
        return "unknown_component"
    uri = getattr(params, "uri", None)
    return "resource" if uri is not None else None


def _domain(component: str | None) -> str | None:
    if component is None:
        return None
    return _component_domain(component)


def _component_domain(name: str) -> str | None:
    return next(
        (domain for domain in KNOWN_DOMAINS if name.startswith(f"{domain}_")),
        None,
    )
