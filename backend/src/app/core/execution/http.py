"""Bounded, target-locked HTTP client with shared pooling and runner control."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import time
from typing import Any
import zlib

import httpx

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.policy import ExecutionPolicy
from app.core.execution.runner import CallRunner, current_deadline
from app.observability.correlation import HEADERS, downstream_headers
from app.core.request_context import request_id as current_request_id

_ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_ALLOWED_REQUEST_HEADERS = frozenset(
    {
        "accept",
        "accept-language",
        "content-type",
        "if-match",
        "if-none-match",
        "if-modified-since",
        "if-unmodified-since",
        "prefer",
    }
)
_REMOVED_RESPONSE_HEADERS = frozenset(
    {"content-encoding", "content-length", "transfer-encoding", "trailer"}
)
_SUPPORTED_ENCODINGS = frozenset({"", "identity", "gzip", "x-gzip", "deflate"})


def _invalid_response(message: str) -> DependencyError:
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE,
        ExecutionState.UNKNOWN,
        message,
    )


def _too_large() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.RESPONSE_TOO_LARGE,
        ExecutionState.UNKNOWN,
        "上游响应超过允许的大小上限，已停止读取。",
    )


def _timed_out(not_sent: bool) -> DependencyError:
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_TIMEOUT,
        ExecutionState.NOT_SENT if not_sent else ExecutionState.UNKNOWN,
        "依赖调用超出执行时限。",
    )


class _BoundedDecoder:
    """Incremental gzip/deflate decode with a per-step output bound."""

    def __init__(self, encoding: str, max_bytes: int) -> None:
        self._encoding = encoding
        self._max_bytes = max_bytes
        self._total = 0
        self._decoder = zlib.decompressobj(self._wbits())

    def _wbits(self) -> int:
        if self._encoding in {"gzip", "x-gzip"}:
            return 16 + zlib.MAX_WBITS
        return zlib.MAX_WBITS

    @property
    def total(self) -> int:
        return self._total

    def _count(self, chunk: bytes) -> bytes:
        self._total += len(chunk)
        if self._total > self._max_bytes:
            raise _too_large()
        return chunk

    def feed(self, data: bytes) -> bytes:
        output = bytearray()
        pending = data
        while pending:
            allowance = self._max_bytes - self._total + 1
            try:
                chunk = self._decoder.decompress(pending, allowance)
            except zlib.error as exc:
                raise _invalid_response("上游压缩响应无法解压。") from exc
            output.extend(self._count(chunk))
            if self._decoder.eof:
                leftover = self._decoder.unused_data
                if self._encoding in {"gzip", "x-gzip"} and leftover:
                    self._decoder = zlib.decompressobj(self._wbits())
                    pending = leftover
                    continue
                break
            tail = self._decoder.unconsumed_tail
            if tail == pending:
                raise _invalid_response("上游压缩响应无法继续解压。")
            pending = tail
        return bytes(output)

    def finish(self) -> bytes:
        output = bytearray()
        if not self._decoder.eof:
            allowance = self._max_bytes - self._total + 1
            try:
                chunk = self._decoder.flush(allowance)
            except (ValueError, zlib.error) as exc:
                raise _invalid_response("上游压缩响应不完整。") from exc
            output.extend(self._count(chunk))
        if not self._decoder.eof:
            raise _invalid_response("上游压缩响应不完整。")
        return bytes(output)


async def _read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    encoding = (response.headers.get("content-encoding") or "").strip().lower()
    if encoding not in _SUPPORTED_ENCODINGS:
        raise _invalid_response("上游响应使用了不支持的压缩编码。")
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            declared_bytes = int(declared)
        except ValueError as exc:
            raise _invalid_response("上游响应长度信息无效。") from exc
        if declared_bytes < 0:
            raise _invalid_response("上游响应长度信息无效。")
        if declared_bytes > max_bytes:
            raise _too_large()
    if response.is_stream_consumed:
        # httpx has already decoded a preloaded response (for example MockTransport).
        body = response.content
        if len(body) > max_bytes:
            raise _too_large()
        return body
    decoder = None if encoding in {"", "identity"} else _BoundedDecoder(encoding, max_bytes)
    body = bytearray()
    async for chunk in response.aiter_raw():
        if decoder is None:
            if len(body) + len(chunk) > max_bytes:
                raise _too_large()
            body.extend(chunk)
        else:
            body.extend(decoder.feed(chunk))
    if decoder is not None:
        body.extend(decoder.finish())
    if len(body) > max_bytes:
        raise _too_large()
    return bytes(body)


def _buffered_response(response: httpx.Response, body: bytes) -> httpx.Response:
    headers = [
        (key, value)
        for key, value in response.headers.multi_items()
        if key.lower() not in _REMOVED_RESPONSE_HEADERS
    ]
    headers.append(("content-length", str(len(body))))
    extensions = {
        key: value
        for key, value in response.extensions.items()
        if key in {"http_version", "reason_phrase"}
    }
    return httpx.Response(
        response.status_code,
        headers=headers,
        content=body,
        request=response.request,
        extensions=extensions,
        history=[],
    )


def _validate_headers(headers: Mapping[str, str] | None) -> dict[str, str] | None:
    if headers is None:
        return None
    if not isinstance(headers, Mapping):
        raise ValueError("headers must be a mapping")
    clean: dict[str, str] = {}
    for raw_key, value in headers.items():
        if not isinstance(raw_key, str) or raw_key.lower() not in _ALLOWED_REQUEST_HEADERS:
            raise ValueError("request header is not allowed")
        if not isinstance(value, str) or "\r" in value or "\n" in value:
            raise ValueError("invalid request header value")
        clean[raw_key] = value
    return clean


def _validate_params(params: Mapping[str, Any] | Sequence[tuple[str, Any]] | None):
    if params is None:
        return None
    if isinstance(params, Mapping):
        pairs = list(params.items())
    elif isinstance(params, Sequence) and not isinstance(params, (str, bytes)):
        pairs = list(params)
    else:
        raise ValueError("params must be a mapping or a sequence of pairs")
    result: list[tuple[str, str]] = []
    for pair in pairs:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise ValueError("params entries must be key/value pairs")
        key, value = pair
        if not isinstance(key, str) or not key:
            raise ValueError("params keys must be non-empty strings")
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError("params values must be scalar values")
        result.append((key, str(value)))
    return result


class HttpClient:
    """One reusable HTTP connection pool around a controlled CallRunner."""

    def __init__(
        self,
        base_url: str,
        *,
        policy: ExecutionPolicy,
        headers: Mapping[str, str] | None = None,
        auth: httpx.Auth | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        name: str = "http",
        propagate_correlation: bool = False,
        max_response_bytes: int | None = None,
    ) -> None:
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError("policy must be an ExecutionPolicy")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        normalized = base_url.strip()
        parsed = httpx.URL(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.host:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password:
            raise ValueError("base_url must not contain credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("base_url must not contain a query or fragment")
        if not parsed.path.endswith("/"):
            normalized = normalized + "/"
        self._base_url = httpx.URL(normalized)
        if type(propagate_correlation) is not bool:
            raise ValueError("propagate_correlation must be a boolean")
        self._propagate = propagate_correlation
        self._origin = (self._base_url.scheme, self._base_url.host, self._base_url.port)
        self._policy = policy
        self._name = name
        self._transport = transport
        self._auth = auth
        self._default_headers = self._validate_server_headers(headers)
        limit = policy.http_max_response_bytes if max_response_bytes is None else max_response_bytes
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_response_bytes must be a positive integer")
        if limit > policy.http_max_response_bytes:
            raise ValueError("max_response_bytes cannot exceed the shared policy limit")
        self._max_response_bytes = limit
        self._runner = CallRunner(
            policy, name=f"http:{name}", max_concurrency=policy.http_max_concurrency
        )
        self._client: httpx.AsyncClient | None = None
        self._closed = False

    @staticmethod
    def _validate_server_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
        if headers is None:
            return {}
        if not isinstance(headers, Mapping):
            raise ValueError("headers must be a mapping")
        clean: dict[str, str] = {}
        for key, value in headers.items():
            if not isinstance(key, str) or not key or any(c.isspace() for c in key):
                raise ValueError("invalid server header name")
            if not isinstance(value, str) or "\r" in value or "\n" in value:
                raise ValueError("invalid server header value")
            if key.lower() in {header.lower() for header in HEADERS}:
                raise ValueError("reserved correlation header")
            clean[key] = value
        return clean

    @property
    def base_url(self) -> httpx.URL:
        return self._base_url

    @property
    def started(self) -> bool:
        return self._client is not None

    async def start(self) -> None:
        if self._closed:
            raise RuntimeError("HttpClient has been closed")
        if self._client is not None:
            return
        client_headers = dict(self._default_headers)
        if not any(key.lower() == "accept-encoding" for key in client_headers):
            client_headers["Accept-Encoding"] = "gzip, deflate"
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=client_headers,
            auth=self._auth,
            transport=self._transport,
            follow_redirects=False,
            event_hooks={"request": [self._attach_correlation]},
            trust_env=False,
            timeout=httpx.Timeout(
                connect=self._policy.http_connect_timeout_seconds,
                read=self._policy.http_read_timeout_seconds,
                write=self._policy.http_connect_timeout_seconds,
                pool=self._policy.http_connect_timeout_seconds,
            ),
            limits=httpx.Limits(
                max_connections=self._policy.http_max_concurrency,
                max_keepalive_connections=self._policy.http_max_concurrency,
            ),
        )

    async def close(self) -> None:
        if self._closed and self._client is None:
            return
        self._closed = True
        client, self._client = self._client, None
        await self._runner.finish_with(lambda: self._finish_close(client))

    async def _finish_close(self, client: httpx.AsyncClient | None) -> None:
        try:
            await self._runner.aclose()
        finally:
            if client is not None:
                await client.aclose()

    def _resolve_target(self, path: str) -> httpx.URL:
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise ValueError("path must be a relative path beginning with one slash")
        if "\\" in path:
            raise ValueError("path must not contain a backslash")
        target = self._base_url.join(path.lstrip("/"))
        if (target.scheme, target.host, target.port) != self._origin:
            raise ValueError("path changes the configured target origin")
        if target.username or target.password:
            raise ValueError("path must not contain credentials")
        return target

    async def _attach_correlation(self, request: httpx.Request) -> None:
        # Auth handlers may produce a second request. Check every final URL.
        for key in HEADERS:
            request.headers.pop(key, None)
        url = request.url
        if self._propagate and (url.scheme, url.host, url.port) == self._origin:
            request.headers.update(downstream_headers())

    def _request_headers(self, headers: Mapping[str, str] | None) -> dict[str, str] | None:
        clean = _validate_headers(headers)
        if clean is None:
            clean = {}
        request_id = current_request_id.get()
        if request_id and "x-request-id" not in {key.lower() for key in clean}:
            clean["X-Request-ID"] = request_id
        return clean or None

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | Sequence[tuple[str, Any]] | None = None,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        if self._client is None:
            raise RuntimeError("HttpClient must be started before requesting")
        if not isinstance(method, str) or method.upper() not in _ALLOWED_METHODS:
            raise ValueError("unsupported HTTP method")
        target = self._resolve_target(path)
        clean_params = _validate_params(params)
        request_headers = self._request_headers(headers)
        upper = method.upper()
        return await self._runner.run_async(
            lambda: self._send(upper, target, clean_params, json, request_headers)
        )

    async def get(self, path: str, **options: Any) -> httpx.Response:
        return await self.request("GET", path, **options)

    async def post(self, path: str, **options: Any) -> httpx.Response:
        return await self.request("POST", path, **options)

    def _timeout_for(self, remaining: float) -> httpx.Timeout:
        return httpx.Timeout(
            connect=min(self._policy.http_connect_timeout_seconds, remaining),
            read=min(self._policy.http_read_timeout_seconds, remaining),
            write=remaining,
            pool=remaining,
        )

    async def _send(
        self,
        method: str,
        target: httpx.URL,
        params: list[tuple[str, str]] | None,
        json_body: Any,
        headers: dict[str, str] | None,
    ) -> httpx.Response:
        client = self._client
        if client is None:
            raise RuntimeError("HttpClient is not started")
        deadline = current_deadline()
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            raise _timed_out(not_sent=True)
        timeout = self._timeout_for(remaining if remaining is not None else 60.0)
        try:
            async with client.stream(
                method,
                target,
                params=tuple(params) if params is not None else None,
                json=json_body,
                headers=headers,
                timeout=timeout,
                follow_redirects=False,
            ) as response:
                body = await _read_limited(response, self._max_response_bytes)
                return _buffered_response(response, body)
        except DependencyError:
            raise
        except httpx.ConnectTimeout as exc:
            raise _timed_out(not_sent=True) from exc
        except httpx.PoolTimeout as exc:
            raise _timed_out(not_sent=True) from exc
        except httpx.ConnectError as exc:
            raise DependencyError(
                DependencyErrorCode.DEPENDENCY_CONNECTION_FAILED,
                ExecutionState.NOT_SENT,
                "无法建立上游连接，未发送请求。",
            ) from exc
        except httpx.TimeoutException as exc:
            raise _timed_out(not_sent=False) from exc
        except httpx.DecodingError as exc:
            raise _invalid_response("上游响应无法解压。") from exc
        except httpx.HTTPError as exc:
            raise DependencyError(
                DependencyErrorCode.DEPENDENCY_UNAVAILABLE,
                ExecutionState.UNKNOWN,
                "上游传输失败，无法确认上游执行结果。",
            ) from exc
        except OSError as exc:
            raise DependencyError(
                DependencyErrorCode.DEPENDENCY_CONNECTION_FAILED,
                ExecutionState.NOT_SENT,
                "无法建立上游连接，未发送请求。",
            ) from exc
