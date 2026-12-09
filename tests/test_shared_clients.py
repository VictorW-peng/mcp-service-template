import asyncio

import httpx
import pytest

from app.clients.dify_file_client import DifyFileClient, DifyFileDownloadError
from app.core.client_config import DifyFilesConfig
from app.core.request_context import request_id
from app.core.resources import AppResources


def test_download_propagates_request_id_and_disabled_client_does_not_connect():
    seen = []

    def respond(request):
        seen.append(request.headers.get("X-Request-ID"))
        return httpx.Response(200, content=b"content")

    async def exercise():
        client = DifyFileClient(DifyFilesConfig(base_url="http://files.test"), transport=httpx.MockTransport(respond))
        token = request_id.set("forwarded-123")
        try:
            assert await client.download_bytes("http://files.test/a", max_bytes=100) == b"content"
        finally:
            request_id.reset(token)
            await client.close()
        disabled = DifyFileClient(DifyFilesConfig(enabled=False), transport=httpx.MockTransport(respond))
        with pytest.raises(DifyFileDownloadError, match="disabled"):
            await disabled.download_bytes("http://files.test/a", max_bytes=100)
        assert disabled._client is None

    asyncio.run(exercise())
    assert seen == ["forwarded-123"]
    assert request_id.get() is None


def test_failed_start_cleans_partially_initialized_resource():
    calls = []

    async def start():
        calls.append("allocated")
        raise RuntimeError("sensitive detail")

    async def close():
        calls.append("closed")

    resources = AppResources()
    resources.register("partial", enabled=True, start=start, close=close)
    asyncio.run(resources.start())
    asyncio.run(resources.close())
    assert calls == ["allocated", "closed"]
    assert resources.statuses() == {"partial": "error"}
    assert "sensitive detail" not in resources.error_message("partial")
