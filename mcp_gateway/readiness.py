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
    probe_ready: bool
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
        probe_task = self._probe_admin(client, downstream)
        socket_task = self._probe_socket(downstream)
        (
            (probe_ready, status_code, probe_error),
            (
                mcp_reachable,
                mcp_error,
            ),
        ) = await asyncio.gather(probe_task, socket_task)
        errors = [item for item in (probe_error, mcp_error) if item is not None]
        return self._result(
            downstream.name,
            started,
            ready=probe_ready and mcp_reachable,
            probe_ready=probe_ready,
            mcp_reachable=mcp_reachable,
            status_code=status_code,
            error="+".join(errors) or None,
        )

    async def _probe_admin(
        self,
        client: httpx.AsyncClient,
        downstream: DownstreamSettings,
    ) -> tuple[bool, int | None, str | None]:
        try:
            response = await asyncio.wait_for(
                client.get(downstream.readiness_url),
                timeout=self._settings.readiness_timeout_seconds,
            )
        except (TimeoutError, httpx.TimeoutException):
            return False, None, "timeout"
        except httpx.HTTPError:
            return False, None, "unreachable"

        if response.status_code != 200:
            return False, response.status_code, "unhealthy_status"
        return True, response.status_code, None

    async def _probe_socket(
        self,
        downstream: DownstreamSettings,
    ) -> tuple[bool, str | None]:
        parsed = urlsplit(downstream.mcp_url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            await asyncio.wait_for(
                self._socket_probe(
                    parsed.hostname or "",
                    port,
                    self._settings.readiness_timeout_seconds,
                ),
                timeout=self._settings.readiness_timeout_seconds,
            )
        except TimeoutError:
            return False, "mcp_timeout"
        except OSError:
            return False, "mcp_unreachable"
        return True, None

    @staticmethod
    async def _default_socket_probe(host: str, port: int, timeout: float) -> None:
        del timeout
        reader, writer = await asyncio.open_connection(host, port)
        del reader
        writer.close()
        await writer.wait_closed()

    @staticmethod
    def _result(
        name: str,
        started: float,
        *,
        ready: bool = False,
        probe_ready: bool = False,
        mcp_reachable: bool = False,
        status_code: int | None = None,
        error: str | None = None,
    ) -> DownstreamReadiness:
        return DownstreamReadiness(
            name=name,
            ready=ready,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            probe_ready=probe_ready,
            mcp_reachable=mcp_reachable,
            status_code=status_code,
            error=error,
        )
