from __future__ import annotations

import asyncio

import httpx
import pytest

from mcp_gateway.config import GatewaySettings
from mcp_gateway.readiness import ReadinessChecker


async def reachable_socket(_: str, __: int, ___: float) -> None:
    return None


@pytest.mark.asyncio
async def test_readiness_reports_each_downstream_and_degraded_state(
    settings: GatewaySettings,
) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 9000:
            return httpx.Response(200, json={"status": "ready"})
        if request.url.port == 9004:
            return httpx.Response(200, json={"status": "ready"})
        if request.url.port == 9010:
            return httpx.Response(503, json={"status": "not-ready"})
        if request.url.port == 8030:
            return httpx.Response(200, json={"status": "ready"})
        raise httpx.ConnectError("offline", request=request)

    transport = httpx.MockTransport(handler)
    checker = ReadinessChecker(
        settings,
        client_factory=lambda: httpx.AsyncClient(transport=transport),
        socket_probe=reachable_socket,
    )

    report = await checker.check()
    body = report.as_dict()

    assert report.status == "degraded"
    assert body["downstreams"]["recipe"]["ready"] is True  # type: ignore[index]
    assert body["downstreams"]["recipe"]["probe_ready"] is True  # type: ignore[index]
    assert body["downstreams"]["recipe"]["mcp_reachable"] is True  # type: ignore[index]
    assert body["downstreams"]["recipe_creator"]["ready"] is True  # type: ignore[index]
    assert body["downstreams"]["planning"] == {  # type: ignore[index]
        "ready": False,
        "latency_ms": body["downstreams"]["planning"]["latency_ms"],  # type: ignore[index]
        "probe_ready": False,
        "mcp_reachable": True,
        "status_code": 503,
        "error": "unhealthy_status",
    }
    assert body["downstreams"]["shopping"]["error"] == "unreachable"  # type: ignore[index]
    assert body["downstreams"]["shopping"]["mcp_reachable"] is True  # type: ignore[index]


@pytest.mark.asyncio
async def test_readiness_classifies_timeout(settings: GatewaySettings) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    checker = ReadinessChecker(
        settings,
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ),
        socket_probe=reachable_socket,
    )

    report = await checker.check()

    assert {item.error for item in report.downstreams} == {"timeout"}


@pytest.mark.asyncio
async def test_readiness_is_ready_when_every_domain_answers_200(
    settings: GatewaySettings,
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    checker = ReadinessChecker(
        settings,
        client_factory=lambda: httpx.AsyncClient(transport=transport),
        socket_probe=reachable_socket,
    )

    report = await checker.check()

    assert report.status == "ready"
    assert all(item.ready for item in report.downstreams)


@pytest.mark.asyncio
async def test_readiness_requires_the_mcp_listener(settings: GatewaySettings) -> None:
    async def unreachable_socket(_: str, __: int, ___: float) -> None:
        raise OSError("offline")

    checker = ReadinessChecker(
        settings,
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200))
        ),
        socket_probe=unreachable_socket,
    )

    report = await checker.check()

    assert report.status == "degraded"
    assert {item.error for item in report.downstreams} == {"mcp_unreachable"}
    assert all(item.probe_ready for item in report.downstreams)
    assert not any(item.mcp_reachable for item in report.downstreams)


@pytest.mark.asyncio
async def test_readiness_bounds_hanging_admin_and_socket_probes(
    settings: GatewaySettings,
) -> None:
    async def hanging_handler(_: httpx.Request) -> httpx.Response:
        await asyncio.Future()
        raise AssertionError("unreachable")

    async def hanging_socket(_: str, __: int, ___: float) -> None:
        await asyncio.Future()

    checker = ReadinessChecker(
        settings,
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(hanging_handler),
            timeout=None,
        ),
        socket_probe=hanging_socket,
    )

    report = await asyncio.wait_for(checker.check(), timeout=0.5)

    assert report.status == "degraded"
    assert {item.error for item in report.downstreams} == {"timeout+mcp_timeout"}
