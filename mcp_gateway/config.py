"""Environment-backed gateway configuration."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from urllib.parse import urlsplit


class ConfigurationError(ValueError):
    """Raised when gateway configuration is unsafe or inconsistent."""


@dataclass(frozen=True, slots=True)
class DownstreamSettings:
    """Configuration of one domain MCP server."""

    name: str
    namespace: str
    mcp_url: str
    readiness_url: str


@dataclass(frozen=True, slots=True)
class AuthSettings:
    """OAuth resource-server settings for the public gateway endpoint."""

    enabled: bool
    public_base_url: str
    issuer_url: str | None
    jwks_uri: str | None
    audience: str
    required_role: str


@dataclass(frozen=True, slots=True)
class GatewaySettings:
    """Validated runtime settings."""

    host: str
    port: int
    request_timeout_seconds: float
    readiness_timeout_seconds: float
    max_concurrency: int
    auth: AuthSettings
    downstreams: tuple[DownstreamSettings, ...]

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GatewaySettings:
        values = os.environ if env is None else env
        enabled = _enabled_domains(values.get("MCP_GATEWAY_ENABLED_DOMAINS"))

        definitions = {
            "recipe": (
                "recipe",
                "http://127.0.0.1:8001/mcp",
                "http://127.0.0.1:9000/ready",
            ),
            "recipe_creator": (
                "recipe_creator",
                "http://127.0.0.1:8004/mcp",
                "http://127.0.0.1:9004/ready",
            ),
            "planning": (
                "planning",
                "http://127.0.0.1:8011/mcp",
                "http://127.0.0.1:9010/ready",
            ),
            "shopping": (
                "shopping",
                "http://127.0.0.1:8021/mcp",
                "http://127.0.0.1:9020/ready",
            ),
            "media": (
                "media",
                "http://127.0.0.1:8030/mcp",
                "http://127.0.0.1:8030/ready",
            ),
        }

        downstreams: list[DownstreamSettings] = []
        for name in ("recipe", "recipe_creator", "planning", "shopping", "media"):
            if name not in enabled:
                continue
            namespace, default_mcp_url, default_readiness_url = definitions[name]
            prefix = f"MCP_GATEWAY_{name.upper()}"
            mcp_url = values.get(f"{prefix}_URL", default_mcp_url)
            readiness_url = values.get(f"{prefix}_READY_URL", default_readiness_url)
            _validate_url(mcp_url, variable=f"{prefix}_URL")
            _validate_url(readiness_url, variable=f"{prefix}_READY_URL")
            downstreams.append(
                DownstreamSettings(
                    name=name,
                    namespace=namespace,
                    mcp_url=mcp_url,
                    readiness_url=readiness_url,
                )
            )

        request_timeout = _positive_float(
            values.get("MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS", "300"),
            variable="MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS",
        )
        readiness_timeout = _positive_float(
            values.get("MCP_GATEWAY_READY_TIMEOUT_SECONDS", "2"),
            variable="MCP_GATEWAY_READY_TIMEOUT_SECONDS",
        )
        port = _port(values.get("MCP_GATEWAY_PORT", "8051"))
        host = values.get("MCP_GATEWAY_HOST", "127.0.0.1")
        max_concurrency = _positive_int(
            values.get("MCP_GATEWAY_MAX_CONCURRENCY", "32"),
            variable="MCP_GATEWAY_MAX_CONCURRENCY",
        )
        auth = _auth_settings(values, host=host, port=port)

        return cls(
            host=host,
            port=port,
            request_timeout_seconds=request_timeout,
            readiness_timeout_seconds=readiness_timeout,
            max_concurrency=max_concurrency,
            auth=auth,
            downstreams=tuple(downstreams),
        )


def _auth_settings(
    values: Mapping[str, str],
    *,
    host: str,
    port: int,
) -> AuthSettings:
    disabled = _boolean(
        values.get("MCP_GATEWAY_AUTH_DISABLED", "false"),
        variable="MCP_GATEWAY_AUTH_DISABLED",
    )
    public_base_url = values.get(
        "MCP_GATEWAY_PUBLIC_BASE_URL",
        _default_public_base_url(host, port),
    ).rstrip("/")
    _validate_url(public_base_url, variable="MCP_GATEWAY_PUBLIC_BASE_URL")
    resource_url = f"{public_base_url}/mcp"

    issuer_url = values.get("MCP_GATEWAY_AUTH_ISSUER_URL")
    jwks_uri = values.get("MCP_GATEWAY_AUTH_JWKS_URI")
    required_role = values.get(
        "MCP_GATEWAY_AUTH_REQUIRED_ROLE",
        "rekipe:mcp-access",
    ).strip()
    audience = values.get("MCP_GATEWAY_AUTH_AUDIENCE", resource_url).strip()

    if disabled:
        environment = values.get("MCP_GATEWAY_ENVIRONMENT", "").strip().lower()
        if environment != "local" or host not in {"127.0.0.1", "::1", "localhost"}:
            raise ConfigurationError(
                "MCP_GATEWAY_AUTH_DISABLED is restricted to a loopback local environment"
            )
        return AuthSettings(
            enabled=False,
            public_base_url=public_base_url,
            issuer_url=issuer_url,
            jwks_uri=jwks_uri,
            audience=audience,
            required_role=required_role,
        )

    if not issuer_url:
        raise ConfigurationError(
            "MCP_GATEWAY_AUTH_ISSUER_URL is required when authentication is enabled"
        )
    if not jwks_uri:
        raise ConfigurationError(
            "MCP_GATEWAY_AUTH_JWKS_URI is required when authentication is enabled"
        )
    _validate_url(issuer_url, variable="MCP_GATEWAY_AUTH_ISSUER_URL")
    _validate_url(jwks_uri, variable="MCP_GATEWAY_AUTH_JWKS_URI")
    _require_https(issuer_url, variable="MCP_GATEWAY_AUTH_ISSUER_URL")
    _require_https_or_cluster_http(jwks_uri, variable="MCP_GATEWAY_AUTH_JWKS_URI")
    if not audience:
        raise ConfigurationError("MCP_GATEWAY_AUTH_AUDIENCE must not be empty")
    if not required_role:
        raise ConfigurationError("MCP_GATEWAY_AUTH_REQUIRED_ROLE must not be empty")

    return AuthSettings(
        enabled=True,
        public_base_url=public_base_url,
        issuer_url=issuer_url,
        jwks_uri=jwks_uri,
        audience=audience,
        required_role=required_role,
    )


def _enabled_domains(raw: str | None) -> frozenset[str]:
    known = frozenset({"recipe", "recipe_creator", "planning", "shopping", "media"})
    if raw is None:
        return known
    enabled = frozenset(part.strip().lower() for part in raw.split(",") if part.strip())
    unknown = enabled - known
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ConfigurationError(f"Unknown MCP gateway domain(s): {names}")
    if not enabled:
        raise ConfigurationError("At least one MCP gateway domain must be enabled")
    return enabled


def _validate_url(value: str, *, variable: str) -> None:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError(f"{variable} must be an absolute HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise ConfigurationError(f"{variable} must not contain credentials")
    if parsed.fragment:
        raise ConfigurationError(f"{variable} must not contain a fragment")
    try:
        parsed.port
    except ValueError as exc:
        raise ConfigurationError(f"{variable} contains an invalid port") from exc


def _positive_float(value: str, *, variable: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ConfigurationError(f"{variable} must be a number") from exc
    if not isfinite(parsed) or parsed <= 0:
        raise ConfigurationError(
            f"{variable} must be a finite number greater than zero"
        )
    return parsed


def _require_https(value: str, *, variable: str) -> None:
    if urlsplit(value).scheme != "https":
        raise ConfigurationError(
            f"{variable} must use HTTPS when authentication is enabled"
        )


def _require_https_or_cluster_http(value: str, *, variable: str) -> None:
    parsed = urlsplit(value)
    hostname = parsed.hostname or ""
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and hostname.endswith(".svc.cluster.local"):
        return
    raise ConfigurationError(
        f"{variable} must use HTTPS or an internal .svc.cluster.local HTTP URL"
    )


def _default_public_base_url(host: str, port: int) -> str:
    url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"http://{url_host}:{port}"


def _positive_int(value: str, *, variable: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigurationError(f"{variable} must be an integer") from exc
    if parsed <= 0:
        raise ConfigurationError(f"{variable} must be greater than zero")
    return parsed


def _boolean(value: str, *, variable: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{variable} must be a boolean")


def _port(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigurationError("MCP_GATEWAY_PORT must be an integer") from exc
    if not 1 <= parsed <= 65535:
        raise ConfigurationError("MCP_GATEWAY_PORT must be between 1 and 65535")
    return parsed
