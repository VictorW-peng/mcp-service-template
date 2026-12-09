"""Optional asynchronous facade over the synchronous MinIO SDK."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from io import BytesIO
from typing import Any, TypeVar

from minio import Minio
from minio.error import S3Error
from app.core.client_config import MinioConfig

from app.core.resources import CapabilityDisabledError, CapabilityNotReadyError


Result = TypeVar("Result")
ThreadBridge = Callable[..., Awaitable[Any]]
RETRY_DELAYS_SECONDS = (0.0, 0.2, 0.5, 1.0)


class MinioDownloadTooLargeError(RuntimeError):
    pass




class MinioClient:
    """MinIO operations suitable for injection into async business services."""

    def __init__(
        self,
        config: MinioConfig,
        *,
        client_factory: Callable[..., Any] = Minio,
        to_thread: ThreadBridge = asyncio.to_thread,
    ) -> None:
        self.config = config
        self._client_factory = client_factory
        self._to_thread = to_thread
        self._client: Any | None = None

    async def start(self) -> None:
        if not self.config.enabled or self._client is not None:
            return
        if not self.config.access_key or self.config.secret_key is None:
            raise ValueError("minio access_key and secret_key are required when enabled")
        self._client = self._client_factory(
            endpoint=self.config.endpoint,
            access_key=self.config.access_key,
            secret_key=self.config.secret_key.get_secret_value(),
            secure=self.config.secure,
        )
        if self.config.create_bucket:
            exists = await self._call("check bucket", self._client.bucket_exists, self.config.bucket)
            if not exists:
                await self._call("create bucket", self._client.make_bucket, self.config.bucket)

    async def close(self) -> None:
        self._client = None

    async def upload_bytes(
        self,
        object_name: str,
        data: bytes,
        *,
        bucket: str | None = None,
        content_type: str = "application/octet-stream",
    ) -> Any:
        await self.start()
        client = self._require_client()
        return await self._call(
            "upload object",
            client.put_object,
            bucket or self.config.bucket,
            object_name,
            BytesIO(data),
            len(data),
            content_type=content_type,
        )

    async def download_bytes(self, object_name: str, *, bucket: str | None = None) -> bytes:
        await self.start()
        client = self._require_client()

        def _download() -> bytes:
            response = client.get_object(bucket or self.config.bucket, object_name)
            try:
                content = response.read(self.config.max_download_bytes + 1)
                if len(content) > self.config.max_download_bytes:
                    raise MinioDownloadTooLargeError("minio object exceeds download limit")
                return content
            finally:
                response.close()
                response.release_conn()

        return await self._call("download object", _download)

    async def remove_object(self, object_name: str, *, bucket: str | None = None) -> None:
        await self.start()
        client = self._require_client()
        await self._call(
            "remove object", client.remove_object, bucket or self.config.bucket, object_name
        )

    async def object_exists(self, object_name: str, *, bucket: str | None = None) -> bool:
        await self.start()
        client = self._require_client()
        try:
            await self._to_thread(
                client.stat_object, bucket or self.config.bucket, object_name
            )
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}:
                return False
            raise RuntimeError("minio stat object failed") from None
        except Exception:
            raise RuntimeError("minio stat object failed") from None
        return True

    async def presigned_get_url(
        self,
        object_name: str,
        *,
        bucket: str | None = None,
        expiry_seconds: int | None = None,
    ) -> str:
        await self.start()
        client = self._require_client()
        expiry = timedelta(
            seconds=expiry_seconds or self.config.presigned_expiry_seconds
        )
        return await self._call(
            "create presigned URL",
            client.presigned_get_object,
            bucket or self.config.bucket,
            object_name,
            expires=expiry,
        )

    async def _call(self, operation: str, function: Callable[..., Result], *args: Any, **kwargs: Any) -> Result:
        last_attempt = len(RETRY_DELAYS_SECONDS) - 1
        for attempt, delay in enumerate(RETRY_DELAYS_SECONDS):
            if delay:
                await asyncio.sleep(delay)
            try:
                return await self._to_thread(function, *args, **kwargs)
            except MinioDownloadTooLargeError:
                raise
            except S3Error:
                raise RuntimeError(f"minio {operation} failed") from None
            except Exception:
                if attempt == last_attempt:
                    raise RuntimeError(f"minio {operation} failed") from None
        raise AssertionError("unreachable")

    def _require_client(self) -> Any:
        if not self.config.enabled:
            raise CapabilityDisabledError("minio")
        if self._client is None:
            raise CapabilityNotReadyError("minio")
        return self._client
