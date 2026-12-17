from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from typing import Any

import pytest
from fastmcp import Client, FastMCP

from mcp_gateway.composition import build_gateway
from mcp_gateway.config import GatewaySettings

from conftest import make_domain_server


@pytest.mark.asyncio
async def test_components_are_namespaced_and_routed_to_their_owner(
    settings: GatewaySettings,
) -> None:
    servers = {
        name: make_domain_server(name)
        for name in ("recipe", "recipe_creator", "planning", "shopping", "media")
    }
    gateway = build_gateway(settings, targets=servers)

    async with Client(gateway) as client:
        tools = await client.list_tools()
        prompts = await client.list_prompts()
        resources = await client.list_resources()

        assert {tool.name for tool in tools} == {
            "platform_readiness",
            "recipe_shared_action",
            "recipe_creator_shared_action",
            "planning_shared_action",
            "shopping_shared_action",
            "media_shared_action",
        }
        assert [prompt.name for prompt in prompts] == [
            "recipe_help",
            "recipe_creator_help",
            "planning_help",
            "shopping_help",
            "media_help",
        ]
        assert {str(resource.uri) for resource in resources} == {
            "rekipe://recipe/recipe/summary",
            "rekipe://recipe_creator/recipe_creator/summary",
            "rekipe://planning/planning/summary",
            "rekipe://shopping/shopping/summary",
            "rekipe://media/media/summary",
        }
        assert all(tool.inputSchema["type"] == "object" for tool in tools)

        for domain in ("recipe", "recipe_creator", "planning", "shopping", "media"):
            result = await client.call_tool(
                f"{domain}_shared_action",
                {"value": "routed"},
            )
            assert result.data == {"domain": domain, "value": "routed"}


@pytest.mark.asyncio
async def test_unavailable_domain_does_not_hide_healthy_domains(
    settings: GatewaySettings,
) -> None:
    gateway = build_gateway(
        settings,
        targets={
            "recipe": make_domain_server("recipe"),
            "recipe_creator": make_domain_server("recipe_creator"),
            "planning": "http://127.0.0.1:9/mcp",
            "shopping": make_domain_server("shopping"),
            "media": make_domain_server("media"),
        },
    )

    async with Client(gateway) as client:
        names = {tool.name for tool in await client.list_tools()}

    assert names == {
        "recipe_shared_action",
        "recipe_creator_shared_action",
        "shopping_shared_action",
        "media_shared_action",
        "platform_readiness",
    }


@pytest.mark.asyncio
async def test_failed_write_is_not_retried(settings: GatewaySettings) -> None:
    attempts = 0
    recipe = FastMCP("recipe")

    @recipe.tool(name="failing_write")
    def failing_write() -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("controlled downstream failure")

    gateway = build_gateway(
        GatewaySettings.from_env(
            {
                "MCP_GATEWAY_AUTH_DISABLED": "true",
                "MCP_GATEWAY_ENVIRONMENT": "local",
                "MCP_GATEWAY_ENABLED_DOMAINS": "recipe",
                "MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS": "0.2",
            }
        ),
        targets={"recipe": recipe},
    )

    async with Client(gateway) as client:
        result = await client.call_tool(
            "recipe_failing_write", {}, raise_on_error=False
        )

    assert result.is_error is True
    assert attempts == 1


@pytest.mark.asyncio
async def test_controlled_writes_are_routed_once_and_cleaned_up(
    settings: GatewaySettings,
) -> None:
    records: dict[str, list[str]] = {
        "recipe": [],
        "recipe_creator": [],
        "planning": [],
        "shopping": [],
        "media": [],
    }
    servers: dict[str, FastMCP] = {}
    for domain in records:
        server = FastMCP(domain)

        @server.tool(name="controlled_write")
        def controlled_write(value: str, owner: str = domain) -> int:
            records[owner].append(value)
            return len(records[owner])

        @server.tool(name="cleanup_write")
        def cleanup_write(owner: str = domain) -> None:
            records[owner].clear()

        servers[domain] = server

    gateway = build_gateway(settings, targets=servers)
    async with Client(gateway) as client:
        for domain in records:
            result = await client.call_tool(
                f"{domain}_controlled_write",
                {"value": f"issue-60-{domain}"},
            )
            assert result.data == 1
        assert records == {
            "recipe": ["issue-60-recipe"],
            "recipe_creator": ["issue-60-recipe_creator"],
            "planning": ["issue-60-planning"],
            "shopping": ["issue-60-shopping"],
            "media": ["issue-60-media"],
        }
        for domain in records:
            await client.call_tool(f"{domain}_cleanup_write", {})

    assert records == {
        "recipe": [],
        "recipe_creator": [],
        "planning": [],
        "shopping": [],
        "media": [],
    }


@pytest.mark.asyncio
async def test_configured_concurrency_limit_is_enforced(
    settings: GatewaySettings,
) -> None:
    active = 0
    maximum_active = 0
    server = FastMCP("recipe")

    @server.tool(name="slow_read")
    async def slow_read() -> str:
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return "ok"

    gateway = build_gateway(
        replace(
            settings,
            max_concurrency=1,
            downstreams=(settings.downstreams[0],),
        ),
        targets={"recipe": server},
    )

    async def call() -> None:
        async with Client(gateway) as client:
            result = await client.call_tool("recipe_slow_read", {})
            assert result.data == "ok"

    await asyncio.gather(call(), call())

    assert maximum_active == 1


@pytest.mark.asyncio
async def test_audit_log_excludes_arguments_results_and_credentials(
    settings: GatewaySettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway = build_gateway(
        settings,
        targets={
            name: make_domain_server(name)
            for name in ("recipe", "recipe_creator", "planning", "shopping", "media")
        },
    )
    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")

    async with Client(gateway) as client:
        await client.call_tool(
            "recipe_shared_action",
            {"value": "secret-argument"},
        )

    records: list[dict[str, Any]] = []
    for record in caplog.records:
        if record.name == "mcp_gateway.audit":
            records.append(json.loads(record.message))

    tool_record = next(record for record in records if record["method"] == "tools/call")
    assert tool_record["component"] == "recipe_component"
    assert tool_record["domain"] == "recipe"
    assert tool_record["outcome"] == "success"
    assert "secret-argument" not in caplog.text
    assert "authorization" not in caplog.text.lower()


@pytest.mark.asyncio
async def test_audit_log_marks_downstream_tool_errors(
    settings: GatewaySettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    recipe = FastMCP("recipe")

    @recipe.tool(name="failed_read")
    def failed_read() -> None:
        raise RuntimeError("controlled failure")

    gateway = build_gateway(
        replace(settings, downstreams=(settings.downstreams[0],)),
        targets={"recipe": recipe},
    )
    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")

    async with Client(gateway) as client:
        result = await client.call_tool(
            "recipe_failed_read",
            {},
            raise_on_error=False,
        )

    assert result.is_error is True
    records = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "mcp_gateway.audit"
    ]
    tool_record = next(record for record in records if record["method"] == "tools/call")
    assert tool_record["outcome"] == "error"
