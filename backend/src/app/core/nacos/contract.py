"""Nacos endpoint and server-definition value objects."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.tool_contract import ToolSpec


@dataclass(frozen=True)
class Endpoint:
    """A registered runtime endpoint."""

    address: str
    port: int


@dataclass(frozen=True)
class ServerDefinition:
    """The parts of a Nacos MCP definition this application compares."""

    version: str
    protocol: str
    tools: tuple[ToolSpec, ...]
    endpoints: tuple[Endpoint, ...] = ()
