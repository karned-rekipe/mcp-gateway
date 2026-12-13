"""Executable entry point for the Rekipe MCP gateway."""

from __future__ import annotations

import logging

import uvicorn

from mcp_gateway.app import build_app
from mcp_gateway.composition import build_gateway
from mcp_gateway.config import GatewaySettings
from mcp_gateway.logging_security import install_fastmcp_log_redaction
from mcp_gateway.readiness import ReadinessChecker

settings = GatewaySettings.from_env()
gateway = build_gateway(settings)
app = build_app(gateway, ReadinessChecker(settings))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    install_fastmcp_log_redaction()
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
