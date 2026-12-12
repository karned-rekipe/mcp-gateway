"""Prevent dependency exception logs from exposing downstream data."""

from __future__ import annotations

import logging

_SENSITIVE_LOG_PREFIXES = {
    "fastmcp.server.server": (
        "Error calling tool ",
        "Error reading resource ",
        "Error rendering prompt ",
        "Error validating tool ",
    ),
    "fastmcp.server.providers.aggregate": ("Error during ",),
}


class FastMCPExceptionRedactionFilter(logging.Filter):
    """Remove exception payloads from FastMCP component failure records."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        prefixes = _SENSITIVE_LOG_PREFIXES.get(record.name, ())
        if message.startswith(prefixes):
            record.msg = "FastMCP component execution failed"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install_fastmcp_log_redaction() -> None:
    """Install the idempotent dependency-log redaction policy."""

    for logger_name in _SENSITIVE_LOG_PREFIXES:
        logger = logging.getLogger(logger_name)
        if not any(
            isinstance(item, FastMCPExceptionRedactionFilter)
            for item in logger.filters
        ):
            logger.addFilter(FastMCPExceptionRedactionFilter())
