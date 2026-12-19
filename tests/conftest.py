"""Run the official MCP client against a real, ephemeral loopback endpoint."""

import socket
from contextlib import asynccontextmanager, contextmanager
from threading import Thread
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn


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


@pytest.fixture
def mcp_client():
    @asynccontextmanager
    async def connect(app):
        with running_server(app) as url:
            async with httpx.AsyncClient(
                headers={
                    "Authorization": "Bearer protocol-test-token",
                    "X-Request-ID": "protocol-001",
                },
                trust_env=False,
                timeout=15,
            ) as http_client:
                async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        info = await session.initialize()
                        assert info.serverInfo.name == app.title
                        yield session

    return connect
