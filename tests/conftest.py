from __future__ import annotations

import pytest
from fastmcp import FastMCP

from mcp_gateway.config import GatewaySettings


@pytest.fixture
def settings() -> GatewaySettings:
    return GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_DISABLED": "true",
            "MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS": "0.2",
            "MCP_GATEWAY_READY_TIMEOUT_SECONDS": "0.1",
        }
    )


def make_domain_server(domain: str) -> FastMCP:
    server = FastMCP(domain)

    @server.tool(name="shared_action")
    def shared_action(value: str) -> dict[str, str]:
        """Return the owning domain and supplied value."""

        return {"domain": domain, "value": value}

    @server.resource(f"rekipe://{domain}/summary", name="summary")
    def summary() -> str:
        return f"{domain} summary"

    @server.prompt(name="help")
    def help_prompt() -> str:
        return f"Help for {domain}"

    return server
