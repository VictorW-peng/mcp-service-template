"""ASGI authentication for the mounted MCP transport, plus request-ID propagation."""

import re
from secrets import compare_digest
from uuid import uuid4

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.request_context import request_id as current_request_id


class RequestSecurityMiddleware:
    def __init__(self, app, *, token: str | None, observer):
        self.observer = observer
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        request_id = headers.get("x-request-id", "")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", request_id):
            request_id = uuid4().hex
            if "x-request-id" in headers:
                self.observer.invalid("http_request_id", request_id)
        scope.setdefault("state", {})["request_id"] = request_id

        rejection_status = None
        bearer_denied = False

        async def send_with_request_id(message):
            nonlocal rejection_status
            if message["type"] == "http.response.body" and rejection_status is not None:
                # Only these fixed SDK rejection responses identify a DNS protection failure.
                reason = "other"
                if bearer_denied:
                    reason = "bearer"
                elif (
                    path == "/mcp"
                    and rejection_status == 421
                    and message.get("body") == b"Invalid Host header"
                ):
                    reason = "host"
                elif (
                    path == "/mcp"
                    and rejection_status == 403
                    and message.get("body") == b"Invalid Origin header"
                ):
                    reason = "origin"
                self.observer.reject(reason, rejection_status, request_id)
                rejection_status = None
            if message["type"] == "http.response.start":
                status = message["status"]
                if protected and status in (401, 403, 421):
                    rejection_status = status
                message = dict(message)
                message["headers"] = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"x-request-id"
                ] + [(b"x-request-id", request_id.encode())]
            await send(message)

        path = scope["path"]
        protected = path == "/mcp" or path.startswith("/mcp/")
        if protected and self.token:
            authorization = headers.get("authorization", "")
            if not compare_digest(authorization.encode(), f"Bearer {self.token}".encode()):
                bearer_denied = True
                await JSONResponse(
                    {"errorCode": "UNAUTHORIZED", "message": "Missing or invalid bearer token"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )(scope, receive, send_with_request_id)
                return
        context_token = current_request_id.set(request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            current_request_id.reset(context_token)
