"""Nacos registration for the single MCP application."""

from app.core.nacos.contract import Endpoint, ServerDefinition
from app.core.nacos.registry import NacosRegistry
from app.core.tool_contract import ToolSpec

__all__ = ["Endpoint", "NacosRegistry", "ServerDefinition", "ToolSpec"]
