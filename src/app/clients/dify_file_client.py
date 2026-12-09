"""Bounded downloads from one configured Dify file origin."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.client_config import DifyFilesConfig
from app.core.request_context import request_id


logger = logging.getLogger(__name__)
RETRY_DELAYS_SECONDS = (0.0, 0.2, 0.5, 1.0)


class DifyFileDownloadError(RuntimeError):
    """A sanitized Dify download failure."""


class DifyFileTooLargeError(DifyFileDownloadError):
    """The response exceeded the caller-provided byte limit."""


class DifyFileClient:
    """Download signed files without becoming a general URL fetcher."""

    def __init__(
        self,
        config: DifyFilesConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._origin = self._parse_origin(config.base_url)
        self._request_origin = self._parse_origin(
            config.request_base_url or config.base_url
        )

    async def start(self) -> None:
        if not self.config.enabled:
            return
        if self._client is not None:
            if not self._client.is_closed:
                return
            self._client = None
        timeout = httpx.Timeout(
            connect=self.config.connect_timeout_seconds,
            read=self.config.read_timeout_seconds,
            write=self.config.read_timeout_seconds,
            pool=self.config.connect_timeout_seconds,
        )
        self._client = httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            transport=self._transport,
        )

    async def close(self) -> None:
        if self._client is None:
            return
        await self._client.aclose()
        self._client = None

    async def download_bytes(self, url: str, *, max_bytes: int) -> bytes:
        if not self.config.enabled:
            raise DifyFileDownloadError("Dify file client is disabled")
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        try:
            self._validate_url(url)
        except DifyFileDownloadError:
            logger.warning(
                "Dify file download rejected reason=url_validation "
                "actual_origin=%s expected_origin=%s",
                self._safe_origin(url),
                self._format_origin(self._origin),
            )
            raise
        last_attempt = len(RETRY_DELAYS_SECONDS) - 1
        for attempt, delay in enumerate(RETRY_DELAYS_SECONDS):
            if delay:
                await asyncio.sleep(delay)
            await self.start()
            client = self._client
            if client is None:  # pragma: no cover - start always creates the client
                raise DifyFileDownloadError("Dify file client is not ready")
            try:
                async with client.stream(
                    "GET", self._request_url(url),
                    headers={"X-Request-ID": request_id.get()} if request_id.get() else None,
                ) as response:
                    if response.is_redirect:
                        raise DifyFileDownloadError("Dify file request was redirected")
                    if not response.is_success:
                        if attempt < last_attempt and response.status_code in {
                            404,
                            502,
                            503,
                            504,
                        }:
                            continue
                        logger.warning(
                            "Dify file download failed status=%s",
                            response.status_code,
                        )
                        raise DifyFileDownloadError("Dify file download failed")

                    content_length = response.headers.get("content-length")
                    if content_length is not None and int(content_length) > max_bytes:
                        raise DifyFileTooLargeError("Dify file exceeded the size limit")

                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise DifyFileTooLargeError("Dify file exceeded the size limit")
                        chunks.append(chunk)
                    return b"".join(chunks)
            except DifyFileDownloadError:
                raise
            except httpx.TimeoutException as exc:
                if attempt < last_attempt:
                    continue
                logger.warning(
                    "Dify file download transport failure type=%s",
                    type(exc).__name__,
                )
                raise DifyFileDownloadError("Dify file download timed out") from None
            except httpx.TransportError as exc:
                if attempt < last_attempt:
                    continue
                logger.warning(
                    "Dify file download transport failure type=%s",
                    type(exc).__name__,
                )
                raise DifyFileDownloadError("Dify file download failed") from None
            except RuntimeError as exc:
                if self._client is client:
                    self._client = None
                if attempt < last_attempt:
                    continue
                logger.warning(
                    "Dify file download transport failure type=%s",
                    type(exc).__name__,
                )
                raise DifyFileDownloadError("Dify file download failed") from None
            except ValueError as exc:
                logger.warning(
                    "Dify file download failed reason=value_error type=%s",
                    type(exc).__name__,
                )
                raise DifyFileDownloadError("Dify file download failed") from None
        raise AssertionError("unreachable")

    @staticmethod
    def _parse_origin(value: str) -> tuple[str, str, int | None]:
        parsed = urlsplit(value)
        if not parsed.scheme or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Dify base_url must be an absolute origin")
        return parsed.scheme.lower(), parsed.hostname.lower(), parsed.port

    @staticmethod
    def _format_origin(origin: tuple[str, str, int | None]) -> str:
        scheme, hostname, port = origin
        host = f"[{hostname}]" if ":" in hostname else hostname
        return f"{scheme}://{host}" + (f":{port}" if port is not None else "")

    def _request_url(self, value: str) -> str:
        parsed = urlsplit(value)
        scheme, hostname, port = self._request_origin
        host = f"[{hostname}]" if ":" in hostname else hostname
        netloc = host + (f":{port}" if port is not None else "")
        return urlunsplit((scheme, netloc, parsed.path, parsed.query, ""))

    @classmethod
    def _safe_origin(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            if not parsed.scheme or not parsed.hostname:
                return "invalid"
            return cls._format_origin(
                (parsed.scheme.lower(), parsed.hostname.lower(), parsed.port)
            )
        except (TypeError, ValueError):
            return "invalid"

    def _validate_url(self, value: str) -> None:
        parsed = urlsplit(value)
        candidate = (
            parsed.scheme.lower(),
            (parsed.hostname or "").lower(),
            parsed.port,
        )
        if (
            candidate != self._origin
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            raise DifyFileDownloadError("Dify file URL is not allowed")
