"""Run the official MCP client against a real, ephemeral loopback endpoint."""

import socket
from contextlib import asynccontextmanager, contextmanager
from threading import Thread
from unittest.mock import patch
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import uvicorn


@contextmanager
def forbid_nacos():
    with patch(
        "app.core.application.build_nacos_client",
        side_effect=AssertionError("Unexpected Nacos client creation"),
    ) as factory:
        yield
        factory.assert_not_called()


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


@asynccontextmanager
async def client_session(url, name, headers=None):
    if headers is None:
        headers = {"Authorization": "Bearer protocol-test-token", "X-Request-ID": "protocol-001"}
    async with httpx.AsyncClient(
        headers=headers,
        trust_env=False,
        timeout=15,
    ) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                info = await session.initialize()
                assert info.serverInfo.name == name
                yield session
