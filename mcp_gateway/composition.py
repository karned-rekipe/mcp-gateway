"""FastMCP composition of Rekipe domain servers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import httpx
from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.middleware import AuthMiddleware
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider

from mcp_gateway import __version__
from mcp_gateway.auth import authorize_gateway_component, build_auth_provider
from mcp_gateway.concurrency import ConcurrencyMiddleware
from mcp_gateway.config import DownstreamSettings, GatewaySettings
from mcp_gateway.logging_security import install_fastmcp_log_redaction
from mcp_gateway.observability import AuditMiddleware
from mcp_gateway.readiness import ReadinessChecker
from mcp_gateway.request_context import forwarded_headers

ClientFactory = Callable[[], ProxyClient[Any]]


def build_gateway(
    settings: GatewaySettings,
    *,
    targets: Mapping[str, object] | None = None,
) -> FastMCP:
    """Compose enabled downstreams under deterministic namespaces."""

    install_fastmcp_log_redaction()
    middleware = [AuditMiddleware(), ConcurrencyMiddleware(settings.max_concurrency)]
    if settings.auth.enabled:
        middleware.insert(0, AuthMiddleware(auth=authorize_gateway_component))
    gateway = FastMCP(
        "Rekipe MCP Gateway",
        instructions=(
            "Unified access to Rekipe Recipe, Recipe Creator, Meal Planner, "
            "Shopping and Media MCP servers. Component prefixes identify the "
            "owning domain."
        ),
        version=__version__,
        auth=build_auth_provider(
            settings.auth,
            enabled_domains={item.name for item in settings.downstreams},
        ),
        middleware=middleware,
        mask_error_details=True,
    )

    @gateway.tool(name="platform_readiness")
    async def platform_readiness() -> dict[str, object]:
        """Report bounded operational readiness for every enabled Rekipe domain."""

        return (await ReadinessChecker(settings).check()).as_dict()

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
            allowed_headers = forwarded_headers()
            transport = StreamableHttpTransport(
                target,
                headers=allowed_headers,
                httpx_client_factory=_strict_http_client_factory(allowed_headers),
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


def _strict_http_client_factory(
    allowed_headers: Mapping[str, str],
) -> Callable[..., httpx.AsyncClient]:
    """Discard transport-merged headers and keep the gateway allowlist."""

    def create_client(**kwargs: Any) -> httpx.AsyncClient:
        timeout = kwargs.get("timeout") or httpx.Timeout(30.0, read=300.0)
        auth = kwargs.get("auth")
        client_kwargs: dict[str, Any] = {
            "headers": dict(allowed_headers),
            "timeout": timeout,
        }
        if auth is not None:
            client_kwargs["auth"] = auth
        return httpx.AsyncClient(
            **client_kwargs,
        )

    return create_client
