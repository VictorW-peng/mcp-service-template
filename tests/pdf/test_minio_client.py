import asyncio

import pytest

from app.clients import minio_client as minio_module
from app.clients.minio_client import MinioClient, MinioConfig


class FakeSdk:
    def __init__(self) -> None:
        self.uploads = []
        self.removed = []

    def put_object(self, *args, **kwargs):
        self.uploads.append((args, kwargs))
        return object()

    def remove_object(self, bucket, object_name):
        self.removed.append((bucket, object_name))

    def presigned_get_object(self, *_args, **_kwargs):
        return "https://objects.example/signed"


class ThreadBridge:
    async def __call__(self, function, *args, **kwargs):
        return function(*args, **kwargs)


def make_client(sdk: FakeSdk) -> MinioClient:
    return MinioClient(
        MinioConfig(enabled=True, access_key="access", secret_key="secret"),
        client_factory=lambda **_: sdk,
        to_thread=ThreadBridge(),
    )


def test_minio_upload_sign_and_remove_use_async_facade() -> None:
    sdk = FakeSdk()
    client = make_client(sdk)

    asyncio.run(client.upload_bytes("report.pdf", b"%PDF", content_type="application/pdf"))
    url = asyncio.run(client.presigned_get_url("report.pdf"))
    asyncio.run(client.remove_object("report.pdf"))

    assert url == "https://objects.example/signed"
    assert sdk.uploads[0][0][0:2] == ("app", "report.pdf")
    assert sdk.removed == [("app", "report.pdf")]


def test_minio_errors_are_retried_and_sanitized(monkeypatch) -> None:
    sdk = FakeSdk()
    secret = "do-not-expose"
    attempts = 0

    def fail(*_args, **_kwargs):
        nonlocal attempts
        attempts += 1
        raise RuntimeError(secret)

    sdk.put_object = fail
    monkeypatch.setattr(minio_module, "RETRY_DELAYS_SECONDS", (0, 0, 0, 0))
    client = make_client(sdk)

    with pytest.raises(RuntimeError) as captured:
        asyncio.run(client.upload_bytes("report.pdf", b"%PDF"))

    assert attempts == 4
    assert secret not in str(captured.value)
