from __future__ import annotations

from typing import Any

import pytest
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth import AccessToken

from mcp_gateway.composition import _client_factory, _strict_http_client_factory
from mcp_gateway.config import DownstreamSettings
from mcp_gateway.request_context import (
    forwarded_headers,
    reset_request_id,
    set_request_id,
)

TENANT_ID = "fc880718-cfc4-57e4-b7c5-2ceaad4199af"
MEMBERSHIP_ID = "8ec10692-f31b-5aba-9771-1b9da653c33e"


def _access_token() -> AccessToken:
    return AccessToken(
        token="opaque",
        client_id="chat",
        scopes=["recipes:read"],
        claims={
            "sub": "user-1",
            "rekipe_tenants": {
                "schema_version": 1,
                "memberships": [
                    {
                        "tenant_id": TENANT_ID,
                        "membership_id": MEMBERSHIP_ID,
                        "roles": ["member"],
                        "version": 1,
                    }
                ],
            },
        },
    )


def test_only_identity_tenant_and_trace_headers_are_forwarded(monkeypatch: Any) -> None:
    monkeypatch.setattr("mcp_gateway.request_context.get_access_token", _access_token)
    monkeypatch.setattr(
        "mcp_gateway.request_context.get_http_headers",
        lambda include_all: {
            "Authorization": "Bearer token-value",
            "Cookie": "session=must-not-leak",
            "Connection": "keep-alive",
            "X-Rekipe-Tenant-Id": TENANT_ID,
            "X-Request-ID": "request-123",
            "Traceparent": "00-trace-parent",
            "Tracestate": "vendor=value",
            "X-Forwarded-For": "203.0.113.1",
        },
    )

    assert forwarded_headers() == {
        "authorization": "Bearer token-value",
        "traceparent": "00-trace-parent",
        "tracestate": "vendor=value",
        "x-request-id": "request-123",
        "x-rekipe-tenant-id": TENANT_ID,
    }


def test_generated_request_id_is_forwarded_to_http_transport(monkeypatch: Any) -> None:
    monkeypatch.setattr("mcp_gateway.request_context.get_access_token", _access_token)
    monkeypatch.setattr(
        "mcp_gateway.request_context.get_http_headers",
        lambda include_all: {"X-Rekipe-Tenant-Id": TENANT_ID},
    )
    token = set_request_id("generated-by-gateway")
    try:
        factory = _client_factory(
            DownstreamSettings(
                name="recipe",
                namespace="recipe",
                mcp_url="http://recipe:8001/mcp",
                readiness_url="http://recipe:9000/ready",
            ),
            target="http://recipe:8001/mcp",
            timeout_seconds=5,
        )
        client = factory()
    finally:
        reset_request_id(token)

    assert isinstance(client.transport, StreamableHttpTransport)
    assert client.transport.headers == {
        "x-request-id": "generated-by-gateway",
        "x-rekipe-tenant-id": TENANT_ID,
    }


def test_missing_identity_is_fail_closed_outside_http_context(monkeypatch: Any) -> None:
    def no_context(include_all: bool) -> dict[str, str]:
        raise RuntimeError("no request")

    monkeypatch.setattr("mcp_gateway.request_context.get_http_headers", no_context)

    monkeypatch.setattr("mcp_gateway.request_context.get_access_token", lambda: None)
    with pytest.raises(PermissionError, match="authentication_required"):
        forwarded_headers()


@pytest.mark.asyncio
async def test_http_client_discards_transport_merged_headers() -> None:
    factory = _strict_http_client_factory(
        {
            "authorization": "Bearer allowed-token",
            "x-rekipe-tenant-id": TENANT_ID,
            "x-request-id": "request-123",
        }
    )
    client = factory(
        headers={
            "authorization": "Bearer unfiltered-token",
            "cookie": "session=must-not-leak",
            "x-forwarded-for": "203.0.113.1",
        },
        auth=None,
        follow_redirects=True,
    )
    try:
        request = client.build_request("POST", "http://recipe:8001/mcp")
    finally:
        await client.aclose()

    assert request.headers["authorization"] == "Bearer allowed-token"
    assert request.headers["x-rekipe-tenant-id"] == TENANT_ID
    assert request.headers["x-request-id"] == "request-123"
    assert "cookie" not in request.headers
    assert "x-forwarded-for" not in request.headers
