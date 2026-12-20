import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import (
    AccessDecision, ToolAccessPolicy, OperationReceiptResult,
    BusinessApp,
    DuplicateToolError,
    ModuleDefinition,
    ToolMetadata,
)
from mcp.types import ToolAnnotations


def build(register, name="sample"):
    return create_app(Settings(mcp_delegation_secret="x" * 32), business=BusinessApp((ModuleDefinition(name, register),)))


def test_read_only_metadata_sets_framework_hints():
    annotations = ToolMetadata(read_only=True, open_world=False).mcp_annotations()
    assert annotations.readOnlyHint is True
    assert annotations.destructiveHint is False
    assert annotations.idempotentHint is True
    assert annotations.openWorldHint is False


def test_write_metadata_maps_declared_hints():
    annotations = ToolMetadata(
        read_only=False, idempotent=True, destructive=False, open_world=True
    ).mcp_annotations()
    assert annotations.readOnlyHint is False
    assert annotations.destructiveHint is False
    assert annotations.idempotentHint is True
    assert annotations.openWorldHint is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"read_only": False},
        {"read_only": False, "destructive": False},
        {"read_only": False, "idempotent": True},
        {"read_only": True, "destructive": True},
        {"read_only": True, "idempotent": False},
        {"read_only": "yes"},
        {"read_only": None, "idempotent": True, "destructive": True},
        {"read_only": True, "open_world": "false"},
        {"read_only": False, "idempotent": True, "destructive": "no"},
    ],
)
def test_metadata_rejects_missing_or_contradictory_hints(kwargs):
    with pytest.raises(ValueError):
        ToolMetadata(**kwargs)


def test_missing_metadata_fails_at_assembly():
    def register(tools, context):
        @tools.tool()
        def missing() -> str:
            """Return a value."""
            return "ok"

    with pytest.raises(ValueError, match="metadata"):
        build(register)


def test_raw_annotations_cannot_bypass_metadata():
    def register(tools, context):
        @tools.tool(
            metadata=ToolMetadata(read_only=True),
            annotations=ToolAnnotations(readOnlyHint=False),
        )
        def annotated() -> str:
            """Return a value."""
            return "ok"

    with pytest.raises(ValueError, match="annotations"):
        build(register)


def test_metadata_must_be_a_tool_metadata_value():
    def register(tools, context):
        @tools.tool(metadata=object())
        def wrong() -> str:
            """Return a value."""
            return "ok"

    with pytest.raises(ValueError, match="metadata"):
        build(register)


@pytest.mark.parametrize("docstring", [None, "", "   \n", "  "])
def test_description_is_required(docstring):
    def register(tools, context):
        def documented() -> str:
            return "ok"

        if docstring is not None:
            documented.__doc__ = docstring

        tools.tool(metadata=ToolMetadata(read_only=True))(documented)

    with pytest.raises(ValueError, match="description"):
        build(register)


def test_explicit_blank_description_does_not_fall_back_to_the_docstring():
    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True), description="  ")
        def documented() -> str:
            """A valid docstring."""
            return "ok"

    with pytest.raises(ValueError, match="description"):
        build(register)


def test_duplicate_name_check_precedes_metadata_validation():
    def register(tools, context):
        @tools.tool(name="replay", metadata=ToolMetadata(read_only=True))
        def first() -> str:
            """First."""
            return "first"

        @tools.tool(name="replay")
        def second() -> str:
            """Second."""
            return "second"

    with pytest.raises(DuplicateToolError, match="replay.*sample"):
        build(register)


@pytest.mark.asyncio
async def test_public_annotations_and_maintenance_module_are_visible(mcp_client):
    def register(tools, context):
        @tools.tool(
            name="lookup",
            title="查询",
            metadata=ToolMetadata(read_only=True, open_world=False),
            description="用途：查询对象。\n边界：只读。",
        )
        def lookup() -> str:
            """This docstring must lose to the explicit description."""
            return "ok"

        class Rule:
            def authorize(self, context):
                return AccessDecision(False)

        @tools.tool(
            name="update",
            access=ToolAccessPolicy(authorize=Rule(), confirmation_required=True,
                                    operation_id_required=True),
            structured_output=True,
            metadata=ToolMetadata(read_only=False, idempotent=False, destructive=True),
        )
        def update() -> OperationReceiptResult:
            """Update one object."""
            raise AssertionError("metadata-only test")

    async with mcp_client(build(register, name="catalog")) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}

    lookup = tools["lookup"]
    assert lookup.title == "查询"
    assert lookup.description == "用途：查询对象。\n边界：只读。\n\n维护模块：catalog"
    assert lookup.annotations.readOnlyHint is True
    assert lookup.annotations.destructiveHint is False
    assert lookup.annotations.idempotentHint is True
    assert lookup.annotations.openWorldHint is False

    update = tools["update"]
    assert update.description.endswith("\n\n维护模块：catalog")
    assert update.annotations.readOnlyHint is False
    assert update.annotations.destructiveHint is True
    assert update.annotations.idempotentHint is False
