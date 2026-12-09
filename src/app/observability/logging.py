"""Logging setup."""

import logging

from app.core.config import ObservabilitySettings


def configure_logging(settings: ObservabilitySettings) -> None:
    """Configure process-wide logging."""
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
