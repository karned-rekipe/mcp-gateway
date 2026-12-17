from __future__ import annotations

import time
from types import SimpleNamespace
from typing import cast

import pytest
from authlib.jose import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp.server.auth import AccessToken, RemoteAuthProvider
from fastmcp.server.auth.authorization import AuthContext
from fastmcp.utilities.components import FastMCPComponent
from httpx import ASGITransport, AsyncClient

from mcp_gateway.auth import (
    KeycloakJWTVerifier,
    authorize_gateway_component,
    build_auth_provider,
)
from mcp_gateway.composition import build_gateway
from mcp_gateway.config import GatewaySettings

ISSUER = "https://keycloak.example.test/realms/rekipe"
RESOURCE = "https://rekipe.example.test/mcp-gateway/mcp"
TENANT_ID = "fc880718-cfc4-57e4-b7c5-2ceaad4199af"
MEMBERSHIP_ID = "8ec10692-f31b-5aba-9771-1b9da653c33e"


def _membership_claim() -> dict[str, object]:
    return {
        "schema_version": 1,
        "memberships": [
            {
                "tenant_id": TENANT_ID,
                "membership_id": MEMBERSHIP_ID,
                "roles": ["member"],
                "version": 1,
            }
        ],
    }


@pytest.fixture(scope="module")
def signing_keys() -> tuple[bytes, bytes]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def _token(private_key: bytes, **overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": ISSUER,
        "aud": RESOURCE,
        "sub": "user-123",
        "azp": "rekipe-chat",
        "iat": now,
        "nbf": now,
        "exp": now + 300,
        "scope": "recipes:read planning:write",
        "realm_access": {"roles": ["rekipe:mcp-access"]},
        "rekipe_tenants": _membership_claim(),
    }
    claims.update(overrides)
    encoded = jwt.encode({"alg": "RS256"}, claims, private_key)
    return encoded.decode()


def _verifier(public_key: bytes) -> KeycloakJWTVerifier:
    return KeycloakJWTVerifier(
        public_key=public_key.decode(),
        issuer=ISSUER,
        audience=RESOURCE,
        algorithm="RS256",
        required_role="rekipe:mcp-access",
    )


@pytest.mark.asyncio
async def test_verifier_preserves_incoming_identity_and_scopes(
    signing_keys: tuple[bytes, bytes],
) -> None:
    private_key, public_key = signing_keys

    access_token = await _verifier(public_key).verify_token(_token(private_key))

    assert access_token is not None
    assert access_token.claims["sub"] == "user-123"
    assert access_token.scopes == ["recipes:read", "planning:write"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "https://another-resource.example.test/mcp"},
        {"realm_access": {"roles": []}},
        {"sub": ""},
        {"iat": int(time.time()) + 3600},
        {"exp": int(time.time()) - 60},
    ],
)
async def test_verifier_rejects_unbound_or_invalid_tokens(
    signing_keys: tuple[bytes, bytes],
    overrides: dict[str, object],
) -> None:
    private_key, public_key = signing_keys

    assert (
        await _verifier(public_key).verify_token(_token(private_key, **overrides))
        is None
    )


def test_provider_uses_validated_gateway_resource() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_ISSUER_URL": ISSUER,
            "MCP_GATEWAY_AUTH_JWKS_URI": f"{ISSUER}/protocol/openid-connect/certs",
            "MCP_GATEWAY_PUBLIC_BASE_URL": ("https://rekipe.example.test/mcp-gateway"),
        }
    )

    provider = build_auth_provider(settings.auth)

    assert isinstance(provider, RemoteAuthProvider)
    assert str(provider.base_url) == "https://rekipe.example.test/mcp-gateway"
    assert provider.token_verifier.audience == RESOURCE
    assert provider.token_verifier.required_role == "rekipe:mcp-access"


def test_provider_advertises_scopes_only_for_enabled_scoped_domains() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_ISSUER_URL": ISSUER,
            "MCP_GATEWAY_AUTH_JWKS_URI": f"{ISSUER}/protocol/openid-connect/certs",
            "MCP_GATEWAY_PUBLIC_BASE_URL": ("https://rekipe.example.test/mcp-gateway"),
        }
    )

    planning_only = build_auth_provider(
        settings.auth,
        enabled_domains={"planning"},
    )
    recipe_and_planning = build_auth_provider(
        settings.auth,
        enabled_domains={"recipe", "planning"},
    )

    assert isinstance(planning_only, RemoteAuthProvider)
    assert planning_only._scopes_supported == [
        "planning:read",
        "planning:write",
        "planning:admin",
    ]
    assert isinstance(recipe_and_planning, RemoteAuthProvider)
    assert recipe_and_planning._scopes_supported == [
        "planning:read",
        "planning:write",
        "planning:admin",
        "recipes:read",
        "recipes:write",
        "recipes:image:generate",
        "recipes:delete",
        "recipes:admin",
    ]

    recipe_creator = build_auth_provider(
        settings.auth,
        enabled_domains={"recipe_creator"},
    )
    assert isinstance(recipe_creator, RemoteAuthProvider)
    assert recipe_creator._scopes_supported == [
        "recipe-agent:invoke",
        "recipes:write",
        "recipes:image:generate",
    ]


def test_every_gateway_component_requires_its_domain_policy() -> None:
    component = cast(
        FastMCPComponent,
        SimpleNamespace(name="recipe_creator_ai_create_recipe_from_url"),
    )
    recipe_component = cast(
        FastMCPComponent,
        SimpleNamespace(name="recipe_list_recipes"),
    )

    def context(scopes: list[str], target: FastMCPComponent = component) -> AuthContext:
        return AuthContext(
            token=AccessToken(
                token="opaque",
                client_id="chat",
                scopes=scopes,
                claims={"sub": "user-123", "rekipe_tenants": _membership_claim()},
            ),
            component=target,
        )

    assert not authorize_gateway_component(context(["recipes:write"]))
    assert authorize_gateway_component(
        context(["recipe-agent:invoke", "recipes:write", "recipes:image:generate"])
    )
    assert not authorize_gateway_component(context([], recipe_component))
    assert authorize_gateway_component(context(["recipes:read"], recipe_component))
    platform_component = cast(
        FastMCPComponent,
        SimpleNamespace(name="platform_readiness"),
    )
    assert authorize_gateway_component(context([], platform_component))


def test_catalog_policy_exposes_only_the_scoped_domain() -> None:
    components = [
        cast(FastMCPComponent, SimpleNamespace(name="recipe_list_recipes")),
        cast(FastMCPComponent, SimpleNamespace(name="planning_list_meal_plans")),
        cast(FastMCPComponent, SimpleNamespace(name="shopping_list_shopping_lists")),
        cast(FastMCPComponent, SimpleNamespace(name="unknown_tool")),
    ]
    token = AccessToken(
        token="opaque",
        client_id="chat",
        scopes=["planning:read"],
        claims={"sub": "user-123", "rekipe_tenants": _membership_claim()},
    )

    visible = [
        component.name
        for component in components
        if authorize_gateway_component(AuthContext(token=token, component=component))
    ]

    assert visible == ["planning_list_meal_plans"]


def test_provider_is_disabled_only_by_explicit_local_setting() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_DISABLED": "true",
            "MCP_GATEWAY_ENVIRONMENT": "local",
        }
    )

    assert build_auth_provider(settings.auth) is None


@pytest.mark.asyncio
async def test_protected_gateway_advertises_oauth_resource_metadata() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_ISSUER_URL": ISSUER,
            "MCP_GATEWAY_AUTH_JWKS_URI": f"{ISSUER}/protocol/openid-connect/certs",
            "MCP_GATEWAY_PUBLIC_BASE_URL": ("https://rekipe.example.test/mcp-gateway"),
        }
    )
    app = build_gateway(settings).http_app(path="/mcp", stateless_http=True)
    metadata_path = "/.well-known/oauth-protected-resource/mcp-gateway/mcp"

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://rekipe.example.test",
    ) as client:
        metadata = await client.get(metadata_path)
        anonymous = await client.post("/mcp", json={})

    assert metadata.status_code == 200
    assert metadata.json()["resource"] == RESOURCE
    assert metadata.json()["authorization_servers"] == [ISSUER]
    assert anonymous.status_code == 401
    assert "resource_metadata=" in anonymous.headers["www-authenticate"]
