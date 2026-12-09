"""ASGI entry point for the single MCP application."""

from app.core.application import create_app

app = create_app()
