from __future__ import annotations

import asyncio
import io
import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import Client, FastMCP

from mcp_gateway.composition import build_gateway
from mcp_gateway.config import GatewaySettings
from mcp_gateway.logging_security import install_fastmcp_log_redaction
from mcp_gateway.observability import AuditMiddleware


@pytest.mark.asyncio
async def test_resource_audit_does_not_log_request_uri(
    caplog: pytest.LogCaptureFixture,
) -> None:
    context = SimpleNamespace(
        method="resources/read",
        message=SimpleNamespace(uri="rekipe://tenant-secret/business-id?token=value"),
    )

    async def call_next(_: Any) -> object:
        return object()

    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")
    await AuditMiddleware().on_message(context, call_next)

    record = json.loads(caplog.records[-1].message)
    assert record["component"] == "resource"
    assert "tenant-secret" not in caplog.text
    assert "business-id" not in caplog.text
    assert "token=value" not in caplog.text


@pytest.mark.asyncio
async def test_cancelled_request_is_not_logged_as_success(
    caplog: pytest.LogCaptureFixture,
) -> None:
    context = SimpleNamespace(
        method="tools/call",
        message=SimpleNamespace(name="recipe_controlled_write"),
    )

    async def call_next(_: Any) -> object:
        raise asyncio.CancelledError

    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")
    with pytest.raises(asyncio.CancelledError):
        await AuditMiddleware().on_message(context, call_next)

    record = json.loads(caplog.records[-1].message)
    assert record["outcome"] == "cancelled"


@pytest.mark.asyncio
async def test_request_controlled_component_name_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    context = SimpleNamespace(
        method="tools/call",
        message=SimpleNamespace(name="recipe_tenant-secret-business-id"),
    )

    async def call_next(_: Any) -> object:
        raise LookupError("unknown tool")

    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")
    with pytest.raises(LookupError, match="unknown tool"):
        await AuditMiddleware().on_message(context, call_next)

    record = json.loads(caplog.records[-1].message)
    assert record["component"] == "recipe_component"
    assert record["domain"] == "recipe"
    assert "tenant-secret" not in caplog.text
    assert "business-id" not in caplog.text


@pytest.mark.asyncio
async def test_recipe_creator_audit_uses_the_specialized_domain(
    caplog: pytest.LogCaptureFixture,
) -> None:
    context = SimpleNamespace(
        method="tools/call",
        message=SimpleNamespace(name="recipe_creator_ai_create_recipe_from_url"),
    )

    async def call_next(_: Any) -> object:
        return object()

    caplog.set_level(logging.INFO, logger="mcp_gateway.audit")
    await AuditMiddleware().on_message(context, call_next)

    record = json.loads(caplog.records[-1].message)
    assert record["component"] == "recipe_creator_component"
    assert record["domain"] == "recipe_creator"


@pytest.mark.asyncio
async def test_fastmcp_exception_logs_redact_downstream_error_content(
    settings: GatewaySettings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    recipe = FastMCP("recipe")

    @recipe.tool(name="failed_read")
    def failed_read() -> None:
        raise RuntimeError("tenant-secret downstream payload")

    gateway = build_gateway(
        settings,
        targets={
            "recipe": recipe,
            "recipe_creator": FastMCP("recipe_creator"),
            "planning": FastMCP("planning"),
            "shopping": FastMCP("shopping"),
        },
    )
    async with Client(gateway) as client:
        result = await client.call_tool(
            "recipe_failed_read",
            {},
            raise_on_error=False,
        )

    assert result.is_error is True
    error_output = capsys.readouterr().err
    assert "tenant-secret" not in error_output
    assert "downstream payload" not in error_output
    assert "MCP SDK event redacted" in error_output


def test_fastmcp_provider_lookup_logs_redact_uri_and_error(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install_fastmcp_log_redaction()
    logger = logging.getLogger("fastmcp.server.providers.aggregate")
    caplog.set_level(logging.DEBUG, logger=logger.name)

    logger.debug(
        "Error during get_resource(%r) from provider %s: %s",
        "rekipe://tenant-secret/business-id?token=value",
        "ProxyProvider(secret-endpoint)",
        "downstream payload",
    )

    error_output = capsys.readouterr().err
    assert "tenant-secret" not in error_output
    assert "business-id" not in error_output
    assert "secret-endpoint" not in error_output
    assert "downstream payload" not in error_output
    assert "MCP SDK event redacted" in error_output


@pytest.mark.parametrize(
    ("logger_name", "level", "message"),
    [
        (
            "fastmcp.client.mixins.resources",
            logging.DEBUG,
            "Read resource rekipe://tenant-secret/business-id?token=value",
        ),
        (
            "fastmcp.server.context.to_client",
            logging.DEBUG,
            "Notification payload tenant-secret downstream-result",
        ),
        (
            "mcp.client.streamable_http",
            logging.ERROR,
            "Failed to parse malformed response containing bearer-secret",
        ),
        (
            "mcp.shared.session",
            logging.WARNING,
            "Malformed notification tenant-secret validation-input",
        ),
        (
            "mcp.server.lowlevel.server",
            logging.DEBUG,
            "Received request tenant-secret protocol-payload",
        ),
    ],
)
def test_mcp_sdk_protocol_logs_are_fully_redacted(
    logger_name: str,
    level: int,
    message: str,
) -> None:
    install_fastmcp_log_redaction()
    logger = logging.getLogger(logger_name)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    previous_level = logger.level
    logger.setLevel(level)
    logger.addHandler(handler)
    try:
        logger.log(level, message)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    output = stream.getvalue()
    assert "tenant-secret" not in output
    assert "business-id" not in output
    assert "downstream-result" not in output
    assert "bearer-secret" not in output
    assert "validation-input" not in output
    assert "protocol-payload" not in output
    assert "MCP SDK event redacted" in output


def test_root_logger_record_from_mcp_sdk_source_is_redacted() -> None:
    install_fastmcp_log_redaction()
    root_logger = logging.getLogger()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root_logger.addHandler(handler)
    try:
        record = root_logger.makeRecord(
            "root",
            logging.WARNING,
            "/venv/site-packages/mcp/shared/session.py",
            430,
            "Malformed notification tenant-secret validation-input",
            (),
            None,
        )
        root_logger.handle(record)
    finally:
        root_logger.removeHandler(handler)

    output = stream.getvalue()
    assert "tenant-secret" not in output
    assert "validation-input" not in output
    assert "MCP SDK event redacted" in output
