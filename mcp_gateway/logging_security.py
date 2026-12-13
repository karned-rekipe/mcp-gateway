"""Prevent dependency exception logs from exposing downstream data."""

from __future__ import annotations

import logging
from collections.abc import Callable

_SENSITIVE_LOG_PREFIXES = {
    "fastmcp.server.server": (
        "Error calling tool ",
        "Error reading resource ",
        "Error rendering prompt ",
        "Error validating tool ",
    ),
    "fastmcp.server.providers.aggregate": ("Error during ",),
}
_FULLY_REDACTED_LOGGERS = frozenset(
    {
        "fastmcp.client.mixins.resources",
        "fastmcp.server.context.to_client",
        "mcp.client.streamable_http",
        "mcp.server.lowlevel.server",
        "mcp.shared.session",
    }
)
_SDK_LOGGER_PREFIXES = ("fastmcp.", "mcp.")
_SDK_SOURCE_SEGMENTS = ("/fastmcp/", "/mcp/")
_FACTORY_MARKER = "_mcp_gateway_redacting_factory"


class FastMCPExceptionRedactionFilter(logging.Filter):
    """Remove exception payloads from FastMCP component failure records."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        prefixes = _SENSITIVE_LOG_PREFIXES.get(record.name, ())
        replacement: str | None = None
        if record.name in _FULLY_REDACTED_LOGGERS:
            replacement = "MCP SDK event redacted"
        elif message.startswith(prefixes):
            replacement = "FastMCP component execution failed"
        if replacement is not None:
            record.msg = replacement
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install_fastmcp_log_redaction() -> None:
    """Install the idempotent dependency-log redaction policy."""

    current_factory = logging.getLogRecordFactory()
    if not getattr(current_factory, _FACTORY_MARKER, False):
        logging.setLogRecordFactory(_redacting_record_factory(current_factory))

    for logger_name in _SENSITIVE_LOG_PREFIXES.keys() | _FULLY_REDACTED_LOGGERS:
        logger = logging.getLogger(logger_name)
        if not any(
            isinstance(item, FastMCPExceptionRedactionFilter)
            for item in logger.filters
        ):
            logger.addFilter(FastMCPExceptionRedactionFilter())


def _redacting_record_factory(
    base_factory: Callable[..., logging.LogRecord],
) -> Callable[..., logging.LogRecord]:
    """Redact every current and future MCP SDK logger before handlers run."""

    def create_record(*args: object, **kwargs: object) -> logging.LogRecord:
        record = base_factory(*args, **kwargs)
        source_path = record.pathname.replace("\\", "/")
        if record.name.startswith(_SDK_LOGGER_PREFIXES) or any(
            segment in source_path for segment in _SDK_SOURCE_SEGMENTS
        ):
            record.msg = "MCP SDK event redacted"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return record

    setattr(create_record, _FACTORY_MARKER, True)
    return create_record
