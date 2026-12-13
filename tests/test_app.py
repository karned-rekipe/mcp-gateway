from __future__ import annotations

from typing import Any, cast

import httpx
import pytest

from mcp_gateway.app import build_app
from mcp_gateway.composition import build_gateway
from mcp_gateway.config import GatewaySettings
from mcp_gateway.readiness import ReadinessChecker, ReadinessReport


class StubReadinessChecker:
    def __init__(self, status: str) -> None:
        self._status = status

    async def check(self) -> ReadinessReport:
        return ReadinessReport(status=self._status, downstreams=())


@pytest.mark.asyncio
@pytest.mark.parametrize(("state", "status_code"), [("ready", 200), ("degraded", 503)])
async def test_operational_probes(
    settings: GatewaySettings,
    state: str,
    status_code: int,
) -> None:
    app = build_app(
        build_gateway(settings, targets={}),
        cast(ReadinessChecker, StubReadinessChecker(state)),
    )
    transport = httpx.ASGITransport(app=cast(Any, app))

    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        health = await client.get("/health")
        ready = await client.get("/ready")

    assert health.status_code == 200
    assert health.json()["service"] == "rekipe-mcp-gateway"
    assert ready.status_code == status_code
    assert ready.json() == {"status": state, "downstreams": {}}
