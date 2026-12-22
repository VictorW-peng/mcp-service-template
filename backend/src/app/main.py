"""ASGI entry point for the single MCP application."""

from app.core.application import create_app
from app.core.config import load_settings
from app.modules import application

settings = load_settings()
app = create_app(settings, business=application)

if __name__ == "__main__":
    import math

    import uvicorn

    uvicorn.run(
        app,
        host=settings.server_host,
        port=settings.server_port,
        workers=1,
        access_log=False,
        timeout_graceful_shutdown=math.ceil(settings.mcp_shutdown_timeout_seconds),
    )
