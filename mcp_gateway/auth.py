"""OAuth 2.1 resource-server policy for the unified gateway."""

from __future__ import annotations

import time
from typing import Any

from fastmcp.server.auth import AccessToken, JWTVerifier, RemoteAuthProvider
from fastmcp.server.auth.authorization import AuthContext
from pydantic import AnyHttpUrl

from mcp_gateway.config import AuthSettings
from mcp_gateway.request_context import incoming_headers
from mcp_gateway.tenant_context import TenantContextError, select_tenant_context

_CLOCK_SKEW_SECONDS = 30
_DOMAIN_SCOPES = {
    "recipe": [
        "recipes:read",
        "recipes:write",
        "recipes:image:generate",
        "recipes:delete",
        "recipes:admin",
    ],
    "recipe_creator": [
        "recipe-agent:invoke",
        "recipes:write",
        "recipes:image:generate",
    ],
    "planning": ["planning:read", "planning:write", "planning:admin"],
    "shopping": ["shopping:read", "shopping:write", "shopping:admin"],
    "media": ["media:read", "media:write", "media:generate"],
    "platform": [],
}

_COMPONENT_SCOPE_POLICY = {
    "recipe_creator": frozenset(
        {"recipe-agent:invoke", "recipes:write", "recipes:image:generate"}
    ),
    "recipe": frozenset({"recipes:read"}),
    "planning": frozenset({"planning:read"}),
    "shopping": frozenset({"shopping:read"}),
    "media": frozenset({"media:generate"}),
    "platform": frozenset(),
}


class KeycloakJWTVerifier(JWTVerifier):
    """Verify Keycloak JWTs without changing their scopes or identity."""

    def __init__(self, *, required_role: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.required_role = required_role

    async def load_access_token(self, token: str) -> AccessToken | None:
        access_token = await super().load_access_token(token)
        if access_token is None:
            return None

        claims = access_token.claims
        now = int(time.time())
        if not _valid_expiration(claims.get("exp"), now):
            return None
        if not _valid_future_date(claims.get("nbf"), now + _CLOCK_SKEW_SECONDS):
            return None
        if not _valid_future_date(claims.get("iat"), now + _CLOCK_SKEW_SECONDS):
            return None
        if not _valid_subject(claims.get("sub")):
            return None
        if not _has_realm_role(claims, self.required_role):
            return None
        return access_token


def build_auth_provider(
    settings: AuthSettings,
    *,
    enabled_domains: set[str] | None = None,
) -> RemoteAuthProvider | None:
    """Build the gateway OAuth provider, or the explicit local bypass."""

    if not settings.enabled:
        return None
    if settings.issuer_url is None or settings.jwks_uri is None:
        raise RuntimeError("validated OAuth settings are incomplete")

    verifier = KeycloakJWTVerifier(
        jwks_uri=settings.jwks_uri,
        issuer=settings.issuer_url,
        audience=settings.audience,
        algorithm="RS256",
        required_role=settings.required_role,
    )
    domains = enabled_domains or set(_DOMAIN_SCOPES)
    scopes_supported = list(
        dict.fromkeys(
            scope
            for domain in sorted(domains)
            for scope in _DOMAIN_SCOPES.get(domain, [])
        )
    )
    return RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[AnyHttpUrl(settings.issuer_url)],
        base_url=settings.public_base_url,
        scopes_supported=scopes_supported,
        resource_name="Rekipe MCP Gateway",
    )


def authorize_gateway_component(context: AuthContext) -> bool:
    """Validate membership and apply a fail-closed domain policy to every component."""

    if context.token is None:
        return False
    try:
        select_tenant_context(
            context.token.claims,
            incoming_headers().get("x-rekipe-tenant-id"),
        )
    except TenantContextError:
        return False

    required = _required_component_scopes(context.component.name)
    return required is not None and required.issubset(context.token.scopes)


def _required_component_scopes(component_name: str) -> frozenset[str] | None:
    for domain in (
        "recipe_creator",
        "recipe",
        "planning",
        "shopping",
        "media",
        "platform",
    ):
        if component_name.startswith(f"{domain}_"):
            return _COMPONENT_SCOPE_POLICY[domain]
    return None


def _valid_future_date(value: Any, latest: int) -> bool:
    if value is None:
        return True
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and value <= latest
    )


def _valid_expiration(value: Any, now: int) -> bool:
    return (
        not isinstance(value, bool) and isinstance(value, (int, float)) and value > now
    )


def _valid_subject(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_realm_role(claims: dict[str, Any], required_role: str) -> bool:
    realm_access = claims.get("realm_access")
    roles = realm_access.get("roles", []) if isinstance(realm_access, dict) else []
    return isinstance(roles, list) and required_role in roles
