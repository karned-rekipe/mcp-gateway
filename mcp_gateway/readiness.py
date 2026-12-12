"""Detailed downstream readiness without business calls."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from mcp_gateway.config import DownstreamSettings, GatewaySettings


@dataclass(frozen=True, slots=True)
class DownstreamReadiness:
    name: str
    ready: bool
    latency_ms: float
    mcp_reachable: bool
    status_code: int | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    status: str
    downstreams: tuple[DownstreamReadiness, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "downstreams": {
                item.name: {
                    key: value
                    for key, value in asdict(item).items()
                    if key != "name" and value is not None
                }
                for item in self.downstreams
            },
        }


ClientFactory = Callable[[], httpx.AsyncClient]
SocketProbe = Callable[[str, int, float], Awaitable[None]]


class ReadinessChecker:
    """Probe each enabled domain exactly once per readiness request."""

    def __init__(
        self,
        settings: GatewaySettings,
        *,
        client_factory: ClientFactory | None = None,
        socket_probe: SocketProbe | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory or self._default_client
        self._socket_probe = socket_probe or self._default_socket_probe

    async def check(self) -> ReadinessReport:
        async with self._client_factory() as client:
            results = await asyncio.gather(
                *(
                    self._probe(client, downstream)
                    for downstream in self._settings.downstreams
                )
            )
        status = "ready" if all(result.ready for result in results) else "degraded"
        return ReadinessReport(status=status, downstreams=tuple(results))

    def _default_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._settings.readiness_timeout_seconds,
            follow_redirects=False,
        )

    async def _probe(
        self,
        client: httpx.AsyncClient,
        downstream: DownstreamSettings,
    ) -> DownstreamReadiness:
        started = perf_counter()
        try:
            response = await client.get(downstream.readiness_url)
        except httpx.TimeoutException:
            return self._result(downstream.name, started, error="timeout")
        except httpx.HTTPError:
            return self._result(downstream.name, started, error="unreachable")

        probe_ready = response.status_code == 200
        if not probe_ready:
            return self._result(
                downstream.name,
                started,
                status_code=response.status_code,
                error="unhealthy_status",
            )

        parsed = urlsplit(downstream.mcp_url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            await self._socket_probe(
                parsed.hostname or "",
                port,
                self._settings.readiness_timeout_seconds,
            )
        except TimeoutError:
            return self._result(
                downstream.name,
                started,
                status_code=response.status_code,
                error="mcp_timeout",
            )
        except OSError:
            return self._result(
                downstream.name,
                started,
                status_code=response.status_code,
                error="mcp_unreachable",
            )

        return self._result(
            downstream.name,
            started,
            ready=True,
            mcp_reachable=True,
            status_code=response.status_code,
        )

    @staticmethod
    async def _default_socket_probe(host: str, port: int, timeout: float) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout,
        )
        del reader
        writer.close()
        await writer.wait_closed()

    @staticmethod
    def _result(
        name: str,
        started: float,
        *,
        ready: bool = False,
        mcp_reachable: bool = False,
        status_code: int | None = None,
        error: str | None = None,
    ) -> DownstreamReadiness:
        return DownstreamReadiness(
            name=name,
            ready=ready,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            mcp_reachable=mcp_reachable,
            status_code=status_code,
            error=error,
        )
