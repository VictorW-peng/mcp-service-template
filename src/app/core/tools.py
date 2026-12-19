"""Preserve SDK tool metadata while limiting public failures to safe messages."""

from collections.abc import Mapping
from dataclasses import dataclass
import inspect

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import ValidationError

from app.core.resources import CapabilityUnavailableError


class PublicToolError(RuntimeError):
    """An adapter has explicitly translated a failure into a safe public message."""


@dataclass(frozen=True)
class _StrictInput:
    allowed: frozenset[str]
    string_fields: frozenset[str]


class ServiceMCP(FastMCP):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._strict_inputs: dict[str, _StrictInput] = {}

    def enable_strict_input(
        self, name: str, allowed: frozenset[str], string_fields: frozenset[str]
    ) -> None:
        self._strict_inputs[name] = _StrictInput(allowed, string_fields)

    def _strict_arguments_ok(self, arguments, spec: _StrictInput) -> bool:
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            return False
        if set(arguments) - spec.allowed:
            return False
        for name in spec.string_fields:
            if name in arguments and not isinstance(arguments[name], str):
                return False
        return True

    async def call_tool(self, name, arguments):
        spec = self._strict_inputs.get(name)
        if spec is not None and not self._strict_arguments_ok(arguments, spec):
            raise ToolError("Invalid tool arguments") from None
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


@dataclass(frozen=True)
class ToolMetadata:
    """The declared safety hints of one tool; hints do not grant permissions."""

    read_only: bool
    idempotent: bool | None = None
    destructive: bool | None = None
    open_world: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.read_only, bool):
            raise ValueError("read_only metadata must be a boolean")
        for field in ("idempotent", "destructive", "open_world"):
            value = getattr(self, field)
            if value is not None and not isinstance(value, bool):
                raise ValueError(f"{field} metadata must be a boolean")
        if self.read_only:
            if self.destructive is True:
                raise ValueError("a read-only tool cannot be destructive")
            if self.idempotent is False:
                raise ValueError("a read-only tool must be idempotent")
        elif self.idempotent is None or self.destructive is None:
            raise ValueError("a write tool must declare idempotent and destructive metadata")

    def mcp_annotations(self) -> ToolAnnotations:
        """Return the standard MCP annotations generated from these hints."""
        destructive = False if self.read_only else self.destructive
        idempotent = True if self.read_only else self.idempotent
        return ToolAnnotations(
            readOnlyHint=self.read_only,
            destructiveHint=destructive,
            idempotentHint=idempotent,
            openWorldHint=self.open_world,
        )


class ToolRegistry:
    def __init__(self, mcp: FastMCP, owner: str, owners: dict[str, str]) -> None:
        self._mcp = mcp
        self._owner = owner
        self._owners = owners

    def tool(
        self,
        name: str | None = None,
        *,
        metadata: ToolMetadata | None = None,
        description: str | None = None,
        strict_input: bool = False,
        **options,
    ):
        def register(fn):
            public = name or fn.__name__
            if public in self._owners:
                raise DuplicateToolError(
                    f"duplicate tool: {public} ({self._owners[public]}, {self._owner})"
                )
            if not isinstance(metadata, ToolMetadata):
                raise ValueError(f"tool {public} must declare metadata=ToolMetadata(read_only=...)")
            if "annotations" in options:
                raise ValueError(
                    f"tool {public} cannot set raw annotations; use ToolMetadata instead"
                )
            text = description if description is not None else inspect.getdoc(fn)
            if text is None or not text.strip():
                raise ValueError(f"tool {public} needs a non-empty description or docstring")
            if not isinstance(strict_input, bool):
                raise ValueError(f"tool {public} strict_input must be a boolean")
            self._mcp.add_tool(
                fn,
                name=public,
                description=f"{text.strip()}\n\n维护模块：{self._owner}",
                annotations=metadata.mcp_annotations(),
                **options,
            )
            self._owners[public] = self._owner
            if strict_input:
                self._enable_strict_input(public)
            return fn

        return register

    def _enable_strict_input(self, public: str) -> None:
        tool = self._mcp._tool_manager.get_tool(public)
        if tool is None:
            raise RuntimeError(f"registered tool is unavailable: {public}")
        properties = dict(tool.parameters.get("properties", {}))
        tool.parameters["additionalProperties"] = False
        string_fields = frozenset(
            name
            for name, schema in properties.items()
            if isinstance(schema, dict) and schema.get("type") == "string"
        )
        self._mcp.enable_strict_input(public, frozenset(properties), string_fields)
