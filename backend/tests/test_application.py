import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import Settings
from app.core.resources import AppResources
from app.extensions import BusinessApp
from tests.support.alpha import module as alpha
from tests.support.beta import module as beta
from tests.support.warehouse import register_shared


def direct_app(resources=None, events=None):
    business = BusinessApp(
        (alpha, beta), register_shared_resources=lambda r: register_shared(r, events)
    )
    return create_app(
        Settings(
            security_bearer_token="protocol-test-token", nacos_enabled=False, nacos_required=False
        ),
        resources=resources,
        business=business,
        nacos_client_factory=lambda _: pytest.fail("Nacos accessed"),
    )


def test_readiness_is_public_and_mcp_requires_the_token():
    resources = AppResources()
    app = direct_app(resources)
    with TestClient(app) as client:
        response = client.get("/health/readiness", headers={"X-Request-ID": "request-123"})
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "request-123"
        assert response.json()["modules"] == ["alpha", "beta"]
        assert client.post("/mcp", json={}).status_code == 401
        assert (
            client.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code
            == 401
        )
        headers = {"Authorization": "Bearer protocol-test-token", "Host": "bad.invalid"}
        assert client.post("/mcp", json={}, headers=headers).status_code == 421
        headers.update(Host="127.0.0.1:18082", Origin="https://bad.invalid")
        assert client.post("/mcp", json={}, headers=headers).status_code == 403
        assert client.post("/internal/mcp/services/pdf/start").status_code == 404
    assert not app.state.ready


def test_failed_resource_marks_readiness_unhealthy_and_stays_sanitized():
    resources = AppResources()

    def fail():
        raise RuntimeError("private upstream detail")

    resources.register("broken", enabled=True, start=fail, close=lambda: None)
    app = direct_app(resources)
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["broken"] == "error"
        assert "private upstream" not in response.text
        assert client.portal is not None
        content, _ = client.portal.call(app.state.mcp.call_tool, "shipping_zone", {})
        assert content[0].text == "north"


@pytest.mark.asyncio
async def test_two_modules_share_one_client_and_transport(monkeypatch, mcp_client):
    monkeypatch.setenv("ALPHA_LIMIT", "4")
    events = []
    app = direct_app(events=events)
    assert not events
    async with mcp_client(app) as session:
        assert {t.name for t in (await session.list_tools()).tools} == {
            "available",
            "shipping_zone",
        }
        stock, result = await asyncio.gather(
            session.call_tool("available", {"count": 4}), session.call_tool("shipping_zone", {})
        )
        assert not stock.isError and stock.content[0].text == "true"
        assert not result.isError and result.content[0].text == "north"
        assert (await session.call_tool("unknown_tool", {})).isError
    assert events == ["create", "start", "close"]


@pytest.mark.asyncio
async def test_invalid_input_does_not_echo_request_arguments(mcp_client):
    app = direct_app()
    async with mcp_client(app) as session:
        error = await session.call_tool("available", {"count": "private-request-value"})
        assert error.isError
        assert "private-request-value" not in str(error.content)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "state", "message"),
    [(True, "error", "failed to start"), (False, "disabled", "disabled")],
)
async def test_optional_failure_is_local_and_safe(enabled, state, message, mcp_client, caplog):
    from app.extensions import ModuleDefinition, ToolMetadata

    events = []

    def fail():
        events.append("create")
        raise RuntimeError("https://private.invalid/?signature=secret-value")

    def register(resources, config):
        resources.register("parts.http", factory=fail, required=False, enabled=enabled)

    def tools(registry, context):
        provider = context.resources.provider("parts.http")

        @registry.tool(metadata=ToolMetadata(read_only=True))
        def dependent() -> str:
            """Return the dependent capability description."""
            return provider().description

        @registry.tool(metadata=ToolMetadata(read_only=True))
        def independent() -> str:
            """Return the independent value."""
            return "ok"

    def build():
        return create_app(
            Settings(),
            business=BusinessApp((ModuleDefinition("parts", tools, register_resources=register),)),
        )

    with TestClient(build()) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 200
        assert response.json()["capabilities"]["parts.http"] == state
    async with mcp_client(build()) as session:
        assert {t.name for t in (await session.list_tools()).tools} == {"dependent", "independent"}
        error = await session.call_tool("dependent", {})
        assert error.isError and message in error.content[0].text
        assert (await session.call_tool("independent", {})).content[0].text == "ok"
        assert "secret-value" not in str(error) + response.text + caplog.text
    assert events == (["create"] * 2 if enabled else [])


@pytest.mark.asyncio
async def test_official_initialize_rejects_untrusted_requests(caplog):
    import httpx
    from tests.support.protocol import client_session, running_server

    auth = {"Authorization": "Bearer protocol-test-token"}
    app = direct_app()
    with running_server(app) as url:
        for headers, status in (
            ({}, 401),
            ({"Authorization": "Bearer wrong"}, 401),
            ({**auth, "Host": "invalid.example"}, 421),
            ({**auth, "Origin": "https://invalid.example/?signature=secret-marker"}, 403),
        ):
            with pytest.raises(ExceptionGroup) as failure:
                async with client_session(url, app.title, headers):
                    pytest.fail("unexpected successful initialization")
            assert failure.group_contains(httpx.HTTPStatusError, match=rf"\b{status}\b")
    assert "secret-marker" not in caplog.text
