import asyncio
from contextlib import contextmanager
from io import BytesIO
import socket
from threading import Thread
import time
from types import SimpleNamespace

import fitz
import httpx
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from openpyxl import Workbook
import uvicorn

from app.clients import ApplicationClients
from app.core.application import create_app
from app.core.config import Settings
from app.core.resources import AppResources

TOOLS = {
    "excel_to_content", "content_to_excel", "fill_excel_template", "read_excel",
    "write_excel_rows", "write_excel_cells", "pdf_to_content", "content_to_pdf", "extract_pdf_text",
}


class FakeFiles:
    def __init__(self):
        self.starts = self.closes = 0
        workbook = Workbook()
        workbook.active.title = "Sheet1"
        workbook.active.append(["Name", "Score"])
        workbook.active.append(["Alice", 1])
        output = BytesIO()
        workbook.save(output)
        self.excel = output.getvalue()
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "A deterministic PDF test document. " * 6)
        self.pdf = document.tobytes()
        document.close()

    async def start(self):
        self.starts += 1

    async def close(self):
        self.closes += 1

    async def download_bytes(self, url, *, max_bytes):
        data = self.excel if url.endswith(".xlsx") else self.pdf
        assert len(data) <= max_bytes
        return data


class FakeMinio:
    config = SimpleNamespace(bucket="files")

    def __init__(self):
        self.objects = {}
        self.starts = self.closes = 0

    async def start(self):
        self.starts += 1

    async def close(self):
        self.closes += 1

    async def upload_bytes(self, name, data, **kwargs):
        self.objects[name] = data

    async def object_exists(self, name, **kwargs):
        return name in self.objects

    async def presigned_get_url(self, name, **kwargs):
        return f"http://storage.test/files/{name}"

    async def remove_object(self, name, **kwargs):
        self.objects.pop(name, None)


def fake_clients():
    resources = AppResources()
    dify, minio = FakeFiles(), FakeMinio()
    for name, client in (("dify_files", dify), ("minio", minio)):
        resources.register(name, enabled=True, start=client.start, close=client.close, value=client)
    return ApplicationClients(resources, dify, minio)


def settings(**kwargs):
    return Settings(security={"bearer_token": "protocol-test-token"}, **kwargs)


def test_shared_clients_have_one_lifecycle_and_health_is_public():
    clients = fake_clients()
    app = create_app(settings(), clients=clients)
    with TestClient(app) as client:
        response = client.get("/health/readiness", headers={"X-Request-ID": "request-123"})
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "request-123"
        assert response.json()["modules"] == ["excel", "pdf"]
        assert clients.dify_files.starts == clients.minio.starts == 1
        assert client.post("/mcp", json={}).status_code == 401
        assert client.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/internal/mcp/services/pdf/start").status_code == 404
    assert clients.dify_files.closes == clients.minio.closes == 1
    assert not app.state.ready


def test_disabled_module_does_not_register_tools():
    app = create_app(settings(pdf={"enabled": False}), clients=fake_clients())
    names = {tool.name for tool in asyncio.run(app.state.mcp.list_tools())}
    assert names == TOOLS - {"pdf_to_content", "content_to_pdf", "extract_pdf_text"}


def test_failed_client_marks_readiness_unhealthy_and_other_client_closes():
    clients = fake_clients()

    async def fail():
        raise RuntimeError("private upstream detail")

    clients.resources._entries["minio"].start = fail
    app = create_app(settings(), clients=clients)
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["minio"] == "error"
        assert "private upstream" not in response.text
    assert clients.dify_files.closes == 1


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


def test_official_client_lists_both_modules_and_calls_real_processors():
    clients = fake_clients()
    app = create_app(settings(), clients=clients)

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
                    cases = [
                        ("excel_to_content", {"file_url": "http://files.test/input.xlsx", "filename": "input.xlsx"}),
                        ("content_to_excel", {"filename": "created.xlsx", "sheets": [{
                            "name": "Sheet1", "columns": [{"key": "name", "title": "Name"}],
                            "rows": [{"name": "Alice"}],
                        }]}),
                        ("fill_excel_template", {"template_url": "http://files.test/input.xlsx", "filename": "filled.xlsx",
                                                 "operations": [{"type": "set_cells", "sheet_name": "Sheet1",
                                                                 "writes": [{"cell": "B2", "value": 2}]}]}),
                        ("pdf_to_content", {"file_url": "http://files.test/input.pdf", "filename": "input.pdf"}),
                        ("content_to_pdf", {"filename": "created.pdf", "content": "# Report\n\nA test report."}),
                    ]
                    for name, arguments in cases:
                        result = await session.call_tool(name, arguments)
                        assert not result.isError, (name, result.content)
                    failure = await session.call_tool("excel_to_content", {"filename": "bad.txt"})
                    assert failure.isError
                    unknown = await session.call_tool("unknown_tool", {})
                    assert unknown.isError

    with running_server(app) as url:
        asyncio.run(exercise(url))
    assert len(clients.minio.objects) == 3
    assert clients.dify_files.starts == clients.minio.starts == 1
    assert clients.dify_files.closes == clients.minio.closes == 1
