"""Acceptance boundaries for the verifiable credentials on a single SDK call."""

from types import SimpleNamespace

import jwt
import pytest

from app.core.access import credentials
from tests.support.access import SECRET, Permissions, application, error, request, sdk_request


@pytest.mark.asyncio
async def test_delegation_signature_claim_types_and_boundaries(monkeypatch):
    monkeypatch.setattr(credentials, "time", SimpleNamespace(time=lambda: 1000))
    auth = Permissions()
    app = application(auth)
    claims = dict(
        typ="delegation",
        iss="agent-service-template",
        aud=app.title,
        sub="alice",
        sub_type="user",
        app="agent",
        scope=["read"],
        iat=900,
        exp=1200,
    )

    async def invoke(payload, *, key=SECRET, algorithm="HS256"):
        token = jwt.encode(payload, key, algorithm=algorithm)
        with sdk_request(app, {"app/delegation": token}) as mcp:
            return await mcp.call_tool("inspect_value", {})

    error(await invoke(claims, key="wrong-key-" + SECRET), "UNAUTHENTICATED")
    error(await invoke(claims, algorithm="HS512"), "UNAUTHENTICATED")
    for key in claims:
        error(await invoke({k: v for k, v in claims.items() if k != key}), "UNAUTHENTICATED")
    for change in [
        {"aud": "other"},
        {"aud": [app.title]},
        {"iss": "other"},
        {"typ": "confirmation"},
        {"sub": ""},
        {"app": " "},
        {"sub_type": "unknown"},
        {"scope": ["read", False]},
        {"iat": "900"},
        {"exp": 1200.0},
        {"iat": True},
        {"exp": 900},
        {"exp": 899},
        {"exp": 1201},
        {"iat": 1031},
        {"exp": 970},
    ]:
        error(await invoke(claims | change), "UNAUTHENTICATED")
    assert not auth.checks and not auth.calls
    for change in [{}, {"iat": 1030}, {"exp": 971}]:
        assert not (await invoke(claims | change)).isError
    principal = auth.calls[0].principal
    assert (
        principal.subject_kind.value,
        principal.subject_id,
        principal.application_id,
        principal.scopes,
    ) == ("user", "alice", "agent", frozenset({"read"}))


@pytest.mark.asyncio
async def test_confirmation_ttl_and_expiry_during_consumption(monkeypatch):
    monkeypatch.setenv("MCP_ACCESS_CLOCK_SKEW_SECONDS", "0")
    monkeypatch.setenv("MCP_CONFIRMATION_MAX_TTL_SECONDS", "10")
    auth = Permissions()
    app = application(auth, write=True)
    clock = SimpleNamespace(time=lambda: 100)
    monkeypatch.setattr(credentials, "time", clock)

    def invoke(exp):
        return request(
            app, delegation={"iat": 90, "exp": 200}, confirmation={"iat": 95, "exp": exp}
        )

    with invoke(106) as mcp:
        error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
    # Delegation and proof pass, then the clock reaches exp before atomic consumption.
    clock.time = iter([100, 100, 101]).__next__
    with invoke(101) as mcp:
        error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
    assert not auth.calls
    clock.time = lambda: 100
    with invoke(105) as mcp:
        assert not (await mcp.call_tool("inspect_value", {})).isError


@pytest.mark.asyncio
async def test_raw_digest_distinguishes_omission_default_and_conversion():
    auth = Permissions()
    app = application(auth, write=True)
    raw = {"nested": ["1"]}
    with request(app, arguments=raw) as mcp:
        for changed in [raw | {"value": 7}, raw | {"nested": [1]}, raw | {"nested": ["2"]}]:
            error(await mcp.call_tool("inspect_value", changed), "CONFIRMATION_INVALID")
        error(await mcp.call_tool("inspect_value", raw | {"confirmed": True}), "INVALID_ARGUMENT")
        assert not auth.calls
        assert not (await mcp.call_tool("inspect_value", raw)).isError
    explicit = raw | {"value": 7}
    with request(app, arguments=explicit) as mcp:
        assert not (await mcp.call_tool("inspect_value", explicit)).isError
    first, second = auth.calls
    assert first.arguments == second.arguments == {"value": 7, "nested": (1,)}
    assert first.args_digest != second.args_digest
    assert [c.arguments["nested"] for c in auth.checks] == [(1,), (1,), (2,), (1,), (1,)]
    assert all(c.arguments["value"] == 7 and c.operation_id is None for c in auth.checks)
