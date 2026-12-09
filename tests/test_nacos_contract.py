from app.core.nacos.contract import (
    ToolSpec,
    contracts_match,
    describe_contract_difference,
    parameter_shape,
)


def tool(name="add", description="add two numbers", schema=None):
    return ToolSpec(
        name=name,
        description=description,
        input_schema=schema or {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        },
    )


def test_description_change_is_not_a_contract_change():
    assert contracts_match([tool(description="old")], [tool(description="new")])


def test_parameter_type_change_is_a_contract_change():
    changed = tool(schema={
        "type": "object",
        "properties": {"a": {"type": "string"}, "b": {"type": "integer"}},
        "required": ["a", "b"],
    })
    assert not contracts_match([tool()], [changed])
    assert "add" in describe_contract_difference([tool()], [changed])


def test_required_change_is_a_contract_change():
    changed = tool(schema={
        "type": "object",
        "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        "required": ["a"],
    })
    assert not contracts_match([tool()], [changed])


def test_added_or_removed_tool_is_a_contract_change():
    assert not contracts_match([tool()], [tool(), tool("minus")])
    assert "minus" in describe_contract_difference([tool()], [tool(), tool("minus")])


def test_schema_without_properties_has_empty_shape():
    assert parameter_shape({}) == ()
    assert parameter_shape({"properties": None}) == ()
