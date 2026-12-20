import asyncio

import pytest
from pydantic import BaseModel, ConfigDict

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import (
    BusinessApp,
    ModuleDefinition,
    ToolAccessPolicy,
    ToolMetadata,
    build_result_meta,
)
from tests.support.access import (
    SECRET,
    SOURCE,
    Answer,
    Permissions,
    application,
    error,
    request,
)
from tests.support.signing import signed_meta


@pytest.mark.asyncio
async def test_dynamic_access_and_strict_input(mcp_client, caplog):
    permissions = Permissions()
    app = application(permissions)

    def token(**changes):
        return signed_meta(SECRET, app.title, **changes)

    async with mcp_client(app) as session:
        (tool,) = (await session.list_tools()).tools
        assert set(tool.inputSchema["properties"]) == {"value", "nested"}

        async def call(meta, **args):
            return await session.call_tool(tool.name, args, meta=meta)

        for invalid in [
            {},
            {"app/delegation": "private-marker"},
            token(delegation={"typ": "confirmation"}),
            token(delegation={"aud": [app.title]}),
            token(delegation={"iat": False}),
            token(delegation={"scope": "read"}),
            token(delegation={"iss": "wrong"}),
            token(delegation={"exp": 1}),
            token(delegation={"sub_type": "other"}),
        ]:
            error(await call(invalid, confirmed=True), "UNAUTHENTICATED")
        meta = token()
        error(await call(meta, confirmed=True), "INVALID_ARGUMENT")
        error(await call(token(scopes=())), "ACCESS_DENIED")
        assert permissions.checks == []
        success = await call(meta, nested=["2"])
        assert success.structuredContent["value"] == 7
        (context,) = permissions.calls
        assert context.arguments == {"value": 7, "nested": (2,)}
        assert context.request_id == success.structuredContent["result_meta"]["request_id"]
        permissions.allowed = False
        error(await call(meta), "ACCESS_DENIED")
        permissions.allowed = "fail"
        error(await call(meta), "INTERNAL_ERROR")
        permissions.allowed = 1
        error(await call(meta), "INTERNAL_ERROR")
        permissions.allowed = True
        error(await call(token(kind="service")), "ACCESS_DENIED")
        assert len(permissions.calls) == 1
        permissions.scope = {"public_only": True}
        assert not (await call(token(kind="service"))).isError
    assert "private-marker" not in caplog.text and meta["app/delegation"] not in caplog.text


@pytest.mark.asyncio
async def test_proof_is_bound_to_raw_input_and_consumed_after_authorization(mcp_client):
    permissions = Permissions()
    app = application(permissions, write=True)
    name = "inspect_value"
    args = {"value": "7", "nested": [1]}
    meta = signed_meta(SECRET, app.title, operation="op-1", tool=name, arguments=args)
    async with mcp_client(app) as session:

        async def call(headers, data=args):
            return await session.call_tool(name, data, meta=headers)

        error(
            await call({k: v for k, v in meta.items() if k != "app/operation_id"}),
            "INVALID_ARGUMENT",
        )
        for invalid in ["", "a" * 129, "-first", "line\n", 4]:
            error(await call(meta | {"app/operation_id": invalid}), "INVALID_ARGUMENT")
        error(await call(meta | {"app/operation_id": " "}), "INVALID_ARGUMENT")
        error(await call(meta | {"app/operation_id": "other"}), "CONFIRMATION_INVALID")
        error(await call(signed_meta(SECRET, app.title, operation="op-1")), "CONFIRMATION_REQUIRED")
        for bad in [{"value": 7, "nested": [1]}, {"nested": [1]}, args | {"nested": None}]:
            error(await call(meta, bad), "CONFIRMATION_INVALID")
        permissions.allowed = False
        error(await call(meta), "ACCESS_DENIED")
        permissions.allowed = True
        assert not permissions.calls
        pair = await asyncio.gather(call(meta), call(meta, dict(reversed(args.items()))))
        assert sum(not r.isError for r in pair) == 1
        error(next(r for r in pair if r.isError), "CONFIRMATION_INVALID")
        error(await call(meta), "CONFIRMATION_INVALID")
        (context,) = permissions.calls
        assert context.operation_id == "op-1" and context.args_digest.startswith("sha256:")
        assert all(c.operation_id is None for c in permissions.checks)


@pytest.mark.asyncio
async def test_automatic_receipt_tool_uses_query_and_trusted_principal(mcp_client):
    from datetime import UTC, datetime

    from app.extensions import OperationReceipt

    lookups = []

    class Provider(Permissions):
        source = SOURCE

        async def lookup(self, operation_id, *, principal):
            lookups.append(operation_id)
            if operation_id == "unavailable":
                raise TimeoutError()
            if operation_id == "missing" or principal.subject_id != "u1":
                return None
            return OperationReceipt(
                operation_id="op", execution_state="completed", recorded_at=datetime.now(UTC)
            )

    app = application(Permissions(), provider=lambda ctx: Provider())
    facts = []
    app.state.mcp.observe_access = facts.append
    async with mcp_client(app) as session:

        async def find(key, subject="u1"):
            return await session.call_tool(
                "get_operation_receipt",
                {"operation_id": key},
                meta=signed_meta(SECRET, app.title, subject=subject, operation="wrong"),
            )

        error(
            await session.call_tool("get_operation_receipt", {"operation_id": "op"}),
            "UNAUTHENTICATED",
        )
        error(await find(" "), "INVALID_ARGUMENT")
        assert not lookups
        error(await find("unavailable"), "DEPENDENCY_TIMEOUT", "unknown")
        assert facts[-1].receipt_found is None
        error(await find("other"), "INTERNAL_ERROR", "completed")
        assert (await find("op")).structuredContent["receipt"]["execution_state"] == "completed"
        assert facts[-1].receipt_found is True
        assert facts[-1].receipt_execution_state.value == "completed"
        for result in [await find("op", "u2"), await find("missing")]:
            assert result.structuredContent["found"] is False
            assert result.structuredContent["receipt"] is None
            assert result.structuredContent["result_meta"]["sources"] == [SOURCE.model_dump()]
        assert all(
            f.receipt_found is False and f.receipt_execution_state is None for f in facts[-2:]
        )
        assert lookups == ["unavailable", "other", "op", "op", "missing"]


@pytest.mark.asyncio
async def test_sdk_context_is_excluded_and_nested_extras_are_read_only():
    from mcp.server.fastmcp import Context
    from pydantic import HttpUrl

    class Payload(BaseModel):
        model_config = ConfigDict(extra="allow")
        value: int = 9
        target: HttpUrl
        payload: bytes
        labels: dict[int, str]

    auth = Permissions()

    def register(tools, context):
        @tools.tool(
            metadata=ToolMetadata(read_only=True),
            access=ToolAccessPolicy(authorize=auth),
            structured_output=True,
        )
        def inspect_value(data: Payload, ctx: Context) -> Answer:
            """Read the supplied value."""
            assert ctx.request_id == "1"
            return Answer(
                value=data.value, result_meta=build_result_meta(sources=[SOURCE], data_time=None)
            )

    app = create_app(
        Settings(mcp_delegation_secret=SECRET),
        business=BusinessApp((ModuleDefinition("sample", register),)),
    )
    with request(app) as mcp:
        result = await mcp.call_tool(
            "inspect_value",
            {
                "data": {
                    "extra": [1],
                    "target": "https://example.org",
                    "payload": "abc",
                    "labels": {"1": "first"},
                }
            },
        )
    assert not result.isError
    assert auth.checks[0].arguments == {
        "data": {
            "value": 9,
            "extra": (1,),
            "target": "https://example.org/",
            "payload": b"abc",
            "labels": {1: "first"},
        }
    }
    with pytest.raises(TypeError):
        auth.checks[0].arguments["data"]["labels"][1] = "other"


@pytest.mark.asyncio
async def test_static_scope_is_not_live_and_service_cannot_use_it(mcp_client):
    auth = Permissions()
    calls = []

    def register(tools, context):
        def answer() -> Answer:
            """Read a public value."""
            calls.append(1)
            return Answer(value=1, result_meta=build_result_meta(sources=[SOURCE], data_time=None))

        for name, hook in [("static", None), ("dynamic", auth)]:
            tools.tool(
                name,
                metadata=ToolMetadata(read_only=True),
                structured_output=True,
                access=ToolAccessPolicy(("read",), hook),
            )(answer)

    app = create_app(
        Settings(mcp_delegation_secret=SECRET, security_bearer_token="protocol-test-token"),
        business=BusinessApp((ModuleDefinition("sample", register),)),
    )
    meta = signed_meta(SECRET, app.title)
    async with mcp_client(app) as session:
        for name in ["static", "dynamic"]:
            assert not (await session.call_tool(name, {}, meta=meta)).isError
        auth.allowed = False
        assert not (await session.call_tool("static", {}, meta=meta)).isError
        error(await session.call_tool("dynamic", {}, meta=meta), "ACCESS_DENIED")
        service = signed_meta(SECRET, app.title, kind="service")
        error(await session.call_tool("static", {}, meta=service), "ACCESS_DENIED")
        auth.allowed = True
        auth.scope = {"public_only": True}
        assert len(calls) == 3
        assert not (await session.call_tool("dynamic", {}, meta=service)).isError
        limited = signed_meta(SECRET, app.title, scopes=())
        error(await session.call_tool("dynamic", {}, meta=limited), "ACCESS_DENIED")
        assert len(calls) == 4


@pytest.mark.asyncio
async def test_low_risk_opt_out_still_requires_owner_and_operation(mcp_client):
    auth = Permissions()
    from app.extensions import (
        ExecutionState,
        current_access_context,
        record_write_dispatch,
        record_write_outcome,
    )

    recorded = {}

    def execute(value):
        ctx = current_access_context()
        key = (ctx.principal, ctx.operation_id)
        if key not in recorded:
            record_write_dispatch()
            recorded[key] = value
        record_write_outcome(ExecutionState.COMPLETED)
        return Answer(
            value=recorded[key], result_meta=build_result_meta(sources=[SOURCE], data_time=None)
        )

    app = application(auth, write=True, confirm=False, execute=execute)
    async with mcp_client(app) as session:

        async def call(**kwargs):
            return await session.call_tool(
                "inspect_value", {}, meta=signed_meta(SECRET, app.title, **kwargs)
            )

        error(await call(), "INVALID_ARGUMENT")
        error(await call(kind="service", operation="low"), "ACCESS_DENIED")
        assert not (await call(operation="low")).isError
        assert not (await call(operation="low")).isError
        assert len(auth.calls) == 2 and auth.calls[0].operation_id == "low"
        assert len(recorded) == 1


@pytest.mark.asyncio
async def test_mixed_routes_isolate_scope_and_sensitive_markers(mcp_client, caplog, capsys):
    from uuid import uuid4

    from app.extensions import (
        ExecutionState,
        OutputPolicy,
        ResultMeta,
        ToolResultPolicy,
        current_access_context,
        record_write_dispatch,
        record_write_outcome,
    )

    raw, private, operation, proof_id = [uuid4().hex for _ in range(4)]
    auth = Permissions()
    auth.scope = {"fields": ["public"]}
    scopes = []

    class Reply(BaseModel):
        model_config = ConfigDict(extra="forbid")
        public: str
        restricted: str | None = None
        result_meta: ResultMeta

    class Filter(OutputPolicy):
        def apply(self, result, context):
            scopes.append(context.scope)
            return result.model_copy(update={"restricted": None})

    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True))
        def legacy() -> str:
            """Read a public string."""
            with pytest.raises(RuntimeError):
                current_access_context()
            return "legacy"

        @tools.tool(
            metadata=ToolMetadata(read_only=True),
            structured_output=True,
            result=ToolResultPolicy(output_policy=Filter()),
        )
        def public() -> Reply:
            """Read a public model."""
            with pytest.raises(RuntimeError):
                current_access_context()
            return Reply(
                public="safe", result_meta=build_result_meta(sources=[SOURCE], data_time=None)
            )

        @tools.tool(
            metadata=ToolMetadata(read_only=False, idempotent=True, destructive=False),
            access=ToolAccessPolicy(
                authorize=auth, operation_id_required=True, confirmation_required=True
            ),
            structured_output=True,
            result=ToolResultPolicy(output_policy=Filter()),
        )
        def protected(value: str) -> Reply:
            """Write and return an authorized projection."""
            assert value == raw
            record_write_dispatch()
            record_write_outcome(ExecutionState.COMPLETED)
            return Reply(
                public="safe",
                restricted=private,
                result_meta=build_result_meta(sources=[SOURCE], data_time=None),
            )

    app = create_app(
        Settings(mcp_delegation_secret=SECRET, security_bearer_token="protocol-test-token"),
        business=BusinessApp((ModuleDefinition("mixed", register),)),
    )
    facts = []
    app.state.mcp.observe_access = facts.append
    args = {"value": raw}
    meta = signed_meta(
        SECRET,
        app.title,
        operation=operation,
        tool="protected",
        arguments=args,
        confirmation={"jti": proof_id},
    )
    async with mcp_client(app) as session:
        listing = await session.list_tools()
        assert {tool.name for tool in listing.tools} == {"public", "legacy", "protected"}
        good = await session.call_tool("protected", args, meta=meta)
        assert good.structuredContent["restricted"] is None
        assert good.structuredContent["public"] == "safe"
        replay = await session.call_tool("protected", args, meta=meta)
        error(replay, "CONFIRMATION_INVALID")
        old = await session.call_tool("legacy", {})
        assert old.content[0].text == "legacy"
        read = await session.call_tool("public", {})
        assert read.structuredContent["public"] == "safe"
    assert scopes == [{"fields": ("public",)}, None]
    success, denied = facts
    assert success.request_id == good.structuredContent["result_meta"]["request_id"]
    assert success.code is success.failure_stage is None
    assert (
        success.authentication_status,
        success.authorization_status,
        success.confirmation_status,
    ) == ("passed",) * 3
    assert denied.confirmation_status == "denied"
    rendered = "".join(r.model_dump_json(by_alias=True) for r in (listing, good, replay, old, read))
    captured = capsys.readouterr()
    channels = rendered + repr(facts) + caplog.text + captured.out + captured.err
    for marker in (
        SECRET,
        raw,
        private,
        operation,
        proof_id,
        meta["app/delegation"],
        meta["app/confirmation"],
    ):
        assert marker not in channels


@pytest.mark.asyncio
async def test_child_tasks_lose_result_identity_after_protocol_response(mcp_client):
    from app.extensions import current_access_context, current_call_context
    from tests.support.observability import Capture

    release = asyncio.Event()
    children = []
    sink = Capture()

    def metadata():
        return build_result_meta(sources=[SOURCE], data_time=None)

    async def late_read():
        await release.wait()
        for read in (current_call_context, current_access_context, metadata):
            with pytest.raises(RuntimeError):
                read()

    def execute(value):
        result_meta = metadata()
        assert result_meta.request_id == current_call_context().request_id
        assert result_meta.request_id == current_access_context().request_id
        children.append(asyncio.create_task(late_read()))
        return Answer(value=value, result_meta=result_meta)

    app = application(Permissions(), execute=execute, audit_sink=sink)

    async def check_after_delivery():
        await app.state.audit.queue.join()
        release.set()
        await asyncio.gather(*children)

    async with mcp_client(app) as session:
        await session.list_tools()
        results = await asyncio.gather(
            *(
                session.call_tool(
                    "inspect_value", {"value": n}, meta=signed_meta(SECRET, app.title)
                )
                for n in range(3)
            )
        )
        ids = {r.structuredContent["result_meta"]["request_id"] for r in results}
        assert len(ids) == len(children) == 3
        # The official client and the ASGI server run on different loops.
        check = asyncio.run_coroutine_threadsafe(check_after_delivery(), children[0].get_loop())
        await asyncio.wait_for(asyncio.wrap_future(check), 3)
    assert len(sink.events) == 3
    assert {e.request_id for e in sink.events} == ids
