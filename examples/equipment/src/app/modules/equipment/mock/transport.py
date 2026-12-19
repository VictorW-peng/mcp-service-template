"""An in-process httpx MockTransport for the equipment HTTP adapter."""

from __future__ import annotations

from typing import Any

import httpx

from ..adapters.http import ALARMS_PATH, STATUS_PATH
from . import data


def _bad_request(message: str) -> httpx.Response:
    return httpx.Response(400, json={"error": message})


def build_mock_transport() -> httpx.MockTransport:
    async def handle(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            return httpx.Response(405, json={"error": "method_not_allowed"})
        params = request.url.params
        workshop_id = params.get("workshop_id")
        device_id = params.get("device_id")
        if not workshop_id or not device_id:
            return _bad_request("workshop_id and device_id are required")
        if request.url.path == STATUS_PATH:
            if set(params.keys()) != {"workshop_id", "device_id"}:
                return _bad_request("unexpected query parameters")
            payload = data.status_payload(workshop_id, device_id)
            if payload is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(200, json=payload)
        if request.url.path == ALARMS_PATH:
            if set(params.keys()) != {"workshop_id", "device_id", "limit"}:
                return _bad_request("unexpected query parameters")
            try:
                limit = int(params.get("limit", ""))
            except ValueError:
                return _bad_request("limit must be an integer")
            if limit < 1 or limit > 1001:
                return _bad_request("limit is outside the allowed range")
            if data.status_payload(workshop_id, device_id) is None:
                return httpx.Response(404, json={"error": "not_found"})
            rows: list[dict[str, Any]] = data.alarm_rows(workshop_id, device_id)
            return httpx.Response(
                200,
                json={
                    "items": rows[:limit],
                    "has_more": len(rows) > limit,
                    "total": len(rows),
                },
            )
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handle)
