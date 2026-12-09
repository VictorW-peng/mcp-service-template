"""Tool contract extraction and comparison for Nacos registration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class ToolSpec:
    """One tool as exposed by the local MCP server."""

    name: str
    description: str
    input_schema: Mapping[str, Any]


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


def parameter_shape(schema: Mapping[str, Any]) -> tuple[tuple[str, str, bool], ...]:
    """Return the comparable shape of an input schema: names, types and required flags."""
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        properties = {}
    required = schema.get("required")
    required_names = set(required) if isinstance(required, (list, tuple, set)) else set()
    shape = []
    for name in sorted(properties):
        spec = properties[name] if isinstance(properties[name], Mapping) else {}
        value = spec.get("type", "any")
        if isinstance(value, (list, tuple)):
            kind = "|".join(sorted(str(item) for item in value))
        else:
            kind = str(value)
        shape.append((str(name), kind, name in required_names))
    return tuple(shape)


def contract_signature(
    tools: Sequence[ToolSpec],
) -> tuple[tuple[str, tuple[tuple[str, str, bool], ...]], ...]:
    """A description-independent signature; Nacos does not require descriptions to match."""
    return tuple(sorted((tool.name, parameter_shape(tool.input_schema)) for tool in tools))


def contracts_match(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> bool:
    return contract_signature(existing) == contract_signature(current)


def describe_contract_difference(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> str:
    """Explain the first level of difference so the operator knows what to change."""
    old = {tool.name: tool for tool in existing}
    new = {tool.name: tool for tool in current}
    parts = []
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    if added:
        parts.append("新增工具 " + "、".join(added))
    if removed:
        parts.append("移除工具 " + "、".join(removed))
    for name in sorted(set(old) & set(new)):
        if parameter_shape(old[name].input_schema) != parameter_shape(new[name].input_schema):
            parts.append("工具 " + name + " 的参数不同")
    return "；".join(parts) or "工具契约不同"
