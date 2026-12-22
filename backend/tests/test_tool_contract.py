import copy
import json
from types import SimpleNamespace

import pytest
from mcp.types import ToolAnnotations

from app.core.tool_contract import (
    ToolSpec,
    contract_signature,
    contract_snapshot,
    contract_snapshot_text,
    contracts_match,
    describe_contract_difference,
    normalize_schema,
)


def nested_schema():
    return {
        "type": "object",
        "properties": {
            "filter": {
                "type": "object",
                "properties": {
                    "level": {
                        "type": "string",
                        "enum": ["warning", "info"],
                        "description": "告警级别",
                    },
                    "since": {"type": ["string", "null"]},
                },
                "required": ["level"],
            },
            "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
        },
        "required": ["filter", "limit"],
    }


def spec(schema=None, name="query_alerts", description="query alerts"):
    return ToolSpec(name=name, description=description, input_schema=schema or nested_schema())


def test_normalize_schema_sorts_unordered_keywords_without_mutating_input():
    schema = {
        "type": ["null", "string"],
        "enum": ["z", "a"],
        "required": ["b", "a"],
        "const": [2, 1],
    }
    normalized = normalize_schema(schema)
    assert normalized["type"] == ["null", "string"]
    assert normalized["enum"] == ["a", "z"]
    assert normalized["required"] == ["a", "b"]
    assert normalized["const"] == [2, 1]
    assert normalized is not schema
    assert schema["required"] == ["b", "a"]


def test_normalize_schema_keeps_arrays_inside_enum_literals_as_written():
    normalized = normalize_schema({"enum": [[2, 1], [0, 3]]})
    assert normalized["enum"] == [[0, 3], [2, 1]]


def test_normalize_schema_recurses_through_all_supported_containers():
    inner = {"required": ["b", "a"]}
    schema = {
        "properties": {"p": inner},
        "patternProperties": {"^x": inner},
        "$defs": {"D": inner},
        "definitions": {"E": inner},
        "dependentSchemas": {"d": inner},
        "items": inner,
        "contains": inner,
        "additionalProperties": inner,
        "if": inner,
        "then": inner,
        "else": inner,
        "not": inner,
        "propertyNames": inner,
        "allOf": [inner],
        "anyOf": [inner],
        "oneOf": [inner],
        "prefixItems": [inner],
    }
    normalized = normalize_schema(schema)
    assert normalized["properties"]["p"]["required"] == ["a", "b"]
    assert normalized["patternProperties"]["^x"]["required"] == ["a", "b"]
    assert normalized["$defs"]["D"]["required"] == ["a", "b"]
    assert normalized["definitions"]["E"]["required"] == ["a", "b"]
    assert normalized["dependentSchemas"]["d"]["required"] == ["a", "b"]
    for keyword in (
        "items",
        "contains",
        "additionalProperties",
        "if",
        "then",
        "else",
        "not",
        "propertyNames",
    ):
        assert normalized[keyword]["required"] == ["a", "b"]
    for keyword in ("allOf", "anyOf", "oneOf", "prefixItems"):
        assert normalized[keyword][0]["required"] == ["a", "b"]


def test_description_change_is_not_a_contract_change():
    assert contracts_match([spec(description="old")], [spec(description="new")])


def test_tool_order_and_object_key_order_do_not_affect_the_contract():
    other = spec(schema={"type": "object", "properties": {}}, name="other")
    reordered = json.loads(json.dumps(nested_schema(), sort_keys=True))
    reordered = {key: reordered[key] for key in reversed(list(reordered))}
    assert contracts_match([spec(), other], [other, spec(schema=reordered)])


def test_unordered_schema_arrays_do_not_affect_the_contract():
    changed = copy.deepcopy(nested_schema())
    changed["required"].reverse()
    changed["properties"]["filter"]["properties"]["level"]["enum"].reverse()
    changed["properties"]["filter"]["properties"]["since"]["type"].reverse()
    assert contracts_match([spec()], [spec(schema=changed)])


def test_literal_arrays_in_enum_values_are_still_compared():
    old = {"type": "object", "properties": {"mode": {"enum": [[1, 2], [3, 4]]}}}
    new = {"type": "object", "properties": {"mode": {"enum": [[2, 1], [3, 4]]}}}
    assert not contracts_match([spec(schema=old)], [spec(schema=new)])


def test_nested_enum_addition_is_detected_with_its_field_path():
    changed = copy.deepcopy(nested_schema())
    changed["properties"]["filter"]["properties"]["level"]["enum"].append("debug")
    assert not contracts_match([spec()], [spec(schema=changed)])
    message = describe_contract_difference([spec()], [spec(schema=changed)])
    assert "query_alerts" in message
    assert "properties.filter.properties.level.enum" in message


def test_field_description_constraint_default_and_required_changes_are_detected():
    changes = []
    description = copy.deepcopy(nested_schema())
    description["properties"]["filter"]["properties"]["level"]["description"] = "changed"
    changes.append((description, "properties.filter.properties.level.description"))
    constraint = copy.deepcopy(nested_schema())
    constraint["properties"]["limit"]["maximum"] = 200
    changes.append((constraint, "properties.limit.maximum"))
    default = copy.deepcopy(nested_schema())
    default["properties"]["limit"]["default"] = 30
    changes.append((default, "properties.limit.default"))
    required = copy.deepcopy(nested_schema())
    required["required"].remove("limit")
    changes.append((required, "required"))
    for schema, path in changes:
        assert not contracts_match([spec()], [spec(schema=schema)])
        assert path in describe_contract_difference([spec()], [spec(schema=schema)])


def test_added_and_removed_tools_are_described():
    current = [spec(name="extra")]
    assert not contracts_match([spec()], current)
    message = describe_contract_difference([spec()], current)
    assert "query_alerts" in message and "extra" in message


def test_contract_signature_ignores_description_and_is_stable():
    one = contract_signature([spec(description="one")])
    two = contract_signature([spec(description="two")])
    assert one == two
    assert one[0][0] == "query_alerts"
    assert isinstance(one[0][1], str)


def tool(name, annotation=None):
    return SimpleNamespace(
        name=name,
        title=f"{name} title",
        description=f"{name} description",
        inputSchema={
            "type": "object",
            "required": ["b", "a"],
            "properties": {"a": {"type": "string"}},
        },
        outputSchema={"type": "object", "properties": {"value": {"type": "string"}}},
        annotations=annotation,
        meta={"hidden": True},
        icons=[],
        execution=None,
    )


def test_contract_snapshot_selects_only_protocol_visible_fields_in_name_order():
    annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
    snapshot = contract_snapshot([tool("zeta"), tool("alpha", annotations)], "0.2.0")
    assert snapshot["definition_version"] == "0.2.0"
    assert [entry["name"] for entry in snapshot["tools"]] == ["alpha", "zeta"]
    entry = snapshot["tools"][0]
    assert set(entry) == {
        "name",
        "title",
        "description",
        "inputSchema",
        "outputSchema",
        "annotations",
    }
    assert entry["inputSchema"]["required"] == ["a", "b"]
    assert entry["annotations"]["readOnlyHint"] is True
    assert entry["annotations"].get("openWorldHint") is None
    assert "meta" not in entry and "icons" not in entry and "execution" not in entry


def test_contract_snapshot_text_is_stable_json():
    snapshot = contract_snapshot([tool("alpha")], "0.2.0")
    text = contract_snapshot_text(snapshot)
    assert text.endswith("\n")
    assert json.loads(text) == snapshot
    assert contract_snapshot_text(snapshot) == text


def test_tool_contract_module_does_not_import_nacos():
    import subprocess
    import sys
    import os
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; import app.core.tool_contract; "
        "assert not any(m.startswith('app.core.nacos') for m in sys.modules)"
    )
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_nested_enum_module_lists_and_calls_through_the_official_client(mcp_client):
    from app.core.application import create_app
    from app.core.config import Settings
    from app.extensions import BusinessApp
    from tests.support.nested_contract import module

    app = create_app(Settings(), business=BusinessApp((module,)))
    async with mcp_client(app) as session:
        tools = (await session.list_tools()).tools
        assert [tool.name for tool in tools] == ["query_alerts"]
        schema = tools[0].inputSchema
        assert schema["properties"]["filter"]["$ref"] == "#/$defs/AlertFilter"
        assert schema["$defs"]["AlertLevel"]["enum"] == ["low", "high"]
        result = await session.call_tool("query_alerts", {"filter": {"level": "high"}, "limit": 5})
        assert not result.isError
        assert result.structuredContent == {"matched": 5, "level": "high"}
        defaulted = await session.call_tool("query_alerts", {"filter": {}})
        assert not defaulted.isError
        assert defaulted.structuredContent == {"matched": 10, "level": "low"}
        invalid = await session.call_tool("query_alerts", {"filter": {"level": "unknown"}})
        assert invalid.isError


@pytest.mark.asyncio
async def test_nested_enum_change_in_the_listed_schema_is_a_contract_change():
    from app.core.application import create_app
    from app.core.config import Settings
    from app.extensions import BusinessApp
    from tests.support.nested_contract import module

    app = create_app(Settings(), business=BusinessApp((module,)))
    (tool,) = await app.state.mcp.list_tools()
    existing = ToolSpec(
        name=tool.name, description=tool.description or "", input_schema=tool.inputSchema
    )
    changed_schema = copy.deepcopy(tool.inputSchema)
    changed_schema["$defs"]["AlertLevel"]["enum"].append("critical")
    current = ToolSpec(
        name=tool.name, description=tool.description or "", input_schema=changed_schema
    )
    assert not contracts_match([existing], [current])
    message = describe_contract_difference([existing], [current])
    assert "query_alerts" in message
    assert "$defs.AlertLevel.enum" in message
