"""Nacos registration for the single MCP application."""

from app.core.nacos.contract import Endpoint, ServerDefinition, ToolSpec
from app.core.nacos.registry import NacosRegistry

__all__ = ["Endpoint", "NacosRegistry", "ServerDefinition", "ToolSpec"]
