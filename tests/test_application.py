import asyncio
import socket
from contextlib import contextmanager
from threading import Thread
import time

import httpx
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import uvicorn

from app.core.application import create_app
from app.core.config import Settings
from app.core.resources import AppResources

TOOLS = {"echo", "sum_numbers"}


def settings(**overrides):
    values = {"security_bearer_token": "protocol-test-token", "demo_max_items": 3}
    values.update(overrides)
    return Settings(**values)


def test_readiness_is_public_and_mcp_requires_the_token():
    resources = AppResources()
    app = create_app(settings(), resources=resources)
    with TestClient(app) as client:
        response = client.get("/health/readiness", headers={"X-Request-ID": "request-123"})
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "request-123"
        assert response.json()["modules"] == ["demo"]
        assert client.post("/mcp", json={}).status_code == 401
        assert client.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/internal/mcp/services/pdf/start").status_code == 404
    assert not app.state.ready


def test_failed_resource_marks_readiness_unhealthy_and_stays_sanitized():
    resources = AppResources()

    def fail():
        raise RuntimeError("private upstream detail")

    resources.register("broken", enabled=True, start=fail, close=lambda: None)
    app = create_app(settings(), resources=resources)
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["broken"] == "error"
        assert "private upstream" not in response.text


@contextmanager
def running_server(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def test_official_client_lists_and_calls_the_demo_tools():
    app = create_app(settings(), resources=AppResources())

    async def exercise(url):
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer protocol-test-token", "X-Request-ID": "protocol-001"},
            trust_env=False, timeout=15,
        ) as http_client:
            async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listing = await session.list_tools()
                    assert {tool.name for tool in listing.tools} == TOOLS
                    echoed = await session.call_tool("echo", {"text": "hi", "uppercase": True})
                    assert not echoed.isError, echoed.content
                    summed = await session.call_tool("sum_numbers", {"numbers": [1, 2]})
                    assert not summed.isError, summed.content
                    too_many = await session.call_tool("sum_numbers", {"numbers": [1, 2, 3, 4]})
                    assert too_many.isError
                    unknown = await session.call_tool("unknown_tool", {})
                    assert unknown.isError

    with running_server(app) as url:
        asyncio.run(exercise(url))
