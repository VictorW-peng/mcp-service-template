"""Logging setup that keeps SDK payloads and request details out of diagnostics."""

from __future__ import annotations

import logging

_SAFE_SDK_DIAGNOSTIC = "MCP SDK diagnostic suppressed to avoid leaking request data."


def _is_sensitive_sdk_record(record: logging.LogRecord) -> bool:
    name = record.name or ""
    if name.startswith(("mcp", "httpx", "httpcore")):
        return record.levelno >= logging.WARNING
    if name == "root":
        # mcp.shared.session uses the root logger directly for validation errors.
        path = record.pathname.replace("\\", "/").lower()
        return "/mcp/" in path
    return False


def _sanitize_record(record: logging.LogRecord) -> None:
    if not _is_sensitive_sdk_record(record):
        return
    record.msg = _SAFE_SDK_DIAGNOSTIC
    record.args = ()
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None


def _install_record_factory() -> None:
    current = logging.getLogRecordFactory()
    if getattr(current, "_mcp_result_safe", False):
        return

    def safe_factory(*args, **kwargs):
        record = current(*args, **kwargs)
        _sanitize_record(record)
        return record

    safe_factory._mcp_result_safe = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(safe_factory)


def configure_logging(level: str) -> None:
    """Configure process-wide logging and sanitize payload-bearing SDK diagnostics."""
    _install_record_factory()
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # SDK debug records contain entire messages. Rejected headers and HTTP client
    # request URLs can also include caller-controlled credentials.
    for name, minimum in (
        ("mcp", logging.INFO),
        ("mcp.server.transport_security", logging.ERROR),
        ("mcp.server.lowlevel.server", logging.ERROR),
        ("httpx", logging.WARNING),
        ("httpcore", logging.WARNING),
    ):
        logger = logging.getLogger(name)
        logger.setLevel(max(logger.level, minimum))
