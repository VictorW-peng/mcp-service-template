"""Normalize and compare complete tool input contracts without Nacos."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    """One tool as exposed by the local MCP server."""

    name: str
    description: str
    input_schema: Mapping[str, Any]


_UNORDERED_LIST_KEYWORDS = {"required", "enum", "type"}
_REORDERED_MAP_KEYWORDS = {
    "properties",
    "patternProperties",
    "$defs",
    "definitions",
    "dependentSchemas",
}
_RECURSIVE_KEYWORDS = {
    "items",
    "contains",
    "additionalProperties",
    "unevaluatedProperties",
    "unevaluatedItems",
    "if",
    "then",
    "else",
    "not",
    "propertyNames",
}
_RECURSIVE_LIST_KEYWORDS = {"allOf", "anyOf", "oneOf", "prefixItems"}


def normalize_schema(schema: Any) -> Any:
    """Sort unordered schema keywords without touching arrays in literal JSON values."""
    if not isinstance(schema, dict):
        return schema
    normalized = dict(schema)
    for key, value in schema.items():
        if key in _UNORDERED_LIST_KEYWORDS and isinstance(value, list):
            normalized[key] = sorted(value, key=lambda item: json.dumps(item, sort_keys=True))
        elif key in _REORDERED_MAP_KEYWORDS and isinstance(value, dict):
            normalized[key] = {name: normalize_schema(child) for name, child in value.items()}
        elif key in _RECURSIVE_KEYWORDS:
            normalized[key] = normalize_schema(value)
        elif key in _RECURSIVE_LIST_KEYWORDS and isinstance(value, list):
            normalized[key] = [normalize_schema(child) for child in value]
    return normalized


def _canonical_schema(schema: Mapping[str, Any]) -> str:
    return json.dumps(
        normalize_schema(schema), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )


def contract_signature(tools: Sequence[ToolSpec]) -> tuple[tuple[str, str], ...]:
    """Return a description-independent, order-independent input contract signature."""
    return tuple(sorted((tool.name, _canonical_schema(tool.input_schema)) for tool in tools))


def contracts_match(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> bool:
    return contract_signature(existing) == contract_signature(current)


def _difference_paths(existing: Any, current: Any, path: str) -> list[str]:
    if existing == current:
        return []
    if isinstance(existing, dict) and isinstance(current, dict):
        paths = []
        for key in sorted(set(existing) | set(current)):
            child = f"{path}.{key}" if path else str(key)
            if key not in existing or key not in current:
                paths.append(child)
            else:
                paths.extend(_difference_paths(existing[key], current[key], child))
        return paths
    return [path or "$"]


def describe_contract_difference(existing: Sequence[ToolSpec], current: Sequence[ToolSpec]) -> str:
    """Name changed tools and the nested input-schema paths that differ."""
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
        paths = _difference_paths(
            normalize_schema(old[name].input_schema),
            normalize_schema(new[name].input_schema),
            "",
        )
        if paths:
            parts.append(f"工具 {name} 的输入契约不同：{'、'.join(paths)}")
    return "；".join(parts) or "工具契约一致"


def _annotations_snapshot(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True, exclude_none=True)
    return dict(value)


def contract_snapshot(tools: Sequence[Any], definition_version: str) -> dict[str, Any]:
    """Build the versioned, protocol-visible snapshot of the listed tools."""
    entries = []
    for tool in sorted(tools, key=lambda item: item.name):
        input_schema = getattr(tool, "inputSchema", None) or {}
        output_schema = getattr(tool, "outputSchema", None)
        entries.append(
            {
                "name": tool.name,
                "title": getattr(tool, "title", None),
                "description": getattr(tool, "description", None) or "",
                "inputSchema": normalize_schema(input_schema),
                "outputSchema": normalize_schema(output_schema),
                "annotations": _annotations_snapshot(getattr(tool, "annotations", None)),
            }
        )
    return {"definition_version": definition_version, "tools": entries}


def contract_snapshot_text(snapshot: Mapping[str, Any]) -> str:
    """Serialize a contract snapshot deterministically for review and comparison."""
    return json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
