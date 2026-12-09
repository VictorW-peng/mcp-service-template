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
        DifyFilesConfig(base_url="http://dify.example:13101"),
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
        return httpx.Response(200, content=b"xlsx")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
    finally:
        await client.close()

    assert result == b"xlsx"
    assert calls == 2


@pytest.mark.asyncio
async def test_retries_multiple_transient_transport_failures() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 4:
            raise httpx.ConnectError("temporary routing failure", request=request)
        return httpx.Response(200, content=b"xlsx")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
    finally:
        await client.close()

    assert result == b"xlsx"
    assert calls == 4


@pytest.mark.asyncio
async def test_validates_public_origin_and_downloads_through_internal_route() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api"
        assert request.url.port == 5001
        assert request.url.path == "/files/a.xlsx"
        assert request.url.params["token"] == "signed"
        return httpx.Response(200, content=b"xlsx")

    client = make_internal_route_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
        with pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "http://evil.example:13101/files/a.xlsx?token=secret",
                max_bytes=10,
            )
    finally:
        await client.close()

    assert result == b"xlsx"


@pytest.mark.asyncio
async def test_retries_one_temporarily_missing_file() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(404)
        return httpx.Response(200, content=b"xlsx")

    client = make_client(handler)
    await client.start()
    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
    finally:
        await client.close()

    assert result == b"xlsx"
    assert calls == 2


@pytest.mark.asyncio
async def test_logs_only_safe_status_for_persistent_http_failure(caplog) -> None:
    client = make_client(lambda request: httpx.Response(401))
    await client.start()
    try:
        with caplog.at_level(logging.WARNING), pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "http://dify.example:13101/files/a.xlsx?token=secret",
                max_bytes=10,
            )
    finally:
        await client.close()

    assert "status=401" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.asyncio
async def test_downloads_only_from_exact_origin() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"xlsx"))
    await client.start()
    try:
        assert await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        ) == b"xlsx"
        with pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "https://dify.example:13101/files/a.xlsx?token=secret",
                max_bytes=10,
            )
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_rejects_redirect_and_hides_signed_url() -> None:
    client = make_client(
        lambda request: httpx.Response(302, headers={"location": "https://evil.example"})
    )
    await client.start()
    try:
        with pytest.raises(DifyFileDownloadError) as exc_info:
            await client.download_bytes(
                "http://dify.example:13101/files/a.xlsx?token=secret",
                max_bytes=10,
            )
    finally:
        await client.close()

    assert "secret" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_logs_safe_reason_for_rejected_origin(caplog) -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"xlsx"))
    await client.start()
    try:
        with caplog.at_level(logging.WARNING), pytest.raises(DifyFileDownloadError):
            await client.download_bytes(
                "https://dify.example:13101/files/a.xlsx?token=secret",
                max_bytes=10,
            )
    finally:
        await client.close()

    assert "reason=url_validation" in caplog.text
    assert "actual_origin=https://dify.example:13101" in caplog.text
    assert "expected_origin=http://dify.example:13101" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.asyncio
async def test_lazily_restarts_after_a_previous_session_closed_it() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"xlsx"))
    await client.start()
    await client.close()

    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
    finally:
        await client.close()

    assert result == b"xlsx"


@pytest.mark.asyncio
async def test_replaces_a_closed_client_reference() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"xlsx"))
    await client.start()
    assert client._client is not None
    await client._client.aclose()

    try:
        result = await client.download_bytes(
            "http://dify.example:13101/files/a.xlsx?token=signed",
            max_bytes=10,
        )
    finally:
        await client.close()

    assert result == b"xlsx"


@pytest.mark.asyncio
async def test_rejects_oversized_file() -> None:
    client = make_client(lambda request: httpx.Response(200, content=b"12345"))
    await client.start()
    try:
        with pytest.raises(DifyFileTooLargeError):
            await client.download_bytes(
                "http://dify.example:13101/files/a.xlsx",
                max_bytes=4,
            )
    finally:
        await client.close()
