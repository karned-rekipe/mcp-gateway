"""Safe request context forwarded across the gateway boundary."""

from __future__ import annotations

from contextvars import ContextVar, Token
from uuid import uuid4

from fastmcp.server.dependencies import get_http_headers

FORWARDED_HEADER_NAMES = frozenset(
    {
        "authorization",
        "traceparent",
        "tracestate",
        "x-request-id",
        "x-tenant-id",
        "x-tenant-uri",
    }
)

_request_id: ContextVar[str | None] = ContextVar("mcp_gateway_request_id", default=None)


def incoming_headers() -> dict[str, str]:
    """Return request headers when called inside an HTTP MCP request."""

    try:
        return {key.lower(): value for key, value in get_http_headers(True).items()}
    except RuntimeError:
        return {}


def forwarded_headers() -> dict[str, str]:
    """Build the strict allowlist passed to a downstream MCP server."""

    headers = incoming_headers()
    forwarded = {
        name: headers[name]
        for name in FORWARDED_HEADER_NAMES
        if name in headers and headers[name]
    }
    request_id = _request_id.get() or forwarded.get("x-request-id") or new_request_id()
    forwarded["x-request-id"] = request_id
    return forwarded


def new_request_id() -> str:
    return str(uuid4())


def set_request_id(value: str) -> Token[str | None]:
    return _request_id.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    _request_id.reset(token)
