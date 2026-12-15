"""Safe request context forwarded across the gateway boundary."""

from __future__ import annotations

from contextvars import ContextVar, Token
import os
from uuid import uuid4

from fastmcp.server.dependencies import get_access_token, get_http_headers

from mcp_gateway.tenant_context import TenantContext, select_tenant_context

FORWARDED_HEADER_NAMES = frozenset(
    {
        "authorization",
        "traceparent",
        "tracestate",
        "x-request-id",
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
    tenant = validated_tenant_context()
    forwarded["x-rekipe-tenant-id"] = tenant.tenant_id
    return forwarded


def validated_tenant_context() -> TenantContext:
    token = get_access_token()
    if token is None:
        if (
            os.getenv("MCP_GATEWAY_AUTH_DISABLED", "").strip().lower()
            not in {"1", "true", "yes", "on"}
            or os.getenv("MCP_GATEWAY_ENVIRONMENT", "").strip().lower() != "local"
        ):
            raise PermissionError("authentication_required")
        tenant_id = os.getenv("REKIPE_TENANT_ID", "").strip()
        membership_id = os.getenv("REKIPE_MEMBERSHIP_ID", "").strip()
        context = select_tenant_context(
            {
                "sub": "local-dev",
                "rekipe_tenants": {
                    "schema_version": 1,
                    "memberships": [
                        {
                            "tenant_id": tenant_id,
                            "membership_id": membership_id,
                            "roles": ["admin"],
                            "version": 1,
                        }
                    ],
                },
            },
            tenant_id,
        )
        selected = incoming_headers().get("x-rekipe-tenant-id")
        if selected and selected != context.tenant_id:
            raise PermissionError("invalid_tenant")
        return context
    headers = incoming_headers()
    return select_tenant_context(
        token.claims,
        headers.get("x-rekipe-tenant-id"),
    )


def new_request_id() -> str:
    return str(uuid4())


def set_request_id(value: str) -> Token[str | None]:
    return _request_id.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    _request_id.reset(token)
