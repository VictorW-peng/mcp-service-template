"""ASGI entry point for the single MCP application."""

from app.core.application import create_app
from app.modules import application

app = create_app(business=application)
