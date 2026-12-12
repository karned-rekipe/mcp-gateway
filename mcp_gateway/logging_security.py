"""Prevent dependency exception logs from exposing downstream data."""

from __future__ import annotations

import logging

_FASTMCP_SERVER_LOGGER = "fastmcp.server.server"
_SENSITIVE_EXCEPTION_PREFIXES = (
    "Error calling tool ",
    "Error reading resource ",
    "Error rendering prompt ",
    "Error validating tool ",
)


class FastMCPExceptionRedactionFilter(logging.Filter):
    """Remove exception payloads from FastMCP component failure records."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.name == _FASTMCP_SERVER_LOGGER and message.startswith(
            _SENSITIVE_EXCEPTION_PREFIXES
        ):
            record.msg = "FastMCP component execution failed"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install_fastmcp_log_redaction() -> None:
    """Install the idempotent dependency-log redaction policy."""

    logger = logging.getLogger(_FASTMCP_SERVER_LOGGER)
    if not any(
        isinstance(item, FastMCPExceptionRedactionFilter) for item in logger.filters
    ):
        logger.addFilter(FastMCPExceptionRedactionFilter())
