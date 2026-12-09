import asyncio
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import pytest


def load_template_module():
    try:
        from app.clients import minio_client

        return minio_client
    except ImportError:
        path = Path(__file__).with_name("client.py")
        spec = spec_from_file_location("_minio_template_client", path)
        assert spec and spec.loader
        module = module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module


minio_template = load_template_module()
MinioClient = minio_template.MinioClient
MinioConfig = minio_template.MinioConfig


class FakeResponse:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False
        self.released = False

    def read(self, size: int) -> bytes:
        return self.data[:size]

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


class FakeSdk:
    def __init__(self) -> None:
        self.bucket_exists_result = False
        self.created: list[str] = []
        self.removed: list[tuple[str, str]] = []
        self.response = FakeResponse(b"content")

    def bucket_exists(self, bucket: str) -> bool:
        return self.bucket_exists_result

    def make_bucket(self, bucket: str) -> None:
        self.created.append(bucket)

    def put_object(self, *args, **kwargs):
        return {"args": args, "kwargs": kwargs}

    def get_object(self, *_):
        return self.response

    def remove_object(self, bucket: str, object_name: str) -> None:
        self.removed.append((bucket, object_name))

    def stat_object(self, *_):
        return object()

    def presigned_get_object(self, *_args, **_kwargs) -> str:
        return "https://objects.example/file"


class ThreadRecorder:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def __call__(self, function, *args, **kwargs):
        self.calls.append(function.__name__)
        return function(*args, **kwargs)


def test_bucket_creation_is_explicit_and_sdk_calls_use_thread_bridge() -> None:
    sdk = FakeSdk()
    threads = ThreadRecorder()
    client = MinioClient(
        MinioConfig(
            enabled=True,
            access_key="access",
            secret_key="secret",
            create_bucket=True,
        ),
        client_factory=lambda **_: sdk,
        to_thread=threads,
    )

    asyncio.run(client.start())
    asyncio.run(client.upload_bytes("file.txt", b"hello"))
    assert asyncio.run(client.download_bytes("file.txt")) == b"content"
    assert asyncio.run(client.object_exists("file.txt")) is True
    asyncio.run(client.remove_object("file.txt"))
    assert asyncio.run(client.presigned_get_url("file.txt")) == "https://objects.example/file"

    assert sdk.created == ["app"]
    assert sdk.response.closed is True
    assert sdk.response.released is True
    assert threads.calls == [
        "bucket_exists",
        "make_bucket",
        "put_object",
        "_download",
        "stat_object",
        "remove_object",
        "presigned_get_object",
    ]


def test_bucket_is_not_created_when_option_is_disabled() -> None:
    sdk = FakeSdk()
    threads = ThreadRecorder()
    client = MinioClient(
        MinioConfig(enabled=True, access_key="access", secret_key="secret"),
        client_factory=lambda **_: sdk,
        to_thread=threads,
    )

    asyncio.run(client.start())

    assert sdk.created == []
    assert threads.calls == []


def test_operation_error_does_not_expose_secret() -> None:
    sdk = FakeSdk()
    secret = "do-not-expose"

    def fail(*_):
        raise RuntimeError(secret)

    sdk.remove_object = fail
    client = MinioClient(
        MinioConfig(enabled=True, access_key="access", secret_key=secret),
        client_factory=lambda **_: sdk,
        to_thread=ThreadRecorder(),
    )
    asyncio.run(client.start())

    with pytest.raises(RuntimeError) as captured:
        asyncio.run(client.remove_object("file.txt"))

    assert secret not in str(captured.value)


def test_upload_retries_transient_sdk_failures(monkeypatch) -> None:
    sdk = FakeSdk()
    attempts = 0

    def flaky_put(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 4:
            raise ConnectionError("temporary host routing failure")
        return {"args": args, "kwargs": kwargs}

    sdk.put_object = flaky_put
    monkeypatch.setattr(minio_template, "RETRY_DELAYS_SECONDS", (0, 0, 0, 0))
    client = MinioClient(
        MinioConfig(enabled=True, access_key="access", secret_key="secret"),
        client_factory=lambda **_: sdk,
        to_thread=ThreadRecorder(),
    )
    asyncio.run(client.start())

    asyncio.run(client.upload_bytes("file.txt", b"hello"))

    assert attempts == 4


def test_upload_lazily_restarts_after_a_previous_session_closed_it() -> None:
    sdk = FakeSdk()
    client = MinioClient(
        MinioConfig(enabled=True, access_key="access", secret_key="secret"),
        client_factory=lambda **_: sdk,
        to_thread=ThreadRecorder(),
    )
    asyncio.run(client.start())
    asyncio.run(client.close())

    asyncio.run(client.upload_bytes("file.txt", b"hello"))
