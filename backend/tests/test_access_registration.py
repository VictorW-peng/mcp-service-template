from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.extensions import (
    AccessDecision,
    OperationReceipt,
    Principal,
    SubjectKind,
    ToolAccessPolicy,
    current_access_context,
    record_write_dispatch,
)


def test_immutable_authorization_and_scope():
    fields = ["public"]
    projection = AccessDecision(True, result_scope={"fields": fields})
    fields.append("private")
    assert projection.result_scope["fields"] == ("public",)
    with pytest.raises(TypeError):
        projection.result_scope["public_only"] = True
    with pytest.raises(ValueError):
        Principal(SubjectKind.USER, "", "app", frozenset())
    with pytest.raises(ValueError):
        AccessDecision(1)
    with pytest.raises(RuntimeError):
        current_access_context()
    with pytest.raises(RuntimeError):
        record_write_dispatch()


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"required_scopes": ("a", "a")},
        {"required_scopes": (" ",)},
        {"authorize": object()},
        {"required_scopes": ("a",), "confirmation_required": 0},
        {"required_scopes": ("a",), "operation_id_required": 1},
    ],
)
def test_invalid_access_policy(kwargs):
    with pytest.raises(ValueError):
        ToolAccessPolicy(**kwargs)


def test_receipt_requires_aware_time():
    with pytest.raises(ValidationError):
        OperationReceipt(
            operation_id="one", execution_state="completed", recorded_at=datetime.now()
        )
    OperationReceipt(operation_id="one", execution_state="unknown", recorded_at=datetime.now(UTC))


@pytest.mark.parametrize(
    "key,value",
    [
        ("mcp_delegation_secret", "sensitive-marker"),
        ("mcp_delegation_secret", "x" * 31),
        ("mcp_delegation_issuer", "a" * 129),
        ("mcp_delegation_max_ttl_seconds", 3601),
        ("mcp_confirmation_max_ttl_seconds", 0),
        ("mcp_access_clock_skew_seconds", -1),
        ("mcp_delegation_issuer", " "),
        ("mcp_confirmation_max_ttl_seconds", 3601),
        ("mcp_delegation_max_ttl_seconds", 0),
        ("mcp_access_clock_skew_seconds", 301),
    ],
)
def test_access_config_boundaries(key, value):
    with pytest.raises(ValidationError) as err:
        Settings(**{key: value})
    assert "sensitive-marker" not in str(err.value)


def test_only_one_provider_before_instantiation():
    from app.core.application import create_app
    from app.extensions import BusinessApp, ModuleDefinition

    def module(name):
        return ModuleDefinition(
            name, lambda *_: None, receipt_provider=lambda _: pytest.fail("called")
        )

    with pytest.raises(ValueError, match="receipt"):
        create_app(Settings(), business=BusinessApp((module("one"), module("two"))))


@pytest.mark.parametrize(
    "options",
    [
        None,
        {"authorize": None},
        {"confirmation_required": None},
        {"operation_id_required": False},
        {"confirmation_required": False},
    ],
)
def test_writes_cannot_omit_safety_declarations(options):
    from app.core.application import create_app
    from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata

    class Allow:
        def authorize(self, context):
            return AccessDecision(True)

    def register(tools, context):
        defaults = dict(
            required_scopes=("write",),
            authorize=Allow(),
            operation_id_required=True,
            confirmation_required=True,
        )
        access = None if options is None else ToolAccessPolicy(**(defaults | options))

        @tools.tool(
            access=access, metadata=ToolMetadata(read_only=False, destructive=True, idempotent=True)
        )
        def update():
            """Update one object."""

    with pytest.raises(ValueError, match="write access"):
        create_app(Settings(), business=BusinessApp((ModuleDefinition("sample", register),)))


@pytest.mark.parametrize("ttl,skew,length", [(1, 0, 1), (3600, 300, 128)])
def test_valid_access_configuration_limits(ttl, skew, length):
    from secrets import token_hex

    secret = token_hex(16)
    settings = Settings(
        mcp_delegation_secret=secret,
        mcp_delegation_issuer="a" * length,
        mcp_delegation_max_ttl_seconds=ttl,
        mcp_confirmation_max_ttl_seconds=ttl,
        mcp_access_clock_skew_seconds=skew,
    )
    assert settings.mcp_delegation_secret.get_secret_value() == secret
    assert secret not in repr(settings)
    assert settings.mcp_access_clock_skew_seconds == skew
    assert (
        settings.mcp_confirmation_max_ttl_seconds == settings.mcp_delegation_max_ttl_seconds == ttl
    )


@pytest.mark.asyncio
async def test_receipt_provider_reserves_name_before_creation_and_registers_once():
    from app.core.application import create_app
    from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata
    from tests.support.access import SECRET, SOURCE, Permissions

    class Provider(Permissions):
        source = SOURCE

        async def lookup(self, operation_id, *, principal):
            return None

    def register(tools, ctx):
        @tools.tool(metadata=ToolMetadata(read_only=True))
        def get_operation_receipt() -> str:
            """Business tool using the reserved name."""
            return "custom"

    created = []

    def factory(ctx):
        created.append(ctx.module_name)
        return Provider()

    owner = ModuleDefinition("owner", lambda *_: None, receipt_provider=factory)
    other = ModuleDefinition("other", lambda *_: None)
    settings = Settings(mcp_delegation_secret=SECRET)
    with pytest.raises(ValueError, match="duplicate tool: get_operation_receipt"):
        create_app(settings, business=BusinessApp((owner, ModuleDefinition("other", register))))
    assert created == []
    with pytest.raises(ValueError, match="MCP_DELEGATION_SECRET"):
        create_app(Settings(), business=BusinessApp((owner,)))
    created.clear()
    app = create_app(settings, business=BusinessApp((other, owner)))
    tools = await app.state.mcp.list_tools()
    assert [t.name for t in tools] == ["get_operation_receipt"]
    assert tools[0].annotations.readOnlyHint is True
    assert created == ["owner"]


@pytest.mark.parametrize("invalid", ["presence", "missing", "extra", "nested"])
def test_receipt_result_requires_consistent_strict_models(invalid):
    from app.core.request_context import result_call
    from app.extensions import OperationReceiptResult, build_result_meta
    from tests.support.access import SOURCE

    with result_call("public"):
        meta = build_result_meta(sources=[SOURCE], data_time=None)
    receipt = dict(operation_id="op", execution_state="completed", recorded_at=datetime.now(UTC))
    data = dict(found=True, receipt=receipt, result_meta=meta)
    if invalid == "presence":
        data["found"] = False
    elif invalid == "missing":
        del data["result_meta"]
    elif invalid == "extra":
        data["extra"] = "hidden"
    else:
        receipt["extra"] = "hidden"
    with pytest.raises(ValidationError):
        OperationReceiptResult.model_validate(data)


@pytest.mark.parametrize("failure", ["structured_output", "result_meta", "extra"])
def test_protected_registration_enforces_strict_output(failure):
    from pydantic import BaseModel, ConfigDict

    from app.core.application import create_app
    from app.extensions import BusinessApp, ModuleDefinition, ResultMeta, ToolMetadata
    from tests.support.access import SECRET, Answer

    class Incomplete(BaseModel):
        model_config = ConfigDict(extra="forbid")
        found: bool

    class OpenReceipt(BaseModel):
        operation_id: str

    class Unsafe(BaseModel):
        model_config = ConfigDict(extra="forbid")
        result_meta: ResultMeta
        receipt: OpenReceipt

    def register(tools, context):
        def query():
            """Query one protected record."""

        query.__annotations__["return"] = {
            "structured_output": Answer,
            "result_meta": Incomplete,
            "extra": Unsafe,
        }[failure]
        tools.tool(
            metadata=ToolMetadata(read_only=True),
            access=ToolAccessPolicy(("query",)),
            structured_output=failure != "structured_output",
        )(query)

    with pytest.raises(ValueError, match=failure):
        create_app(
            Settings(mcp_delegation_secret=SECRET),
            business=BusinessApp((ModuleDefinition("sample", register),)),
        )
