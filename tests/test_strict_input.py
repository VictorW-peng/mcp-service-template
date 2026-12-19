import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata


def build(strict: bool, calls: list[str] | None = None):
    calls = calls if calls is not None else []

    def register(tools, context):
        @tools.tool(
            name="lookup",
            metadata=ToolMetadata(read_only=True),
            strict_input=strict,
        )
        def lookup(query: str) -> str:
            """Return the query value."""
            calls.append(query)
            return query

    return create_app(Settings(), business=BusinessApp((ModuleDefinition("sample", register),))), calls


@pytest.mark.asyncio
async def test_strict_tool_public_schema_forbids_additional_properties(mcp_client):
    app, _ = build(True)
    async with mcp_client(app) as session:
        (tool,) = (await session.list_tools()).tools
        assert tool.inputSchema["additionalProperties"] is False
        assert tool.inputSchema["required"] == ["query"]
        assert set(tool.inputSchema["properties"]) == {"query"}


@pytest.mark.asyncio
async def test_non_strict_tool_schema_and_valid_input_behavior_are_unchanged(mcp_client):
    app, calls = build(False)
    async with mcp_client(app) as session:
        (tool,) = (await session.list_tools()).tools
        assert "additionalProperties" not in tool.inputSchema
        result = await session.call_tool("lookup", {"query": "ok"})
        assert not result.isError and result.content[0].text == "ok"
    assert calls == ["ok"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "ok", "extra": "should-not-leak"},
        {"query": "ok", "page": 1},
        {"query": "ok", "limit": 100},
        {"query": 7},
        {"query": True},
        {"query": ["ok"]},
        {},
    ],
)
async def test_strict_tool_rejects_raw_extra_or_wrong_typed_fields_before_service(
    arguments, mcp_client,
):
    app, calls = build(True)
    async with mcp_client(app) as session:
        result = await session.call_tool("lookup", arguments)
        assert result.isError
        assert "Invalid tool arguments" in result.content[0].text
        assert "should-not-leak" not in str(result)
    assert calls == []


@pytest.mark.asyncio
async def test_strict_field_names_come_from_the_public_input_not_the_tool_name(mcp_client):
    calls = []

    def register(tools, context):
        @tools.tool(name="anything", metadata=ToolMetadata(read_only=True), strict_input=True)
        def handler(some_text: str) -> str:
            """Return a value."""
            calls.append(some_text)
            return some_text

    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),))
    )
    async with mcp_client(app) as session:
        assert not (await session.call_tool("anything", {"some_text": "x"})).isError
        rejected = await session.call_tool("anything", {"some_text": "x", "other": 1})
        assert rejected.isError
    assert calls == ["x"]


def test_strict_input_must_be_a_boolean():
    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True), strict_input="yes")
        def lookup(query: str) -> str:
            """Return the query."""
            return query

    with pytest.raises(ValueError, match="strict_input"):
        create_app(Settings(), business=BusinessApp((ModuleDefinition("sample", register),)))
