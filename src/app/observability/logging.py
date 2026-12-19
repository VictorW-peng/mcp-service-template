"""Logging setup."""

import logging


def configure_logging(level: str) -> None:
    """Configure process-wide logging."""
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
