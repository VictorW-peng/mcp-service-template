import asyncio
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import httpx
import pytest

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.http import HttpClient
from app.core.execution.policy import ExecutionPolicy


class RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self, response=None):
        self.requests = []
        self.response = response

    async def handle_async_request(self, request):
        await request.aread()
        self.requests.append(request)
        if isinstance(self.response, BaseException):
            raise self.response
        if self.response is not None:
            return self.response
        return httpx.Response(200, json={"ok": True})

    async def aclose(self):
        pass


class BlockingStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"x"
        await asyncio.sleep(5)
        yield b"y"

    async def aclose(self):
        pass


def policy(**overrides):
    return ExecutionPolicy(**overrides)


@pytest.mark.asyncio
async def test_client_sends_controlled_request_and_reuses_the_same_instance():
    transport = RecordingTransport()
    client = HttpClient(
        "https://api.example.test/base/",
        policy=policy(),
        headers={"Authorization": "Bearer hidden", "X-API-Key": "key"},
        transport=transport,
    )
    with pytest.raises(RuntimeError):
        await client.get("/devices/status")
    await client.start()
    await client.start()
    response = await client.get(
        "/devices/status",
        params={"workshop_id": "W01", "device_id": "A08"},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200 and response.json() == {"ok": True}
    request = transport.requests[0]
    assert str(request.url) == (
        "https://api.example.test/base/devices/status?workshop_id=W01&device_id=A08"
    )
    assert request.headers["authorization"] == "Bearer hidden"
    assert request.headers["accept"] == "application/json"
    assert request.headers["x-api-key"] == "key"
    await client.close()
    await client.close()
    with pytest.raises(RuntimeError):
        await client.get("/devices/status")
    with pytest.raises(RuntimeError):
        await client.start()


@pytest.mark.asyncio
async def test_client_rejects_target_host_credential_and_header_overrides_before_io():
    transport = RecordingTransport()
    client = HttpClient("https://api.example.test/", policy=policy(), transport=transport)
    await client.start()
    bad_requests = [
        ("GET", "https://evil.example/status", {}),
        ("GET", "//evil.example/status", {}),
        ("GET", "status", {}),
        ("GET", "/status", {"headers": {"Host": "evil.example"}}),
        ("GET", "/status", {"headers": {"Authorization": "Bearer other"}}),
        ("GET", "/status", {"headers": {"Cookie": "session=1"}}),
        ("TRACE", "/status", {}),
    ]
    for method, path, options in bad_requests:
        with pytest.raises(ValueError):
            await client.request(method, path, **options)
    assert transport.requests == []
    await client.close()


@pytest.mark.asyncio
async def test_redirects_are_not_followed():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "https://evil.example/next"})
        raise AssertionError("redirect was followed")

    client = HttpClient(
        "https://api.example.test/",
        policy=policy(),
        transport=httpx.MockTransport(handler),
    )
    await client.start()
    response = await client.get("/start")
    assert response.status_code == 302
    assert seen == ["https://api.example.test/start"]
    await client.close()


@pytest.mark.asyncio
async def test_response_limit_accepts_exactly_the_limit_and_rejects_one_more():
    body = b"x" * 16
    client = HttpClient(
        "https://api.example.test/",
        policy=policy(http_max_response_bytes=16),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body)),
    )
    await client.start()
    assert (await client.get("/exact")).content == body
    await client.close()

    client = HttpClient(
        "https://api.example.test/",
        policy=policy(http_max_response_bytes=16),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body + b"!")),
    )
    await client.start()
    with pytest.raises(DependencyError) as error:
        await client.get("/over")
    assert error.value.code is DependencyErrorCode.RESPONSE_TOO_LARGE
    assert error.value.execution_state is ExecutionState.UNKNOWN
    await client.close()


@pytest.mark.asyncio
async def test_response_limit_counts_decompressed_bytes_without_trusting_content_length():
    raw = gzip.compress(b"a" * 4096)
    assert len(raw) < 100
    client = HttpClient(
        "https://api.example.test/",
        policy=policy(http_max_response_bytes=100),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=raw, headers={"Content-Encoding": "gzip"}
            )
        ),
    )
    await client.start()
    with pytest.raises(DependencyError) as error:
        await client.get("/compressed")
    assert error.value.code is DependencyErrorCode.RESPONSE_TOO_LARGE
    await client.close()


@pytest.mark.asyncio
async def test_gzip_response_is_decoded_and_its_encoding_headers_are_cleaned():
    payload = b'{"ok": true}'
    client = HttpClient(
        "https://api.example.test/",
        policy=policy(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=gzip.compress(payload), headers={"Content-Encoding": "gzip"}
            )
        ),
    )
    await client.start()
    response = await client.get("/compressed")
    assert response.content == payload and response.json() == {"ok": True}
    assert response.headers.get("content-encoding") in (None, "identity")
    assert response.headers["content-length"] == str(len(payload))
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["zstd", "br", "gzip, gzip"])
async def test_unsupported_or_malformed_encodings_fail_safely(encoding):
    client = HttpClient(
        "https://api.example.test/",
        policy=policy(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=b"not-really-compressed", headers={"Content-Encoding": encoding}
            )
        ),
    )
    await client.start()
    with pytest.raises(DependencyError) as error:
        await client.get("/weird")
    assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE
    await client.close()


@pytest.mark.asyncio
async def test_connect_timeout_and_connect_error_are_not_sent():
    async def failing(request):
        raise httpx.ConnectTimeout("connect timed out", request=request)

    client = HttpClient(
        "https://api.example.test/",
        policy=policy(),
        transport=httpx.MockTransport(failing),
    )
    await client.start()
    with pytest.raises(DependencyError) as timeout:
        await client.get("/slow")
    assert timeout.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
    assert timeout.value.execution_state is ExecutionState.NOT_SENT
    await client.close()

    async def refusing(request):
        raise httpx.ConnectError("refused", request=request)

    client = HttpClient(
        "https://api.example.test/",
        policy=policy(),
        transport=httpx.MockTransport(refusing),
    )
    await client.start()
    with pytest.raises(DependencyError) as failure:
        await client.get("/down")
    assert failure.value.code is DependencyErrorCode.DEPENDENCY_CONNECTION_FAILED
    assert failure.value.execution_state is ExecutionState.NOT_SENT
    await client.close()


@pytest.mark.asyncio
async def test_read_timeout_is_unknown_and_does_not_leak_the_payload():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, stream=BlockingStream())
    )
    client = HttpClient(
        "https://api.example.test/",
        policy=policy(
            timeout_seconds=1, http_read_timeout_seconds=0.02, http_connect_timeout_seconds=0.02
        ),
        transport=transport,
    )
    await client.start()
    with pytest.raises(DependencyError) as error:
        await client.get("/slow")
    assert error.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
    assert error.value.execution_state is ExecutionState.UNKNOWN
    assert "x" not in error.value.public_message
    await client.close()


class _CountingHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    connections = 0

    def setup(self):
        super().setup()
        type(self).connections += 1

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.mark.asyncio
async def test_real_loopback_transport_keeps_the_connection_and_closes_it_on_close():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _CountingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _CountingHandler.connections = 0
        port = server.server_address[1]
        client = HttpClient(f"http://127.0.0.1:{port}/", policy=policy())
        await client.start()
        for _ in range(3):
            response = await client.get("/health")
            assert response.content == b"ok"
        assert _CountingHandler.connections == 1
        await client.close()
        with pytest.raises(RuntimeError):
            await client.get("/health")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.asyncio
async def test_real_loopback_read_timeout_is_classified_unknown():
    import socket
    import time

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    accepted = []

    def serve():
        connection, _ = listener.accept()
        accepted.append(connection)
        try:
            connection.recv(4096)
            time.sleep(0.5)
        finally:
            connection.close()

    import threading

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = HttpClient(
        f"http://127.0.0.1:{port}/",
        policy=policy(
            timeout_seconds=1, http_connect_timeout_seconds=0.5, http_read_timeout_seconds=0.05
        ),
    )
    await client.start()
    try:
        with pytest.raises(DependencyError) as error:
            await client.get("/slow")
        assert error.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
        assert error.value.execution_state is ExecutionState.UNKNOWN
    finally:
        await client.close()
        listener.close()
        thread.join(timeout=2)
