"""Preserve SDK tool metadata while limiting public failures to safe messages."""

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from app.core.resources import CapabilityUnavailableError


class PublicToolError(RuntimeError):
    """An adapter has explicitly translated a failure into a safe public message."""


class ServiceMCP(FastMCP):
    async def call_tool(self, name, arguments):
        try:
            return await super().call_tool(name, arguments)
        except ToolError as exc:
            # FastMCP wraps both validation failures and tool exceptions with their raw input.
            cause = exc.__cause__
            if isinstance(cause, (PublicToolError, CapabilityUnavailableError)):
                raise ToolError(str(cause)) from None
            if isinstance(cause, ValidationError):
                raise ToolError("Invalid tool arguments") from None
            raise ToolError("Tool unavailable or execution failed") from None


class DuplicateToolError(ValueError):
    pass


class ToolRegistry:
    def __init__(self, mcp: FastMCP, owner: str, owners: dict[str, str]) -> None:
        self._mcp = mcp
        self._owner = owner
        self._owners = owners

    def tool(self, name: str | None = None, **options):
        def register(fn):
            public = name or fn.__name__
            if public in self._owners:
                raise DuplicateToolError(
                    f"duplicate tool: {public} ({self._owners[public]}, {self._owner})"
                )
            self._mcp.add_tool(fn, name=public, **options)
            self._owners[public] = self._owner
            return fn

        return register
