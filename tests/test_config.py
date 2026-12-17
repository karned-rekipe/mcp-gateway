from __future__ import annotations

import pytest

from mcp_gateway.config import ConfigurationError, GatewaySettings

LOCAL_BYPASS = {
    "MCP_GATEWAY_AUTH_DISABLED": "true",
    "MCP_GATEWAY_ENVIRONMENT": "local",
}


def test_defaults_enable_all_domains() -> None:
    settings = GatewaySettings.from_env(LOCAL_BYPASS)

    assert settings.host == "127.0.0.1"
    assert settings.port == 8051
    assert settings.max_concurrency == 32
    assert settings.auth.enabled is False
    assert [item.name for item in settings.downstreams] == [
        "recipe",
        "recipe_creator",
        "planning",
        "shopping",
        "media",
    ]
    assert [item.namespace for item in settings.downstreams] == [
        "recipe",
        "recipe_creator",
        "planning",
        "shopping",
        "media",
    ]


def test_enabled_domains_are_configuration_driven() -> None:
    settings = GatewaySettings.from_env(
        {
            **LOCAL_BYPASS,
            "MCP_GATEWAY_ENABLED_DOMAINS": " shopping, recipe ",
        }
    )

    assert [item.name for item in settings.downstreams] == ["recipe", "shopping"]


@pytest.mark.parametrize(
    ("variable", "value", "message"),
    [
        ("MCP_GATEWAY_ENABLED_DOMAINS", "recipe,unknown", "Unknown"),
        ("MCP_GATEWAY_ENABLED_DOMAINS", "", "At least one"),
        ("MCP_GATEWAY_RECIPE_URL", "file:///tmp/mcp", "absolute HTTP"),
        (
            "MCP_GATEWAY_RECIPE_URL",
            "https://user:secret@example.test/mcp",
            "must not contain credentials",
        ),
        ("MCP_GATEWAY_RECIPE_URL", "https://example.test/mcp#fragment", "fragment"),
        ("MCP_GATEWAY_RECIPE_URL", "http://example.test:70000/mcp", "invalid port"),
        (
            "MCP_GATEWAY_RECIPE_URL",
            "http://example.test:not-a-port/mcp",
            "invalid port",
        ),
        ("MCP_GATEWAY_RECIPE_CREATOR_URL", "file:///tmp/mcp", "absolute HTTP"),
        ("MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS", "0", "greater than zero"),
        ("MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS", "nan", "finite number"),
        ("MCP_GATEWAY_READY_TIMEOUT_SECONDS", "inf", "finite number"),
        ("MCP_GATEWAY_READY_TIMEOUT_SECONDS", "invalid", "must be a number"),
        ("MCP_GATEWAY_MAX_CONCURRENCY", "0", "greater than zero"),
        ("MCP_GATEWAY_MAX_CONCURRENCY", "invalid", "must be an integer"),
        ("MCP_GATEWAY_AUTH_DISABLED", "sometimes", "must be a boolean"),
        ("MCP_GATEWAY_PORT", "70000", "between 1 and 65535"),
        ("MCP_GATEWAY_PORT", "invalid", "must be an integer"),
    ],
)
def test_invalid_configuration_is_rejected(
    variable: str,
    value: str,
    message: str,
) -> None:
    with pytest.raises(ConfigurationError, match=message):
        GatewaySettings.from_env({**LOCAL_BYPASS, variable: value})


def test_authentication_bypass_is_rejected_on_a_shared_listener() -> None:
    with pytest.raises(ConfigurationError, match="loopback local"):
        GatewaySettings.from_env(
            {
                "MCP_GATEWAY_AUTH_DISABLED": "true",
                "MCP_GATEWAY_ENVIRONMENT": "shared",
                "MCP_GATEWAY_HOST": "0.0.0.0",
            }
        )


def test_authentication_is_secure_by_default() -> None:
    with pytest.raises(ConfigurationError, match="AUTH_ISSUER_URL is required"):
        GatewaySettings.from_env({})


def test_global_auth_bypass_does_not_disable_gateway_authentication() -> None:
    with pytest.raises(ConfigurationError, match="AUTH_ISSUER_URL is required"):
        GatewaySettings.from_env({"REKIPE_AUTH_DISABLED": "true"})


def test_oauth_issuer_requires_https() -> None:
    values = {
        "MCP_GATEWAY_AUTH_ISSUER_URL": ("https://keycloak.example.test/realms/rekipe"),
        "MCP_GATEWAY_AUTH_JWKS_URI": (
            "https://keycloak.example.test/realms/rekipe/certs"
        ),
    }
    values["MCP_GATEWAY_AUTH_ISSUER_URL"] = "http://keycloak.example.test/realms/rekipe"

    with pytest.raises(ConfigurationError, match="must use HTTPS"):
        GatewaySettings.from_env(values)


def test_jwks_allows_only_https_or_cluster_internal_http() -> None:
    base = {
        "MCP_GATEWAY_AUTH_ISSUER_URL": "https://keycloak.example.test/realms/rekipe",
    }
    settings = GatewaySettings.from_env(
        {
            **base,
            "MCP_GATEWAY_AUTH_JWKS_URI": (
                "http://keycloak-keycloakx-http.keycloak.svc.cluster.local/realms/rekipe/certs"
            ),
        }
    )
    assert settings.auth.jwks_uri is not None

    with pytest.raises(ConfigurationError, match="svc.cluster.local"):
        GatewaySettings.from_env(
            {
                **base,
                "MCP_GATEWAY_AUTH_JWKS_URI": "http://keycloak.example.test/certs",
            }
        )


def test_oauth_settings_are_validated() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_AUTH_ISSUER_URL": (
                "https://keycloak.example.test/realms/rekipe"
            ),
            "MCP_GATEWAY_AUTH_JWKS_URI": (
                "https://keycloak.example.test/realms/rekipe/certs"
            ),
            "MCP_GATEWAY_PUBLIC_BASE_URL": "https://rekipe.example.test/mcp-gateway",
        }
    )

    assert settings.auth.enabled is True
    assert settings.auth.audience == "https://rekipe.example.test/mcp-gateway/mcp"
    assert settings.auth.required_role == "rekipe:mcp-access"


def test_urls_can_be_overridden_without_code_changes() -> None:
    settings = GatewaySettings.from_env(
        {
            "MCP_GATEWAY_ENABLED_DOMAINS": "planning",
            "MCP_GATEWAY_PLANNING_URL": "https://mcp.example.test/planning",
            "MCP_GATEWAY_PLANNING_READY_URL": "https://mcp.example.test/ready",
            "MCP_GATEWAY_HOST": "0.0.0.0",
            "MCP_GATEWAY_PORT": "18051",
            "MCP_GATEWAY_AUTH_ISSUER_URL": "https://keycloak.example.test/realms/rekipe",
            "MCP_GATEWAY_AUTH_JWKS_URI": "https://keycloak.example.test/realms/rekipe/certs",
        }
    )

    assert settings.host == "0.0.0.0"
    assert settings.port == 18051
    assert settings.downstreams[0].mcp_url.endswith("/planning")
    assert settings.downstreams[0].readiness_url.endswith("/ready")


def test_default_public_url_brackets_an_ipv6_listen_address() -> None:
    settings = GatewaySettings.from_env(
        {
            **LOCAL_BYPASS,
            "MCP_GATEWAY_HOST": "::1",
        }
    )

    assert settings.host == "::1"
    assert settings.auth.public_base_url == "http://[::1]:8051"
