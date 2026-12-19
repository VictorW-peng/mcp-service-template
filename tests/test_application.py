import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import ModuleSettings, Settings
from app.core.modules import Module
from app.core.resources import AppResources


class StockSettings(ModuleSettings):
    stock_limit: int = 2


def stock_tools(mcp, config, resources):
    @mcp.tool()
    def available(count: int) -> bool:
        """Check an item count."""
        return count <= config.stock_limit and resources.get("warehouse")["open"]


def shipping_tools(mcp, config, resources):
    @mcp.tool()
    def shipping_zone() -> str:
        """Return the delivery region."""
        return resources.get("warehouse")["zone"]


MODULES = (Module("stock", stock_tools, StockSettings), Module("shipping", shipping_tools))


def settings():
    return Settings(security_bearer_token="protocol-test-token")


def test_readiness_is_public_and_mcp_requires_the_token():
    resources = AppResources()
    app = create_app(settings(), resources=resources, modules=MODULES)
    with TestClient(app) as client:
        response = client.get("/health/readiness", headers={"X-Request-ID": "request-123"})
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "request-123"
        assert response.json()["modules"] == ["stock", "shipping"]
        assert client.post("/mcp", json={}).status_code == 401
        assert (
            client.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code
            == 401
        )
        assert client.post("/internal/mcp/services/pdf/start").status_code == 404
    assert not app.state.ready


def test_failed_resource_marks_readiness_unhealthy_and_stays_sanitized():
    resources = AppResources()

    def fail():
        raise RuntimeError("private upstream detail")

    resources.register("broken", enabled=True, start=fail, close=lambda: None)
    resources.register(
        "warehouse", enabled=True, value={"zone": "north"}, start=lambda: None, close=lambda: None
    )
    app = create_app(settings(), resources=resources, modules=MODULES)
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["broken"] == "error"
        assert "private upstream" not in response.text
        content, _ = client.portal.call(app.state.mcp.call_tool, "shipping_zone", {})
        assert content[0].text == "north"


@pytest.mark.asyncio
async def test_two_modules_share_one_client_and_transport(monkeypatch, mcp_client):
    monkeypatch.setenv("STOCK_LIMIT", "4")
    events = []
    resources = AppResources()
    resources.register(
        "warehouse",
        enabled=True,
        value={"open": True, "zone": "north"},
        start=lambda: events.append("start"),
        close=lambda: events.append("close"),
    )
    app = create_app(settings(), resources=resources, modules=MODULES)
    async with mcp_client(app) as session:
        assert {t.name for t in (await session.list_tools()).tools} == {
            "available",
            "shipping_zone",
        }
        result = await session.call_tool("available", {"count": 4})
        assert not result.isError and result.content[0].text == "true"
        result = await session.call_tool("shipping_zone", {})
        assert not result.isError and result.content[0].text == "north"
        assert (await session.call_tool("unknown_tool", {})).isError
    assert events == ["start", "close"]
