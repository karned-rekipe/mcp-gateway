from __future__ import annotations

from typing import Any

import pytest
from fastmcp.client.transports import StreamableHttpTransport

from mcp_gateway.composition import _client_factory, _strict_http_client_factory
from mcp_gateway.config import DownstreamSettings
from mcp_gateway.request_context import (
    forwarded_headers,
    reset_request_id,
    set_request_id,
)


def test_only_identity_tenant_and_trace_headers_are_forwarded(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        "mcp_gateway.request_context.get_http_headers",
        lambda include_all: {
            "Authorization": "Bearer token-value",
            "Cookie": "session=must-not-leak",
            "Connection": "keep-alive",
            "X-Tenant-URI": "foyer-demo",
            "X-Tenant-ID": "tenant-id",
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
        "x-tenant-id": "tenant-id",
        "x-tenant-uri": "foyer-demo",
    }


def test_generated_request_id_is_forwarded_to_http_transport(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        "mcp_gateway.request_context.get_http_headers",
        lambda include_all: {"X-Tenant-URI": "foyer-demo"},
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
        "x-tenant-uri": "foyer-demo",
    }


def test_request_id_is_created_outside_http_context(monkeypatch: Any) -> None:
    def no_context(include_all: bool) -> dict[str, str]:
        raise RuntimeError("no request")

    monkeypatch.setattr("mcp_gateway.request_context.get_http_headers", no_context)

    headers = forwarded_headers()

    assert set(headers) == {"x-request-id"}
    assert headers["x-request-id"]


@pytest.mark.asyncio
async def test_http_client_discards_transport_merged_headers() -> None:
    factory = _strict_http_client_factory(
        {
            "authorization": "Bearer allowed-token",
            "x-tenant-uri": "foyer-demo",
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
    assert request.headers["x-tenant-uri"] == "foyer-demo"
    assert request.headers["x-request-id"] == "request-123"
    assert "cookie" not in request.headers
    assert "x-forwarded-for" not in request.headers
