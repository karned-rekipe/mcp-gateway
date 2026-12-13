"""ASGI application exposing MCP and operational probes."""

from __future__ import annotations

from fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mcp_gateway import __version__
from mcp_gateway.readiness import ReadinessChecker


def build_app(gateway: FastMCP, readiness: ReadinessChecker) -> Starlette:
    app = gateway.http_app(path="/mcp", stateless_http=True)

    async def health(_: Request) -> JSONResponse:
        return JSONResponse(
            {
                "service": "rekipe-mcp-gateway",
                "status": "ok",
                "version": __version__,
            }
        )

    async def ready(_: Request) -> JSONResponse:
        report = await readiness.check()
        status_code = 200 if report.status == "ready" else 503
        return JSONResponse(report.as_dict(), status_code=status_code)

    app.routes.insert(0, Route("/health", endpoint=health, methods=["GET"]))
    app.routes.insert(1, Route("/ready", endpoint=ready, methods=["GET"]))
    return app
