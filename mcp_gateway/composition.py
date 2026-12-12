"""FastMCP composition of Rekipe domain servers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider

from mcp_gateway import __version__
from mcp_gateway.auth import build_auth_provider
from mcp_gateway.concurrency import ConcurrencyMiddleware
from mcp_gateway.config import DownstreamSettings, GatewaySettings
from mcp_gateway.observability import AuditMiddleware
from mcp_gateway.request_context import forwarded_headers

ClientFactory = Callable[[], ProxyClient[Any]]


def build_gateway(
    settings: GatewaySettings,
    *,
    targets: Mapping[str, object] | None = None,
) -> FastMCP:
    """Compose enabled downstreams under deterministic namespaces."""

    gateway = FastMCP(
        "Rekipe MCP Gateway",
        instructions=(
            "Unified access to Rekipe Recipe, Meal Planner and Shopping MCP "
            "servers. Component prefixes identify the owning domain."
        ),
        version=__version__,
        auth=build_auth_provider(settings.auth),
        middleware=[AuditMiddleware(), ConcurrencyMiddleware(settings.max_concurrency)],
        mask_error_details=True,
    )
    overrides = targets or {}
    for downstream in settings.downstreams:
        target = overrides.get(downstream.name, downstream.mcp_url)
        provider = ProxyProvider(
            _client_factory(
                downstream,
                target=target,
                timeout_seconds=settings.request_timeout_seconds,
            )
        )
        gateway.add_provider(provider, namespace=downstream.namespace)
    return gateway


def _client_factory(
    downstream: DownstreamSettings,
    *,
    target: object,
    timeout_seconds: float,
) -> ClientFactory:
    if isinstance(target, str):

        def create_http_client() -> ProxyClient[Any]:
            transport = StreamableHttpTransport(
                target,
                headers=forwarded_headers(),
            )
            return ProxyClient(
                transport,
                name=f"rekipe-{downstream.name}-proxy",
                timeout=timeout_seconds,
                init_timeout=timeout_seconds,
            )

        return create_http_client

    def create_client() -> ProxyClient[Any]:
        return ProxyClient(
            target,
            name=f"rekipe-{downstream.name}-proxy",
            timeout=timeout_seconds,
            init_timeout=timeout_seconds,
        )

    return create_client
