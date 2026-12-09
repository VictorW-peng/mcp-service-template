import logging

import httpx
import pytest

from app.clients.dify_file_client import (
    DifyFileClient,
    DifyFileDownloadError,
    DifyFileTooLargeError,
)
from app.core.client_config import DifyFilesConfig


def make_client(handler) -> DifyFileClient:
    return DifyFileClient(
        DifyFilesConfig(enabled=True, base_url="http://dify.example:13101"),
        transport=httpx.MockTransport(handler),
    )


def make_internal_route_client(handler) -> DifyFileClient:
    return DifyFileClient(
        DifyFilesConfig(
            base_url="http://dify.example:13101",
            request_base_url="http://api:5001",
        ),
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.asyncio
async def test_retries_one_transient_transport_failure() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadError("stale keep-alive connection", request=request)
        return httpx.Response(200, content=b"pdf-bytes")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf-bytes"
    assert calls == 2


@pytest.mark.asyncio
async def test_retries_multiple_transient_transport_failures() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 4:
            raise httpx.ConnectError("temporary routing failure", request=request)
        return httpx.Response(200, content=b"pdf-bytes")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf-bytes"
    assert calls == 4


@pytest.mark.asyncio
async def test_validates_public_origin_and_downloads_through_internal_route() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api"
        assert request.url.port == 5001
        assert request.url.path == "/files/resume.pdf"
        assert request.url.params["token"] == "signed"
        return httpx.Response(200, content=b"pdf-bytes")

    client = make_internal_route_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
        with pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "http://evil.example:13101/files/resume.pdf?token=secret",
                max_bytes=1024,
            )
    finally:
        await client.close()

    assert result == b"pdf-bytes"


@pytest.mark.asyncio
async def test_retries_one_temporarily_missing_file() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(404)
        return httpx.Response(200, content=b"pdf-bytes")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf-bytes"
    assert calls == 2


@pytest.mark.asyncio
async def test_logs_only_safe_status_for_persistent_http_failure(caplog) -> None:
    client = make_client(lambda request: httpx.Response(401))
    await client.start()
    try:
        with caplog.at_level(logging.WARNING), pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "http://dify.example:13101/files/resume.pdf?token=secret",
                max_bytes=1024,
            )
    finally:
        await client.close()

    assert "status=401" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.asyncio
async def test_downloads_from_exact_dify_origin() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "dify.example"
        assert request.url.port == 13101
        assert request.url.params["token"] == "signed"
        return httpx.Response(200, content=b"pdf-bytes")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf-bytes"


@pytest.mark.parametrize(
    "url",
    [
        "https://dify.example:13101/files/resume.pdf",
        "http://other.example:13101/files/resume.pdf",
        "http://dify.example:13102/files/resume.pdf",
        "http://user:password@dify.example:13101/files/resume.pdf",
        "http://dify.example:13101/files/resume.pdf#fragment",
    ],
)
@pytest.mark.asyncio
async def test_rejects_urls_outside_the_configured_origin(url: str) -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"unused"))
    await client.start()
    try:
        with pytest.raises(DifyFileDownloadError, match="not allowed"):
            await client.download_bytes(url, max_bytes=1024)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_logs_safe_reason_for_rejected_origin(caplog) -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"pdf"))
    await client.start()
    try:
        with caplog.at_level(logging.WARNING), pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "https://dify.example:13101/files/resume.pdf?token=secret",
                max_bytes=1024,
            )
    finally:
        await client.close()

    assert "reason=url_validation" in caplog.text
    assert "actual_origin=https://dify.example:13101" in caplog.text
    assert "expected_origin=http://dify.example:13101" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.asyncio
async def test_lazily_restarts_after_a_previous_session_closed_it() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"pdf"))
    await client.start()
    await client.close()

    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf"


@pytest.mark.asyncio
async def test_replaces_a_closed_client_reference() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"pdf"))
    await client.start()
    assert client._client is not None
    await client._client.aclose()

    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/resume.pdf?token=signed",
            max_bytes=1024,
        )
    finally:
        await client.close()

    assert result == b"pdf"


@pytest.mark.asyncio
async def test_rejects_redirect_without_following_it() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://evil.example/file"})

    client = make_client(handler)
    await client.start()
    try:
        with pytest.raises(DifyFileDownloadError, match="redirected"):
            await client.download_bytes(
                "http://dify.example:13101/files/resume.pdf",
                max_bytes=1024,
            )
    finally:
        await client.close()

    assert calls == 1


@pytest.mark.asyncio
async def test_stops_when_stream_exceeds_limit() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"12345"))
    await client.start()
    try:
        with pytest.raises(DifyFileTooLargeError, match="size limit"):
            await client.download_bytes(
                "http://dify.example:13101/files/resume.pdf",
                max_bytes=4,
            )
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_timeout_error_does_not_expose_signed_url() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("token=do-not-expose", request=request)

    client = make_client(handler)
    await client.start()
    try:
        with pytest.raises(DifyFileDownloadError) as caught:
            await client.download_bytes(
                "http://dify.example:13101/files/resume.pdf?token=secret",
                max_bytes=1024,
            )
    finally:
        await client.close()

    assert "timed out" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert "do-not-expose" not in str(caught.value)
